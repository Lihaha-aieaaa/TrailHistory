"""One system identity check per destructive action. No credentials or saved approvals."""
import os,re,secrets,stat,subprocess,sys,time
from pathlib import Path

_ACTIONS={
    'discussion-purge':('永久移除这份本机对话备份','Permanently remove this local discussion backup','永久移除這份本機對話備份'),
    'review-purge':('永久删除选中的已发送草稿在本机的清洗副本和报告','Permanently remove selected sent drafts’ local copies and reports','永久刪除選取的已傳送草稿在本機的清洗副本和報告'),
    'guard-add':('开启所选文件的本机备份和盯防','Enable local backup and monitoring for the selected file','啟用所選檔案的本機備份和監看'),
    'guard-stop':('取消所选文件的盯防，保留保护副本','Stop watching the selected file and keep its backup','取消監看所選檔案，保留保護副本'),
    'guard-purge':('永久删除所选文件的保护副本和事件','Permanently delete the selected file’s backup and events','永久刪除所選檔案的保護副本和事件'),
    'guard-restore':('用已验证的保护副本恢复原文件','Restore the original file from its verified backup','以已驗證的保護副本還原原檔案'),
    'clear':('永久清空本地时间线','Permanently clear the local timeline','永久清空本機時間軸'),
    'trim':('永久删除所选步骤的本地记录','Permanently remove the selected local steps','永久刪除選定步驟的本機記錄'),
    'undo':('恢复本地时间线','Restore the local timeline','還原本機時間軸'),
    'purge':('永久删除本地撤销副本','Permanently delete the local recovery copy','永久刪除本機復原副本'),
}
_LANGUAGES=('zh','en','zh-Hant')
_MAC_ID='org.trailhistory.desktop'
_RETRIES={b'Verify result: verify-'+code+b' (not done)' for code in
          (b'retry-scan',b'swipe-too-short',b'finger-not-centered',b'remove-and-retry',b'too-fast')}

def _mac_helper():
    import plistlib
    from xml.parsers.expat import ExpatError
    # Installed recorder modules can live outside the app. The trusted launcher's
    # Python binary still identifies the bundle without a HOME or PATH search.
    for file,relative in [(__file__,'owner_check.py'),(sys.executable,'python/bin/python3.13')]:
        source=Path(file)
        if not source.is_absolute() or source.resolve()!=source or not source.is_file():continue
        if len(source.parts)<=len(Path(relative).parts):continue
        folder=source.parents[len(Path(relative).parts)-1]
        if folder/relative!=source or folder.parts[-3:]!=('Contents','Resources','TrailHistory'):continue
        contents=folder.parent.parent
        plist=contents/'Info.plist'
        if contents.parent.suffix!='.app' or plist.is_symlink() or not plist.is_file() or plist.stat().st_size>65536:continue
        try:meta=plistlib.loads(plist.read_bytes())
        except (ValueError,ExpatError,plistlib.InvalidFileException):continue
        if not isinstance(meta,dict) or meta.get('CFBundleIdentifier')!=_MAC_ID:continue
        if meta.get('CFBundleExecutable')!='TrailHistory' or meta.get('CFBundlePackageType')!='APPL':continue
        helper=contents/'MacOS/TrailHistory'
        if helper.resolve()==helper and helper.is_file() and os.access(helper,os.X_OK):return helper

def _linux_helper():
    path=Path('/usr/bin/fprintd-verify')
    try:path.lstat()
    except FileNotFoundError:
        try:path=Path('/run/current-system/sw/bin/fprintd-verify').resolve(strict=True)
        except FileNotFoundError:return None
        if not re.fullmatch(r'/nix/store/[0-9a-df-np-sv-z]{32}-fprintd(?:-tod)?-[0-9][\w.+-]*/bin/fprintd-verify',str(path)):return None
    for node in [path,*path.parents]:
        info=node.lstat()
        mode=info.st_mode
        if info.st_uid!=0 or stat.S_ISLNK(mode):return None
        if node==path and (not stat.S_ISREG(mode) or mode&0o6000):return None
        # Multi-user Nix uses a sticky, group-writable store and read-only packages.
        if node==Path('/nix/store') and mode&stat.S_ISVTX and not mode&0o002:continue
        if mode&0o022 or (Path('/nix/store') in node.parents and mode&0o200):return None
    if os.access(path,os.X_OK):return str(path)

def _provider():
    try:
        if sys.platform=='darwin' and (mac:=_mac_helper()):return 'LocalAuthentication',mac
        if sys.platform=='linux' and (linux:=_linux_helper()):return 'fprintd',linux
        if sys.platform=='win32' and sys.getwindowsversion().build>=22000:return 'Windows Hello',None
    except (OSError,ValueError,RuntimeError,AttributeError):pass
    return '',None

def backend():
    """Platform capability only. Registration, hardware and actual consent may still fail."""
    return _provider()[0]

def availability():return bool(backend())

def _mac(helper,reason,language):
    options=dict(stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,cwd='/',env={})
    # Check the executable and signed Info.plist on each request, including renamed apps.
    # Ad-hoc signing does not prove publisher identity.
    requirement=(f'-R=identifier "{_MAC_ID}" and info[CFBundleIdentifier] = "{_MAC_ID}" '
                 'and info[CFBundleExecutable] = "TrailHistory"')
    checked=subprocess.run(['/usr/bin/codesign','--verify','--strict','--ignore-resources',
        requirement,str(helper)],stdin=subprocess.DEVNULL,timeout=4,**options)
    if checked.returncode!=0:return False
    nonce=secrets.token_hex(16).encode()+b'\n'
    result=subprocess.run([str(helper),'--verify-owner',reason,language],input=nonce,timeout=43,**options)
    return result.returncode==0 and result.stdout==b'confirmed '+nonce

def _fingerprint(helper):
    # No username selects only the invoking user. Never inherit DBUS_SYSTEM_BUS_ADDRESS
    # or a private locale, PATH, preload library, or plugin search path.
    result=subprocess.run([helper],cwd='/',env={'LC_ALL':'C'},stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=40)
    lines=result.stdout.splitlines()
    if result.returncode or not lines or lines[-1]!=b'Verify result: verify-match (done)':return False
    return all(line in _RETRIES for line in lines[:-1] if b'Verify result:' in line)

def _com_method(obj,slot,*args):
    import ctypes as c
    ptr=c.c_void_p
    table=c.cast(obj,c.POINTER(c.POINTER(ptr))).contents
    return c.WINFUNCTYPE(c.c_long,ptr,*args)(table[slot])

def _sta_wait(release):
    """Pump only COM's default STA calls between polls, never the Tk event loop."""
    import ctypes as c
    from ctypes import wintypes as w
    kernel=c.WinDLL('kernel32',winmode=0x800)
    kernel.CreateEventW.argtypes=[w.LPVOID,w.BOOL,w.BOOL,w.LPCWSTR]
    kernel.CreateEventW.restype=w.HANDLE
    kernel.CloseHandle.argtypes=[w.HANDLE]
    wait=c.WinDLL('ole32',winmode=0x800).CoWaitForMultipleHandles
    wait.argtypes=[w.DWORD,w.DWORD,w.ULONG,c.POINTER(w.HANDLE),w.LPDWORD]
    wait.restype=c.c_long
    # An unnamed, unsignaled event keeps the STA responsive until RPC_S_CALLPENDING.
    handle=w.HANDLE(kernel.CreateEventW(None,True,False,None))
    if not handle:raise OSError('Cannot initialize verification wait')
    release.callback(kernel.CloseHandle,handle)
    index=w.DWORD()
    return lambda:wait(0,50,1,c.byref(handle),c.byref(index))&0xffffffff==0x80010115

def _windows(hwnd,message):
    """Win32 desktop verification via the system IUserConsentVerifierInterop factory."""
    import contextlib,ctypes as c,uuid
    from ctypes import wintypes as w
    user=c.WinDLL('user32',winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    user.GetAncestor.argtypes=[w.HWND,w.UINT]
    user.GetAncestor.restype=w.HWND
    user.GetWindowThreadProcessId.argtypes=[w.HWND,w.LPDWORD]
    root=user.GetAncestor(hwnd,2)  # GA_ROOT, not the inner Tk child
    pid=w.DWORD()
    if not root or not user.GetWindowThreadProcessId(root,c.byref(pid)) or pid.value!=os.getpid():return False
    rt=c.WinDLL('combase',winmode=0x800)
    ptr=c.c_void_p
    out=c.POINTER(ptr)
    def guid(value):return c.create_string_buffer(uuid.UUID(value).bytes_le,16)
    def check(hr):
        if hr<0:raise OSError('WinRT request failed')
    def string(value):
        text=ptr()
        rt.WindowsCreateString.argtypes=[w.LPCWSTR,w.UINT,out]
        check(rt.WindowsCreateString(value,len(value),c.byref(text)))
        release.callback(rt.WindowsDeleteString,text)
        return text
    def owned(obj):
        if not obj.value:raise OSError('Missing interface')
        release.callback(_com_method(obj,2),obj)  # IUnknown.Release
    with contextlib.ExitStack() as release:
        check(rt.RoInitialize(0))  # single-threaded apartment
        release.callback(rt.RoUninitialize)
        wait=_sta_wait(release)
        name=string('Windows.Security.Credentials.UI.UserConsentVerifier')
        factory,operation,info=ptr(),ptr(),ptr()
        rt.RoGetActivationFactory.argtypes=[ptr,ptr,out]
        check(rt.RoGetActivationFactory(name,guid('39e050c3-4e74-441a-8dc0-b81104df949c'),c.byref(factory)))
        owned(factory)
        # IAsyncOperation<UserConsentVerificationResult>, parameterized WinRT interface.
        iid=guid('0cffc6c9-4c2b-5cd4-b38c-7b8df3ff5afb')
        check(_com_method(factory,6,w.HWND,ptr,ptr,out)(factory,root,string(message),iid,c.byref(operation)))
        owned(operation)
        check(_com_method(operation,0,ptr,out)(operation,guid('00000036-0000-0000-c000-000000000046'),c.byref(info)))
        owned(info)
        status=_com_method(info,7,c.POINTER(c.c_int))
        deadline=time.monotonic()+40
        while time.monotonic()<deadline:
            state=c.c_int(-1)
            check(status(info,c.byref(state)))
            if state.value==1:  # AsyncStatus.Completed
                result=c.c_int(-1)
                check(_com_method(operation,8,c.POINTER(c.c_int))(operation,c.byref(result)))
                return result.value==0  # UserConsentVerificationResult.Verified
            if state.value!=0:return False
            if not wait():break
        _com_method(info,9)(info)  # IAsyncInfo.Cancel
        return False

def verify(reason,*,window=None,language='zh'):
    """Called by the manager on the UI thread. A stale or closed window cannot authorize."""
    if window is None or not isinstance(reason,str) or reason not in _ACTIONS or language not in _LANGUAGES:return False
    try:
        if not window.winfo_viewable():return False
        handle=window.winfo_id()
        if not handle:return False
        provider,helper=_provider()
        if provider=='LocalAuthentication':ok=_mac(helper,reason,language)
        elif provider=='Windows Hello':ok=_windows(handle,_ACTIONS[reason][_LANGUAGES.index(language)])
        elif provider=='fprintd':ok=_fingerprint(helper)
        else:return False
        return bool(ok is True and window.winfo_viewable() and window.winfo_id()==handle)
    except Exception:
        # Includes toolkit shutdown, system policy denials, timeouts and unavailable hardware.
        return False
