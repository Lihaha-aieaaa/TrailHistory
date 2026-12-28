"""Test login with a synthetic profile. macOS uses a unique, temporary launchd job."""
import importlib.util,json,os,shlex,subprocess,sys,tempfile,time,uuid
from pathlib import Path
src=Path(__file__).resolve().parents[1]

def mac_setup(label,args):
    # Never register, stop or overwrite the user's normal LaunchAgent.
    spec=importlib.util.spec_from_file_location('installer',src/'setup.py')
    app=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    app.label=label
    app.plist=app.plist.with_name(label+'.plist')
    sys.argv=['setup.py',*args]
    app.main()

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
    mac=sys.platform=='darwin'
    if mac:
        label='org.local.trail-history.test.'+uuid.uuid4().hex
        job='gui/'+str(os.getuid())+'/'+label
        login=home/'Library/LaunchAgents'/(label+'.plist')
        def loaded():
            return subprocess.run(['/bin/launchctl','print',job],capture_output=True).returncode==0
        assert not loaded()
    def cmd(*args):
        subprocess.run(args,cwd=src,env=env,check=True,timeout=75)
    def setup(*args):
        if mac:cmd(sys.executable,'-IB',Path(__file__).resolve(),label,*args)
        else:cmd(sys.executable,'-IB',src/'setup.py',*args)
    def cli(*args):cmd(sys.executable,'-IB',store/'recorder.py',*args)
    # The NixOS VM links only setup.py into the isolated test workspace.
    spec=importlib.util.spec_from_file_location('platform_host',(src/'setup.py').resolve().with_name('host.py'))
    host=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    def read(name):
        path=store/name
        return json.loads(host.status_io(path,path.read_bytes))
    def capture(message,old_pid):
        before=read('last.json')['head']
        (project/'model.js').write_bytes(message)
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            last=read('last.json')
            if read('heartbeat.json')['pid']!=old_pid and last['head']!=before:
                assert last['tool']=='filesystem'
                assert subprocess.check_output([read('settings.json')['git'],'--git-dir='+str(store/'history.git'),
                                                'show','main:model.js'],env=env)==message
                return
            time.sleep(.3)
        raise RuntimeError('No login capture')
    try:
        setup('install',project,'--scope','model.js',*(() if mac else ('--autostart',)))
        try:
            assert login.is_file()
            pid=read('heartbeat.json')['pid']
            if mac:
                assert loaded()
                cmd('/bin/launchctl','kickstart','-k',job)
            else:
                cli('stop')
                if os.name=='nt':cmd(login)
                else:
                    line=next(line for line in login.read_text().splitlines() if line.startswith('Exec='))
                    cmd(*shlex.split(line[5:]))
            capture(b'after login\n',pid)
            before=read('last.json')
            settings=read('settings.json')
            setup('upgrade')
            assert read('last.json')==before and read('settings.json')==settings
            assert login.exists()
            pid=read('heartbeat.json')['pid']
        finally:setup('uninstall')
        assert not login.exists() and (store/'uninstalled').exists()
        setup('restore')
        try:
            assert login.is_file() and not (store/'uninstalled').exists()
            assert read('last.json')==before and read('settings.json')==settings
            assert not (store/'paused').exists() and not (store/'maintenance').exists()
            capture(b'after restore\n',pid)
            assert not list(store.glob('*.issue'))
        finally:setup('uninstall')
        assert not login.exists()
        if mac:assert not loaded()
    finally:
        if mac and loaded():cmd('/bin/launchctl','bootout',job)
    print('Login entry, capture, upgrade, restore, new capture and clean uninstall OK')

if __name__=='__main__':
    if sys.platform=='darwin' and len(sys.argv)>1:
        import re
        assert re.fullmatch(r'org[.]local[.]trail-history[.]test[.][0-9a-f]{32}',sys.argv[1])
        assert Path.home().name=='sample account' and Path.home().parent==Path(os.environ['TMPDIR'])
        mac_setup(sys.argv[1],sys.argv[2:])
    else:
        with tempfile.TemporaryDirectory() as tmp:trial(Path(tmp).resolve())
