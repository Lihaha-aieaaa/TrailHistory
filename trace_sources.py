"""Select one local original. Source-specific decoding stays separate from draft policy."""
import hashlib,io,json
from pathlib import Path

HARNESSES={'codex':'codex','claude':'claude-code','gemini':'gemini-cli','antigravity':'antigravity',
           'deepseek':'deepseek-harness','kimi':'kimi-code','zcode':'zcode','opencode':'opencode'}
LIMIT=64*1024**2
LOGS=('session.v4.jsonl','session.v4.jsonl.zstd')

def require(test):
    if not test:raise ValueError('无法核对原始会话、所属项目或客户端权限。')

def reason(r,link,config=None,readers=None):
    """Use only archive metadata in a picker or plan. Never probe client directories."""
    agent=link.get('agent')
    if agent not in HARNESSES or link.get('retrospective'):return 'index_only'
    if not r.extension('adapters').enabled(agent,r.CFG if config is None else config):return 'disabled'
    if agent=='codex':return ''
    if link.get('end_only') or link.get('interrupted'):return 'incomplete'
    if link.get('mode') in ('subagent','side','rewind') or link.get('edge')=='native':return 'branch'
    ref=link.get('original')
    sid=link.get('session')
    org=r.extension('originals')
    if not isinstance(sid,str) or not org.ID.fullmatch(sid) or not isinstance(ref,dict):return 'unbound'
    if agent=='kimi':
        if link.get('mode') not in ('kimi-cli','kimi-app') or ref.get('kind')!=link['mode']:return 'unbound'
    elif ref.get('kind')!=agent:return 'unbound'
    if agent in ('kimi','zcode'):
        access=r.extension('client_access').readers(r) if readers is None else readers
        if agent not in access:return 'disabled'
        if type(ref.get('since')) is not int or ref['since']<access[agent]:return 'unbound'
    if (agent!='claude' or 'cwd' in ref) and ref.get('cwd')!='.' and not org.relative_path(ref.get('cwd')):return 'unbound'
    if agent=='zcode':return '' if link.get('mode')=='app-cli' else 'unbound'
    if agent=='opencode':
        if link.get('background_task'):return 'background'
        if (link.get('mode')!='app-cli' or not link.get('closed') or not sid.startswith('ses_')
                or set(ref)!={'kind','cwd','schema'} or type(ref['schema']) is not int or ref['schema'] not in (1,2)):return 'unbound'
        return ''
    if agent in ('deepseek','antigravity'):return '' if set(ref)=={'kind','cwd'} else 'unbound'
    rel=org.relative_path(ref.get('relative'))
    if not rel or not org.valid(ref['kind'],rel,sid) or (agent=='kimi' and rel.parent.name!='main'):return 'unbound'
    return ''

def available(r,link,config=None,readers=None):
    return not reason(r,link,config,readers)

def location(r,link,relative,*,config=None):
    """Reconstruct a receipt without opening, discovering or trusting any path in the review."""
    agent=link['agent']
    org=r.extension('originals')
    rel=org.relative_path(relative)
    require(rel)
    if agent=='codex':
        require(org.valid(agent,rel,link['session']) and (not link.get('rollout') or link['rollout']==relative))
        return r.SESSIONS/rel
    require(available(r,link,config))
    ref=link['original']
    if agent=='antigravity':
        require(org.valid(agent,rel,link['session']))
        return org.roots(r)[agent]/rel
    if agent in ('zcode','opencode'):
        require(relative==org.roots(r)[agent].name)
        return org.roots(r)[agent]
    if agent=='deepseek':
        if relative=='sessions.sqlite':return org.roots(r)[agent]
        require(rel.name in LOGS and len(rel.parts)==1)
        key=org.deepseek_project_key(str(r.ROOT/ref['cwd']))
        return org.roots(r)[agent].parent.parent/key/link['session']/rel
    require(ref['relative']==relative)
    return org.roots(r)[ref['kind']]/rel

def reference(r,link,source,*,config=None):
    agent=link['agent']
    if agent=='codex':rel=source.relative_to(r.SESSIONS).as_posix()
    elif agent in ('deepseek','zcode','opencode'):rel=source.name
    elif agent=='antigravity':rel=source.relative_to(r.extension('originals').roots(r)[agent]).as_posix()
    else:rel=link['original']['relative']
    require(location(r,link,rel,config=config)==source)
    return rel

def resolve(r,link,allowed):
    """Resolve one explicitly selected session, never a shared database or sibling."""
    agent=link['agent']
    require(agent!='codex' and available(r,link))
    ref=link['original']
    if 'cwd' in ref:require(allowed(r.ROOT/ref['cwd']))
    hit=r.extension('originals').verify(r,link,True,scope=allowed)
    require(hit.get('path'))
    path=Path(hit['path'])
    file_only=agent in ('kimi','antigravity') or agent=='deepseek' and path.name in LOGS
    require(hit.get('status')==('file_only' if file_only else 'matched'))
    reference(r,link,path)
    return path

def checked_info(r,link,source,allowed):
    """Call under the reader barrier, including on rechecks after a long model run."""
    agent=link['agent']
    ref=link['original']
    org=r.extension('originals')
    # A long-lived worker can predate a bridge grant. Check the receipt and
    # permission against the same live settings under the reader barrier.
    cfg=r.extension('client_access').project_settings(r)[2]
    require(r.extension('adapters').enabled(agent,cfg) and reference(r,link,source,config=cfg))
    if 'cwd' in ref:require(allowed(r.ROOT/ref['cwd']))
    if agent=='deepseek':require(org.deepseek_path(r,org.roots(r)[agent],link['session'],ref)==source)
    if agent=='antigravity':require(org.antigravity_path(r,org.roots(r)[agent],link['session'],ref)==source)
    info=r.host.regular_file(source)
    if agent in ('kimi','zcode'):
        require(ref.get('identity')==[info.st_dev,info.st_ino])
    if agent=='claude' and 'cwd' not in ref:
        require(org.header(r,source,info,agent,link['session'],ref,scope=allowed)=='matched')
    if info.st_size>LIMIT and not shared(agent,source):raise ValueError('原始会话超过本机转换限制。')
    require(info.st_size>0)
    return info

def shared(agent,path):
    return agent in ('zcode','opencode') or (agent=='deepseek' and path.name=='sessions.sqlite')

def records(raw,unique,sid,cwd):
    for line in io.BytesIO(raw):
        row=json.loads(line.decode('utf-8'),object_pairs_hook=unique)
        require(isinstance(row,dict) and row.get('sessionId',sid)==sid and row.get('cwd',str(cwd))==str(cwd))
        yield row

def claude(rows,sid,cwd):
    for row in rows:
        if row.get('type') not in ('user','assistant') or row.get('isMeta'):continue
        require(row.get('sessionId')==sid and not row.get('isSidechain'))
        m=row['message']
        require(m['role']==row['type'])
        content=m.get('content')
        if isinstance(content,list):
            m['content']=[p for p in content if isinstance(p,dict) and p.get('type') in ('text','tool_use','tool_result')]
            if not m['content']:continue
        else:require(isinstance(content,str))
        yield dict(cwd=str(cwd),type=row['type'],sessionId=sid,
                   message={k:m[k] for k in ('id','role','model','content') if k in m})

def gemini(rows,sid,cwd):
    first=next(rows)
    marker=hashlib.sha256(str(cwd).encode()).hexdigest()
    require(first.get('sessionId')==sid and first.get('projectHash')==marker and 'type' not in first
            and first.get('kind','main')=='main')
    yield dict(cwd=str(cwd),sessionId=sid,projectHash=marker)
    # CLI 0.74 writes the startup directory listing as a separate "user".
    # Do not confuse its exact wrapper with ordinary questions about the CLI.
    setup='<session_context>\nThis is the Gemini CLI. We are setting up the context for our chat.\n'
    seen=set()
    for row in rows:
        require('projectHash' not in row)
        if '$patch' in row:
            change=row['$patch']
            updates=[{k:u[k] for k in ('id','content','toolCalls') if k in u}
                     for u in change.get('updates') or [change] if u.get('id') in seen]
            removed=[k for k in change.get('removeIds',[]) if k in seen]
            if updates or removed:yield {'$patch':dict(updates=updates,removeIds=removed)}
        elif row.get('type') in ('user','gemini'):
            require(isinstance(row.get('id'),str) and row['id'])
            content=row.get('content')
            if not seen and row['type']=='user' and isinstance(content,list) and len(content)==1:
                text=content[0].get('text')
                if isinstance(text,str) and text.startswith(setup) and text.endswith('\n</session_context>'):continue
            seen.add(row['id'])
            yield {k:row[k] for k in ('id','type','model','content','toolCalls') if k in row}

def read(r,link,source,allowed):
    """One bounded snapshot, with raw SHA and project binding from those same bytes."""
    agent=link['agent']
    sid=link['session']
    ref=link['original']
    org=r.extension('originals')
    unique=r.extension('trace_review').unique
    db=shared(agent,source)
    with r.extension('client_access').permission(r,agent) as grant:
        require(grant)
        info=checked_info(r,link,source,allowed)
        if db:
            before,log=r.extension('session_store').snapshot(r,link,source,info,LIMIT)
        else:
            raw=r.host.read_stable(source,info,LIMIT)
            before=hashlib.sha256(raw).hexdigest()
    try:
        if agent=='claude' and 'cwd' not in ref:
            # The initial event may be a file-history snapshot without a working directory.
            cwd=None
            stream=io.BytesIO(raw)
            for _ in range(64):
                line=stream.readline(org.LIMIT+1)
                if not line or stream.tell()>org.LIMIT:break
                item=json.loads(line,object_pairs_hook=unique)
                if item.get('sessionId')==sid and item.get('cwd'):
                    cwd=Path(item['cwd'])
                    break
            require(cwd)
        else:cwd=r.ROOT/ref['cwd']
        require(allowed(cwd))
        if agent=='antigravity':
            require(raw.startswith(b'SQLite format 3\x00') and len(raw)>100)
            # The verified CommonTraces worker owns the protobuf decoder. Never
            # let it reopen the live database or walk an attachment directory.
            return cwd,before,b'AGY1 '+json.dumps(str(cwd)).encode()+b'\n'+raw
        if agent in ('zcode','opencode'):projection=r.extension(agent+'_trace').project(r,link,log,cwd,unique)
        elif agent=='deepseek':
            harness=r.extension('harness_trace')
            if db:rows=harness.events(r,log,unique,LIMIT)
            else:
                if source.name.endswith('.zstd'):raw=harness.decompress(r,raw,LIMIT)
                rows=records(raw,unique,sid,cwd)
            projection=harness.project(rows,sid,cwd)
        else:
            rows=records(raw,unique,sid,cwd)
            if agent=='kimi':projection=r.extension('kimi_trace').project(r,link,rows,source.parents[3].name,cwd)
            else:projection={'claude':claude,'gemini':gemini}[agent](rows,sid,cwd)
        data=io.BytesIO()
        for row in projection:
            data.write(json.dumps(row,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()+b'\n')
            require(data.tell()<=LIMIT)
        require(data.tell())
        return cwd,before,data.getvalue()
    except NotImplementedError:
        raise ValueError('读取 DeepSeek 压缩记录需要 zstd 或支持 Zstandard 的 Node.js。') from None
    except (TypeError,KeyError,AttributeError,ValueError,RecursionError,RuntimeError,StopIteration,OverflowError):
        raise ValueError('原始会话格式不支持、记录未结束或跨越了已确认的范围。') from None
