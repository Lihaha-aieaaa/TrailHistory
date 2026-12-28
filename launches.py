"""Optional local command evidence. Never establishes ownership."""
import hashlib,json,re,time,os
from pathlib import Path

def launch_key(command,r=None):
    """Accept only a single literal prompt-mode CLI launch. Never shell-evaluate input."""
    import shlex
    if not isinstance(command,str) or len(command)>16384:return None
    try:args=shlex.split(command)
    except ValueError:return None
    if len(args)!=3 or Path(args[0]).name not in ('kimi','zcode') or args[1] not in ('-p','--prompt'):return None
    if len(args[2].strip())<10 or any(x in args[2] for x in ('$',chr(96))):return None
    if r is not None:
        policy=r.extension('prompt_policy')
        if policy.disabled(r) or policy.refusal(args[2]):return None
        text,reason=policy.candidate(r,args[2],veto='')
        if reason!='stored' or not policy.screened(r,text,reason)[0]:return None
    return Path(args[0]).name,hashlib.sha256(args[2].strip().encode()).hexdigest()

def note_launch(r,task,command,when=None):
    received=time.time_ns()//1_000_000
    pair=launch_key(command,r)
    if not pair:return
    with r.lock('capture.lock'):
        if not r.extension('prompt_policy').allowed_at(r,received) or r.relationship(task).get('share_blocked'):return
        path=r.HOME/'launches.json'
        now=time.time()
        rows=[row for row in r.read(path,[]) if now-row['at']<180]
        rows.append(dict(kind=pair[0],digest=pair[1],at=when or now,task=task))
        r.write(path,rows[-64:])

def codex_launches(r,at):
    """Only inspect recent in-project Codex tool calls, never prompts or responses."""
    import datetime
    for entry in (r.HOME/'current').glob('*'):
        if not entry.is_file() or entry.stat().st_mtime<at-86400:continue
        key=r.read(entry,{}).get('round')
        if not re.fullmatch('[a-f0-9]{10}',key or ''):continue
        link=r.read(r.HOME/'links'/(key+'.json'),{})
        if link.get('share_blocked') or link.get('agent')!='codex' or not link.get('rollout'):continue
        path=r.SESSIONS/link['rollout']
        if not path.is_relative_to(r.SESSIONS) or not path.name.endswith('-'+link['session']+'.jsonl'):continue
        try:
            if path.stat().st_mtime<at-90:continue
            with r.open_rollout(path,link['session']) as f:
                f.seek(max(0,os.fstat(f.fileno()).st_size-1024*1024))
                if f.tell():f.readline()
                turn=None
                for line in f:
                    if not any(k in line for k in (b'turn_context',b'custom_tool_call',b'function_call')):continue
                    try:
                        obj=json.loads(line)
                        data=obj['payload']
                        if obj.get('type')=='turn_context':
                            turn=r.fingerprint(link['session']+'|'+data['turn_id']) if r.accepts_directory(data['cwd']) else None
                            continue
                        if turn!=key or obj.get('type')!='response_item':continue
                        ts=datetime.datetime.fromisoformat(obj['timestamp'].replace('Z','+00:00')).timestamp()
                        if not -2<=at-ts<=90:continue
                        if data.get('type')=='function_call' and data.get('name') in ('exec_command','shell_command'):
                            args=json.loads(data['arguments'])
                            cmd=args.get('cmd') or args.get('command')
                        elif data.get('type')=='custom_tool_call' and data.get('name')=='exec':
                            match=re.search(r"""tools\.exec_command\(\{\s*cmd:\s*("(?:[^"\\]|\\.)*"|[^\w\s][^\n]+?[^\w\s])\s*[,}]""",data['input'])
                            if not match:continue
                            token=match[1]
                            if token.startswith('"'):cmd=json.loads(token)
                            elif token[0]==token[-1]==chr(96) and '\\' not in token:cmd=token[1:-1]
                            else:continue
                        else:continue
                        pair=launch_key(cmd)
                        if pair:yield pair,key
                    except (KeyError,ValueError,TypeError,AttributeError):continue
        except (OSError,ValueError,RuntimeError):continue

def launch_parent(r,kind,raw,stamp):
    """Return a unique round for literal prompt matches. Ambiguity is not a link."""
    if not stamp or not raw:return ''
    if len(raw.strip())<10:return ''
    at=stamp/1000
    pair=(kind,hashlib.sha256(raw.strip().encode()).hexdigest())
    hits=[row['task'] for row in r.read(r.HOME/'launches.json',[])
          if -2<=at-row['at']<=90 and (row['kind'],row['digest'])==pair]
    hits.extend(key for found,key in codex_launches(r,at) if found==pair)
    if len(hits)!=1:return ''
    return hits[0]
