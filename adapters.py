"""Client boundaries. The recorder consumes the same event fields for push and pull clients."""
import re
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
    'claude':Adapter('cli','hook',setting='claude'),
    'codex':Adapter('unknown','hook','deepseek','DSH_SESSION_ID','DSH_TRAIL_CALL',rollout=True,setting='codex'),
    'deepseek':Adapter('harness','hook','codex','CODEX_THREAD_ID','CODEX_TOOL_CALL_ID'),
    'kimi':Adapter('kimi-cli','reader',prompt_match=True),
    'zcode':Adapter('app-cli','reader',prompt_match=True),
}

def enabled(kind,config):
    flag=CLIENTS[kind].setting
    return not flag or config.get(flag,kind=='codex')

def hook(kind,data,env):
    spec=CLIENTS[kind]
    if spec.delivery!='hook':raise ValueError('not a hook adapter')
    if kind=='claude':return claude_hook(data,env)
    # Never accept parent evidence injected via the serialized tool arguments.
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
    sources=(r.HOME/'sources.enabled').is_file()
    for label,kind in [('claude','claude'),('codex','codex'),('deepseek','deepseek'),('kimi-cli','kimi'),('kimi-app','kimi'),('zcode','zcode')]:
        event=r.read(r.HOME/(label+'.seen'),{})
        if not enabled(kind,r.CFG) or (CLIENTS[kind].delivery=='reader' and not sources):
            state='未启用'
        elif (r.HOME/(label+'.issue')).exists():
            state='读取异常，请查看 status'
        elif event:
            state='最后收到 '+time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(event['time']))
        else:state='尚无事件'
        print(label,state)
    if any(r.HOME.glob('*.issue')):print('存在诊断信息，请查看 status')
    print('事件时间仅代表曾收到信号。请用时间线核对实际提示词和测试结果。')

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
        row.update(tool_name=name,tool_use_id=data.get('tool_use_id'))
        if name=='Bash':
            row['tool_input']=dict(command=(data.get('tool_input') or {}).get('command',''))
            failed=event=='PostToolUseFailure'
            result=data.get('tool_response') or {}
            if not isinstance(result,dict):result={}
            code=result.get('exitCode',result.get('exit_code'))
            if failed and code is None:
                match=re.match(r'\AExit code ([1-9]\d{0,3})(?:\r?\n|$)',str(data.get('error','')))
                if match:code=int(match[1])
            stdout=result.get('stdout','')
            row['tool_response']=dict(exit_code=code if type(code) is int else None,
                tool_error=failed or bool(result.get('interrupted')),
                output=stdout[-3000:] if isinstance(stdout,str) else '')
    return row
