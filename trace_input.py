"""Isolated CLI input adapter. No on-disk staging of unredacted conversations."""
import hashlib,io,json,os,sqlite3,sys,types
from contextlib import closing
from pathlib import Path

LIMIT=64*1024**2

def antigravity(ct,source,packet):
    """Decode the selected, checkpointed SQLite image, without paths from the payload."""
    header,raw=packet.split(b'\n',1)
    cwd=json.loads(header[5:])
    if not (source.endswith('.db') and raw.startswith(b'SQLite format 3\x00') and 100<len(raw)<=LIMIT):
        raise ValueError
    # SQLite deserialize expects rollback mode. Only the private in-memory
    # copy changes. The parent refuses any pending WAL or rollback journal.
    if raw[18:20]==b'\x02\x02':raw=raw[:18]+b'\x01\x01'+raw[20:]
    with closing(sqlite3.connect(':memory:')) as db:
        db.deserialize(raw)
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA query_only=ON')
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,LIMIT)
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
        budget=iter(range(3000))
        db.set_progress_handler(lambda:next(budget,None) is None,10000)
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='view' OR upper(sql) LIKE 'CREATE VIRTUAL%' LIMIT 1").fetchone():
            raise ValueError
        tables=ct._tables(db)
        if not {'trajectory_meta','trajectory_metadata_blob','steps'}<=tables:raise ValueError
        if 'parent_references' in tables and db.execute('SELECT 1 FROM parent_references LIMIT 1').fetchone():raise ValueError
        if db.execute('SELECT count(*) FROM trajectory_metadata_blob').fetchone()[0]!=1:raise ValueError
        meta=ct._agy_meta(db)
        if meta.get(5) or any(v!=0 for v in meta.get(17,())):raise ValueError
        folders=[*meta.get(7,()),*(v for item in meta.get(1,()) for v in ct._agy(item).get(1,()))]
        if not folders or any(ct._agy_path(v.decode('utf-8'))!=cwd for v in folders):raise ValueError
        n,ids,total=db.execute('SELECT count(*),count(distinct idx),sum(length(step_payload)) FROM steps').fetchone()
        if not 0<n==ids<=100000 or not 0<total<=LIMIT:raise ValueError
        old_db,old_media=ct._open_db,ct._agy_media
        try:
            ct._open_db=lambda path:db
            ct._agy_media=lambda *_:''
            messages,model=ct.from_antigravity(source)
        finally:
            ct._open_db,ct._agy_media=old_db,old_media
    rows=[dict(type='session',harness='antigravity',cwd=cwd)]
    if model:rows[0]['model']=model
    for item in messages:
        if item['role'] not in ('user','assistant','tool') or not (item.get('content') or item.get('toolCalls')):continue
        message={k:item[k] for k in ('role','content','toolCalls','toolCallId','model') if k in item}
        rows.append(dict(type='message',message=message))
    return b''.join(json.dumps(row,ensure_ascii=False).encode()+b'\n' for row in rows)

def main():
    module,sha,*args=sys.argv[1:]
    if (len(args)!=9 or args[0]!='--site' or args[2]!='prep' or args[4:7]!=['--model','--no-images','-o']
            or args[-1]!='--json' or args[3].endswith('.cleaned.jsonl')):return 2
    # Never run a mismatched CLI, a neighbouring .pyc, or any project plugin.
    code=Path(module).read_bytes()
    if hashlib.sha256(code).hexdigest()!=sha:return 2
    ct=types.ModuleType('commontraces')
    sys.modules[ct.__name__]=ct
    ct.__file__=module
    exec(compile(code,module,'exec'),ct.__dict__)
    source=args[3]
    raw=sys.stdin.buffer.read(LIMIT+16385)
    if raw.startswith(b'AGY1 '):
        try:raw=antigravity(ct,source,raw)
        except (ValueError,TypeError,sqlite3.Error,AttributeError,OverflowError,KeyError,IndexError):return 3
    if not 0<len(raw)<=LIMIT or not raw.startswith(b'{'):return 2
    def read_selected(path,mode='r',*a,**kw):
        if isinstance(path,(str,os.PathLike)) and os.fspath(path)==source:
            if mode=='rb':return io.BytesIO(raw)
            if mode=='r':return io.TextIOWrapper(io.BytesIO(raw),encoding='utf-8')
            raise ValueError('Read only')
        return open(path,mode,*a,**kw)
    # Only this CLI module in this worker sees the in-memory input. The upstream
    # converter, folder checks, redactor, Gitleaks, model, cache and review stay intact.
    ct.open=read_selected
    folder=ct.session_folder(source)
    if not folder or not ct.folder_allowed(folder):return 2
    return ct.main(args)

if __name__=='__main__':sys.exit(main())
