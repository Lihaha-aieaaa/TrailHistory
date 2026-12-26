"""Best-effort launcher hint for a Codex CLI hook. No session attribution."""
import os,subprocess,sys,time

def _windows(pid):
    """One read-only handle for ProcessBasicInformation and the Win32 executable path."""
    import ctypes as c
    from ctypes import wintypes as w
    class Basic(c.Structure):
        _fields_=[('status',w.LONG),('peb',w.LPVOID),('mask',c.c_size_t),('priority',w.LONG),
                  ('pid',c.c_size_t),('parent',c.c_size_t)]
    kernel=c.WinDLL('kernel32')
    query=c.WinDLL('ntdll').NtQueryInformationProcess
    query.argtypes=[w.HANDLE,c.c_int,w.LPVOID,w.ULONG,w.PULONG]
    query.restype=w.LONG
    kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD]
    kernel.OpenProcess.restype=w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,w.PDWORD]
    kernel.QueryFullProcessImageNameW.restype=w.BOOL
    kernel.CloseHandle.argtypes=[w.HANDLE]
    kernel.CloseHandle.restype=w.BOOL
    if not 0<pid<=0xffffffff:raise ValueError('Invalid PID')
    handle=kernel.OpenProcess(0x1000,False,pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:raise OSError
    try:
        info=Basic()
        size=w.ULONG()
        if (query(handle,0,c.byref(info),c.sizeof(info),c.byref(size))!=0 or
                size.value!=c.sizeof(info) or info.pid!=pid):raise OSError
        path=c.create_unicode_buffer(32768)
        length=w.DWORD(len(path))
        if not kernel.QueryFullProcessImageNameW(handle,0,path,c.byref(length)):raise OSError
        return info.parent,path.value
    finally:kernel.CloseHandle(handle)

def _process(pid,timeout):
    """Read only one ancestor's parent ID and executable, never its arguments."""
    if sys.platform=='darwin':
        output=subprocess.check_output(['/bin/ps','-ww','-p',str(pid),'-o','ppid=,comm='],
            stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={},timeout=timeout,text=True)
        row,=output.splitlines()
        parent,exe=row.split(None,1)
        return int(parent),exe
    base=f'/proc/{pid}'
    with open(base+'/stat','rb') as stream:
        # The parenthesized process name may itself contain spaces or parentheses.
        _,fields=stream.read(4096).rsplit(b') ',1)
    _,parent,_=fields.split(None,2)
    return int(parent),os.readlink(base+'/exe')

def launcher():
    if sys.platform not in ('darwin','linux','win32'):return ''
    windows=sys.platform=='win32'
    deadline=time.monotonic()+0.2
    codex=False
    try:
        # Some Windows Python versions use a process snapshot for getppid().
        pid=_windows(os.getpid())[0] if windows else os.getppid()
        for _ in range(5):
            remaining=deadline-time.monotonic()
            if pid<=1 or remaining<=0:break
            parent,exe=_windows(pid) if windows else _process(pid,remaining)
            if parent<=0 or parent==pid or time.monotonic()>deadline:break
            if windows:
                exe=exe.lower().replace('\\','/')
                if exe[1:3]!=':/':break
            if codex:
                # Only the immediate launcher counts. An outer agent or IDE is ambiguous.
                if windows:return 'antigravity' if exe.endswith('/appdata/local/agy/bin/agy.exe') else ''
                mac=sys.platform=='darwin' and exe.endswith('/Antigravity.app/Contents/Resources/bin/language_server')
                if exe.startswith('/') and (mac or exe.endswith('/.local/bin/agy')):return 'antigravity'
                break
            name=exe.rsplit('/',1)[-1]
            if name==('codex.exe' if windows else 'codex'):codex=True
            elif name not in (('cmd.exe','powershell.exe','pwsh.exe') if windows else ('sh','bash','dash','zsh')):break
            pid=parent
    except (OSError,AttributeError,ImportError,ValueError,subprocess.SubprocessError):pass
    return ''
