"""Bounded, indexed, read-only selection from a shared client database."""
import hashlib,os,sqlite3
from contextlib import closing,contextmanager

def require(test):
    if not test:raise ValueError

@contextmanager
def reader(r,agent,path,info,*,local_turn=False):
    """An immutable view is stale when committed pages still reside in a WAL."""
    def stamp(entry):
        try:file=r.host.regular_file(entry)
        except FileNotFoundError:return None
        return file.st_dev,file.st_ino,file.st_size,file.st_mtime_ns
    def state():
        current=r.host.regular_file(path)
        require(os.path.samestat(current,info) and current.st_size==info.st_size
                and current.st_mtime_ns==info.st_mtime_ns)
        if agent!='opencode' and not (agent=='zcode' and local_turn):
            require(not r.extension('originals').busy(r,path))
            return None
        wal,shm,journal=(stamp(path.with_name(path.name+ext)) for ext in ('-wal','-shm','-journal'))
        require(not journal or not journal[2])
        if not wal or not wal[2]:return None
        # Only let SQLite open a pre-existing pair. Never checkpoint or create a missing index.
        require(shm and shm[2]>=32768 and wal[2]>=32)
        with r.host.open_source(path.with_name(path.name+'-wal')) as stream:
            require(stream.read(4) in (b'7\x7f\x06\x82',b'7\x7f\x06\x83'))
        return wal,shm[:2]
    base=state()
    mode='?mode=ro' if base else '?mode=ro&immutable=1'
    with closing(sqlite3.connect(path.as_uri()+mode,uri=True,timeout=.15)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('BEGIN')
        if base:require(db.execute('PRAGMA journal_mode').fetchone()==('wal',))
        yield db
    require(base==state())

def snapshot(r,link,path,info,limit,*,digest_only=False,cancel=None,selected=None):
    """Bind the review to selected rows, not the lifetime of other sessions in the store."""
    digest=hashlib.sha256()
    remaining=limit
    def indexed(sql,*keys):
        nonlocal remaining
        plan=db.execute('EXPLAIN QUERY PLAN '+sql,keys).fetchall()
        # No fallback to a scan, temporary sort, join or view of another collection.
        table=sql.split(' FROM ')[1].split()[0]
        require(len(plan)==1 and plan[0][-1].startswith('SEARCH '+table+' USING '))
        digest.update(table.encode()+b'\0')
        for n,row in enumerate(db.execute(sql,keys)):
            if cancel and cancel():raise InterruptedError()
            require(n<100000)
            digest.update(b'R')
            for value in row:
                data=value if isinstance(value,bytes) else str(value).encode()
                remaining-=len(data)+9
                require(remaining>=0)
                digest.update(type(value).__name__.encode()+len(data).to_bytes(8,'big'))
                digest.update(data)
            yield row
        digest.update(b'E')
    try:
        if selected is not None:require(link['agent']=='zcode' and not digest_only)
        with reader(r,link['agent'],path,info,local_turn=selected is not None) as db:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,limit)
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
            budget=iter(range(1200))
            db.set_progress_handler(lambda:next(budget,None) is None,10000)
            module={'deepseek':'harness_trace','zcode':'zcode_trace','opencode':'opencode_trace'}[link['agent']]
            decoder=r.extension(module)
            if selected is None:log=decoder.select(r,link,db,indexed,digest_only)
            else:log=decoder.select(r,link,db,indexed,False,selected=selected)
        return digest.hexdigest(),log
    except (sqlite3.Error,AttributeError,TypeError,KeyError,ValueError,RecursionError,OverflowError):
        raise ValueError('原始会话格式不支持、记录未结束或跨越了已确认的范围。') from None
