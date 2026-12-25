"""Merge or remove only the project hooks owned by this runtime."""
import json,os,shlex,tempfile,subprocess,stat
from pathlib import Path

PROJECT_HOOKS={
    'codex':('.codex/hooks.json',('PostToolUse','UserPromptSubmit','Stop')),
    'gemini':('.gemini/settings.json',('BeforeAgent','AfterTool','AfterAgent')),
    'antigravity':('.agents/hooks.json',('PreInvocation','PostToolUse','Stop')),
    'claude':('.claude/settings.local.json',('UserPromptSubmit','PostToolUse','PostToolUseFailure','SubagentStart','SubagentStop','Stop')),
}

def definitions(cfg,runtime,kind='codex'):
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

def update(cfg,runtime,tx,remove=False):
    for kind,(relative,_) in PROJECT_HOOKS.items():
        if cfg.get(kind):
            merge(Path(cfg['root'])/relative,definitions(cfg,runtime,kind),tx,remove)

def merge(path,entries,tx,remove):
    def linked(p):
        return p.is_symlink() or (p.exists() and getattr(p.lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)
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
            if key in obj:raise ValueError('Conflicting Antigravity hook')
            obj[key]=entries
        save(path,obj,original,mode,tx)
        return
    groups=obj.setdefault('hooks',{})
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
