"""Local pointers only. Never discover sessions or construct a trace from history."""
import argparse,hashlib,json,os,re,sqlite3
from pathlib import Path

ID=re.compile('[a-zA-Z0-9_-]{1,100}')
SUPPORTED=('codex','claude','gemini','antigravity','deepseek','kimi','zcode','opencode')
AGY_FOLDERS=('antigravity-cli','antigravity')
LIMIT=2*1024*1024

def roots(r):
    home=Path.home()
    return {**r.extension('sources').locations(home),'codex':r.SESSIONS,'claude':home/'.claude/projects',
            'gemini':home/'.gemini/tmp','antigravity':home/'.gemini',
            'opencode':home/'.local/share/opencode/opencode.db',
            'deepseek':home/'.dsh/sessions/.segments/sessions.sqlite'}

def relative_path(value):
    if not isinstance(value,str) or not value or len(value)>2048 or re.search(r'[:\\\x00-\x1f]',value):return None
    parts=value.split('/')
    if any(not p or p in ('.','..') or p.endswith((' ','.')) for p in parts):return None
    return Path(*parts)

def valid(name,rel,sid):
    if name=='codex':return rel.name.endswith('-'+sid+'.jsonl') and rel.name.startswith(('rollout-','chat-'))
    if name=='claude':return len(rel.parts)==2 and rel.name==sid+'.jsonl'
    if name=='gemini':
        return (len(rel.parts)==3 and rel.parts[1]=='chats' and rel.name.startswith('session-')
                and rel.name.endswith('-'+sid[:8]+'.jsonl'))
    if name=='antigravity':
        return len(rel.parts)==3 and rel.parts[0] in AGY_FOLDERS and rel.parts[1:] == ('conversations',sid+'.db')
    if name in ('kimi-app','kimi-cli') and len(rel.parts)>=5:
        s,agents,aid,wire=rel.parts[-4:]
        token=s if aid=='main' else 'branch-'+hashlib.sha256((s+aid).encode()).hexdigest()[:16]
        return rel.parts[0]=='sessions' and agents=='agents' and wire=='wire.jsonl' and token==sid and bool(ID.fullmatch(s))
    return False

def reference(r,kind,data):
    """Validate syntax at receipt. No file reads, globbing, or absolute path storage."""
    if kind in ('kimi','zcode'):
        record=data.get('_original')
        return dict(original=record) if isinstance(record,dict) else {}
    raw=data.get('transcript_path')
    sid=data.get('session_id','')
    if not isinstance(sid,str) or not ID.fullmatch(sid):return {}
    if kind=='antigravity' and data.get('_single_root') is not True:return {}
    if kind=='opencode' and (data.get('_default_db') is not True or data.get('parent_session')):return {}
    if kind in ('deepseek','gemini','claude','antigravity','opencode'):
        cwd=data.get('cwd')
        if not isinstance(cwd,str) or not Path(cwd).is_relative_to(r.ROOT):return {}
        folder=Path(cwd).relative_to(r.ROOT).as_posix()
        if folder!='.' and not relative_path(folder):return {}
        if kind=='opencode':return dict(original=dict(kind=kind,cwd=folder,schema=data.get('_schema',1)))
        if kind in ('deepseek','antigravity'):return dict(original=dict(kind=kind,cwd=folder))
    if kind not in ('codex','gemini','claude') or not isinstance(raw,str) or not raw:return {}
    path=Path(raw)
    base=roots(r)[kind]
    if not path.is_relative_to(base):return {}
    rel=path.relative_to(base)
    if not relative_path(rel.as_posix()) or not valid(kind,rel,sid):return {}
    if kind=='codex':return dict(rollout=rel.as_posix())
    ref=dict(kind=kind,relative=rel.as_posix())
    if kind in ('gemini','claude'):ref['cwd']=folder
    return dict(original=ref)

def indexed(link):
    return (not link.get('retrospective') and link.get('agent') in SUPPORTED and
            bool(link.get('rollout') or link.get('original') or link['agent'] in ('deepseek','zcode')))

def header(r,path,info,agent,sid,ref,*,scope=None):
    with r.host.open_source(path,expected=info) as f:
        for _ in range(64 if agent=='claude' else 1):
            limit=LIMIT-f.tell()
            if limit<=0:break
            line=f.readline(limit+1)
            if len(line)>limit or not line:break
            row=json.loads(line)
            if not isinstance(row,dict):return 'unknown'
            if agent=='codex':
                if row.get('type')!='session_meta':return 'unknown'
                meta=row.get('payload')
                if not isinstance(meta,dict):return 'unknown'
                if meta.get('id',meta.get('session_id'))!=sid:return 'mismatch'
                cwd=meta.get('cwd')
            else:
                if row.get('sessionId',sid)!=sid:return 'mismatch'
                if row.get('sessionId')!=sid:continue
                if agent=='gemini':
                    rel=Path() if ref.get('cwd')=='.' else relative_path(ref.get('cwd'))
                    if rel is None or not r.accepts_directory(r.ROOT/rel):return 'mismatch'
                    marker=hashlib.sha256(str(r.ROOT/rel).encode()).hexdigest()
                    if marker!=row.get('projectHash'):return 'mismatch'
                    return 'matched'
                cwd=row.get('cwd')
                if not cwd:continue
            if not cwd:return 'unknown'
            if 'cwd' in ref and str(r.ROOT/ref['cwd'])!=cwd:return 'mismatch'
            if scope and not scope(Path(cwd)):return 'mismatch'
            return 'matched' if r.accepts_directory(cwd) else 'mismatch'
    return 'unknown'

def deepseek_project_key(cwd):
    """Harness JSONL projectKey escapes UTF-16 code units, then truncates the ASCII key."""
    def escape(match):
        units=match[0].encode('utf-16-be').hex().upper()
        return ''.join('~'+units[i:i+4] for i in range(0,len(units),4))
    slug=re.sub(r'[/\\:]+','-',cwd).lstrip('-') or 'root'
    return '--'+re.sub(r'[^a-zA-Z0-9._-]',escape,slug)[:251]+'--'

def deepseek_path(r,db,sid,ref):
    """Resolve a registered SQLite route or the default v4 log, with no session discovery."""
    cwd=None
    if ref:
        rel=Path() if ref.get('cwd')=='.' else relative_path(ref.get('cwd'))
        if set(ref)!={'kind','cwd'} or ref['kind']!='deepseek' or rel is None:return None
        cwd=r.ROOT/rel
        if not r.accepts_directory(cwd):return None
    # Imported logs can remain on disk. Never fall back to one when SQLite owns the session.
    marker=db.with_name(hashlib.sha256(sid.encode()).hexdigest()+'.json')
    try:info=r.host.regular_file(marker)
    except FileNotFoundError:
        if cwd is None:raise ValueError('No recorded working directory')
        folder=db.parent.parent/deepseek_project_key(str(cwd))/sid
        plain=folder/'session.v4.jsonl'
        compressed=folder/'session.v4.jsonl.zstd'
        if not os.path.lexists(plain):return compressed
        if os.path.lexists(compressed):return None
        return plain
    with r.host.open_source(marker,expected=info) as f:raw=f.read(8193)
    if len(raw)>8192 or json.loads(raw)!={'id':sid,'database':str(db)}:return None
    return db

def antigravity_path(r,base,sid,ref):
    """Check only two exact names. Never guess which client or journal is authoritative."""
    rel=Path() if ref.get('cwd')=='.' else relative_path(ref.get('cwd'))
    if rel is None or ref.get('kind')!='antigravity' or not r.accepts_directory(r.ROOT/rel):return None
    paths=[base/app/'conversations'/(sid+'.db') for app in AGY_FOLDERS]
    found=[p for p in paths if os.path.lexists(p)]
    if len(found)!=1:return None
    path=found[0]
    if busy(r,path):return None
    return path

def busy(r,path):
    for ext in ('-wal','-journal'):
        try:info=r.host.regular_file(path.with_name(path.name+ext))
        except FileNotFoundError:continue
        if info.st_size:return True
    return False

def database(r,path,agent,sid,ref=None):
    if agent=='deepseek':query='SELECT cwd FROM sessions WHERE session_id=? LIMIT 2'
    elif agent=='opencode' and (ref or {}).get('schema')==2:query='SELECT directory FROM session_v2 WHERE id=? LIMIT 2'
    else:query='SELECT directory FROM session WHERE id=? LIMIT 2'
    if agent!='opencode' and busy(r,path):return 'busy'
    with r.extension('session_store').reader(r,agent,path,r.host.regular_file(path)) as db:
        db.set_progress_handler(lambda:1,5000)
        plan=db.execute('EXPLAIN QUERY PLAN '+query,(sid,)).fetchall()
        if len(plan)!=1 or not plan[0][-1].startswith('SEARCH '):return 'unknown'
        rows=db.execute(query,(sid,)).fetchall()
    if not rows:return 'missing'
    if len(rows)!=1 or not r.accepts_directory(rows[0][0]):return 'mismatch'
    if agent=='opencode' and (not ref or rows[0][0]!=str(r.ROOT/ref['cwd'])):return 'mismatch'
    return 'matched'

def verify(r,link,show=False,*,scope=None):
    agent=link.get('agent')
    sid=link.get('session')
    if (agent not in SUPPORTED or not isinstance(sid,str) or not ID.fullmatch(sid)
            or not indexed(link)):return dict(status='unknown')
    try:
        with r.extension('client_access').permission(r,agent) as allowed:
            if not allowed:return dict(status='disabled')
            paths=roots(r)
            ref=link.get('original') or {}
            if not isinstance(ref,dict):return dict(status='unknown')
            if agent=='antigravity':
                path=antigravity_path(r,paths[agent],sid,ref)
                if not path:return dict(status='unknown')
                info=r.host.regular_file(path)
                status='file_only' if info.st_size else 'unknown'
            elif agent in ('deepseek','zcode','opencode'):
                path=paths[agent]
                if agent=='deepseek':
                    path=deepseek_path(r,path,sid,ref)
                    if path is None:return dict(status='mismatch')
                info=r.host.regular_file(path)
                if path==paths[agent]:status=database(r,path,agent,sid,ref)
                else:status='file_only' if info.st_size else 'unknown'
            else:
                key=ref.get('kind') if agent=='kimi' else agent
                if agent=='kimi' and key not in ('kimi-app','kimi-cli'):return dict(status='unknown')
                if agent!='codex' and ref.get('kind')!=key:return dict(status='unknown')
                raw=link.get('rollout') if agent=='codex' else ref.get('relative')
                if os.name=='nt' and agent=='codex' and isinstance(raw,str):raw=raw.replace('\\','/')
                rel=relative_path(raw)
                if not rel or not valid(key,rel,sid):return dict(status='unknown')
                path=paths[key]/rel
                info=r.host.regular_file(path)
                if agent=='kimi':
                    status='file_only' if ref.get('identity')==[info.st_dev,info.st_ino] else 'mismatch'
                else:status=header(r,path,info,agent,sid,ref,scope=scope)
            if not os.path.samestat(r.host.regular_file(path),info):return dict(status='unknown')
            if show and status in ('matched','file_only'):return dict(status=status,path=str(path))
            return dict(status=status)
    except FileNotFoundError:return dict(status='missing')
    except (ValueError,TypeError,RuntimeError,OSError,sqlite3.Error,RecursionError):return dict(status='unknown')

def main(r,argv):
    p=argparse.ArgumentParser(prog='originals',allow_abbrev=False)
    p.add_argument('round')
    p.add_argument('--verify',action='store_true')
    p.add_argument('--show-path',action='store_true')
    p.add_argument('--json',action='store_true')
    a=p.parse_args(argv)
    if not re.fullmatch('[0-9a-f]{10}',a.round):p.error('Select a single round from tasks')
    if a.show_path and not a.verify:p.error('--show-path requires --verify')
    with r.lock('capture.lock'):link=r.relationship(a.round)
    data=dict(round=a.round,client=link.get('agent') if link.get('agent') in SUPPORTED else 'unknown',
              status='indexed' if indexed(link) else 'unknown')
    if a.verify:data.update(verify(r,link,a.show_path))
    if a.json:return print(json.dumps(data,ensure_ascii=False))
    print(data['round'],data['client'],data['status'],data.get('path',''))
