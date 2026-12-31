"""Read one selected Codex log, matching only tool inputs inside patch windows."""
import bisect,datetime,json,os,re
from pathlib import Path

WINDOW=30
ROW_LIMIT=2*1024*1024
STAMP=re.compile(rb'^\{\s*"timestamp":\s*"([^"]{10,40})"')
HASH=re.compile('[0-9a-f]{40}')

def describe(r,path,previous=None):
    """Require a real rollout under the client store and a relevant working directory."""
    if path.suffix!='.jsonl' or not path.name.startswith(('rollout-','chat-')):
        raise ValueError('Select a Codex session file')
    with r.open_rollout(path) as f:
        st=os.fstat(f.fileno())
        if previous and ([st.st_dev,st.st_ino]!=previous.get('identity') or
                         st.st_size<max(previous['size'],previous['offset'])):
            raise ValueError('Session replaced or truncated')
        header=json.loads(f.readline(ROW_LIMIT))
    meta=header.get('payload') if isinstance(header,dict) else None
    if not isinstance(meta,dict) or header.get('type')!='session_meta':raise ValueError('Invalid session header')
    sid=meta.get('id')
    alias=r.extension('associations').token(r,'codex',sid)
    if not alias or not r.extension('originals').valid('codex',path,sid):raise ValueError('Incorrect session')
    if previous and alias!=previous['alias']:raise ValueError('Different session')
    cwd=Path(meta.get('cwd') or '')
    if (not cwd.is_absolute() or cwd==Path.home() or not cwd.name or cwd.resolve()!=cwd or
            not (r.ROOT.is_relative_to(cwd) or r.accepts_directory(cwd))):
        raise ValueError('Unrelated session')
    role,_=r.extension('adapters').codex_origin(meta)
    return dict(file=path.relative_to(r.SESSIONS).as_posix(),alias=alias,identity=[st.st_dev,st.st_ino],
                size=st.st_size,role=role,user_thread=role!='subagent' and meta.get('thread_source')=='user')

def timestamp(prefix):
    m=STAMP.match(prefix)
    if not m:return
    try:
        stamp=datetime.datetime.fromisoformat(m[1].decode('ascii').replace('Z','+00:00'))
        if stamp.tzinfo:return stamp.timestamp()
    except (ValueError,OSError,OverflowError):pass

def seek_time(f,lo,hi,lower):
    """Skip gaps in an append-only log using timestamps, not payloads."""
    while hi-lo>64*1024:
        mid=(lo+hi)//2
        f.seek(mid)
        while f.tell()<hi:
            chunk=f.readline(65536)
            if not chunk:raise ValueError('Session truncated')
            if chunk.endswith(b'\n'):break
        pos=f.tell()
        stamp=timestamp(f.readline(96))
        if stamp is not None and stamp<lower and pos<hi:lo=pos
        else:hi=mid
    f.seek(lo)

def command(line,turns=None):
    # Do not decode messages, tool results, reasoning or images.
    header=line[:256]
    if b'"response_item"' not in header or not re.search(rb'"type":\s*"(?:custom_tool_call|function_call)"',header):return
    try:
        item=json.loads(line)
        if item.get('type')!='response_item':return
        args=item['payload']
        kind,name=args['type'],args['name'].removeprefix('functions.')
        if kind=='custom_tool_call' and name in ('exec','apply_patch'):text=args['input']
        elif kind=='function_call' and name in ('exec_command','shell_command','shell','apply_patch','exec'):
            data=json.loads(args['arguments'])
            text=data.get('cmd') or data.get('command') or data.get('patch') or data.get('code')
        else:return
        if isinstance(text,str) and 80<=len(text)<=ROW_LIMIT:
            return (text,turns.call(args)) if turns else text
    except (KeyError,ValueError,AttributeError,TypeError,RecursionError):return

def calls(f,offset,end,windows,turns=None):
    """Yield only complete, in-window calls. Preserve an incomplete trailing record."""
    for lower,upper in windows:
        seek_time(f,offset,end,lower)
        if turns:turns.seek(f)
        while f.tell()<end:
            start=f.tell()
            prefix=f.readline(min(512 if turns else 256,end-start))
            if not prefix:raise ValueError('Session truncated')
            stamp=timestamp(prefix)
            if stamp is not None and stamp>=upper:
                f.seek(start)
                break
            inspect=turns if turns and start>=turns.floor and stamp is not None and stamp>=turns.lower else None
            context=inspect and inspect.header(prefix)
            wanted=context or (start>=offset and stamp is not None and stamp>=lower and b'"response_item"' in prefix[:256]
                    and re.search(rb'"type":\s*"(?:custom_tool_call|function_call)"',prefix[:256]))
            line=prefix
            while not line.endswith(b'\n'):
                if f.tell()>=end:
                    f.seek(start)
                    return
                tail=f.readline(min(65536,end-f.tell()))
                if not tail:raise ValueError('Session truncated')
                if not wanted or len(line)+len(tail)>ROW_LIMIT:
                    line=tail;wanted=False
                else:line+=tail
            if wanted and context:inspect.context(line)
            elif wanted:
                value=command(line,inspect)
                if value:
                    text,ref=value if inspect else (value,None)
                    yield stamp,text,ref
        offset=f.tell()
        if turns:turns.floor=max(turns.floor,offset)

def patches(r,after,head):
    if not HASH.fullmatch(head) or (after and not HASH.fullmatch(after)):raise ValueError('Invalid range')
    if after:
        # A shallow history may no longer contain the cursor. Never silently rescan old commits.
        revision=after+'..'+head
    else:revision=head
    log=r.git('-c','core.quotepath=false','log','--reverse','--max-count=4096','--format=%x1e%H%x09%ct%x09%s%x1d',
              '--fixed-strings','--grep=[filesystem local] change ','--no-ext-diff','--no-textconv',
              '--no-color','--no-renames','-U0','-p',revision)
    for row in re.split(r'\x1e(?=[a-f0-9]{40}\t)',log):
        if not row.strip():continue
        header,_,diff=row.partition('\x1d')
        sha,stamp,subject=header.split('\t',2)
        if not subject.startswith('[filesystem local] change '):continue
        files={}
        for part in diff.split('\ndiff --git ')[1:]:
            info,_,body=part.partition('\n@@ ')
            name=next((line[6:].rstrip('\t') for line in info.splitlines() if line.startswith('+++ b/')),None)
            if not name or not r.allowed(name):continue
            additions={line[1:].strip() for line in body.splitlines() if line.startswith('+') and 24<=len(line[1:].strip())<=4096}
            if len(additions)>=2 and sum(map(len,additions))>=80:files[name]=additions
        yield int(stamp),sha,files

def literal_commands(text):
    """Recover a single literal punctuation substitution, without interpreting JS."""
    if '.replaceAll(' not in text:return
    # Code containing backticks is often embedded in a JS template via a sentinel.
    # Do not join template chunks, execute expressions or accept dynamic arguments.
    for m in re.finditer(r"""`([^`]*)`\.replaceAll\(\s*(['"])([^\w\s\\$'"])\2\s*,\s*(['"])([^\w\s\\$'"])\4\s*\)""",text):
        literal=m[1].split('$'+'{',1)[0]
        if '\\' not in literal and m[3] in literal:
            yield literal.replace(m[3],m[5])

def matching_files(text,files,root):
    matched=set()
    for content in (text,*literal_commands(text)):
        for name in literal_matches(content,files,root):
            if name not in matched:
                matched.add(name)
                yield name

def literal_matches(text,files,root):
    # Normalize just the path comparison. Added code must still match verbatim.
    paths=re.sub(r'\\+','/',text) if '\\' in text else text
    windows=root.drive.endswith(':')
    if windows:paths=paths.casefold()
    for name,lines in files.items():
        if (name.casefold() if windows else name) not in paths:continue
        # Accept project-relative paths, a named project prefix, or this exact absolute path.
        # A different project with the same basename is not a path match.
        choices=(name,'./'+name,root.name+'/'+name,'./'+root.name+'/'+name,(root/name).as_posix())
        pattern='|'.join(map(re.escape,choices))
        if not re.search(r'(?<![\w./\\-])(?:'+pattern+r')(?![\w./\\-])',paths,re.I if windows else 0):continue
        chars=hits=0
        for line in lines:
            if line in text:
                hits+=1;chars+=len(line)
                if hits>=2 and chars>=80:
                    yield name
                    break

def overlap(text,files,root):
    return any(matching_files(text,files,root))

def match(r,cfg,head,*,keys=None):
    rows=sorted(patches(r,cfg['after'],head))
    cutoff=cfg['since']
    resumed=r.read(r.HOME/'resumed.json',{}).get('since',0)/1000
    if cfg['after']:cutoff=max(cutoff,resumed,r.CFG.get("scope_since",0)/1000)
    times=[];items=[];windows=[]
    for stamp,sha,files in rows:
        if keys is not None:
            files={n:v for n,v in files.items() if r.extension('associations').file_key(sha,n) in keys}
        if not files or stamp+1<=cutoff:continue
        times.append(stamp);items.append((sha,files))
        lower=max(stamp-WINDOW,cutoff)
        if windows and windows[-1][1]>=lower:windows[-1][1]=stamp+1
        else:windows.append([lower,stamp+1])
    offset=cfg['offset']
    if not windows:return [],offset,len(rows),{}
    rel=r.extension('originals').relative_path(cfg['file'])
    if not rel or not re.fullmatch('[a-f0-9]{12}',cfg['alias']):raise ValueError('Invalid binding')
    matches={}
    with r.open_rollout(r.SESSIONS/rel) as f:
        st=os.fstat(f.fileno())
        if ([st.st_dev,st.st_ino]!=cfg['identity'] or not 0<=offset<=st.st_size or st.st_size<cfg['size']):
            raise ValueError('Session replaced or truncated')
        turns=r.extension('turn_evidence').Turns(r,f,cfg,max(cutoff,resumed)) if cfg.get('models') is True else None
        for stamp,text,ref in calls(f,offset,st.st_size,windows,turns):
            start=bisect.bisect_left(times,int(stamp))
            stop=bisect.bisect_right(times,stamp+WINDOW)
            for sha,files in items[start:stop]:
                for name in matching_files(text,files,r.ROOT):
                    key=(sha,name)
                    matches[key]=ref if key not in matches else None
        offset=f.tell()
    result=[(sha,'codex',cfg['alias'],'patch',name,cfg.get('role',''),'')
            for sha,files in items for name in files if (sha,name) in matches]
    models={k:value for k,ref in matches.items() if (value:=turns.resolve(ref))} if turns else {}
    return result,offset,len(rows),models
