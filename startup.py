"""Current-user desktop login entries. Never take ownership of an unrelated file."""
import hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path

def entry(home,python,base,*,desktop=False):
    script=base/('launcher.py' if desktop else 'login.py')
    if os.name=='nt':
        startup=Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs'
        if not startup.is_absolute():raise ValueError('APPDATA must be absolute')
        if not desktop:startup/='Startup'
        exe=Path(python).with_name('pythonw.exe')
        if not exe.is_file():exe=Path(python)
        line='@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n'
        line+='start "" "'+str(exe).replace('%','%%')+'" -IB "'+str(script).replace('%','%%')+'"\r\n'
        return startup/'TrailHistory.cmd',line.encode()
    root=Path(os.environ.get('XDG_CONFIG_HOME') or home/'.config')
    if desktop:root=Path(os.environ.get('XDG_DATA_HOME') or home/'.local/share')
    if not root.is_absolute():raise ValueError('Invalid XDG directory')
    def quote(value):
        text=str(value)
        if any(c in text for c in '\r\n'):raise ValueError('Invalid login path')
        text=text.replace('%','%%')
        for char in ('\\','"','`','$'):text=text.replace(char,'\\'+char)
        return '"'+text.replace('\\','\\\\')+'"'
    line='[Desktop Entry]\nType=Application\nName=TrailHistory\nTerminal=false\nExec='
    line+=quote(python)+' -IB '+quote(script)+'\n'
    name='applications/trail-history.desktop' if desktop else 'autostart/trail-history.desktop'
    if desktop:
        icon=str(base/'TrailHistory.png').replace('\\','\\\\')
        line+='Categories=Development;Utility;\nIcon='+icon+'\n'
    return root/name,line.encode()

def register(home,cfg,base,tx):
    path,data=entry(home,cfg['python'],base)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as stream:
        tx.callback(path.unlink,missing_ok=True)
        stream.write(data)

def unregister(home,cfg,base):
    path,data=entry(home,cfg['python'],base)
    if path.is_symlink() or (path.exists() and path.read_bytes()!=data):
        raise ValueError('Login entry changed. Inspect '+str(path))
    path.unlink(missing_ok=True)

def windows_link(folder,python,base):
    """Use fixed PowerShell code and separate environment values, including for unusual paths."""
    env=dict(os.environ)
    exe=Path(python).with_name('pythonw.exe')
    env.update(TRAIL_TARGET=str(exe),TRAIL_FOLDER=str(base),TRAIL_ICON=str(base/'TrailHistory.ico'),
               TRAIL_LINK=str(folder/'TrailHistory.lnk'))
    binary=Path(os.environ['SYSTEMROOT'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    if not exe.is_file() or not binary.is_file():return None
    create="""
$ErrorActionPreference = 'Stop'
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($env:TRAIL_LINK)
$shortcut.TargetPath = $env:TRAIL_TARGET
$shortcut.WorkingDirectory = $env:TRAIL_FOLDER
$shortcut.Arguments = '-IB "' + $env:TRAIL_FOLDER + '\\launcher.py"'
$shortcut.IconLocation = $env:TRAIL_ICON + ',0'
$shortcut.Description = 'TrailHistory'
$shortcut.Save()
"""
    try:
        subprocess.run([binary,'-NoLogo','-NoProfile','-NonInteractive','-Command',create],
                       env=env,check=True,capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
        return (folder/'TrailHistory.lnk').read_bytes()
    except (OSError,subprocess.SubprocessError):return None

def shortcut(r,home,tx,*,remove=False):
    """A desktop installation owns one shortcut, separate from optional login."""
    base=r.BASE
    python=r.CFG['python']
    if sys.platform=='darwin' or not Path(python).is_relative_to(home/'.local/share/trail-history-tools'):return
    location,command=entry(home,python,base,desktop=True)
    icon=base/('TrailHistory.ico' if os.name=='nt' else 'TrailHistory.png')
    receipt=base/'desktop-entry.json'
    if any(r.host.linked(f) for f in (icon,receipt)):raise ValueError('Linked desktop state')
    previous=r.read(receipt,{})
    if previous.get('entry')=='TrailHistory.lnk' and os.name=='nt':location=location.with_suffix('.lnk')
    def owned(file,digest):
        return not r.host.linked(file) and (not file.exists() or (file.is_file() and file.stat().st_size<=1024*1024 and
                hashlib.sha256(file.read_bytes()).hexdigest()==digest))
    if not owned(location,previous.get('digest')) or not owned(icon,previous.get('icon')):
        print('Existing application menu entry retained.')
        return
    def save(path,data=None):
        if path.exists():
            old=path.read_bytes()
            if old==data:return
            tx.callback(path.write_bytes,old)
            path.unlink()
        elif data is not None:tx.callback(path.unlink,missing_ok=True)
        if data is not None:
            with path.open('xb') as f:f.write(data)
    if remove:
        if previous:
            for file in (location,icon,receipt):save(file)
        return
    if os.name=='nt':
        if not previous:
            link=location.with_suffix('.lnk')
            if link.exists() or r.host.linked(link):
                print('Existing Start menu entry retained.')
                return
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                data=windows_link(Path(tmp),python,base)
            if data:location,command=link,data
        elif location.suffix=='.lnk':
            if location.is_file():command=location.read_bytes()
            else:
                with tempfile.TemporaryDirectory(dir=base) as tmp:
                    command=windows_link(Path(tmp),python,base)
                if not command:raise ValueError('Cannot restore desktop shortcut')
    art=r.extension('artwork')
    image=art.ico() if os.name=='nt' else art.png(256)
    location.parent.mkdir(parents=True,exist_ok=True)
    save(icon,image)
    save(location,command)
    save(receipt,json.dumps(dict(entry=location.name,digest=hashlib.sha256(command).hexdigest(),
                                 icon=hashlib.sha256(image).hexdigest())).encode())
