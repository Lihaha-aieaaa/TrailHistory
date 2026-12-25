"""Current-user desktop login entries. Never take ownership of an unrelated file."""
import os,sys
from pathlib import Path

def entry(home,python,base):
    if os.name=='nt':
        startup=Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs/Startup'
        exe=Path(python).with_name('pythonw.exe')
        if not exe.is_file():exe=Path(python)
        line='@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n'
        line+='start "" "'+str(exe).replace('%','%%')+'" -IB "'+str(base/'login.py').replace('%','%%')+'"\r\n'
        return startup/'TrailHistory.cmd',line.encode()
    root=Path(os.environ.get('XDG_CONFIG_HOME') or home/'.config')
    if not root.is_absolute():raise ValueError('XDG_CONFIG_HOME must be absolute')
    def quote(value):
        text=str(value)
        if any(c in text for c in '\r\n'):raise ValueError('Invalid login path')
        text=text.replace('%','%%')
        for char in ('\\','"','`','$'):text=text.replace(char,'\\'+char)
        return '"'+text.replace('\\','\\\\')+'"'
    line='[Desktop Entry]\nType=Application\nName=TrailHistory\nTerminal=false\nExec='
    line+=quote(python)+' -IB '+quote(base/'login.py')+'\n'
    return root/'autostart/trail-history.desktop',line.encode()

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
