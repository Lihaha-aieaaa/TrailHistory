"""Tools are data. Classify tests and decode result envelopes without executing them."""
import re,json,os,shlex
from pathlib import Path

TITLE=re.compile(r'^\[([a-z][a-z0-9_-]{0,31}) ([a-f0-9]{10}|local)\] (\S+)')

def unique_fields(pairs):
    data=dict(pairs)
    if len(data)!=len(pairs):raise ValueError('Duplicate status field')
    return data

def test_result(value,depth=0,*,states=None):
    """Read status from the tool envelope, never infer it from a passing test count."""
    if depth>6:return [],''
    if isinstance(value,list):
        parts=[test_result(item,depth+1,states=states) for item in value]
        return [code for codes,_ in parts for code in codes],'\n'.join(out for _,out in parts)
    if isinstance(value,dict):
        if states is not None:states.append(value)
        codes=[str(value[key]) for key in ('exit_code','exitCode') if key in value]
        if 'content' in value:
            nested=test_result(value['content'],depth+1,states=states)
            if not codes:return nested
            if nested[0] and nested[0]!=codes[:1]:return ['?','?'],''
        if codes:
            if len(set(codes))>1:return ['?','?'],''
            code=codes[0]
            return [code if re.fullmatch(r'-?[0-9]{1,4}',code) else '?'],str(value.get('output',''))
        # Only the typed Codex exec envelope carries a status. A command may print JSON.
        text=value.get('text')
        if value.get('type')=='input_text' and isinstance(text,str) and text.lstrip().startswith('{'):
            try:row=json.loads(text,object_pairs_hook=unique_fields)
            except (ValueError,RecursionError):return [],''
            if (isinstance(row,dict) and isinstance(row.get('chunk_id'),str) and row['chunk_id']
                    and 'exit_code' in row and isinstance(row.get('output'),str)):
                return test_result(row,depth+1,states=states)
        if isinstance(text,str):return [],text
        return [],str(value.get('output',''))
    if not isinstance(value,str):return [],''
    return [],value

def command_status(data,open_rollout,execution_error):
    """Only match the exact Codex event in this project's current session."""
    child=data.get('_status_path')
    sid=data.get('agent_id') if child else data.get('session_id','')
    path=child or data.get('transcript_path')
    turn=data.get('turn_id')
    call=data.get('tool_use_id')
    if not (sid and turn and call and path):return None
    try:
        with open_rollout(path,sid) as f:
            if child:
                meta=json.loads(f.readline(2*1024*1024)).get('payload',{})
                if meta.get('id')!=sid or meta.get('cwd')!=data.get('cwd'):return None
            size=os.fstat(f.fileno()).st_size
            f.seek(max(0,size-4*1024*1024))
            if f.tell():f.readline()
            for line in reversed(f.read().splitlines()):
                if call.encode() not in line or b'item_completed' not in line:continue
                d=json.loads(line).get('payload',{})
                if child and d.get('thread_id')!=sid:continue
                i=d.get('item',{})
                if (d.get('type')=='item_completed' and d.get('turn_id')==turn and
                    i.get('type')=='CommandExecution' and i.get('id')==call):
                    n=i.get('exit_code')
                    if type(n) is int and -9999<=n<=9999:
                        if i.get('status') not in (None,'completed','failed') or execution_error(i,n):return None
                        return str(n)
    except (ValueError,OSError,TypeError,AttributeError,RuntimeError):pass
    return None


# Keep only recognized executables and project-relative test references.
# This small grammar never executes hook input or expands shell arguments.
TOKENS=re.compile(r"""(?:"[^"\n]*"|'[^'\n]*'|[^\s'";&|]+)|[;&|\n]+""")
TEST_PATH=re.compile(r'(?:[A-Za-z0-9_-]+/){0,3}(?:test|tests)/[a-zA-Z0-9_.*-]{1,65}\.(?:cjs|mjs|js|ts|gd|py)')
LABELS=('node --test','node --check','package test','build','pytest','unittest','test_suite.py',
        'Godot test','cargo test','go test','dotnet test')
EXIT=re.compile(r'(?:^|\s)exit=(-?[0-9]{1,4}|\?)(?=\s|$)')

def command_name(words):
    name=re.split(r'[/\\]',words[0])[-1].lower().removesuffix('.exe').removesuffix('.cmd')
    args=words[1:]
    first=args[0] if args else ''
    options=args[:args.index('--')] if '--' in args else args
    # Package runners and cargo also forward information-only flags after --.
    forwarded=args if name in ('npm','pnpm','yarn','cargo') else options
    if any(v in ('-h','--help','--version','--dry-run') for v in forwarded):return
    if name in ('npm','pnpm','yarn') and any(v in (
            '--if-present','--listTests','--list','--co','--collect-only','--collectonly') for v in args):return
    if name=='node' and '-v' in options:return
    if name=='go' and any(v in ('-n','-c','-list') or v.startswith('-list=') for v in options):return
    if name=='cargo' and '--no-run' in options:return
    if name=='cargo' and '--list' in args:return
    if name=='dotnet' and any(v in ('-t','--list-tests') for v in options):return
    if any(v in ('--co','--collect-only','--collectonly','-V') for v in options) and (
            name in ('pytest','py.test') or name.startswith('py') and 'pytest' in options):return
    if name=='node' and first in ('--test','--check'):return 'node '+first
    if name in ('npm','pnpm','yarn'):
        sub=args[1] if first=='run' and len(args)>1 else first
        return {'test':'package test','build':'build'}.get(sub)
    if name in ('cargo','go','dotnet') and first=='test':return name+' test'
    if name in ('pytest','py.test'):return 'pytest'
    if re.fullmatch(r'(?:python[0-9.]*|py)',name):
        while args and re.fullmatch(r'-(?:[IBuE]+|[23](?:\.\d+)?)',args[0]):args=args[1:]
        if args[:2] in (['-m','pytest'],['-m','unittest']):return args[1]
        if args and args[0].replace('\\','/').removeprefix('./')=='test_suite.py':return 'test_suite.py'
    if name in ('godot','godot4','$godot_bin','$'+'{godot_bin}'):
        for i,v in enumerate(args[:-1]):
            if v in ('-s','--script') and re.search(r'(?:^|[/\\])tests?[/\\]',args[i+1]):return 'Godot test'

def classify(cmd,valid):
    if not isinstance(cmd,str) or len(cmd)>16384:return []
    cmd=cmd.strip()
    if cmd.startswith('& '):cmd=cmd[1:].lstrip()  # PowerShell call operator
    checks=[];words=[];compound=False
    for token in TOKENS.findall(cmd)+['']:
        if token and token[0] not in ';&|\n':
            words.append(token[1:-1] if token[0] in ('"',"'") else token)
            continue
        if token:compound=True
        if not words:continue
        label=command_name(words)
        if label:
            if label not in checks:checks.append(label)
            for raw in words[1:]:
                f=raw.replace('\\','/')
                if len(checks)<7 and TEST_PATH.fullmatch(f) and f not in checks and valid(f):checks.append(f)
        words=[]
    return checks[:7]+(['scope=compound'] if checks and compound else [])

def check_labels(detail):
    """Allowlisted tool names only. Do not surface paths, arguments or output."""
    return [s for s in LABELS if re.search(r'(?:^|\s)'+re.escape(s)+r'(?=\s|$)',detail)]

CHILD_LABELS=('node --check','node --test','pytest','unittest')

def child_check(r,item,cwd):
    """A single direct check on a selected file. Never evaluate a shell or store its arguments."""
    if item.get('cwd') not in (str(cwd),cwd.as_uri()):return
    code=item.get('exit_code')
    if type(code) is not int or abs(code)>9999 or item.get('status')!=('failed' if code else 'completed'):return
    if r.extension('adapters').execution_error(item,code):return
    argv=item.get('command')
    if not isinstance(argv,list) or not 2<=len(argv)<=5 or not all(isinstance(v,str) and len(v)<=512 for v in argv):return
    if len(argv)==3 and Path(argv[0]).name in ('zsh','bash','sh') and argv[1] in ('-c','-lc'):
        if not re.fullmatch(r"""[\w./'"\t -]+""",argv[2]):return
        try:argv=shlex.split(argv[2])
        except ValueError:return
    if len(argv)<2:return
    tool=argv[0].removesuffix('.exe')
    label=command_name(argv)
    if label not in CHILD_LABELS:return
    if tool=='node':
        if len(argv)!=3 or argv[1] not in ('--test','--check'):return
        extensions=('.js','.mjs','.cjs')
    else:
        if (not (tool in ('pytest','py.test') and len(argv)==2) and
                not (re.fullmatch(r'python(?:3(?:\.\d+)?)?|py',tool) and
                     argv[1:-1] in (['-m',label],['-IB','-m',label]) and label in ('pytest','unittest'))):return
        extensions=('.py',)
    name=argv[-1]
    if (not name.endswith(extensions) or len(name)>240 or
            not re.fullmatch(r'(?:\./)?(?:\w[\w-]*/)*\w[\w.-]*',name)):return
    target=cwd/name
    if (not r.allowed(target.relative_to(r.ROOT).as_posix()) or not r.accepts_directory(target.parent)
            or target.is_symlink() or not target.is_file()):return
    return [label,code]

def safe_result(detail,allowed):
    """Reconstruct a bounded summary, including for older commits with free text."""
    names=check_labels(detail)
    paths=[s for s in detail.split() if TEST_PATH.fullmatch(s) and allowed(s)]
    codes=EXIT.findall(detail)
    code=codes[0] if len(codes)==1 else '?'
    fields=re.findall(r'(?:^|\s)((?:tests|pass|fail|skipped)=[0-9]{1,6}|tool_error=[01]|scope=compound)(?=\s|$)',detail)
    return ' '.join((names+paths)[:7]+['exit='+code]+fields[:7])

def describe(kind,data,valid,open_rollout,execution_error):
    name=str(data.get('tool_name','')).lower()
    arg=data.get('tool_input') or {}
    cmd=str(arg.get('command','')) if isinstance(arg,dict) else ''
    result=data.get('tool_response')
    action='tool'
    if name in ('apply_patch','edit','write','str_replace_editor','write_file'):action='edit'
    elif name in ('shell','exec_command','exec','bash','pwsh','terminal','functions.exec','write_stdin'):action='shell'
    if data.get('hook_event_name') in ('Stop','Interrupt'):action='stop'
    if data.get('hook_event_name')=='UserPromptSubmit':action='start'
    checks=[] if action in ('edit','start','stop') else classify(cmd,valid)
    if kind in ('kimi','zcode') and data.get('checks'):
        checks=data['checks']
    details=''
    if checks:
        action='test'
        states=[v for v in (data,data.get('tool_result'),data.get('result')) if isinstance(v,dict)]
        codes,raw=test_result(result,states=states)
        code=codes[0] if len(codes)==1 else '?'
        status=None if code=='?' else int(code)
        error=any(execution_error(state,status) for state in states)
        if not error and kind=='codex' and name=='bash' and codes in ([],['?']):
            code=command_status(data,open_rollout,execution_error) or '?'
        summary=re.findall(r'(?:ℹ|#) (tests|pass|fail|skipped) (\d{1,6})\b',raw)
        details=' '.join([v for v in checks if v!='scope=compound'][:7])+' exit='+code
        if error:details+=' tool_error=1'
        elif kind in ('kimi','claude') and code=='?' and isinstance(result,dict) and result.get('tool_error') is False:
            details+=' tool_error=0'
        details+=''.join(' '+k+'='+v for k,v in summary[-4:])
        if 'scope=compound' in checks:details+=' scope=compound'
    return action,details
