"""Opt-in local file protection, independent of Git, reports and sharing.

Only explicit regular files are eligible. The monitoring path has no API to
turn protection off, replace a baseline, or write to the original file.
"""
import contextlib,hashlib,json,os,re,secrets,stat,tempfile,time,unicodedata
from pathlib import Path

FOLDER='file-guard'
INDEX='items.json'
MAX_FILE=16*1024**2
MAX_TOTAL=64*1024**2
MAX_COUNT=16
MAX_EVENTS=128
KEY=re.compile('[0-9a-f]{32}')
SHA=re.compile('[0-9a-f]{64}')
STATES={'unchanged','deleted','modified','restored','unsafe','unavailable','damaged','replaced','permission'}
EVENTS=STATES|{'recovered','verified'}
UNKNOWN=dict(evidence='unknown',client='',model='',role='unknown',round='')

def require(test):
    if not test:raise ValueError('Protection state or file changed. Refresh and review.')

def digest(body):return hashlib.sha256(body).hexdigest()

def direct(path,*,directory=False):
    info=path.lstat()
    require(path.is_absolute() and path.resolve(strict=True)==path and not stat.S_ISLNK(info.st_mode)
            and not (getattr(info,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT))
    if directory:require(stat.S_ISDIR(info.st_mode))
    else:require(stat.S_ISREG(info.st_mode) and info.st_nlink==1)
    return info

def vault(home,create=False):
    folder=home/FOLDER
    if create:
        direct(home,directory=True)
        folder.mkdir(mode=0o700,exist_ok=True)
    info=direct(folder,directory=True)
    if os.name!='nt':require(info.st_uid==os.getuid() and not info.st_mode&0o077)
    return folder

def valid_stamp(value):
    return isinstance(value,list) and len(value)==5 and all(type(v)==int for v in value)

def valid_time(value):return type(value) in (float,int) and 0<value<32503680000

def validate(key,row):
    require(KEY.fullmatch(key) and isinstance(row,dict) and type(row['watching']) is bool and type(row['unread']) is int
            and 0<=row['unread']<2**63 and row['status'] in STATES and type(row['events']) is list and len(row['events'])<=MAX_EVENTS
            and type(row['size']) is int and 0<=row['size']<=MAX_FILE and SHA.fullmatch(row['digest'])
            and isinstance(row['name'],str) and row['name'].isprintable() and KEY.fullmatch(row['revision'])
            and SHA.fullmatch(row['last']) and type(row['mode']) is int and 0<=row['mode']<=0o7777
            and isinstance(row['parent'],list) and len(row['parent'])==2 and all(type(v)==int for v in row['parent'])
            and valid_time(row['created']) and (valid_stamp(row['stamp']) or row['stamp'] in ('deleted','unavailable','unsafe'))
            and (valid_stamp(row['copy_stamp']) or (row['copy_stamp'] is None and row.get('damaged') is True)))
    if 'prior' in row or 'prior_slot' in row:
        require(SHA.fullmatch(row['prior']) and row['prior_slot'] in (1,2) and type(row['prior_size']) is int
                and 0<=row['prior_size']<=MAX_FILE and valid_stamp(row['prior_stamp']))
    if row.get('purging'):require(not row['watching'])
    for e in row['events']:
        require(e['kind'] in EVENTS and valid_time(e['at']) and e['evidence'] in ('unknown','target','mixed')
                and e['role'] in ('main','subagent','unknown') and re.fullmatch('[a-f0-9]{10}|',e['round'])
                and all(isinstance(e[k],str) and len(e[k])<=64 and e[k].isprintable() for k in ('model','client')))

def read_index(home):
    folder=vault(home)
    path=folder/INDEX
    info=direct(path)
    require(info.st_size<=2*1024**2)
    try:
        with path.open('rb') as f:
            require(os.path.samestat(info,os.fstat(f.fileno())))
            data=json.loads(f.read(2*1024**2+1))
        require(data['format']==1 and type(data['items']) is dict and len(data['items'])<=MAX_COUNT)
        for key,row in data['items'].items():validate(key,row)
        return data['items']
    except (TypeError,KeyError,AttributeError,RecursionError,OverflowError) as exc:
        raise ValueError('Invalid protection index') from exc

def summary(home):
    """No path, file ID, client name or model is needed in a project list."""
    try:
        if not (home/FOLDER).exists() and not (home/FOLDER).is_symlink():return dict(watching=0,unread=0,issue=False)
        items=read_index(home)
        issue=any(i.get('damaged') or i.get('purging') for i in items.values())
        issue=issue or any((home/(key+'.issue')).exists() for key in ('guard-watch','guard-notify','guard-hook'))
        return dict(watching=sum(i['watching'] for i in items.values()),unread=sum(i['unread'] for i in items.values()),issue=issue)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,OverflowError):
        return dict(watching=0,unread=0,issue=True)

def ensure_cancellable(home):
    if not (home/FOLDER).exists() and not (home/FOLDER).is_symlink():return
    if any(row['watching'] for row in read_index(home).values()):
        raise ValueError('请先在「重点文件保护」逐个验证并取消盯防。 Review protected files in the desktop app first.')

def before_shutdown(r):
    ensure_cancellable(r.HOME)
    projects=r.extension('projects')
    for name in projects.entries(r):ensure_cancellable(projects.directory(r,name))

@contextlib.contextmanager
def guard_lock(r,*,init=False):
    path=r.HOME/'guard.lock'
    direct(r.HOME,directory=True)
    if path.exists() or r.host.linked(path):direct(path)
    with r.host.locked(path,timeout=3):
        if init and not (r.HOME/FOLDER).exists():
            folder=vault(r.HOME,True)
            try:persist(r,{})
            except BaseException:
                with contextlib.suppress(OSError):folder.rmdir()
                raise
        yield read_index(r.HOME)

def sync_directory(folder):
    if os.name=='nt':return
    fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def atomic(path,body):
    """Stage in the destination directory. Never open an existing file for writing."""
    direct(path.parent,directory=True)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.protect-')
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(body);f.flush();os.fsync(f.fileno())
        if path.exists() or path.is_symlink():direct(path)
        os.replace(name,path)
        sync_directory(path.parent)
    finally:
        with contextlib.suppress(FileNotFoundError):os.unlink(name)

def persist(r,items):
    folder=vault(r.HOME)
    data=json.dumps(dict(format=1,items=items),ensure_ascii=False,separators=(',',':')).encode()
    require(len(data)<=2*1024**2)
    atomic(folder/INDEX,data)

def scope_name(r,name):
    """Enrollment may include a document inside an already selected source folder.
    Never add that document to the regular source inventory or Git selection.
    """
    require(isinstance(name,str) and name.isprintable() and len(name.encode())<=2048 and '\\' not in name and ':' not in name)
    rel=Path(name)
    require(not rel.anchor and rel.parts and rel.as_posix()==name and all(r.scope.eligible(r,p) for p in rel.parts))
    require(not r.CFG.get('excluded_files') or not r.scope.excluded(r.CFG,rel))
    first=rel.parts[0]
    if len(rel.parts)==1:
        require((first in r.SCOPE and r.CFG.get('scope_types',{}).get(first,'file')=='file')
                or (r.CFG.get('include_top') and r.allowed(name)))
    else:
        require(first in r.SCOPE and r.CFG.get('scope_types',{}).get(first,'directory')=='directory')
    return r.ROOT/rel

def normalized(value):return unicodedata.normalize('NFC',value).casefold()

def inside(path,root):
    # Case-insensitive volumes and canonical Unicode aliases must not turn
    # "Save as" into an implicit import into any watched project.
    return Path(normalized(path.as_posix())).is_relative_to(Path(normalized(root.as_posix())))

def root_info(r):
    info=direct(r.ROOT,directory=True)
    require(r.CFG.get('identity',[info.st_dev,info.st_ino])==[info.st_dev,info.st_ino])
    require(not inside(r.ROOT,r.BASE) and not inside(r.BASE,r.ROOT))
    return info

def file_info(r,path):
    info=r.host.regular_file(path)
    require(info.st_size<=MAX_FILE)
    return info

def read_file(r,path,info=None):
    if info is None:info=file_info(r,path)
    stamp=r.stamp(info)
    with r.host.open_source(path,expected=info) as stream:
        require(r.stamp(os.fstat(stream.fileno()))==stamp)
        body=stream.read(MAX_FILE+1)
        require(len(body)==stamp[0] and len(body)<=MAX_FILE and r.stamp(os.fstat(stream.fileno()))==stamp)
    require(r.stamp(file_info(r,path))==stamp)
    return body

def copy_path(r,key,slot=0):
    require(KEY.fullmatch(key) and slot in (0,1,2))
    return vault(r.HOME)/(key+('.bin','.previous','.alternate')[slot])

def checked_copy(r,key,row,previous=False):
    body=read_file(r,copy_path(r,key,row['prior_slot'] if previous else 0))
    require(digest(body)==row.get('prior' if previous else 'digest'))
    return body

def location(r,row):
    path=scope_name(r,row['name'])
    root_info(r)
    # The parent must still be the original directory. A renamed folder or
    # replaced junction is not the same target, even when the file is missing.
    parent=direct(path.parent,directory=True)
    require(row['parent']==[parent.st_dev,parent.st_ino])
    return path

def source_stamp(r,row):
    try:
        path=location(r,row)
        try:return r.stamp(file_info(r,path))
        except FileNotFoundError:return 'deleted'
    except (OSError,RuntimeError):return 'unavailable'
    except ValueError:return 'unsafe'

def mutate(row):
    row['revision']=secrets.token_hex(16)

def event(row,kind,evidence=None,*,notify=True):
    if kind not in ('damaged','verified'):row.update(status='restored' if kind=='recovered' else kind)
    row['events'].insert(0,dict(at=time.time(),kind=kind,**(evidence or UNKNOWN)))
    del row['events'][MAX_EVENTS:]
    if notify:row['unread']+=1
    mutate(row)

def merge_receipt(row,hint):
    """A late explicit target may explain a just-observed modification.
    Two different receipts for the same observation revoke the single label.
    """
    if not hint or not row['events']:return False
    last=row['events'][0]
    if (last['kind'] not in ('modified','replaced','deleted','restored','permission')
            or last['evidence']=='mixed' or not 0<=time.time()-last['at']<5):return False
    if last['evidence']=='unknown':last.update(hint)
    elif all(last.get(k)==v for k,v in hint.items()):return False
    else:last.update(UNKNOWN|dict(evidence='mixed'))
    mutate(row)
    return True

def observe(r,key,row,hint=None):
    """Stat first. Hash a watched file only after its own metadata changed."""
    if not row['watching']:return False
    old=row['stamp']
    stamp=source_stamp(r,row)
    cached=backup_stamp(r,key)
    changed=row['copy_stamp']!=cached
    if changed:
        row['copy_stamp']=cached
        try:
            require(cached is not None)
            checked_copy(r,key,row)
            if row.pop('damaged',False):event(row,'verified',notify=False)
        except (OSError,ValueError,RuntimeError):
            if not row.get('damaged'):event(row,'damaged')
            row['damaged']=True
        mutate(row)
    if old==stamp:return merge_receipt(row,hint) or changed
    if isinstance(stamp,str):
        kind=stamp
        row['stamp']=stamp
    else:
        try:
            path=location(r,row)
            info=file_info(r,path)
            require(r.stamp(info)==stamp)
            current=digest(read_file(r,path,info))
        except (OSError,ValueError,RuntimeError):
            if row['status']=='unavailable':return False
            row['stamp']='unavailable'
            event(row,'unavailable')
            return True
        prior=row.get('last')
        row.update(stamp=stamp,last=current)
        if not isinstance(old,list) or old[4]!=stamp[4]:kind='replaced'
        elif current!=prior:kind='restored' if current==row['digest'] else 'modified'
        elif old[3]!=stamp[3]:kind='permission'
        else:
            mutate(row)
            return True
    event(row,kind,hint if kind not in ('unsafe','unavailable') else None)
    return True

def signature(r,items):
    """The observer only polls explicit watched paths. No directory inventory."""
    return tuple((key,source_stamp(r,row),backup_stamp(r,key)) for key,row in items.items() if row['watching'])

def backup_stamp(r,key):
    try:return r.stamp(file_info(r,copy_path(r,key)))
    except (ValueError,OSError,RuntimeError):return None

class Observer:
    """Use the existing watcher clock and fixed index. No timer thread or extra Git pass."""
    def __init__(self,r):
        self.r=r
        self.marker=None
        self.items={}
        self.stamps=()
        self.due=0
        self.last_notice=-30
    def check(self):
        r=self.r
        path=r.HOME/FOLDER/INDEX
        try:mark=r.stamp(path.lstat())
        except FileNotFoundError:
            if self.marker is not None or (r.HOME/FOLDER).exists():raise ValueError('Missing file protection state')
            return False
        if self.marker==mark and self.stamps==signature(r,self.items):return False
        with guard_lock(r) as items:
            dirty=False
            for key,row in items.items():
                if observe(r,key,row):dirty=True
            if dirty:persist(r,items)
            self.items=items
            self.marker=r.stamp(path.lstat())
            # Cache only what was actually checked, never a later replacement.
            self.stamps=tuple((key,row['stamp'],row['copy_stamp']) for key,row in items.items() if row['watching'])
            return dirty
    def tick(self,now):
        if now<self.due:return
        self.due=now+3
        r=self.r
        try:
            self.check()
            if not self.stamps:self.due=now+10
            if (r.HOME/'guard-watch.issue').exists():r.notice('guard-watch')
        except (OSError,RuntimeError,ValueError):
            if not (r.HOME/'guard-watch.issue').exists():r.notice('guard-watch',ValueError())
            return
        # The foreground manager and menu also show persistent unread counts.
        # Desktop banners are best effort, generic and coalesced across bursts.
        if any(row['unread'] for row in self.items.values()) and now-self.last_notice>=30:
            stamp=r.HOME/FOLDER/'notified'
            try:
                newest=max((row['events'][0]['at'] for row in self.items.values() if row['events'] and row['unread']),default=0)
                if not stamp.exists() or direct(stamp).st_mtime<newest:
                    self.last_notice=now
                    notify(r)
                    atomic(stamp,b'')
                    if (r.HOME/'guard-notify.issue').exists():r.notice('guard-notify')
            except Exception:
                if not (r.HOME/'guard-notify.issue').exists():r.notice('guard-notify',ValueError())
        elif (r.HOME/'guard-notify.issue').exists() and not any(row['unread'] for row in self.items.values()):
            r.notice('guard-notify')

def notify(r):
    """Only fixed application text crosses into desktop notification APIs."""
    import subprocess
    title='TrailHistory'
    language=r.extension('languages')
    code=language.read(language.preference())
    text={'en':'A protected file changed. Review Protected files in project settings.',
          'zh-Hant':'重點檔案發生變動，請在專案設定中檢查。'}.get(code,'重点文件发生变动，请在项目设置中查看。')
    if r.host.MAC:
        command=['/usr/bin/osascript','-e','on run argv','-e','display notification (item 1 of argv) with title "TrailHistory" sound name "Glass"','-e','end run',text]
    elif r.host.WINDOWS:
        helper=Path(os.environ.get('SYSTEMROOT',''))/'System32/WindowsPowerShell/v1.0/powershell.exe'
        if not helper.is_absolute() or not helper.is_file():raise OSError('Notification service unavailable')
        # No paths or project data in the notification or its process command.
        script="""Add-Type -AssemblyName System.Windows.Forms
$n=New-Object System.Windows.Forms.NotifyIcon
$n.Icon=[System.Drawing.SystemIcons]::Warning
$n.Visible=$true
$n.ShowBalloonTip(6000,'TrailHistory','"""+text+"""',[System.Windows.Forms.ToolTipIcon]::Warning)
Start-Sleep -Seconds 6
$n.Dispose()"""
        command=[helper,'-NoProfile','-NonInteractive','-Command',script]
    else:
        helper=next((p for p in ('/usr/bin/notify-send','/run/current-system/sw/bin/notify-send') if Path(p).is_file()),None)
        if not helper:raise OSError('Desktop notification command unavailable')
        command=[helper,'-u','critical',title,text]
    options=dict(cwd=r.HOME,env=r.host.environment(),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    # Do not wait for the Windows notification's lifetime on the capture path.
    if r.host.WINDOWS:subprocess.Popen(command,**options,creationflags=subprocess.CREATE_NO_WINDOW)
    else:subprocess.run(command,**options,timeout=1,check=True)

def receipt(r,kind,data,*,outer=False):
    """Match only exact, explicit edit targets. No shell or transcript inspection."""
    catalog=r.extension('adapters')
    if (not (r.HOME/FOLDER/INDEX).is_file() or not r.scope.active(r) or kind=='external'
            or not catalog.enabled(kind,r.CFG) or catalog.tool_failed(data)):return
    targets={p.relative_to(r.ROOT).as_posix() for p in r.extension('associations').edit_targets(data)
             if p.is_relative_to(r.ROOT)}
    sid=data.get('session_id')
    if not targets or not isinstance(sid,str) or not re.fullmatch('[a-zA-Z0-9_-]{1,100}',sid):return
    with guard_lock(r) as items:
        hits=[(k,row) for k,row in items.items() if row['watching'] and row['name'] in targets]
        if not hits:return
        # A receipt from an ancestor folder is an explicit file target only.
        # It does not enroll the other conversation or read its session header.
        task='' if outer else r.turn_key(kind,sid,data.get('turn_id',''))
        if not outer and kind in ('antigravity','gemini') and re.fullmatch('[0-9a-f]{10}',str(data.get('_round'))):
            task=data['_round']
        link=r.relationship(task) if task else {}
        if link and (link.get('agent')!=kind or link.get('session')!=sid):return
        kind_role=r.extension('lineage').role(link)
        role={'child':'subagent','main':'main'}.get(kind_role,'unknown')
        if data.get('session_origin')=='subagent' or data.get('agent_id'):role='subagent'
        model=catalog.model(data.get('_model')) or catalog.model(link.get('reported_model'))
        hint=dict(evidence='target',client=catalog.names().get(kind,''),model=model,role=role,round=task)
        dirty=False
        for key,row in hits:
            if observe(r,key,row,hint):dirty=True
        if dirty:persist(r,items)

def check_tool(r,kind,event,*,outer=False):
    """A failed guard never suppresses normal recording or reveals hook arguments."""
    try:
        receipt(r,kind,event,outer=outer)
        if (r.HOME/'guard-hook.issue').exists():r.notice('guard-hook')
    except Exception:r.notice('guard-hook',ValueError())

def bind(r):
    """Revalidate user-selected scope and storage independently of the Git HEAD."""
    path,_,cfg=r.extension('client_access').project_settings(r)
    require(all(cfg.get(k)==r.CFG.get(k) for k in ('scope','scope_types','include_top','excluded_files','extra')))
    require(r.HOME.is_relative_to(r.BASE) and not any((r.BASE/n).exists() for n in ('uninstalled','maintenance')))
    return [(v.st_dev,v.st_ino) for v in (direct(path),direct(r.HOME,directory=True),direct(r.BASE,directory=True))]

def public(r,key,row):
    item={k:row[k] for k in ('name','revision','size','created','status','watching','unread','events')}
    def available(slot,stamp):
        try:return stamp==r.stamp(file_info(r,copy_path(r,key,slot)))
        except (ValueError,OSError,RuntimeError):return False
    if row.get('damaged') or row.get('purging') or not available(0,row['copy_stamp']):item['status']='damaged'
    previous=bool(row.get('prior')) and available(row['prior_slot'],row['prior_stamp'])
    return dict(id=key,previous=previous,previous_error=bool(row.get('prior')) and not previous,**item)

def fresh(items,key,revision):
    row=items.get(key)
    require(row and row['revision']==revision)
    return row

def new_file(path,body):
    direct(path.parent,directory=True)
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_BINARY',0),0o600)
    original=os.fstat(fd)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(body);f.flush();os.fsync(f.fileno())
        require(os.path.samestat(original,direct(path)))
        sync_directory(path.parent)
    except BaseException:
        with contextlib.suppress(OSError):
            if os.path.samestat(original,path.lstat()):path.unlink()
        raise

class Manager:
    """Called only from the native manager's per-file dialogs. No CLI mutation."""
    def __init__(self,r,language):
        self.r=r
        self.language=language
        self.observer=Observer(r)

    @contextlib.contextmanager
    def session(self,*,init=False):
        r=self.r
        with contextlib.ExitStack() as stack:
            # Same order as installation/project controls. Never hold a lock
            # while waiting for a person or an authentication service.
            for name in ('setup.lock','projects.lock'):
                path=r.BASE/name
                if path.exists() or r.host.linked(path):direct(path)
                stack.enter_context(r.host.locked(path,timeout=2))
            binding=bind(r)
            items=stack.enter_context(guard_lock(r,init=init))
            yield items,binding

    def revision(self):
        """Single index stat for an open panel. Never reopen watched content on a timer."""
        try:return self.r.stamp((self.r.HOME/FOLDER/INDEX).lstat())
        except FileNotFoundError:return None
        except OSError:return 'unavailable'

    def load(self):
        r=self.r
        bind(r)
        beat=r.read(r.HOME/'heartbeat.json',{})
        active=0<=time.time()-beat.get('time',0)<16 and not (r.HOME/'paused').exists()
        if not (r.HOME/FOLDER).exists() and not r.host.linked(r.HOME/FOLDER):return dict(active=active,items=[])
        self.observer.check()
        return dict(active=active,revision=self.observer.marker,items=[public(r,k,row) for k,row in self.observer.items.items()])

    def protect(self,path,window):
        # A working owner check at enrollment avoids enabling a feature the
        # owner cannot later turn off on this system. Never reuse an approval.
        r=self.r
        require(window is not None)
        root_info(r)
        require(path.is_absolute() and path.is_relative_to(r.ROOT))
        name=path.relative_to(r.ROOT).as_posix()
        require(scope_name(r,name)==path and not (r.HOME/'paused').exists())
        info=file_info(r,path)
        identity=bind(r)
        start=time.monotonic()
        if r.extension('owner_check').verify('guard-add',window=window,language=self.language) is not True:
            raise ValueError('Cancelled')
        with self.session(init=True) as (items,after):
            require(after==identity and time.monotonic()-start<60 and not (r.HOME/'paused').exists())
            root_info(r)
            require(r.stamp(info)==r.stamp(file_info(r,path)))
            for key,row in items.items():
                if normalized(name)!=normalized(row['name']):continue
                require(row['name']==name and location(r,row)==path and not row.get('purging'))
                checked_copy(r,key,row)
                if not row['watching']:
                    row['watching']=True
                    observe(r,key,row)
                    mutate(row)
                    persist(r,items)
                return key
            require(len(items)<MAX_COUNT and info.st_size+sum(i['size'] for i in items.values())<=MAX_TOTAL)
            parent=direct(path.parent,directory=True)
            data=read_file(r,path,info)
            key=secrets.token_hex(16)
            baseline=copy_path(r,key)
            sha=digest(data)
            new_file(baseline,data)
            try:
                row=dict(name=name,size=len(data),created=time.time(),digest=sha,last=sha,stamp=r.stamp(info),
                    mode=stat.S_IMODE(info.st_mode),parent=[parent.st_dev,parent.st_ino],status='unchanged',
                    revision=secrets.token_hex(16),watching=True,events=[],unread=0,copy_stamp=r.stamp(file_info(r,baseline)))
                checked_copy(r,key,row)
                require(source_stamp(r,row)==row['stamp'])
                items[key]=row
                persist(r,items)
            except BaseException:
                # An fsync failure may follow a completed rename. Never delete
                # an already indexed baseline or roll back the user's file.
                if key not in read_index(r.HOME):baseline.unlink(missing_ok=True)
                raise
            return key

    def save_copy(self,key,revision,dest,*,previous=False):
        r=self.r
        require(dest.is_absolute() and dest.resolve()==dest and dest.name.isprintable()
                and ':' not in dest.name and not inside(dest,r.BASE))
        with self.session() as (items,_):
            row=fresh(items,key,revision)
            roots=[r.ROOT]
            if (r.BASE/'projects.json').exists():
                with r.host.open_source(r.BASE/'projects.json') as source:
                    roots.extend(Path(cfg['root']) for cfg in json.load(source).values())
            if r.HOME!=r.BASE:
                with r.host.open_source(r.BASE/'settings.json') as source:roots.append(Path(json.load(source)['root']))
            require(not any(inside(dest,root) for root in roots))
            data=checked_copy(r,key,row,previous)
            new_file(dest,data)

    def save_previous(self,key,revision,dest):
        self.save_copy(key,revision,dest,previous=True)

    def acknowledge(self,key,revision):
        with self.session() as (items,_):
            row=fresh(items,key,revision)
            if not row['unread']:return
            row['unread']=0
            mutate(row)
            persist(self.r,items)

    def remove(self,key,revision,window):
        self.confirmed('guard-stop',key,revision,window)

    def purge(self,key,revision,window):
        self.confirmed('guard-purge',key,revision,window)

    def restore(self,key,revision,window):
        self.confirmed('guard-restore',key,revision,window)

    def confirmed(self,op,key,revision,window):
        r=self.r
        require(window is not None and op in ('guard-stop','guard-purge','guard-restore'))
        with self.session() as (items,identity):
            row=fresh(items,key,revision)
            require(not row.get('purging') or op=='guard-purge')
            require(op=='guard-restore' or row['watching']==(op=='guard-stop'))
            if op=='guard-restore':
                baseline=checked_copy(r,key,row)
                current=source_stamp(r,row)
                require((isinstance(current,list) or current=='deleted') and (not row['watching'] or current==row['stamp']))
            # Bind an approval to this data and storage, even if IDs are copied.
            token=(digest(json.dumps(row,sort_keys=True).encode()),direct(vault(r.HOME),directory=True).st_ino)
        start=time.monotonic()
        if r.extension('owner_check').verify(op,window=window,language=self.language) is not True:
            raise ValueError('Cancelled')
        with self.session() as (items,after):
            row=fresh(items,key,revision)
            require(after==identity and time.monotonic()-start<60 and
                    token==(digest(json.dumps(row,sort_keys=True).encode()),direct(vault(r.HOME),directory=True).st_ino))
            if op=='guard-stop':
                # Record a concurrent last write, do not quietly discard it.
                if observe(r,key,row):
                    persist(r,items)
                    raise ValueError('Changed during confirmation')
                row['watching']=False
                mutate(row)
            elif op=='guard-purge':
                files=[copy_path(r,key,n) for n in (0,1,2)]
                for path in files:
                    if path.exists() or r.host.linked(path):direct(path)
                row['purging']=True
                mutate(row)
                persist(r,items)
                for path in files:path.unlink(missing_ok=True)
                sync_directory(vault(r.HOME))
                del items[key]
            else:
                require(checked_copy(r,key,row)==baseline and current==source_stamp(r,row))
                old=None
                previous=row.get('prior_slot')
                prior_state=row.copy()
                if current!='deleted':
                    old=read_file(r,location(r,row))
                    require(current==source_stamp(r,row))
                    if old==baseline:return
                    # Switch the index only after a complete, durable save.
                    # Never overwrite the last indexed version on disk-full.
                    require(len(old)+sum(i.get('prior_size',0) for k,i in items.items() if k!=key)<=MAX_TOTAL)
                    slot=2 if previous==1 else 1
                    atomic(copy_path(r,key,slot),old)
                    row.update(prior=digest(old),prior_slot=slot,prior_size=len(old))
                    row['prior_stamp']=r.stamp(file_info(r,copy_path(r,key,slot)))
                    checked_copy(r,key,row,True)
                    mutate(row)
                    persist(r,items)
                path=location(r,row)
                mode=row['mode'] if old is None else current[3]
                def matches():return location(r,row)==path and current==source_stamp(r,row)
                try:
                    r.extension('file_restore').install(path,baseline,mode,old,matches)
                except (ValueError,OSError):
                    # If exchange was rejected before touching this file, the new
                    # safety copy is redundant. Keep the last successful one.
                    # In an ambiguous failure prefer the just-saved original.
                    if old is not None and matches() and read_file(r,path)==old:
                        items[key]=prior_state
                        persist(r,items)
                        copy_path(r,key,slot).unlink(missing_ok=True)
                    raise
                info=file_info(r,location(r,row))
                require(digest(read_file(r,location(r,row),info))==row['digest'])
                row.update(stamp=r.stamp(info),last=row['digest'])
                event(row,'recovered',notify=False)
                if previous and previous!=row['prior_slot']:
                    copy_path(r,key,previous).unlink(missing_ok=True)
            persist(r,items)
