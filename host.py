"""Platform primitives shared by the installer and the installed recorder."""
import contextlib,errno,os,stat,sys,time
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
    if WINDOWS:keys.update(('SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','PATHEXT','COMSPEC'))
    return {k:v for k,v in os.environ.items() if k in keys}

def linked(path):
    try:info=path.lstat()
    except FileNotFoundError:return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)

def scope_ok(root,item):
    return bool(item and not item.startswith('.') and not any(c in item for c in '/\\:')
                and (root/item).exists() and not linked(root/item))

def open_source(path):
    # Do not follow junctions or symlinks. The caller also checks the opened
    # file identity against the pre-scan, and rechecks the tree after copying.
    if linked(path) or path.resolve(strict=True)!=path:raise RuntimeError('link detected')
    flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)
    return os.fdopen(os.open(path,flags),'rb')

@contextlib.contextmanager
def locked(path,timeout=None):
    with path.open('a+b') as handle:
        if WINDOWS:import msvcrt
        else:import fcntl
        deadline=None if timeout is None else time.monotonic()+timeout
        while True:
            try:
                if WINDOWS:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    fcntl.flock(handle,fcntl.LOCK_EX|(fcntl.LOCK_NB if deadline is not None else 0))
                break
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN,errno.EACCES,errno.EDEADLK):raise
                if deadline is not None and time.monotonic()>=deadline:
                    raise TimeoutError('Busy: '+path.name) from exc
                time.sleep(.05)
        yield
        # Closing releases both the Windows byte range and the POSIX flock.

def cli_stdio():
    if WINDOWS:
        for stream in (sys.stdin,sys.stdout,sys.stderr):
            if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8')
