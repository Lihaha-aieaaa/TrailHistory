"""Exercise real previous releases against the newly packaged code, with no external accounts."""
import datetime,hashlib,importlib.util,io,json,os,subprocess,sys,tempfile,time,zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DISCUSSION=('1.0.0-rc.7','1.0.0-rc.8','1.0.0-rc.9','1.0.0-rc.10')
PREVIOUS={'0.7.0-beta.3':'d2b5d783149bea47ea64829cf4f441907951c354',
          '0.7.0-beta.4':'06eeb84421e69c34542c7495f5c3c1574198b6c1',
          '0.7.0-beta.5':'96c6b21e7d89190c933c8fc29fd8da81a1879cf5',
          '0.7.0-beta.6':'bad31304a6a5ce9fbc3aab37771a589b87207377',
          '0.7.0':'cd9305c442c58d2f88d219d73a2b216737eb2381',
          '0.8.0':'b4e94c4d2c6a5ea5a148487b6a35545bebb878ef',
          '0.9.0':'a73ddd5690ce0ccf043d026c2073c9f70d610e6a',
          '1.0.0-rc.1':'d9b63eede24046b8167095eb16a705ce8119e632',
          '1.0.0-rc.2':'a1b9691ba98321b78e2074d4bd4cc6742bea03f6',
          '1.0.0-rc.3':'678dae3b0abec28a5406269191106b4c6ed61976',
          '1.0.0-rc.4':'7eee7f4542edab9bba6741350ba50cbcbcb70edf',
          '1.0.0-rc.5':'a3a96158e5a4645b546e36740db3e2b7b05504ee'}

def load(folder,name):
    spec=importlib.util.spec_from_file_location(name,folder/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def release(old,store,asset,target):
    # Exercise the old client's own digest check, update installer and watcher restart.
    data=asset.read_bytes()
    url=f'https://github.com/{old.REPO}/releases/download/v{target}/{old.ASSET}'
    def feed(blob):
        entry=dict(name=old.ASSET,browser_download_url=url,size=len(data),
                   digest='sha256:'+hashlib.sha256(data).hexdigest())
        rows=[dict(tag_name='v'+target,draft=False,prerelease=True,assets=[entry])]
        old.fetch=lambda link:blob if link==url else json.dumps(rows).encode()
        item=old.check(store)
        if hasattr(old,'install_checked'):old.install_checked(store,item)
    settings=(store/'settings.json').read_bytes()
    try:feed(data+b'!')
    except ValueError as err:assert 'digest' in str(err)
    else:raise AssertionError('Modified update accepted')
    assert (store/'settings.json').read_bytes()==settings
    feed(data)

def upgrade_ui(src,version,*,repair=False):
    import tkinter as tk
    from tkinter import ttk,messagebox
    app=load(src,'launcher')
    confirmed=[]
    def answer(title,text,**kw):
        assert kw.get('default')=='no'
        if repair:assert '升级未完成' in text
        else:assert version in text and app.VERSION in text
        confirmed.append(title)
        return len(confirmed)==2
    messagebox.askyesno=answer
    messagebox.showinfo=lambda *args:None
    errors=[]
    messagebox.showerror=lambda *a,**k:errors.append(str(a))
    def drive(window):
        window.attributes('-alpha',0)
        window.update_idletasks()
        def walk(parent):
            for child in parent.winfo_children():
                yield child
                yield from walk(child)
        action='修复中断的升级' if repair else '从当前安装包升级'
        button=next(w for w in walk(window) if isinstance(w,ttk.Button) and w.cget('text')==action)
        manifest=app.STORE/'manifest.json'
        before=manifest.read_bytes()
        button.invoke()
        assert manifest.read_bytes()==before,'A cancelled upgrade changed the build'
        assert (app.STORE/'maintenance').exists()==repair
        assert app.config()['version']==version and not errors,errors
        ticks=[]
        window.after_idle(lambda:ticks.append(True))
        button.invoke()
        assert button.instate(['disabled'])
        button.invoke()
        until=time.monotonic()+100
        while button.winfo_exists() and time.monotonic()<until and not errors:
            window.update()
            time.sleep(.02)
        assert ticks and not button.winfo_exists(),errors
        assert not (app.STORE/'maintenance').exists()
        assert len(confirmed)==2 and app.config()['version']==app.VERSION and not errors,errors
        assert any(isinstance(w,ttk.Treeview) and 'second' in w.get_children() for w in walk(window))
        window.destroy()
    tk.Tk.mainloop=drive
    app.main()

def apply_package(src,version,*,desktop=False,repair=False):
    # A transparent Tk window can still take keyboard focus on macOS.
    # Use the same entrypoint as the confirm button unless testing the UI.
    if desktop:return upgrade_ui(src,version,repair=repair)
    subprocess.run([sys.executable,'-IB',src/'update.py','--from-package'],check=True,timeout=100)

def discussion_fixture(home,project,event):
    file=home/'.codex/sessions/rollout-test-demo.jsonl'
    file.parent.mkdir(parents=True,exist_ok=True)
    event['transcript_path']=str(file)
    now=datetime.datetime.now(datetime.timezone.utc).isoformat()
    rows=[('session_meta',dict(id=event['session_id'],cwd=str(project),source='cli')),
          ('event_msg',dict(type='user_message',turn_id=event['turn_id'],message=event['prompt'])),
          ('event_msg',dict(type='agent_message',turn_id=event['turn_id'],message='Fixture reply'))]
    file.write_bytes(b''.join(json.dumps(dict(timestamp=now,type=k,payload=v)).encode()+b'\n' for k,v in rows))

def discussion_check(store,*,create):
    # Separate processes must load the installed runtime before and after the switch.
    code="""import sys
sys.path.insert(0,sys.argv[1])
import recorder as r
step=next(s for s in r.extension('segments').history(r)[1] if s.source=='codex')
reader=r.extension('discussion').Discussion(r,step.sha)
if sys.argv[2]=='create':
    page=reader.preview(approved=True)
    assert [row.text for row in page.rows]==['exercise local code','Fixture reply']
    reader.pin(page,1,1,approved=True)
page=reader.preview(approved=True,saved=True)
assert [(row.role,row.text) for row in page.rows]==[('assistant','Fixture reply')]
assert page.steps[reader.number]==step.sha
"""
    subprocess.run([sys.executable,'-IB','-c',code,store,'create' if create else 'reopen'],check=True,timeout=30)

def sent_check(store,*,create):
    # Exercise real RC.9 receipt serialization with synthetic bytes and no network.
    code="""import hashlib,sys
sys.path.insert(0,sys.argv[1])
import recorder as r
sent=r.extension('sent_reviews')
folder=r.HOME/'share'/'1234567890-example'
if sys.argv[2]=='create':
    folder.mkdir(parents=True)
    hashes=[hashlib.sha256(b'fixture').hexdigest()]
    for name,body in [('trace.cleaned.jsonl',b'{}'),('trace.review.json',b'[]')]:
        (folder/name).write_bytes(body)
        hashes.append(hashlib.sha256(body).hexdigest())
    r.write(folder/'checks.json',dict(hashes=hashes,generation=1))
    (folder/'draft.attempt').touch()
    sent.delivered(r,folder,hashes)
assert sent.snapshot(r,folder.name,verify=True)['folder']==folder.name
assert r.extension('share').attempted(folder)
"""
    subprocess.run([sys.executable,'-IB','-c',code,store,'create' if create else 'reopen'],check=True,timeout=30)

def trial(src,prior,version,mode,*,desktop=False):
    home=Path.home()
    assert home.name=='demo account' and home.parent==prior.parent
    store=home/'.local/share/trail-history'
    project=home/'地图 demo'
    second=home/'extra'
    extra=store/'projects/second'
    (project/'src').mkdir(parents=True)
    second.mkdir()
    script=project/'src/demo.py'
    script.write_bytes(b'x=1\r\n')
    (project/'app.js').write_bytes(b'let x=1\n')
    (second/'other.js').write_bytes(b'let value=2\n')
    scanner=src/'scanner'/('gitleaks.exe' if os.name=='nt' else 'gitleaks')
    def run(file,*args,data=None,fail=False):
        proc=subprocess.run([sys.executable,'-IB',file,*args],cwd=project,capture_output=True,
                            input=json.dumps(data).encode(),timeout=85)
        if bool(proc.returncode)!=fail:raise RuntimeError(repr(proc.stdout+proc.stderr))
        return proc.stdout
    host=load(src,'host')
    def read(path):return json.loads(host.status_io(path,path.read_bytes))
    def cli(*args,**kw):return run(store/'recorder.py',*args,**kw)
    def wait(check):
        end=time.monotonic()+40
        while time.monotonic()<end:
            if check():return
            time.sleep(.25)
        raise TimeoutError([p.name for p in store.glob('*.issue')])
    target=read(src/'manifest.json')['version']
    run(prior/'setup.py','install',project,'--scanner',scanner,'--scope','src','--scope','app.js','--codex','--no-start')
    try:
        cli('projects','add','second',second,'--scope','other.js','--claude')
        cli('--project','second','pause')
        event=dict(cwd=str(project),hook_event_name='UserPromptSubmit',
                   session_id='demo',turn_id='sample',prompt='exercise local code')
        if version in DISCUSSION:discussion_fixture(home,project,event)
        cli('codex',data=event)
        script.write_bytes(b'x=2\r\n')
        cli('capture')
        assert b'exercise local code' in cli('trace',next((store/'links').glob('*.json')).stem)
        policy=store/'gitleaks.toml'
        policy.write_bytes(policy.read_bytes()+b'\n# retain custom scan policy\n')
        # The app preference lives beside (not inside) the selected project store.
        reminders=store.parent/'trail-history-model-alerts'
        reminders.write_text('0' if mode=='feed' else '1000')
        saved={p:p.read_bytes() for p in [reminders,project/'.codex/hooks.json',second/'.claude/settings.local.json',
               store/'last.json',extra/'last.json',store/'files.json',extra/'files.json',policy,
               *(store/'links').glob('*.json')]}
        if version in DISCUSSION:
            discussion_check(store,create=True)
            for path in (store/'discussion.json',Path(event['transcript_path'])):
                saved[path]=path.read_bytes()
        if version in ('1.0.0-rc.9','1.0.0-rc.10'):
            sent_check(store,create=True)
            for path in (store/'share'/'1234567890-example').iterdir():saved[path]=path.read_bytes()
        cfg=read(store/'settings.json')
        registry=read(store/'projects.json')
        assert cfg['version']==version and not cfg['repo']
        assert bool(cfg.get('scope_types'))==(version not in ('0.7.0-beta.3','0.7.0-beta.4'))
        if mode=='bundle':
            # Exercise safe rollback when an old selected file is now a directory.
            chosen=project/'app.js'
            chosen.unlink()
            chosen.mkdir()
            (chosen/'unselected.py').write_bytes(b'unselected')
            run(src/'setup.py','upgrade',fail=True)
            assert read(store/'settings.json')==cfg and read(store/'projects.json')==registry
            assert read(store/'manifest.json')==read(prior/'manifest.json')
            assert not (store/'maintenance').exists()
            assert (store/'recorder.py').read_bytes()==(prior/'recorder.py').read_bytes()
            (chosen/'unselected.py').unlink()
            chosen.rmdir()
            chosen.write_bytes(b'let x=1\n')
        cli('start')
        wait(lambda:(store/'heartbeat.json').is_file() and (extra/'heartbeat.json').is_file())
        if mode=='interrupted':
            # Kill a real installer after it switches the manifest. Only the
            # complete package knows how to repair a mixed old/new runtime.
            cut="""import os,sys,importlib.util
spec=importlib.util.spec_from_file_location('installer',sys.argv[1])
app=importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
original=app.replace
def write(tx,path,*args,**kwargs):
    original(tx,path,*args,**kwargs)
    if path.name=='manifest.json':os._exit(77)
app.replace=write
app.upgrade(manage=True)
"""
            child=subprocess.run([sys.executable,'-IB','-c',cut,src/'setup.py'],cwd=project,timeout=85)
            assert child.returncode==77 and read(store/'maintenance')['restart']
            assert not host.running(store)
            apply_package(src,version,desktop=desktop,repair=True)
        elif mode=='feed':
            old=load(store,'update')
            if old.version(target):
                release(old,store,next(p/'TrailHistory-update.zip' for p in src.parents if (p/'TrailHistory-update.zip').is_file()),target)
            else:
                # Older clients cannot parse rc tags. Verify fail-closed, then open the new installer.
                assert not old.candidate([dict(tag_name='v'+target,draft=False,prerelease=True)],version)
                mode='legacy feed skipped + bundle'
                apply_package(src,version,desktop=desktop)
        else:apply_package(src,version,desktop=desktop)
        expected_build=read(src/'manifest.json')['build']
        wait(lambda:all((beat:=read(where/'heartbeat.json')).get('version')==target and
                        beat.get('package_build')==expected_build for where in (store,extra)))
        assert read(store/'manifest.json')==read(src/'manifest.json')
        assert read(store/'settings.json')==dict(cfg,version=target,scope_types={'app.js':'file','src':'directory'})
        registry['second']['scope_types']={'other.js':'file'}
        assert read(store/'projects.json')==registry
        assert (extra/'paused').is_file() and not (store/'paused').exists()
        for path,contents in saved.items():
            if path.name!='files.json':assert path.read_bytes()==contents,path
            else:assert read(path).keys()==json.loads(contents).keys()
        assert not (store/'sync.json').exists()
        if version in ('1.0.0-rc.9','1.0.0-rc.10'):sent_check(store,create=False)
        else:assert not (store/'share').exists()
        if version in DISCUSSION:discussion_check(store,create=False)
        assert b'exercise local code' in cli('trace',next((store/'links').glob('*.json')).stem)
        run(src/'setup.py','check')
        first=read(store/'last.json')['head']
        second_head=read(extra/'last.json')['head']
        script.write_bytes(b'x=3\r\n')
        (second/'other.js').write_bytes(b'let value=3\n')
        wait(lambda:read(store/'last.json')['head']!=first)
        assert read(extra/'last.json')['head']==second_head
        cli('--project','second','resume')
        wait(lambda:read(extra/'last.json')['head']!=second_head)
        rows=json.loads(cli('projects','list','--json'))
        assert all(row['counts'] is not None and not row['sync'] for row in rows)
        assert all(row['promptRecording'] is True and row['extensions']==[] for row in rows)
        assert len(rows)==2 and not list(store.glob('*.issue')) and not list(extra.glob('*.issue'))
        old_build=read(prior/'manifest.json').get('build',1)
        print(version,'build',old_build,'to',target,'build',expected_build,mode,
              'kept code, prompts, hooks, project scopes, policy, pause and live capture',flush=True)
    finally:
        cli('stop')
        run(store/'setup.py','uninstall')

def main(src,jobs,*,desktop=False):
    started=time.monotonic()
    exe=src/('python/python.exe' if os.name=='nt' else 'python/bin/python3.13')
    # Several RC.5 builds share their marketing version.
    cases=[*PREVIOUS.items(),('1.0.0-rc.5','ea0010922b2631fffd4e95e770e166eb191d82d1'),
                           ('1.0.0-rc.5','b4487954c7dd6eba351084215cbe03a07f35c8a5'),
                           ('1.0.0-rc.5','aabc712ed401f201216a496ac4fb92a477a81b7f'),
                           ('1.0.0-rc.5','93ea9de541f3907adefd99d47a9a57f6e5547144'),
                           ('1.0.0-rc.5','3f7efb635fb81b9f7a585d1bf340c1e49b6e5bf2'),
                           ('1.0.0-rc.5','1df102da22eda48247ebd5e574060049afba8a7b'),
                           ('1.0.0-rc.5','0ce9097e6824fdf706f7171924f101322d9e6358'),
                           ('1.0.0-rc.5','e83e60546ca1efbef9f02523522786bb66ffc9d1'),
                           ('1.0.0-rc.5','43e308c29faf6b9cc2aa849676eeb3e5e566287f'),
                           ('1.0.0-rc.6','f2542aa5c4a74e7b7de812da2fbab5b51c0927e9'),
                           ('1.0.0-rc.6','2c1fd83ed75d77becfecee6fdd54d1d285689306'),
                           ('1.0.0-rc.6','eb9807f5aebac10a5d0bfc9e68ccff1c7cb69a6e'),
                           ('1.0.0-rc.6','3e2f9884a85ffcac8c67a467fec20d878a23d143'),
                           ('1.0.0-rc.6','a7b4d74961dc9a8e78dd49e55b11e644b4de1669'),
                           ('1.0.0-rc.7','f2c537f9be1021f7d347f7c0c751049764075566'),
                           ('1.0.0-rc.8','fa24ba3d1566b228b1f22ee3d38ee6394ebecc78'),
                           ('1.0.0-rc.9','1babc64d6bfafe5f4ebcf01b965d02db89a60da2'),
                           ('1.0.0-rc.10','8637e0b6f5d4ae4c91ad1e2ba04ac2300286a424')]
    def check(entry):
        version,commit=entry
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            home=root/'demo account'
            prior=root/'prior'
            home.mkdir()
            old=subprocess.check_output(['git','archive','--format=zip',commit],cwd=ROOT)
            with zipfile.ZipFile(io.BytesIO(old)) as archive:
                files=json.loads(archive.read('manifest.json'))['runtime']+['setup.py','manifest.json','LICENSE']
                archive.extractall(prior,members=files)
            env={k:v for k,v in os.environ.items() if k in ('PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','LANG','DISPLAY','XAUTHORITY')}
            env.update(HOME=str(home),USERPROFILE=str(home),TEMP=str(root),TMP=str(root),TMPDIR=str(root),
                       APPDATA=str(home/'AppData/Roaming'),XDG_CONFIG_HOME=str(home/'.config'),XDG_DATA_HOME=str(home/'.local/share'))
            mode='feed' if version in ('0.7.0-beta.3','1.0.0-rc.2') else 'bundle'
            if version=='1.0.0-rc.6' and json.loads((prior/'manifest.json').read_bytes())['build']==4:mode='interrupted'
            flags=['--desktop'] if desktop else []
            subprocess.run([exe,'-IB',Path(__file__).resolve(),src,prior,version,mode,*flags],env=env,check=True,timeout=210)

    # Each child has a separate home, prior release, temp tree and watcher.
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(check,cases))
    route='desktop' if desktop else 'CLI'
    print(f'{len(cases)} upgrade cases passed in {time.monotonic()-started:.1f}s ({jobs} workers, {route})')

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('src',type=Path)
    parser.add_argument('case',nargs='*',help=argparse.SUPPRESS)
    parser.add_argument('--desktop',action='store_true',help='Exercise actual windows and confirmation buttons. May take focus.')
    parser.add_argument('-j','--jobs',type=int,choices=range(1,5),default=1)
    args=parser.parse_args()
    if not args.case:main(args.src.resolve(),args.jobs,desktop=args.desktop)
    elif len(args.case)==3 and args.case[-1] in ('feed','bundle','interrupted'):
        trial(args.src.resolve(),Path(args.case[0]),*args.case[1:],desktop=args.desktop)
    else:parser.error('invalid upgrade trial')
