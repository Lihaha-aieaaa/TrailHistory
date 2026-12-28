"""Bounded, indexed, read-only selection from a quiet shared client database."""
import hashlib,os,sqlite3
from contextlib import closing

def require(test):
    if not test:raise ValueError

def snapshot(r,link,path,info,limit,*,digest_only=False):
    """Bind the review to selected rows, not the lifetime of other sessions in the store."""
    digest=hashlib.sha256()
    remaining=limit
    def indexed(sql,key):
        nonlocal remaining
        plan=db.execute('EXPLAIN QUERY PLAN '+sql,(key,)).fetchall()
        # No fallback to a scan, temporary sort, join or view of another collection.
        table=sql.split(' FROM ')[1].split()[0]
        require(len(plan)==1 and plan[0][-1].startswith('SEARCH '+table+' USING '))
        digest.update(table.encode()+b'\0')
        for n,row in enumerate(db.execute(sql,(key,))):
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
    def unchanged():
        current=r.host.regular_file(path)
        require(os.path.samestat(current,info) and current.st_size==info.st_size
                and current.st_mtime_ns==info.st_mtime_ns and not r.extension('originals').busy(r,path))
    try:
        unchanged()
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True,timeout=.15)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA temp_store=MEMORY')
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,limit)
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
            budget=iter(range(1200))
            db.set_progress_handler(lambda:next(budget,None) is None,10000)
            module={'deepseek':'harness_trace','zcode':'zcode_trace'}[link['agent']]
            log=r.extension(module).select(r,link,db,indexed,digest_only)
        unchanged()
        return digest.hexdigest(),log
    except (sqlite3.Error,AttributeError,TypeError,KeyError,ValueError,RecursionError,OverflowError):
        raise ValueError('原始会话格式不支持、记录未结束或跨越了已确认的范围。') from None
