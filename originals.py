"""Local pointers only. Never discover sessions or construct a trace from history."""
import argparse,hashlib,json,os,re,sqlite3,stat
from contextlib import closing
from pathlib import Path

ID=re.compile('[a-zA-Z0-9_-]{1,100}')
SUPPORTED=('codex','claude','gemini','deepseek','kimi','zcode')
LIMIT=2*1024*1024

def roots(r):
    home=Path.home()
    return {**r.extension('sources').locations(home),'codex':r.SESSIONS,'claude':home/'.claude/projects',
            'gemini':home/'.gemini/tmp','deepseek':home/'.dsh/sessions/.segments/sessions.sqlite'}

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
    if name in ('kimi-app','kimi-cli') and len(rel.parts)>=5:
        s,agents,aid,wire=rel.parts[-4:]
        token=s if aid=='main' else 'branch-'+hashlib.sha256((s+aid).encode()).hexdigest()[:16]
        return rel.parts[0]=='sessions' and agents=='agents' and wire=='wire.jsonl' and token==sid and bool(ID.fullmatch(s))
    return False

def reference(r,kind,data):
    """Validate syntax at receipt. No file reads, globbing, or absolute path storage."""
    if kind=='kimi':
        record=data.get('_original')
        return dict(original=record) if isinstance(record,dict) else {}
    raw=data.get('transcript_path')
    sid=data.get('session_id','')
    if kind not in ('codex','gemini','claude') or not isinstance(raw,str) or not raw or not ID.fullmatch(sid):return {}
    path=Path(raw)
    base=roots(r)[kind]
    if not path.is_relative_to(base):return {}
    rel=path.relative_to(base)
    if not relative_path(rel.as_posix()) or not valid(kind,rel,sid):return {}
    if kind=='codex':return dict(rollout=rel.as_posix())
    ref=dict(kind=kind,relative=rel.as_posix())
    if kind=='gemini':
        cwd=data.get('cwd')
        if not isinstance(cwd,str) or not Path(cwd).is_relative_to(r.ROOT):return {}
        ref['cwd']=Path(cwd).relative_to(r.ROOT).as_posix()
    return dict(original=ref)

def indexed(link):
    return (not link.get('retrospective') and link.get('agent') in SUPPORTED and
            bool(link.get('rollout') or link.get('original') or link['agent'] in ('deepseek','zcode')))

def safe(r,path):
    if not path.is_absolute() or path.resolve(strict=True)!=path or r.host.linked(path):raise ValueError('linked')
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:raise ValueError('not a regular file')
    return st.st_dev,st.st_ino

def header(r,path,identity,agent,sid,ref):
    with r.host.open_source(path) as f:
        st=os.fstat(f.fileno())
        if (st.st_dev,st.st_ino)!=identity or st.st_nlink!=1:return 'unknown'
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
            return 'matched' if r.accepts_directory(cwd) else 'mismatch'
    return 'unknown'

def database(r,path,agent,sid):
    if agent=='deepseek':
        marker=path.with_name(hashlib.sha256(sid.encode()).hexdigest()+'.json')
        safe(r,marker)
        with r.host.open_source(marker) as f:
            data=json.loads(f.read(8193))
            if data!={'id':sid,'database':str(path)} or f.tell()>8192:return 'mismatch'
        query='SELECT cwd FROM sessions WHERE session_id=? LIMIT 2'
    else:query='SELECT directory FROM session WHERE id=? LIMIT 2'
    # Immutable prevents SQLite from creating sidecars. Do not use a stale base under a live WAL.
    def busy():
        for suffix in ('-wal','-journal'):
            item=path.with_name(path.name+suffix)
            if r.host.linked(item) or (item.exists() and item.stat().st_size):return True
        return False
    if busy():return 'busy'
    stamp=path.stat().st_mtime_ns
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True,timeout=.15)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.set_progress_handler(lambda:1,5000)
        plan=db.execute('EXPLAIN QUERY PLAN '+query,(sid,)).fetchall()
        if len(plan)!=1 or not plan[0][-1].startswith('SEARCH '):return 'unknown'
        rows=db.execute(query,(sid,)).fetchall()
    if busy() or path.stat().st_mtime_ns!=stamp:return 'busy'
    if not rows:return 'missing'
    if len(rows)!=1 or not r.accepts_directory(rows[0][0]):return 'mismatch'
    return 'matched'

def verify(r,link,show=False):
    agent=link.get('agent')
    sid=link.get('session')
    if (agent not in SUPPORTED or not isinstance(sid,str) or not ID.fullmatch(sid)
            or not indexed(link)):return dict(status='unknown')
    if (not r.extension('adapters').enabled(agent,r.CFG) or
        (agent in ('kimi','zcode') and not (r.HOME/'sources.enabled').is_file())):return dict(status='disabled')
    try:
        paths=roots(r)
        ref=link.get('original') or {}
        if not isinstance(ref,dict):return dict(status='unknown')
        if agent in ('deepseek','zcode'):
            path=paths[agent]
            identity=safe(r,path)
            status=database(r,path,agent,sid)
        else:
            key=ref.get('kind') if agent=='kimi' else agent
            if agent=='kimi' and key not in ('kimi-app','kimi-cli'):return dict(status='unknown')
            if agent!='codex' and ref.get('kind')!=key:return dict(status='unknown')
            raw=link.get('rollout') if agent=='codex' else ref.get('relative')
            if os.name=='nt' and agent=='codex' and isinstance(raw,str):raw=raw.replace('\\','/')
            rel=relative_path(raw)
            if not rel or not valid(key,rel,sid):return dict(status='unknown')
            path=paths[key]/rel
            identity=safe(r,path)
            if agent=='kimi':
                status='file_only' if ref.get('identity')==list(identity) else 'mismatch'
            else:status=header(r,path,identity,agent,sid,ref)
        if safe(r,path)!=identity:return dict(status='unknown')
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
