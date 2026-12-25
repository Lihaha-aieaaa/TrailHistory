"""Tools are data. Classify tests and decode result envelopes without executing them."""
import re,json,os
from pathlib import Path

def test_result(value,depth=0):
    """Read status from the tool envelope, never infer it from a passing test count."""
    if depth>6:return [],''
    if isinstance(value,list):
        parts=[test_result(item,depth+1) for item in value]
        return [code for codes,_ in parts for code in codes],'\n'.join(out for _,out in parts)
    if isinstance(value,dict):
        for key in ('exit_code','exitCode'):
            if key in value:
                code=str(value[key])
                return [code if re.fullmatch(r'-?\d{1,4}',code) else '?'],str(value.get('output',''))
        for key in ('content','text'):
            if key in value:return test_result(value[key],depth+1)
        return [],str(value.get('output',''))
    if not isinstance(value,str):return [],''
    # Codex exec can put a JSON result inside an input_text block.
    if depth and value.lstrip().startswith(('{','[')):
        try:return test_result(json.loads(value),depth+1)
        except json.JSONDecodeError:pass
    return [],value

def command_status(data,sessions):
    """Only match the exact Codex event in this project's current session."""
    sid=data.get('session_id','')
    turn=data.get('turn_id')
    call=data.get('tool_use_id')
    if not (sid and turn and call and data.get('transcript_path')):return None
    try:
        path=Path(data['transcript_path']).resolve()
        if not path.is_relative_to(sessions) or not path.name.endswith('-'+sid+'.jsonl') or not path.is_file():return None
        with path.open('rb') as f:
            size=os.fstat(f.fileno()).st_size
            f.seek(max(0,size-4*1024*1024))
            if f.tell():f.readline()
            for line in reversed(f.read().splitlines()):
                if call.encode() not in line or b'item_completed' not in line:continue
                d=json.loads(line).get('payload',{})
                i=d.get('item',{})
                if (d.get('type')=='item_completed' and d.get('turn_id')==turn and
                    i.get('type')=='CommandExecution' and i.get('id')==call):
                    n=i.get('exit_code')
                    if type(n) is int and -9999<=n<=9999:return str(n)
    except (ValueError,OSError,TypeError):pass
    return None


def classify(cmd,valid):
    checks=[]
    if isinstance(cmd,str) and not re.match(r'^\s*(?:\S*/)?(?:dsh|kimi|codex|zcode|claude|gemini|agy)\s',cmd):
        for pattern,label in [(r'\bnode\s+--test\b','node --test'),(r'\b(?:npm|pnpm|yarn) (?:run )?test\b','package test'),
                (r'\bpytest\b','pytest'),
                (r'(?:^|[;&|\n])\s*(?:\S*/)?python[0-9.]*\s+(?:-[IB]+\s+)*(?:\./)?test_suite\.py(?:\s|$)','test_suite.py'),
                (r'\b(?:[Gg]odot|GODOT_BIN)\b[^\n]*?\s-s\s+[^\s]*test/','Godot test'),
                (r'\bnode --check\b','node --check'),(r'\b(?:npm|pnpm) run build\b','build')]:
            if re.search(pattern,cmd):
                checks.append(label)
        for f in re.findall(r'(?<![\w./-])((?:[A-Za-z0-9_-]+/){0,3}(?:test|tests)/[a-zA-Z0-9_.*-]{1,65}\.(?:cjs|mjs|js|ts|gd|py))\b',cmd):
            if checks and valid(f) and f not in checks: checks.append(f)
    return checks[:7]

def describe(kind,data,valid,sessions):
    name=str(data.get('tool_name','')).lower()
    arg=data.get('tool_input') or {}
    cmd=str(arg.get('command','')) if isinstance(arg,dict) else ''
    result=data.get('tool_response')
    action='tool'
    if name in ('apply_patch','edit','write','str_replace_editor','write_file'):action='edit'
    elif name in ('shell','exec_command','exec','bash','terminal','functions.exec','write_stdin'):action='shell'
    if data.get('hook_event_name') in ('Stop','Interrupt'):action='stop'
    if data.get('hook_event_name')=='UserPromptSubmit':action='start'
    checks=[] if action in ('edit','start','stop') else classify(cmd,valid)
    if kind in ('kimi','zcode') and data.get('checks'):
        checks=data['checks']
    details=''
    if checks:
        action='test'
        codes,raw=test_result(result)
        if kind=='codex' and name=='bash':
            code=command_status(data,sessions)
            if code is not None:codes=[code]
        summary=re.findall(r'(?:ℹ|#) (tests|pass|fail|skipped) (\d{1,6})\b',raw)
        details=' '.join(checks[:7])+' exit='+ (codes[0] if len(codes)==1 else '?')
        if isinstance(result,dict) and codes in ([],['?']):
            error=result.get('tool_error')
            if error is True or (kind in ('kimi','claude') and error is False):
                details+=' tool_error='+str(int(error))
        details+=''.join(' '+k+'='+v for k,v in summary[-4:])
    return action,details
