"""Client boundaries. The recorder consumes the same event fields for push and pull clients."""
import json,re
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

class Adapter(NamedTuple):
    mode:str
    delivery:str
    launcher:str=''
    parent_env:str=''
    call_env:str=''
    prompt_match:bool=False
    rollout:bool=False
    setting:str=''

CLIENTS={
    'gemini':Adapter('cli','hook',setting='gemini'),
    'antigravity':Adapter('app-cli','hook',setting='antigravity'),
    'claude':Adapter('cli','hook',setting='claude'),
    'codex':Adapter('unknown','hook','deepseek','DSH_SESSION_ID','DSH_TRAIL_CALL',rollout=True,setting='codex'),
    'deepseek':Adapter('harness','hook','codex','CODEX_THREAD_ID','CODEX_TOOL_CALL_ID',setting='deepseek'),
    'kimi':Adapter('kimi-cli','reader',prompt_match=True),
    'zcode':Adapter('app-cli','reader',prompt_match=True),
    'external':Adapter('unknown','external'),
}
OPTIONAL=('kimi','zcode','deepseek')
LABELS={'kimi-cli':'kimi','kimi-app':'kimi','zcode':'zcode','deepseek':'deepseek'}

def enabled(kind,config):
    flag=CLIENTS[kind].setting
    # Older installations accepted the manually registered Harness bridge.
    return not flag or config.get(flag,kind in ('codex','deepseek')) is True

def readers(r,home=None):
    """Per-reader activation cutoffs. The old empty opt-in marker enabled both."""
    marker=(home or r.HOME)/'sources.enabled'
    try:info=r.host.regular_file(marker)
    except FileNotFoundError:return {}
    if not info.st_size:return dict(kimi=0,zcode=0)
    if info.st_size>256:raise ValueError('Invalid reader settings')
    with r.host.open_source(marker,expected=info) as f:data=json.loads(f.read(257))
    if not isinstance(data,dict) or any(k not in ('kimi','zcode') or type(t) is not int or t<0 for k,t in data.items()):
        raise ValueError('Invalid reader settings')
    return data

def select_readers(r,previous,names):
    import time
    wanted=set(names)&{'kimi','zcode'}
    if wanted==previous.keys():return
    marker=r.HOME/'sources.enabled'
    if not wanted:return marker.unlink(missing_ok=True)
    now=int(time.time()*1000)
    r.write(marker,{k:previous.get(k,now) for k in wanted})

def initial_readers(r,args):
    select_readers(r,{},[k for k in ('kimi','zcode') if args.sources or getattr(args,k)])

def project_settings(r):
    # Earlier installations also wrote an explicit home for the main project.
    path=r.BASE/('projects.json' if r.HOME!=r.BASE else 'settings.json')
    with r.host.open_source(path) as f:settings=json.load(f)
    if not isinstance(settings,dict):raise ValueError('Invalid project settings')
    cfg=settings.get(r.HOME.name,{}) if r.HOME!=r.BASE else settings
    if not isinstance(cfg,dict) or cfg.get('archived') or any(cfg.get(k)!=r.CFG.get(k) for k in ('root','identity')):
        raise ValueError('Project settings changed')
    return path,settings,cfg

@contextmanager
def permission(r,kind):
    """Finish in-flight reads before an opt-out returns, including a hook waiting on stdin."""
    if kind not in OPTIONAL:
        yield enabled(kind,r.CFG)
        return
    with r.lock('readers.lock'):
        if kind=='deepseek':yield enabled(kind,r.CFG) and enabled(kind,project_settings(r)[2])
        else:yield kind in readers(r)

def clients(r,argv):
    import argparse
    if not argv:return status(r)
    if argv==['--check']:return print(json.dumps(r.extension('client_check').check(r)))
    parser=argparse.ArgumentParser(prog='clients',allow_abbrev=False)
    for option in ('--enable','--disable'):
        parser.add_argument(option,choices=OPTIONAL,action='append',default=[])
    args=parser.parse_args(argv)
    on,off=set(args.enable),set(args.disable)
    if on&off:parser.error('Do not enable and disable the same client')
    with r.host.locked(r.BASE/'setup.lock'),r.host.locked(r.BASE/'projects.lock'),r.lock('readers.lock'):
        if any((r.BASE/name).exists() for name in ('maintenance','uninstalled')):
            raise ValueError('Inactive installation')
        path,settings,cfg=project_settings(r)
        if on:
            st=r.ROOT.stat()
            if (not r.ROOT.is_dir() or r.ROOT.resolve()!=r.ROOT or
                    ('identity' in cfg and cfg['identity']!=[st.st_dev,st.st_ino])):raise ValueError('Root replaced')
        previous=readers(r)
        accept='deepseek' in on
        update='deepseek' in (on|off) and cfg.get('deepseek') is not accept
        if update:
            cfg=dict(cfg,deepseek=accept)
            r.write(path,settings|{r.HOME.name:cfg} if r.HOME!=r.BASE else cfg)
        try:select_readers(r,previous,(previous.keys()|on)-off)
        except Exception:
            if update:r.write(path,settings)
            raise
        if 'deepseek' in cfg:r.CFG['deepseek']=cfg['deepseek']
    status(r)

def hook(kind,data,env):
    spec=CLIENTS[kind]
    if spec.delivery!='hook':raise ValueError('not a hook adapter')
    if kind in ('gemini','antigravity'):return google_hook(kind,data,env)
    if kind=='claude':return claude_hook(data,env)
    # Never accept parent evidence injected via the serialized tool arguments.
    data={k:v for k,v in data.items() if not k.startswith('_')}
    if kind=='codex':
        signal(data,data,'last_assistant_message')
        data.pop('last_assistant_message',None)
    return dict(data,_upstream=spec.launcher,_launcher=env.get(spec.parent_env,''),_call=env.get(spec.call_env,''))

def identity(kind,data,origin):
    spec=CLIENTS[kind]
    if spec.rollout:
        mode,parent=origin(data.get('transcript_path'))
        if data.get('agent_id') or data.get('agent_type'):mode='subagent'
    else:
        mode=data.get('session_origin',spec.mode)
        if mode not in ('cli','subagent','side','rewind','harness','kimi-cli','kimi-app','app-cli'):mode='unknown'
        parent=data.get('parent_session','') if mode=='subagent' else ''
    if not isinstance(parent,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',parent):parent=''
    return mode,parent

def pulled(root,sid,turn,kind,mode,parent,prompt='',command='',code=None,output='',event_ms=None,tool_error=None):
    data=dict(cwd=str(root),session_id=str(sid),turn_id=str(turn),event_ms=event_ms,
              session_origin=mode,parent_session=parent)
    if kind=='start':data.update(hook_event_name='UserPromptSubmit',prompt=prompt)
    elif kind=='test':
        data.update(tool_name='Bash',checks=command,tool_response={
            'exit_code':code if type(code) is int else None,'tool_error':tool_error,
            'output':output[-3000:] if isinstance(output,str) else ''})
    elif kind=='activity':data.update(tool_name='edit')
    else:raise ValueError('unknown reader event')
    return data

def status(r):
    """Only use project diagnostics. No client subprocesses or transcript reads."""
    import time
    beat=r.read(r.HOME/'heartbeat.json',{})
    if (r.HOME/'paused').exists():health='已暂停'
    elif not 0<=time.time()-beat.get('time',0)<16:health='无近期心跳'
    elif beat.get('build')!=r.build_id():health='后台版本与本机文件不一致'
    else:health='运行中'
    print('项目监听',health)
    sources=readers(r)
    for label,kind in [('gemini','gemini'),('antigravity','antigravity'),('claude','claude'),('codex','codex'),*LABELS.items()]:
        if not enabled(kind,r.CFG) or (CLIENTS[kind].delivery=='reader' and kind not in sources):
            state='未启用'
        elif (r.HOME/(label+'.issue')).exists():
            state='读取异常，请查看 status'
        elif event:=r.read(r.HOME/(label+'.seen'),{}):
            state='最后收到 '+time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(event['time']))
        else:state='尚无事件'
        print(label,state)
    if any(r.HOME.glob('*.issue')):print('存在诊断信息，请查看 status')
    print('事件时间仅代表曾收到信号。请用时间线核对实际提示词和测试结果。')

def locations(args):
    # Keep only paths needed to check scope, never file content.
    if not isinstance(args,dict):return {}
    result={key:args[key] for key in ('file_path','path','workdir') if key in args}
    if 'TargetFile' in args:result['file_path']=args['TargetFile']
    if 'Cwd' in args:result['workdir']=args['Cwd']
    return result

def signal(row,data,key):
    if isinstance(data.get('transcript_path'),str):row['transcript_path']=data['transcript_path']
    reply=data.get(key)
    if row.get('hook_event_name')=='Stop' and isinstance(reply,str) and reply.strip():row['_reply_observed']=True

def exit_value(result):
    """Native clients use two spellings. A conflicting pair has no reliable value."""
    if not isinstance(result,dict):return None
    codes=[result[k] for k in ('exitCode','exit_code') if k in result]
    if codes and all(type(code) is int and code==codes[0] for code in codes):return codes[0]

def claude_hook(data,env):
    """Normalize Claude Code hooks without passing transcripts or agent replies through."""
    import hashlib
    event=data.get('hook_event_name')
    sid=data.get('session_id')
    turn=data.get('prompt_id') or data.get('turn_id')
    agent=data.get('agent_id')
    if not all(isinstance(v,str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',v) for v in (sid,turn)):
        raise ValueError('Missing Claude Code identity')
    if event in ('SubagentStart','SubagentStop') and not agent:raise ValueError('Missing agent id')
    row=dict(cwd=data.get('cwd'),session_id=sid,turn_id=turn,hook_event_name=event)
    if not agent:signal(row,data,'last_assistant_message')
    if agent:
        if not isinstance(agent,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',agent):raise ValueError('Invalid agent id')
        branch=hashlib.sha256((sid+'|'+agent).encode()).hexdigest()[:24]
        row.update(session_id='agent-'+branch,session_origin='subagent',parent_session=sid,
                   _native_round=hashlib.sha256((sid+'|'+turn).encode()).hexdigest()[:10],
                   hook_event_name={'SubagentStart':'UserPromptSubmit','SubagentStop':'Stop'}.get(event,event))
    elif event=='UserPromptSubmit':
        prompt=data.get('prompt')
        if isinstance(prompt,str) and not re.search(r'<(?:task-notification|system-reminder|teammate-message|local-command-[\w-]+)\b',prompt,re.I):
            row['prompt']=prompt
        # An inherited pair from more than one launcher cannot establish the direct parent.
        pairs=[(s.launcher,env.get(s.parent_env),env.get(s.call_env)) for s in CLIENTS.values()
               if s.call_env and env.get(s.call_env) and env.get(s.parent_env)]
        if len(pairs)==1:row['_upstream'],row['_launcher'],row['_call']=pairs[0]
    if event in ('PostToolUse','PostToolUseFailure'):
        name=data.get('tool_name')
        row.update(tool_name=name,tool_use_id=data.get('tool_use_id'),tool_input=locations(data.get('tool_input')))
        if name=='Bash':
            row['tool_input']['command']=(data.get('tool_input') or {}).get('command','')
            failed=event=='PostToolUseFailure'
            result=data.get('tool_response') or {}
            if not isinstance(result,dict):result={}
            code=exit_value(result)
            if failed and 'exitCode' not in result and 'exit_code' not in result:
                match=re.match(r'\AExit code ([1-9]\d{0,3})(?:\r?\n|$)',str(data.get('error','')))
                if match:code=int(match[1])
            stdout=result.get('stdout','')
            # Claude also reports an ordinary nonzero shell exit via PostToolUseFailure.
            failed_without_status=failed and (type(code) is not int or not 0<abs(code)<=9999)
            row['tool_response']=dict(exit_code=code,
                tool_error=failed_without_status or bool(result.get('interrupted')),
                output=stdout[-3000:] if isinstance(stdout,str) else '')
    return row

def google_path(value):
    if not isinstance(value,str) or not value.strip() or '\0' in value:
        raise ValueError('Invalid hook path')
    path=Path(value)
    if '..' in path.parts:raise ValueError('Parent traversal')
    return path

def google_locations(args,ag,cwd,workspace):
    """Check aliases before discarding tool arguments. Never infer paths from commands."""
    if not isinstance(args,dict):raise ValueError('Invalid tool arguments')
    files=('Path','TargetFile','file_path','path') if ag else ('file_path','path','TargetFile')
    dirs=('Cwd','workdir') if ag else ('dir_path','workdir','Cwd')
    result={}
    for field,keys in [('file_path',files),('workdir',dirs)]:
        values=[args[k] for k in keys if k in args]
        if not values:continue
        base=google_path(cwd)
        target=base/google_path(values[0])
        if result or any(base/google_path(v)!=target for v in values[1:]):raise ValueError('Ambiguous tool location')
        if workspace and not target.is_relative_to(workspace):raise ValueError('Outside workspace')
        result[field]=values[0]
    return result

def google_hook(kind,data,env):
    """Normalize the two distinct Google schemas. Discard responses and transcripts."""
    ag=kind=='antigravity'
    sid=data.get('conversationId' if ag else 'session_id')
    if not isinstance(sid,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',sid):raise ValueError('Missing session')
    event=data.get('hookEventName' if ag else 'hook_event_name')
    name=dict(PreInvocation='UserPromptSubmit',PostToolUse='PostToolUse',Stop='Stop') if ag else dict(
        BeforeAgent='UserPromptSubmit',AfterTool='PostToolUse',AfterAgent='Stop')
    row=dict(cwd=data.get('cwd'),session_id=sid,hook_event_name=name[event])
    if not ag:signal(row,data,'prompt_response')
    workspace=None
    if ag:
        if 'workspacePaths' in data:
            paths=data['workspacePaths']
            if not isinstance(paths,list) or len(paths)!=1:raise ValueError('Expected one workspace')
            workspace=google_path(paths[0])
            cwd=google_path(row['cwd'])
            if not workspace.is_absolute() or not cwd.is_relative_to(workspace):raise ValueError('Outside workspace')
            if cwd!=workspace:row['_workspace']=str(workspace)
        root=data.get('rootConversationId')
        if root and root!=sid:row.update(session_origin='subagent',parent_session=root)
    if name[event]=='UserPromptSubmit':
        if ag and data.get('invocationNum',0)!=0:raise ValueError('Repeated invocation')
        row['prompt']=data.get('lastUserInput' if ag else 'prompt','')
        pairs=[(s.launcher,env[s.parent_env],env[s.call_env]) for s in CLIENTS.values()
               if s.call_env and env.get(s.call_env) and env.get(s.parent_env)]
        if len(pairs)==1:row['_upstream'],row['_launcher'],row['_call']=pairs[0]
    elif name[event]=='PostToolUse':
        call=data.get('toolCall') if ag else data
        if not isinstance(call,dict):raise ValueError('Invalid tool call')
        tool=call.get('name' if ag else 'tool_name')
        if not isinstance(tool,str) or not tool.strip():raise ValueError('Missing tool name')
        args=call.get('args' if ag else 'tool_input',{})
        row.update(tool_name=tool,tool_input=google_locations(args,ag,row['cwd'],workspace))
        edits=(('write_file','edit_file','write_to_file','replace_file_content','multi_replace_file_content')
               if ag else ('write_file','replace'))
        if tool in edits:
            if 'file_path' not in row['tool_input']:raise ValueError('Missing edit target')
            row['tool_name']='edit'
        if tool==('run_command' if ag else 'run_shell_command'):
            code=None
            if ag:
                match=re.match(r'\ACommand exited with code (-?\d{1,4})\.',str(data.get('result','')))
                if match:code=int(match[1])
            else:code=exit_value(data.get('tool_response'))
            row.update(tool_name='shell',tool_input=dict(row['tool_input'],command=args.get('CommandLine' if ag else 'command','')),
                       tool_response=dict(exit_code=code,tool_error=bool(data.get('error'))))
    return row

def google_round(r,kind,event):
    # Neither protocol provides a stable turn id. Reuse only the same open session.
    import uuid
    if '_workspace' in event:
        if not r.accepts_directory(event['_workspace']):return None
        del event['_workspace']
    sid=event['session_id']
    current=r.read(r.HOME/'current'/r.fingerprint(kind+'|'+sid),{})
    active=r.relationship(current.get('round',''))
    if event['hook_event_name']=='UserPromptSubmit':
        if kind=='antigravity' and active and not active.get('closed'):return None
        event['turn_id']=uuid.uuid4().hex
    elif active.get('session')==sid and active.get('agent')==kind and not active.get('closed'):
        event['_round']=active['round']
    else:return None
    return event
