"""Run desktop login commands in a temporary profile, without registering on the host."""
import json,os,shlex,shutil,subprocess,sys,tempfile,time
from pathlib import Path
src=Path(__file__).resolve().parents[1]

def trial(root):
    home=root/'sample account'
    project=root/'example'
    appdata=home/'AppData/Roaming'
    config=home/'.config'
    home.mkdir()
    project.mkdir()
    (project/'model.js').write_bytes(b'initial\n')
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','COMSPEC','PATHEXT') if k in os.environ}
    env.update(USERPROFILE=str(home),HOME=str(home),APPDATA=str(appdata),XDG_CONFIG_HOME=str(config),
               TEMP=str(root),TMP=str(root),TMPDIR=str(root))
    store=home/'.local/share/trail-history'
    login=(appdata/'Microsoft/Windows/Start Menu/Programs/Startup/TrailHistory.cmd' if os.name=='nt'
           else config/'autostart/trail-history.desktop')
    def cmd(*args):
        subprocess.run(args,cwd=src,env=env,check=True,timeout=75)
    def setup(*args):cmd(sys.executable,'-IB',src/'setup.py',*args)
    def cli(*args):cmd(sys.executable,'-IB',store/'recorder.py',*args)
    def read(name):return json.loads((store/name).read_bytes())
    setup('install',project,'--scope','model.js','--autostart')
    try:
        assert login.is_file()
        pid=read('heartbeat.json')['pid']
        cli('stop')
        if os.name=='nt':cmd(login)
        else:
            line=next(line for line in login.read_text().splitlines() if line.startswith('Exec='))
            cmd(*shlex.split(line[5:]))
        (project/'model.js').write_bytes(b'after login\n')
        for _ in range(100):
            if read('heartbeat.json')['pid']!=pid and read('last.json')['tool']=='filesystem':break
            time.sleep(.3)
        else:raise RuntimeError('No login capture')
        before=read('last.json')
        settings=read('settings.json')
        setup('upgrade')
        assert read('last.json')==before and read('settings.json')==settings
        assert login.exists()
    finally:setup('uninstall')
    assert not login.exists()
    setup('restore')
    assert login.is_file()
    setup('uninstall')
    assert not login.exists()
    print('Login entry, capture, upgrade and clean restore OK')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:trial(Path(tmp).resolve())
