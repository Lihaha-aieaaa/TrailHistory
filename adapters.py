"""Client boundaries. The recorder consumes the same event fields for push and pull clients."""
import hashlib,json,re
from pathlib import Path
from typing import NamedTuple

DEEPSEEK_INDEX="https://raw.githubusercontent.com/Lihaha-aieaaa/trailhistory-deepseek-bridge/main/index.json"

class Adapter(NamedTuple):
    mode:str
    delivery:str
    launcher:str=''
    parent_env:str=''
    call_env:str=''
    prompt_match:bool=False
    rollout:bool=False
    title:str=''
    short:str=''
    surfaces:tuple=()
    bridge:bool=False
    option:str=''
    help:str=''

    @property
    def input(self):
        if self.bridge:return 'bridge'
        return 'project_hook' if self.delivery=='hook' else self.delivery

# The public IDs are also the CLI flags and config keys. A surface has its own
# delivery evidence, even if several surfaces share the same permission.
CLIENTS={
    'codex':Adapter('unknown','hook','deepseek','DSH_SESSION_ID','DSH_TRAIL_CALL',rollout=True,
                    title='Codex',help='Merge three project hooks. Includes filtered prompts.'),
    'claude':Adapter('cli','hook',title='Claude Code',help='Merge Claude Code project hooks. Includes filtered prompts.'),
    'gemini':Adapter('cli','hook',title='Gemini CLI'),
    'antigravity':Adapter('app-cli','hook',title='Antigravity'),
    'opencode':Adapter('app-cli','hook',title='OpenCode',help='Add the local OpenCode project plugin. Includes filtered prompts.'),
    'kimi':Adapter('kimi-cli','reader',prompt_match=True,title='Kimi Code',short='Kimi',option='Kimi Code（桌面与 CLI）',
                   surfaces=(('kimi-cli','CLI'),('kimi-app','桌面')),
                   help='Read future project events from Kimi Code CLI and the desktop app'),
    'zcode':Adapter('app-cli','reader',prompt_match=True,title='ZCode',help='Read future project events from ZCode'),
    'deepseek':Adapter('harness','hook','codex','CODEX_THREAD_ID','CODEX_TOOL_CALL_ID',bridge=True,
                       title='DeepSeek Harness',short='DeepSeek',help='Accept project events from a registered DeepSeek Harness bridge'),
    'external':Adapter('unknown','external'),
}
# These two legacy mechanisms must never opt a user into a newly added reader.
LEGACY_READERS=('kimi','zcode')

def hooks():return tuple(k for k,v in CLIENTS.items() if v.input=='project_hook')
def readers():return tuple(k for k,v in CLIENTS.items() if v.input=='reader')
def optional():return tuple(k for k,v in CLIENTS.items() if v.input in ('reader','bridge'))

def surfaces(key):
    return CLIENTS[key].surfaces or ((key,''),)

def names():
    return {key:spec.short or spec.title for key,spec in CLIENTS.items() if spec.title}

def harness_profile(kind,value):
    """Only a known bundle class, never the user's profile name, paths or plugin list."""
    if kind=='deepseek' and value in ('desktop','headless'):return value

def environment(client,record):
    if client=='deepseek':
        profile=harness_profile(client,record.get('local_launcher'))
        return {'desktop':'desktop','headless':'cli'}.get(profile,'unknown')
    mode=(record.get('client_mode') if record.get('edge')=='call' else None) or record.get('mode')
    return mode if mode in ('cli','desktop/IDE','kimi-cli','kimi-app') else 'unknown'

def preference_surface(link):
    """Stable main-session surfaces; never infer a backend from the product name."""
    client=link.get('agent')
    if client=='deepseek' and link.get('mode')=='harness':
        return harness_profile(client,link.get('local_launcher'))
    if link.get('local_launcher'):return
    mode=link.get('mode')
    if mode in {'codex':('cli','desktop/IDE'),'claude':('cli',),'kimi':('kimi-cli','kimi-app')}.get(client,()):
        return mode

def add_flags(parser):
    parser.add_argument('--sources',action='store_true',help='Read future project prompts and tool metadata from Kimi Code and ZCode')
    for key in hooks()+optional():
        parser.add_argument('--'+key,action='store_true',help=CLIENTS[key].help or None)

def grants(args):
    return {k:getattr(args,k) for k,v in CLIENTS.items() if v.delivery=='hook'}

def requested_readers(args):
    return [k for k in readers() if getattr(args,k) or (args.sources and k in LEGACY_READERS)]

def enabled(kind,config):
    # Older installations accepted Codex and a manually registered Harness bridge.
    return CLIENTS[kind].delivery!='hook' or config.get(kind,kind in ('codex','deepseek')) is True

def selected(config,granted):
    """Consult no files here. The caller supplies the current reader cutoffs."""
    project=[k for k in hooks() if config.get(k) is True]
    extra=[k for k in optional() if (enabled(k,config) if CLIENTS[k].bridge else k in granted)]
    return project,extra

# Only public model families with bounded, familiar version suffixes. Do not
# store provider IDs, aliases, arbitrary labels or response text as identity.
MODEL=re.compile(r'(?:gpt-(?:[1-9]\d?(?:\.\d{1,2})?o?|oss)(?:-(?:codex|mini|nano|pro|chat|max|latest|spark|astra|terra|sol|luna|preview)){0,2}'
    r'|o[1-9](?:-mini|-pro)?|deepseek-(?:chat|reasoner|flash|[rv]\d{1,2}(?:\.\d{1,2})?(?:-flash|-pro|-lite|-preview)?)'
    r'|claude-(?:opus|sonnet|haiku)-\d{1,2}(?:[.-]\d{1,2})?(?:\[1m\])?'
    r'|gemini-\d{1,2}(?:\.\d{1,2})?-(?:pro|flash)(?:-lite|-preview|-low|-medium|-high){0,2}'
    r'|kimi-k\d{1,2}(?:\.\d{1,2})?(?:-code)?|glm-\d{1,2}(?:\.\d{1,2})?(?:-air|-flash)?)'
    r'(?:-20\d\d-?(?:0[1-9]|1[012])-?(?:0[1-9]|[12]\d|3[01]))?',re.ASCII)

def model(value):
    if isinstance(value,str) and len(value)<=48 and MODEL.fullmatch(value):return value
    return ''

# Input normalization only. Stored values, user-written notes and display
# data still pass through the exact allowlist above.
NAMESPACES={'openai':('gpt-','o1','o3','o4'),'anthropic':('claude-',),
            'google':('gemini-',),'models':('gemini-',),'deepseek':('deepseek-',),
            'moonshotai':('kimi-',),'zai':('glm-',)}

def selection(raw):
    if isinstance(raw,dict):
        ids=[raw[k] for k in ('id','modelID','modelId','model_id') if k in raw]
        if not ids or any(v!=ids[0] for v in ids):return ''
        raw=ids[0]
    if not isinstance(raw,str) or not raw.isascii() or len(raw)>64:return ''
    value=raw.lower()
    if '/' in value:
        namespace,_,value=value.partition('/')
        if not value.startswith(NAMESPACES.get(namespace,())):return ''
    return model(value)

def model_field(row,raw):
    if value:=selection(raw):row['_model']=value
    elif raw is not None and raw!='':row['_model_filtered']=True

def observation(row):
    return model(row.get('_model')) or ('filtered' if row.get('_model_filtered') is True else '')

def model_change(link,value):
    if not value:return False
    if value=='filtered':return link.get('model_filtered') is not True
    return link.get('reported_model') not in (value,'multiple')

def merge_model(link,value):
    if value=='filtered':link['model_filtered']=True
    elif value=='multiple' or model(value):
        prior=link.get('reported_model')
        link['reported_model']='multiple' if prior and prior!=value else value

def turn_model(link):
    value=link.get('reported_model')
    if value!='multiple':value=model(value)
    if link.get('model_filtered') is True:return 'partial' if value else 'filtered'
    return value

def step_model(link,commit):
    values=link.get('model_steps')
    value=values.get(commit) if isinstance(values,dict) else None
    return value if value in ('filtered','multiple') else model(value)

def remember_step(link,commit,value):
    # Store no deployment names, paths, prompts or response data. The drawer
    # can always fall back to the turn-level summary for an older receipt.
    if value!='filtered' and not model(value):return
    steps=link.get('model_steps')
    if not isinstance(steps,dict):steps={}
    if commit in steps:
        if steps[commit] in (value,'multiple'):return
        value='multiple'
    elif len(steps)>=256:return
    steps[commit]=value
    link['model_steps']=steps
    return True

# Digest of one fixed Codex next-message template, never a user's message.
# Match the recorder's CRLF/outer whitespace normalization only. No keywords,
# model allowlist, elapsed-time threshold, or inference from a missing reply.
CODEX_SUGGESTION='9650bc30bd53b3572e970221c1b564f9b153ce0e44f81d61814487adf227605d'

def codex_suggestion(data,raw):
    if (data.get('hook_event_name')!='UserPromptSubmit' or not data.get('turn_id') or not isinstance(raw,str) or len(raw)>8000 or
            any(data.get(k) for k in ('transcript_path','agent_id','agent_type','parent_session','session_origin',
                                      '_shared_session','_native_round','_launcher','_call','_prompt_omitted'))):
        return False
    return hashlib.sha256(raw.replace('\r\n','\n').strip().encode(errors='surrogatepass')).hexdigest()==CODEX_SUGGESTION

def suggestion_candidate(link):
    """Only a legacy, independent, unreferenced Codex turn can be background work."""
    return (link.get('accepted_prompt')==CODEX_SUGGESTION and link.get('agent')=='codex'
            and link.get('mode')=='unknown' and link.get('edge')=='root' and link.get('confidence')=='independent'
            and link.get('session') and link.get('round') and link.get('trace')==link['round']
            and link.get('prompt_reason') in (None,'stored')
            and not any(link.get(k) for k in ('parent','parent_round','parent_agent','depth','role','group',
                'candidate_parent_session','candidate_parent_round','pending_call','call_id','attempts',
                'rollout','original','reply_observed','closed','interrupted','end_only','retrospective',
                'share_blocked','bridge_gap','prompt_evidence')))

def codex_origin(meta):
    """Interpret a validated session header consistently across hooks and bindings."""
    src=meta.get('source')
    if isinstance(src,dict) and 'subagent' in src:
        child=src['subagent']
        spawn=child.get('thread_spawn') if isinstance(child,dict) else None
        parent=spawn.get('parent_thread_id') if isinstance(spawn,dict) else None
        return 'subagent',parent if isinstance(parent,str) else ''
    if meta.get('thread_source')=='subagent':return 'subagent',''
    if src in ('cli','exec'):return 'cli',''
    if src=='vscode':return 'desktop/IDE',''
    return 'unknown',''

def child_key(sid,agent):
    if not all(isinstance(v,str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',v) for v in (sid,agent)):
        raise ValueError('Invalid agent identity')
    return 'agent-'+hashlib.sha256((sid+'|'+agent).encode()).hexdigest()[:24]

def launch_session(kind,data,link):
    """Use the shell's thread ID only for the in-memory call digest."""
    sid=link.get('session')
    if not sid or link.get('agent')!=kind or data.get('session_id')!=sid:return ''
    if kind=='opencode':return hashlib.sha256(sid.encode()).hexdigest()[:32]
    if kind=='codex' and data.get('agent_id'):
        thread=data['agent_id']
        root=data.get('_shared_session')
        if not root or thread==root or link.get('mode')!='subagent':return ''
        return thread if child_key(root,thread)==sid else ''
    return sid

def execution_error(state,code):
    """An interrupted tool is distinct from a test which ran and failed."""
    if any(state.get(key) for key in ('tool_error','interrupted','timed_out','timedOut','aborted','denied',
                                      'runner_failed','cancelled','canceled')):
        return True
    status=state.get('status')
    if isinstance(status,str):status=status.strip().lower().replace('_','').replace('-','')
    if status in ('interrupted','aborted','cancelled','canceled','inprogress','running','timedout',
                  'timeout','denied','error','pending','queued','skipped'):
        return True
    if code:return False  # An ordinary nonzero shell exit may also have an error summary.
    return (state.get('success',True) is not True or status=='failed'
            or any(state.get(key) for key in ('error','is_error','isError')))

def shell_error(data,code):
    """Retain the decision, never a client's error text."""
    return any(execution_error(obj,code) for obj in
               (data,data.get('tool_response'),data.get('tool_result'),data.get('result')) if isinstance(obj,dict))

def tool_failed(data):
    """Negative edit evidence survives normalization, without retaining output."""
    for obj in (data,data.get('tool_response'),data.get('tool_result'),data.get('result')):
        if not isinstance(obj,dict):continue
        if execution_error(obj,None):return True
        # The Harness bridge sends null when an edit has no shell exit code.
        if any(obj.get(k) is not None and (type(obj[k]) is not int or obj[k]!=0) for k in ('exitCode','exit_code')):return True
    return False

def spawned(data):
    """The tool result identifies a specific new thread. Do not retain the returned text."""
    if data.get('hook_event_name')!='PostToolUse' or data.get('tool_name')!='spawn_agent':return
    def unique(items):
        obj=dict(items)
        if len(items)!=len(obj):raise ValueError('Ambiguous result')
        return obj
    result=data.get('tool_response')
    try:
        if isinstance(result,str) and len(result)<=2048:result=json.loads(result,object_pairs_hook=unique)
        if not isinstance(result,dict):return
        if tool_failed(data) or tool_failed(result):return
        return child_key(data.get('session_id'),result.get('agent_id'))
    except (ValueError,RecursionError):pass

def child(row,sid,turn,agent):
    # A native child can reuse its parent's session and turn. Keep a separate
    # key even for late PostToolUse, and never treat the parent log as its own.
    row.update(session_id=child_key(sid,agent),session_origin='subagent',parent_session=sid)
    if turn and re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',str(turn)):
        row['_native_round']=hashlib.sha256((sid+'|'+str(turn)).encode()).hexdigest()[:10]

def upstream(row,kind,env):
    """Only one complete launcher pair may claim a cross-client start."""
    pairs=[(s.launcher,env[s.parent_env],env[s.call_env]) for s in CLIENTS.values()
           if s.call_env and s.launcher!=kind and env.get(s.call_env) and env.get(s.parent_env)]
    # OpenCode issues a random, target-specific ticket for one direct shell call.
    # No project, command, real session ID or prompt is passed in the environment.
    ticket=env.get('TRAILHISTORY_OC_CALL')
    if ticket and kind!='opencode' and isinstance(ticket,str):
        parts=ticket.split(':')
        if (len(parts)==3 and parts[0]==kind and re.fullmatch('[a-f0-9]{32}',parts[1])
                and re.fullmatch('[a-f0-9-]{36}',parts[2])):
            pairs.append(('opencode',parts[1],parts[2]))
    if len(pairs)==1:row['_upstream'],row['_launcher'],row['_call']=pairs[0]
    elif len(pairs)>1:row.update(_upstream='',_launcher='',_call='')

def opencode_hook(data,env):
    """Normalize only the minimal envelope produced by the local project plugin."""
    def identifier(key,prefix):
        value=data.get(key)
        if not isinstance(value,str) or not re.fullmatch(prefix+r'_[a-zA-Z0-9_-]{1,90}',value):raise ValueError
        return value
    event=data.get('event')
    names={'start':'UserPromptSubmit','launch':'PreToolUse','tool':'PostToolUse','stop':'Stop','interrupt':'Interrupt'}
    if event not in names:raise ValueError
    if not all(isinstance(data.get(k),str) and Path(data[k]).is_absolute() for k in ('cwd','project')):raise ValueError
    schema=data.get('schema',1)
    if type(schema) is not int or schema not in (1,2):raise ValueError
    sid=identifier('session','ses')
    row=dict(cwd=data['cwd'],_project=data['project'],session_id=sid,turn_id=identifier('turn','msg'),
             hook_event_name=names[event],_schema=schema)
    if event=='stop' and schema==2 and data.get('background') is True:row['_background_task']=True
    if 'parent' in data:
        parent=identifier('parent','ses')
        if parent==sid:raise ValueError
        row.update(session_origin='subagent',parent_session=parent)
        if 'parentTurn' in data:row['_parent_turn']=identifier('parentTurn','msg')
    elif event=='start' and isinstance(data.get('prompt'),str):row['prompt']=data['prompt']
    if event=='start' and 'parent' not in data:
        if 'prompt' not in row:row['_prompt_omitted']=True
        upstream(row,'opencode',env)
    if event=='launch':
        ticket=data.get('ticket')
        if not isinstance(ticket,str) or not re.fullmatch('[a-f0-9-]{36}',ticket):raise ValueError
        row.update(tool_name='bash',tool_use_id=ticket)
    if (not any(env.get(key) for key in ('OPENCODE_DB','OPENCODE_DATABASE','OPENCODE_DATA_DIR')) and
            (not env.get('XDG_DATA_HOME') or Path(env['XDG_DATA_HOME'])==Path.home()/'.local/share')):
        row['_default_db']=True
    model_field(row,data.get('model'))
    if event=='stop' and data.get('reply') is True:row['_reply_observed']=True
    if event=='tool':
        kind=data.get('tool')
        if kind=='bash':
            args=dict(command=data.get('command'))
            if not isinstance(args['command'],str) or len(args['command'])>32768:raise ValueError
            if 'workdir' in data:args['workdir']=data['workdir']
        elif kind in ('edit','write') and isinstance(data.get('path'),str):args=dict(file_path=data['path'])
        elif kind=='apply_patch':
            paths=data.get('paths')
            if (not isinstance(paths,list) or not 1<=len(paths)<=128 or
                    not all(isinstance(name,str) and 0<len(name)<=4096 and '\0' not in name for name in paths)):raise ValueError
            row['_edit_paths']=list(dict.fromkeys(paths))
            args={}
        else:raise ValueError
        response={}
        if type(data.get('code')) is int:response['exit_code']=data['code']
        if data.get('failed') is True:
            response['tool_error']=True
            row['_failed']=True
        row.update(tool_name=kind,tool_input=args,tool_response=response)
    return row

def hook(kind,data,env):
    spec=CLIENTS[kind]
    if spec.delivery!='hook':raise ValueError('not a hook adapter')
    if kind=='opencode':return opencode_hook(data,env)
    if kind in ('gemini','antigravity'):row=google_hook(kind,data,env)
    elif kind=='claude':row=claude_hook(data,env)
    else:
        # Never accept parent evidence injected via the serialized tool arguments.
        row={k:v for k,v in data.items() if not k.startswith('_') and k not in ('model','harness_profile')}
        if profile:=harness_profile(kind,data.get('harness_profile')):row['_profile']=profile
        row.update(_upstream=spec.launcher,_launcher=env.get(spec.parent_env,''),_call=env.get(spec.call_env,''))
        if env.get('TRAILHISTORY_OC_CALL'):upstream(row,kind,env)
        if kind=='codex':
            signal(row,data,'last_assistant_message')
            row.pop('last_assistant_message',None)
            if branch:=spawned(data):row['_spawned']=branch
            if data.get('agent_id'):
                # A shared session and turn can identify the root rather than
                # the immediate launcher. Only spawn_agent proves that edge.
                row['_shared_session']=data.get('session_id')
                child(row,data.get('session_id'),None,data['agent_id'])
                row.pop('parent_session',None)
                for key in ('transcript_path','prompt','_launcher','_call'):row.pop(key,None)
                # New Codex hooks use the parent session ID but a child-specific
                # transcript. Only the test status reader may use that path.
                path=data.get('transcript_path')
                if (isinstance(path,str) and data['agent_id']!=data['session_id']
                        and Path(path).name.endswith('-'+data['agent_id']+'.jsonl')):
                    row['_status_path']=path
            elif data.get('agent_type'):
                raise ValueError('Missing agent identity')
    if row.get('hook_event_name')=='PostToolUse' and tool_failed(data):row['_failed']=True
    model_field(row,data.get('modelName' if kind=='antigravity' else 'model'))
    if kind=='deepseek' and data.get('model_filtered') is True:
        row.pop('_model',None)
        row['_model_filtered']=True
    return row

def identity(kind,data,origin):
    spec=CLIENTS[kind]
    if spec.rollout:
        if data.get('agent_id') or data.get('agent_type'):mode,parent='subagent',''
        else:mode,parent=origin(data.get('transcript_path'))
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
    elif kind=='stop':data.update(hook_event_name='Stop')
    elif kind=='test':
        data.update(tool_name='Bash',checks=command,tool_response={
            'exit_code':code if type(code) is int else None,'tool_error':tool_error,
            'output':output[-3000:] if isinstance(output,str) else ''})
    elif kind=='activity':data.update(tool_name='edit')
    else:raise ValueError('unknown reader event')
    return data

def locations(args):
    # Keep only paths needed to check scope, never file content.
    if not isinstance(args,dict):return {}
    result={key:args[key] for key in ('file_path','path','workdir') if key in args}
    if 'TargetFile' in args:result['file_path']=args['TargetFile']
    if 'Cwd' in args:result['workdir']=args['Cwd']
    return result

def signal(row,data,key,*,transcript=True):
    if transcript and isinstance(data.get('transcript_path'),str):row['transcript_path']=data['transcript_path']
    reply=data.get(key)
    if row.get('hook_event_name')=='Stop' and isinstance(reply,str) and reply.strip():
        row['_reply_observed']=True
        if key=='prompt_response' or (key=='last_assistant_message' and row.get('turn_id') and not data.get('agent_id')):
            row['_reply_digest']=hashlib.sha256(reply.replace('\r\n','\n').strip().encode()).hexdigest()

def exit_value(result):
    """Native clients use two spellings. A conflicting pair has no reliable value."""
    if not isinstance(result,dict):return None
    codes=[result[k] for k in ('exitCode','exit_code') if k in result]
    if codes and all(type(code) is int and code==codes[0] for code in codes):return codes[0]

def claude_hook(data,env):
    """Normalize Claude Code hooks without passing transcripts or agent replies through."""
    event=data.get('hook_event_name')
    sid=data.get('session_id')
    turn=data.get('prompt_id') or data.get('turn_id')
    agent=data.get('agent_id')
    if not all(isinstance(v,str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',v) for v in (sid,turn)):
        raise ValueError('Missing Claude Code identity')
    if event in ('SubagentStart','SubagentStop') and not agent:raise ValueError('Missing agent id')
    row=dict(cwd=data.get('cwd'),session_id=sid,turn_id=turn,hook_event_name=event)
    if agent:
        child(row,sid,turn,agent)
        row['hook_event_name']={'SubagentStart':'UserPromptSubmit','SubagentStop':'Stop'}.get(event,event)
    signal(row,data,'last_assistant_message',transcript=not agent)
    if not agent and event=='UserPromptSubmit':
        prompt=data.get('prompt')
        if isinstance(prompt,str) and not re.search(r'<(?:task-notification|system-reminder|teammate-message|local-command-[\w-]+)\b',prompt,re.I):
            row['prompt']=prompt
        elif prompt:row['_prompt_omitted']=True
        # An inherited pair from more than one launcher cannot establish the direct parent.
        upstream(row,'claude',env)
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
                tool_error=failed_without_status or shell_error(data,code),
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
        # A root conversation can be several levels above the direct caller.
        if root and root!=sid:row['session_origin']='subagent'
        elif root==sid and workspace is not None and cwd==workspace:row['_single_root']=True
    if name[event]=='UserPromptSubmit':
        if ag and data.get('invocationNum',0)!=0:raise ValueError('Repeated invocation')
        row['prompt']=data.get('lastUserInput' if ag else 'prompt','')
        upstream(row,kind,env)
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
                       tool_response=dict(exit_code=code,tool_error=shell_error(data,code)))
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
