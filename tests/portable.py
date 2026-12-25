"""Black-box tests on local files only, including the Windows .cmd entrypoint."""
import json,os,shutil,subprocess,sys,tempfile,time
from pathlib import Path

SRC=Path(__file__).resolve().parents[1]

def run(root):
    home=root/'sample account'
    project=root/'中文 project'
    home.mkdir()
    src=project/'src'
    src.mkdir(parents=True)
    env={k:os.environ[k] for k in ('PATH','SYSTEMROOT','WINDIR','PATHEXT','COMSPEC') if k in os.environ}
    env.update(HOME=str(home),USERPROFILE=str(home),TEMP=str(root),TMP=str(root),TMPDIR=str(root))
    store=home/'.local/share/trail-history'
    tool=home/'.local/bin/trail-history'
    if os.name=='nt':tool=tool.with_suffix('.cmd')
    setup=[sys.executable,'-IB',SRC/'setup.py']
    cli=[sys.executable,'-IB',store/'recorder.py']
    git=[shutil.which('git'),'--git-dir='+str(store/'history.git')]
    def cmd(*args,fail=False):
        proc=subprocess.run(args,env=env,cwd=project,capture_output=True,timeout=90)
        if (proc.returncode!=0)!=fail:
            raise RuntimeError(str(args[-1])+' '+repr(proc.stdout+proc.stderr))
        return proc.stdout
    def read(name):
        return json.loads((store/name).read_bytes())
    def head():
        return cmd(*git,'rev-parse','main')
    def wait(test):
        end=time.monotonic()+45
        while time.monotonic()<end:
            if process.poll() is not None:raise RuntimeError('watcher stopped')
            if test():return
            time.sleep(.25)
        raise TimeoutError(list(store.glob('*.issue')))
    source=src/'地图 [1].py'
    source.write_bytes(b'n=1\r\n')
    (src/'other.js').write_bytes(b'old\n')
    for i in range(400):
        (src/('file-'+str(i)+'-long-file-name.js')).write_bytes(b'original\n')
    (src/'.env').write_bytes(b'ignored')
    cmd(*setup,'install',project,'--scope','src','--no-start')
    initial=head()
    assert len(read('files.json'))==402
    assert b'TrailHistory' in cmd(tool,'status')
    assert b'local-only' in cmd(*cli,'status')
    process=subprocess.Popen([*cli,'watch'],env=env,cwd=project)
    try:
        wait(lambda:(store/'heartbeat.json').exists())
        if sys.platform!='darwin':assert read('heartbeat.json')['mode']=='poll'
        source.write_bytes(b'n=2\r\n')
        (src/'other.js').unlink()
        (src/'new.py').write_bytes(b'x=1\n')
        wait(lambda:head()!=initial)
        assert cmd(*git,'rev-list','--count','main').strip()==b'2'
        wait(lambda:'地图 [1].py' in (store/'latest.html').read_text(encoding='utf-8'))
        cmd(*setup,'upgrade',fail=True)
        assert not (store/'maintenance').exists() and not (store/'paused').exists()
    finally:
        process.terminate()
        process.wait(timeout=15)
    before=head()
    cfg=read('settings.json')
    cmd(*setup,'upgrade')
    cmd(*setup,'check')
    assert head()==before and cfg==read('settings.json')
    cmd(*cli,'storage')
    cmd(*cli,'report','--standalone')
    report=next((store/'reports').glob('*-source'))
    if os.environ.get('GITHUB_ACTIONS')=='true':shutil.copytree(report,SRC/'exchange')
    out=root/'重放 demo'
    cmd(sys.executable,'-IB',report/'replay.py','--out',out)
    for path in src.iterdir():
        if path.name!='.env':assert (out/'src'/path.name).read_bytes()==path.read_bytes()
    assert not (out/'src/other.js').exists() and not (out/'src/.env').exists()
    # A separate CLI process starts the watcher, then exits. Check a second project too.
    other=root/'second'
    other.mkdir()
    sample=other/'second.py'
    sample.write_bytes(b'baseline')
    cmd(*cli,'projects','add','second',other,'--scope','second.py')
    cmd(tool,'start')
    try:
        assert b'already running' in cmd(tool,'start')
        sample.write_bytes(b'new')
        until=time.monotonic()+40
        page=store/'projects/second/latest.html'
        while 'second.py' not in page.read_text(encoding='utf-8'):
            if time.monotonic()>until:raise TimeoutError('secondary project watcher')
            time.sleep(.3)
    finally:
        cmd(tool,'stop')
    cmd(*setup,'uninstall')
    assert not tool.exists() and head()==before
    cmd(*setup,'restore')
    assert b'Enabled' in cmd(tool,'status') and head()==before
    cmd(*setup,'uninstall')
    print('402 files, change batch, lock, upgrade, offline replay, background multi-project capture, restore OK')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:run(Path(tmp).resolve())
