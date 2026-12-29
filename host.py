"""Platform primitives shared by the installer and the installed recorder."""
import contextlib,errno,os,shutil,stat,sys,time
from pathlib import Path

WINDOWS=os.name=='nt'
MAC=sys.platform=='darwin'

def find_tool(name):
    if Path(name).is_absolute():
        if Path(name).is_file() and os.access(name,os.X_OK):return str(name)
        raise RuntimeError('Tool not executable: '+name)
    if Path(name).name!=name:raise ValueError('Provide an absolute executable path')
    if WINDOWS and not name.lower().endswith('.exe'):name+='.exe'
    # Windows which() may search the current (project) directory first.
    for folder in os.get_exec_path():
        if Path(folder).is_absolute():
            path=Path(folder)/name
            if path.is_file() and os.access(path,os.X_OK):return str(path)
    raise RuntimeError('Missing dependency on PATH: '+name)

def git_exe():
    return '/usr/bin/git' if MAC else find_tool('git')

def environment():
    keys={'HOME','USER','LOGNAME','TMPDIR','LANG','PATH','LC_ALL','SSH_AUTH_SOCK','__CF_USER_TEXT_ENCODING'}
    if sys.platform=='linux':keys.update(('DBUS_SESSION_BUS_ADDRESS','XDG_RUNTIME_DIR'))
    if WINDOWS:keys.update(('SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','PATHEXT','COMSPEC'))
    return {k:v for k,v in os.environ.items() if k in keys}

def linked_info(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)

def linked(path):
    try:return linked_info(path.lstat())
    except FileNotFoundError:return False

def status_io(path,operation,*args,**kwargs):
    """A Windows open can briefly overlap a watcher rename. Never retry a whole capture."""
    if WINDOWS and path.name in ('last.json','heartbeat.json'):
        # The CRT can report both sharing violations and a persistent ACL
        # denial as EACCES. The last attempt must propagate the real error.
        for delay in (.01,.02,.04):
            try:return operation(*args,**kwargs)
            except PermissionError as exc:
                if exc.errno!=errno.EACCES:raise
                time.sleep(delay)
    return operation(*args,**kwargs)

def remove_tree(folder):
    """Remove owned scratch data. Git for Windows leaves objects read-only."""
    def retry(function,path,info):
        error=info[1]
        if function is not os.unlink or not isinstance(error,PermissionError):raise error
        target=Path(path)
        if not target.is_relative_to(folder) or linked(target) or target.resolve()!=target:raise error
        meta=target.lstat()
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or meta.st_mode&stat.S_IWRITE:raise error
        # Windows os.chmod changes the attribute without opening the read-only
        # object in following mode. Keep the regular-file and link checks above.
        os.chmod(target,stat.S_IWRITE|stat.S_IREAD)
        function(path)
    if linked(folder):raise ValueError('Refusing linked directory')
    shutil.rmtree(folder,onerror=retry if WINDOWS else None)

def scope_ok(root,item):
    return bool(item and not item.startswith('.') and not any(c in item for c in '/\\:')
                and (root/item).exists() and not linked(root/item))

def regular_file(path):
    """One rule for sources, client indexes, session files and database journals."""
    info=path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or linked_info(info) or
            not path.is_absolute() or path.resolve(strict=True)!=path):
        raise ValueError('Expected an unlinked regular file')
    return info

def open_source(path,*,expected=None):
    info=expected or regular_file(path)
    flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)
    stream=os.fdopen(os.open(path,flags),'rb')
    try:
        current=os.fstat(stream.fileno())
        if current.st_nlink!=1 or not os.path.samestat(current,info):raise ValueError('File changed while opening')
        return stream
    except BaseException:
        stream.close()
        raise

def read_stable(path,info,limit):
    """Compare like-for-like metadata without reopening or rereading a file."""
    def version(s):return (s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_mode,s.st_nlink)
    with open_source(path,expected=info) as stream:
        before=os.fstat(stream.fileno())
        # Windows path and descriptor stats can report different ctime and
        # executable bits. Compare all fields within each view, not across them.
        if (not os.path.samestat(before,info) or before.st_nlink!=1 or
                version(before)[:2]!=version(info)[:2] or
                (not WINDOWS and version(before)!=version(info))):
            raise ValueError('File changed before read')
        body=stream.read(limit+1)
        after=os.fstat(stream.fileno())
        if (len(body)>limit or len(body)!=info.st_size or
                not os.path.samestat(before,after) or version(before)!=version(after)):
            raise ValueError('File changed during read')
    return body

if WINDOWS:
    import ctypes,msvcrt
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    for fn in (kernel.LockFile,kernel.UnlockFile):
        fn.argtypes=[wintypes.HANDLE]+[wintypes.DWORD]*4
        fn.restype=wintypes.BOOL
else:import fcntl

def windows_lock(handle,release=False):
    # Keep the old CRT lock's byte range. Some runtimes lose the actual error in errno.
    op=kernel.UnlockFile if release else kernel.LockFile
    if op(msvcrt.get_osfhandle(handle.fileno()),0,0,1,0):return True
    code=ctypes.get_last_error()
    if not release and code==33:return False  # ERROR_LOCK_VIOLATION
    raise ctypes.WinError(code)

@contextlib.contextmanager
def locked(path,timeout=None):
    with path.open('a+b') as handle:
        deadline=None if timeout is None else time.monotonic()+timeout
        while True:
            if WINDOWS:
                if windows_lock(handle):break
            else:
                try:
                    fcntl.flock(handle,fcntl.LOCK_EX|(fcntl.LOCK_NB if deadline is not None else 0))
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EAGAIN,errno.EACCES,errno.EDEADLK):raise
            if deadline is not None and time.monotonic()>=deadline:
                raise TimeoutError('Busy: '+path.name)
            time.sleep(.05)
        try:yield
        finally:
            if WINDOWS:windows_lock(handle,release=True)

def cli_stdio():
    if WINDOWS:
        for stream in (sys.stdin,sys.stdout,sys.stderr):
            if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8')

def running(folder):
    try:
        with locked(folder/'watch.lock',timeout=0):return False
    except TimeoutError:return True

def stop_watcher(folder,*,for_upgrade=False,before_stop=None):
    """Only a temporary stop may restart recording on an upgrade retry."""
    with locked(folder/'control.lock',timeout=20):
        stop=folder/'stop.request'
        active=running(folder)
        # Older workers check only for existence. Keep the reason until the
        # worker drains, even if this controller times out or exits early.
        intent=b'upgrade\n'
        try:
            with open_source(stop) as f:resume=for_upgrade and f.read(len(intent)+1)==intent
        except FileNotFoundError:
            resume=for_upgrade and active
        if before_stop:before_stop(resume)
        if active:
            if not for_upgrade:stop.unlink(missing_ok=True)
            if not stop.exists():
                with stop.open('xb') as f:
                    if resume:f.write(intent)
            # An in-flight capture, report or private sync can exceed 20s.
            with locked(folder/'watch.lock',timeout=240):pass
        stop.unlink(missing_ok=True)
        return resume if for_upgrade else active

def background(r,action):
    """Manual installs use a detached watcher for this login, never signal a PID from disk."""
    import subprocess
    if not r.CFG.get('manual'):raise ValueError('Use the system service for this installation')
    if action=='stop':
        stop_watcher(r.HOME)
        print('Watcher stopped')
        return
    with locked(r.HOME/'control.lock',timeout=20):
        stop=r.HOME/'stop.request'
        if stop.exists():
            # A timed-out stop can still be draining. It is not a live start.
            with locked(r.HOME/'watch.lock',timeout=20):pass
        elif running(r.HOME):
            print('Watcher already running')
            return
        stop.unlink(missing_ok=True)
        options={'creationflags':subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {'start_new_session':True}
        since=time.time()
        with (r.HOME/'watch.log').open('ab') as log:
            proc=subprocess.Popen([r.CFG['python'],'-IB',str(r.BASE/'recorder.py'),'watch'],
                cwd=r.HOME,stdin=subprocess.DEVNULL,stdout=log,stderr=log,**options)
        # Readiness includes the first inventory. On slow disks it may outlast
        # process initialization. Never accept an old heartbeat after PID reuse.
        try:
            until=time.monotonic()+120
            while time.monotonic()<until and proc.poll() is None:
                path=r.HOME/'heartbeat.json'
                if linked(path):raise ValueError('Unexpected heartbeat link')
                try:beat=r.read(path,{})
                except (ValueError,RecursionError):beat={}
                if (isinstance(beat,dict) and beat.get('pid')==proc.pid
                        and type(beat.get('time')) in (int,float) and since<=beat['time']<32503680000):
                    if beat.get('build')!=r.build_id():break
                    print('Watcher running',proc.pid)
                    return
                time.sleep(.2)
            raise RuntimeError('Watcher startup failed. Check watch.log')
        except BaseException:
            if proc.poll() is None:
                # Let the supervisor drain its workers and release watch.log.
                try:
                    stop.touch()
                    proc.wait(timeout=15)
                except (OSError,subprocess.TimeoutExpired):
                    proc.kill()
                    proc.wait(timeout=5)
                stop.unlink(missing_ok=True)
            raise
