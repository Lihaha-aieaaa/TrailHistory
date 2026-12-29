"""Merge or remove only the project hooks owned by this runtime."""
import json,os,shlex,tempfile,subprocess,stat
from pathlib import Path

PROJECT_HOOKS={
    'opencode':('.opencode/plugins/trailhistory.js',('chat.message','session.created','session.updated','message.updated',
                                                    'message.part.updated','session.idle','session.error','tool.execute.before','shell.env')),
    'codex':('.codex/hooks.json',('PostToolUse','UserPromptSubmit','Stop')),
    'gemini':('.gemini/settings.json',('BeforeAgent','AfterTool','AfterAgent')),
    'antigravity':('.agents/hooks.json',('PreInvocation','PostToolUse','Stop')),
    'claude':('.claude/settings.local.json',('UserPromptSubmit','PostToolUse','PostToolUseFailure','SubagentStart','SubagentStop','Stop')),
}

def definitions(cfg,runtime,kind='codex'):
    if kind=='opencode':
        # No local absolute paths or shell command in a possibly shared checkout.
        store=json.dumps(Path(runtime).parent.name)
        return ("""import {homedir} from "node:os";
import {dirname,join} from "node:path";
import {fileURLToPath,pathToFileURL} from "node:url";
const project=dirname(dirname(dirname(fileURLToPath(import.meta.url))));
const file=join(homedir(),".local","share","""+store+""","opencode.mjs");
const load=()=>import(pathToFileURL(file).href);
export default {
  id:"trailhistory",
  async server(ctx){try{return (await load()).attach(ctx,project)}catch{return {}}},
  async setup(ctx){try{return (await load()).attachV2(ctx,project)}catch{}}
};
""").encode()
    args=[cfg['python'],'-IB',str(runtime),kind]
    if os.name=='nt':
        if any(c in arg for arg in args for c in '%!&|<>^'):raise ValueError('Unsafe Windows hook path')
        # Claude runs project commands in Git Bash, where bare backslashes escape characters.
        cmd=shlex.join([arg.replace(chr(92),'/') for arg in args]) if kind=='claude' else subprocess.list2cmdline(args)
    else:cmd=shlex.join(args)
    handler={'type':'command','command':cmd,'timeout':15000 if kind=='gemini' else 15}
    if kind=='antigravity':
        return {'PreInvocation':[handler],'PostToolUse':[{'matcher':'.*','hooks':[handler]}],'Stop':[handler]}
    return {event:{'hooks':[handler]} for event in PROJECT_HOOKS[kind][1]}

def atomic(path,data,mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
    os.chmod(f.name,mode)
    os.replace(f.name,path)

def update(cfg,runtime,tx,remove=False,*,retry=False):
    for kind,(relative,_) in PROJECT_HOOKS.items():
        if cfg.get(kind):
            path=Path(cfg['root'])/relative
            entries=definitions(cfg,runtime,kind)
            if kind=='opencode':plugin(path,entries,tx,remove,retry=retry)
            else:merge(path,entries,tx,remove,retry=retry)

def plugin(path,body,tx,remove,*,retry=False):
    for entry in (path.parent.parent,path.parent,path):
        if linked(entry):raise ValueError('Refusing linked OpenCode plugin')
    if path.exists():
        info=path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size!=len(body)
                or path.read_bytes()!=body):
            if remove:return
            raise ValueError('Conflicting OpenCode plugin')
        if retry and not remove:return
        if not remove:raise ValueError('Already registered')
        path.unlink()
        tx.callback(atomic,path,body,info.st_mode&0o777)
        return
    if remove:return
    for folder in (path.parent.parent,path.parent):
        if not folder.exists():
            folder.mkdir(mode=0o700)
            tx.callback(folder.rmdir)
    with path.open('xb') as stream:
        tx.callback(path.unlink,missing_ok=True)
        stream.write(body)

def linked(p):
    return p.is_symlink() or (p.exists() and getattr(p.lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)

def merge(path,entries,tx,remove,*,retry=False):
    if linked(path.parent) or linked(path):raise ValueError('Refusing linked hooks')
    if remove and not path.is_file():return
    if not path.parent.exists():
        path.parent.mkdir()
        tx.callback(path.parent.rmdir)
    original=path.read_bytes() if path.exists() else None
    mode=path.stat().st_mode&0o777 if original is not None else 0o600
    obj=json.loads(original) if original is not None else {}
    if not isinstance(obj,dict) or not isinstance(obj.get('hooks',{}),dict):raise ValueError('Invalid hooks file')
    if path.parent.name=='.agents':
        key='trail-history'
        if remove:
            if obj.get(key)!=entries:return
            del obj[key]
        else:
            if retry and obj.get(key)==entries:return
            if key in obj:raise ValueError('Conflicting Antigravity hook')
            obj[key]=entries
        save(path,obj,original,mode,tx)
        return
    groups=obj.setdefault('hooks',{})
    if retry and not remove:
        present=[isinstance(groups.get(event),list) and groups[event].count(entry)==1 for event,entry in entries.items()]
        if all(present):return
        if any(present):raise ValueError('Partially changed hooks')
    changed=False
    for event,entry in entries.items():
        if remove and event not in groups:continue
        items=groups.setdefault(event,[])
        if not isinstance(items,list):raise ValueError('Conflicting hooks')
        if remove:
            if entry not in items:continue
            items.remove(entry)
            changed=True
            if not items:groups.pop(event)
        else:
            if entry in items:raise ValueError('Already registered')
            items.append(entry)
    if remove and not changed:return
    if not groups:obj.pop('hooks',None)
    save(path,obj,original,mode,tx)

def save(path,obj,original,mode,tx):
    if original is None:tx.callback(path.unlink,missing_ok=True)
    else:tx.callback(atomic,path,original,mode)
    if obj:atomic(path,(json.dumps(obj,indent=2,ensure_ascii=False)+'\n').encode(),mode)
    else:path.unlink()
