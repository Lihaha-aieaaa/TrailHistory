"""Private per-project discussion vault. Only encrypted message bodies reach disk."""
import contextlib,hashlib,json,os,re,secrets,sqlite3,tempfile,time
from pathlib import Path

MIB=1024**2
DAY=86400
CLIENTS=('codex','claude','gemini','deepseek','opencode','kimi','zcode')
REMIND=('daily','count','never')
MAX_JOBS=128
DB='discussion-backups'
class Full(ValueError):pass
class Duplicate(ValueError):pass
class Changed(ValueError):pass

class Opened(dict):
    """In-memory preview tied to one ciphertext. No password retained."""
    def __init__(self,record,blob):
        super().__init__(record)
        self.revision=hashlib.sha256(blob).digest()
        self.original=_signature(record)

def _signature(record):
    return hashlib.sha256(json.dumps(record,sort_keys=True).encode()).digest()

def _require(condition):
    if not condition:raise ValueError()

def exists(r):return os.path.lexists(r.HOME/DB)

def writable(r):
    cfg=getattr(r,'CFG',{})
    _require(not cfg.get('archived') and not cfg.get('demo'))
    if cfg:
        _require(not any(os.path.lexists(r.BASE/key) for key in ('maintenance','uninstalled')))
        if r.HOME!=r.BASE:r.extension('client_access').project_settings(r)

@contextlib.contextmanager
def database(r,*,staging=None,write=False):
    folder=staging or r.HOME/DB
    new=staging is not None
    if new or write:writable(r)
    if new:folder.mkdir(mode=0o700)
    _require(not r.host.linked(folder) and folder.resolve(strict=True)==folder)
    def private(info):
        if os.name!='nt':_require(info.st_uid==os.getuid() and not info.st_mode&0o077)
    private(folder.stat())
    path=folder/'store.sqlite'
    for suffix in ('','-journal','-wal','-shm'):
        item=path.with_name(path.name+suffix)
        if new:_require(not os.path.lexists(item))
        elif not suffix or os.path.lexists(item):private(r.host.regular_file(item))
    if new:
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
    try:
        with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=2 if new or write else .08)) as db:
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA temp_store=MEMORY')
            if new:db.execute('PRAGMA auto_vacuum=FULL')
            if write or new:
                db.execute('PRAGMA secure_delete=ON')
                db.execute('BEGIN IMMEDIATE')
                if not new:_budget(db,_config(db)['cap'])
            else:db.execute('BEGIN')
            with db:yield db
    except sqlite3.OperationalError as error:
        if getattr(error,'sqlite_errorcode',None)==getattr(sqlite3,'SQLITE_FULL',13) or 'disk is full' in str(error):raise Full() from None
        raise

def _config(db):
    row=db.execute('SELECT * FROM settings WHERE id=1').fetchone()
    _require(row and set(row.keys())=={'id','salt','pub','remind','cap','automatic','epoch','since','later','issue'}
             and isinstance(row['salt'],bytes) and len(row['salt'])==16 and isinstance(row['pub'],bytes)
             and len(row['pub'])==32 and row['remind'] in REMIND and row['automatic'] in (0,1)
             and type(row['cap'])==int and 1<=row['cap']<=128 and row['issue'] in ('','queue','full','unavailable','library')
             and type(row['since'])==type(row['later'])==int and row['since']>0 and row['later']>=0
             and isinstance(row['epoch'],str) and re.fullmatch('[a-f0-9]{32}',row['epoch']))
    return dict(row)

def _budget(db,cap):
    size=db.execute('PRAGMA page_size').fetchone()[0]
    pages=cap*MIB//size
    if db.execute('PRAGMA max_page_count='+str(pages)).fetchone()[0]>pages:raise Full()

def create(r,password,*,approved=False,automatic=False,limit=32,remind='daily'):
    _require(approved is True and not exists(r) and type(automatic)==bool and
             type(limit)==int and 1<=limit<=128 and remind in REMIND)
    salt,key=r.extension('vault_crypto').generate(password)
    # Publish the directory only once SQLite has committed every table.
    with tempfile.TemporaryDirectory(prefix='.vault-',dir=r.HOME) as temp:
        target=Path(temp)/DB
        with database(r,staging=target) as db:
            db.execute('CREATE TABLE settings(id INTEGER PRIMARY KEY,salt BLOB,pub BLOB,epoch TEXT,since INTEGER,'
                       'automatic INTEGER,cap INTEGER,remind TEXT,later INTEGER,issue TEXT)')
            db.execute('INSERT INTO settings VALUES (1,?,?,?,?,?,?,?,0,?)',
                       (salt,key,secrets.token_hex(16),int(time.time()*1000),automatic,limit,remind,''))
            db.execute('CREATE TABLE copies(uid TEXT PRIMARY KEY,agent TEXT,cohort TEXT,created INTEGER,'
                       'amount INTEGER,reviewed INTEGER,manual INTEGER,digest BLOB,body BLOB)')
            db.execute('CREATE INDEX pending ON copies(cohort,created) WHERE reviewed=0')
            db.execute('CREATE TABLE jobs(turn TEXT PRIMARY KEY,at INTEGER,tries INTEGER,guard TEXT,reply TEXT)')
            db.execute('CREATE INDEX clock ON jobs(at)')

        with r.host.locked(r.HOME/'vault-init.lock',timeout=3):
            _require(not exists(r))
            target.rename(r.HOME/DB)

def settings(r):
    if not exists(r):return {}
    with database(r) as db:return _config(db)

def _options(cfg):
    # UI preferences can change without revoking queued turns.
    return cfg['epoch'],cfg['remind'],cfg['cap']

def configure(r,*,automatic=None,remind=None,limit=None,approved=False,expected=None):
    with database(r,write=True) as db:
        cfg=_config(db)
        if expected is not None and expected!=_options(cfg):raise Changed()
        if automatic is not None and automatic!=cfg['automatic']:
            _require(type(automatic)==bool and (approved is True or not automatic))
            db.execute('DELETE FROM jobs')
            db.execute('UPDATE settings SET epoch=?,since=?,automatic=?,issue=?',
                       (secrets.token_hex(16),int(time.time()*1000),automatic,''))
        if remind is not None:
            _require(remind in REMIND)
            db.execute('UPDATE settings SET remind=?',(remind,))
        if limit is not None:
            _require(type(limit)==int and 1<=limit<=128)
            _budget(db,limit)
            db.execute('UPDATE settings SET cap=?',(limit,))
        # Acknowledge earlier failures on an explicit settings save. This
        # does not import past turns or suppress later failures.
        db.execute("UPDATE settings SET issue=''")

def status(r,*,options=False):
    if not exists(r):return dict(state='off',due=False)
    with database(r) as db:
        cfg=_config(db)
        waiting,oldest=db.execute("SELECT count(DISTINCT cohort),min(created) FROM copies WHERE reviewed=0 "
                                  "AND typeof(created)='integer' AND created BETWEEN 1 AND 32503679999").fetchone()
        now=int(time.time())
        deadline=None
        if cfg['remind']=='daily' and oldest is not None:deadline=max(cfg['later'],oldest+DAY)
        if cfg['remind']=='count' and waiting>=5:deadline=cfg['later']
        size=db.execute('PRAGMA page_count').fetchone()[0]*db.execute('PRAGMA page_size').fetchone()[0]
        return dict(state='auto' if cfg['automatic'] else 'manual',waiting=waiting,
                    due=deadline is not None and now>=deadline,nextDue=deadline,bytes=size,
                    total=db.execute('SELECT count(*) FROM copies').fetchone()[0],
                    queued=db.execute('SELECT count(*) FROM jobs').fetchone()[0],limit=cfg['cap'],
                    remind=cfg['remind'],issue=cfg['issue'],**({'revision':_options(cfg)} if options else {}))

def summary(r,*,options=False):
    try:return status(r,options=options)
    except (ValueError,OSError,TypeError,sqlite3.Error):return dict(state='error',due=False)

def snooze(r):
    with database(r,write=True) as db:db.execute('UPDATE settings SET later=?',(int(time.time())+DAY,))

def reviewed(r,preview):
    _require(isinstance(preview,Opened) and _signature(preview)==preview.original)
    with database(r,write=True) as db:
        if not db.execute('UPDATE copies SET reviewed=1 WHERE uid=? AND digest=?',
                          (preview['uid'],preview.revision)).rowcount:raise Changed()

def entries(r,offset=0,limit=100):
    def item(row):
        if (all(isinstance(row[k],str) and re.fullmatch('[a-f0-9]{32}',row[k]) for k in ('uid','cohort'))
                and row['agent'] in CLIENTS and type(row['created'])==int and 0<row['created']<32503680000
                and type(row['amount'])==int and 0<row['amount']<=r.extension('vault_crypto').LIMIT
                and row['manual'] in (0,1) and row['reviewed'] in (0,1)
                and isinstance(row['digest'],bytes) and len(row['digest'])==32):
            return dict(row)
        return dict(damaged=True)
    with database(r) as db:
        return [item(row) for row in db.execute('SELECT uid,agent,cohort,created,amount,reviewed,manual,digest FROM copies '
                                               'ORDER BY created DESC,rowid DESC LIMIT ? OFFSET ?',(limit,offset))]

def veto(r,text):
    return r.extension('prompt_policy').refusal(text,backup=True)=='record'

def _validate(r,record,*,saving=False):
    _require(isinstance(record,dict) and set(record)=={'uid','agent','created','rows','manual'})
    _require(isinstance(record['uid'],str) and re.fullmatch('[a-f0-9]{32}',record['uid'])
             and record['agent'] in CLIENTS and type(record['manual'])==bool
             and type(record['created'])==int and 0<record['created']<32503680000)
    api=r.extension('discussion')
    rows=record['rows']
    _require(isinstance(rows,(tuple,list)) and 0<len(rows)<=api.MAX_ROWS)
    count=0
    for row in rows:
        _require(isinstance(row,(tuple,list)) and len(row)==2)
        role,text=row
        _require(role in ('user','assistant') and api.visible(text))
        count+=len(text)
        _require(count<=api.TEXT_LIMIT and (not saving or role!='user' or not veto(r,text)))
    if not record['manual']:
        _require(len(rows)>=2 and rows[0][0]=='user' and all(x[0]=='assistant' for x in rows[1:]))
    return record

def _token(salt,*fields):
    return hashlib.sha256(salt+json.dumps(fields,separators=(',',':')).encode()).hexdigest()[:32]

def seal(r,epoch,agent,sid,turn,rows,*,manual=False,approved=False,job=None,reuse=False,selection=None):
    cfg=settings(r)
    _require(cfg and epoch==cfg['epoch'] and (approved is True if manual else cfg['automatic']))
    _require(isinstance(sid,str) and sid and isinstance(turn,str) and turn)
    uid=_token(cfg['salt'],agent,sid,turn,manual)
    cohort=_token(cfg['salt'],agent,sid)
    record=_validate(r,dict(uid=uid,agent=agent,created=int(time.time()),rows=rows,manual=manual),saving=True)
    blob=r.extension('vault_crypto').encrypt(cfg['salt'],cfg['pub'],record)
    with database(r,write=True) as db:
        current=_config(db)
        _require(current['epoch']==epoch and current['pub']==cfg['pub'])
        if job is not None:
            _require(db.execute('DELETE FROM jobs WHERE turn=? AND guard=?',(turn,job['guard'])).rowcount==1)
        indexed=agent=='codex' and (manual or selection is not None)
        if indexed:
            # A direct job, a reviewed excerpt and a parent binding can race.
            # Compare the exact public rows inside one transaction, never decrypt old copies.
            db.execute('CREATE TABLE IF NOT EXISTS selections(key TEXT PRIMARY KEY,uid TEXT)')
            key=_token(cfg['salt'],cohort,turn if manual else selection)
            previous=db.execute('SELECT uid FROM selections JOIN copies USING(uid) WHERE key=?',(key,)).fetchone()
            if previous:
                if manual and not reuse:raise Duplicate()
                return previous[0]
        created=db.execute('INSERT INTO copies VALUES (?,?,?,?,?,0,?,?,?) ON CONFLICT(uid) DO NOTHING',
                           (uid,agent,cohort,record['created'],len(blob),manual,hashlib.sha256(blob).digest(),blob))
        if not created.rowcount and manual and not reuse:raise Duplicate()
        if created.rowcount and indexed:
            db.execute('INSERT OR REPLACE INTO selections VALUES (?,?)',(key,uid))
    return uid

def _blob(r,uid):
    crypto=r.extension('vault_crypto')
    with database(r) as db:
        cfg=_config(db)
        row=db.execute('SELECT body,digest FROM copies WHERE uid=? AND length(body)=amount AND amount<=?',
                       (uid,crypto.LIMIT)).fetchone()
        _require(row and isinstance(row[0],bytes) and row[0].startswith(crypto.MAGIC+cfg['salt']+cfg['pub'])
                 and hashlib.sha256(row[0]).digest()==row[1])
        return row[0]

def restore(r,uid,password):
    blob=_blob(r,uid)
    record=_validate(r,r.extension('vault_crypto').decrypt(blob,password))
    _require(record['uid']==uid)
    return Opened(record,blob)

def mask(r,uid,preview,spans,*,approved=False):
    """Only remove selected characters, never add or synthesize conversation turns."""
    _require(approved is True and isinstance(preview,Opened) and _signature(preview)==preview.original
             and preview.get('uid')==uid and spans and len(spans)<=100)
    rows=[list(row) for row in preview['rows']]
    last=None
    for i,start,end in sorted(spans,reverse=True):
        _require(all(type(x)==int for x in (i,start,end)) and 0<=i<len(rows)
                 and (last is None or i!=last[0] or end<=last[1]))
        text=rows[i][1]
        _require(0<=start<end<=len(text))
        rows[i][1]=text[:start]+'[REDACTED]'+text[end:]
        last=(i,start)
    record=_validate(r,dict(preview,rows=rows))
    cfg=settings(r)
    blob=r.extension('vault_crypto').encrypt(cfg['salt'],cfg['pub'],record)
    with database(r,write=True) as db:
        current=_config(db)
        _require(current['pub']==cfg['pub'])
        old=db.execute('SELECT body FROM copies WHERE uid=?',(uid,)).fetchone()
        _require(old and hashlib.sha256(old[0]).digest()==preview.revision)
        db.execute('UPDATE copies SET body=?,amount=?,digest=?,reviewed=0 WHERE uid=?',
                   (blob,len(blob),hashlib.sha256(blob).digest(),uid))
    return Opened(record,blob)

def remove(r,uid,password,*,approved=False,expected=None):
    _require(approved is True)
    before=restore(r,uid,password).revision
    if expected is not None and before!=expected:raise Changed()
    with database(r,write=True) as db:
        _require(db.execute('DELETE FROM copies WHERE uid=? AND digest=?',(uid,before)).rowcount==1)
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='selections'").fetchone():
            db.execute('DELETE FROM selections WHERE uid=?',(uid,))

def export(r,uid,path,*,expected=None):
    data=_blob(r,uid)
    if expected is not None and hashlib.sha256(data).digest()!=expected:raise Changed()
    path=Path(path)
    _require(path.is_absolute() and path.suffix.lower()=='.thbackup')
    parent,managed=r.extension('report').export_parent(r,path.parent)
    _require(not managed and parent.is_dir())
    r.extension('file_guard').new_file(parent/path.name,data)

def recover(r,path,password):
    crypto=r.extension('vault_crypto')
    info=r.host.regular_file(path)
    _require(info.st_size<=crypto.LIMIT)
    data=r.host.read_stable(path,info,crypto.LIMIT)
    return _validate(r,crypto.decrypt(data,password))
