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
    def cmd(*args,fail=False,stdin=None):
        proc=subprocess.run(args,env=env,cwd=project,capture_output=True,timeout=90,input=stdin)
        if (proc.returncode!=0)!=fail:
            raise RuntimeError(str(args[-1])+' '+repr(proc.stdout+proc.stderr))
        return proc.stdout
    def read(name):
        path=store/name
        return json.loads(host.status_io(path,path.read_bytes))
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
    marker=b'OUTSIDE_SCOPE_SENTINEL_4935'
    (src/'.env').write_bytes(marker)
    (project/'outside.py').write_bytes(marker)
    (src/'local.py').write_bytes(marker)
    cmd(*setup,'install',project,'--scope','src','--exclude-file','src/local.py','--no-start')
    # A second handle must see real contention on precisely the same byte.
    import importlib.util
    spec=importlib.util.spec_from_file_location('platform_host',store/'host.py')
    host=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    with host.locked(store/'watch.lock',timeout=0):assert host.running(store)
    assert not host.running(store)
    if host.WINDOWS:
        # Upgrades can encounter a pre-1.0 process still using the CRT lock.
        import msvcrt
        with (store/'watch.lock').open('a+b') as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            assert host.running(store)
        assert not host.running(store)
    initial=head()
    # Exercise the platform's real replacement primitive, simulating only the
    # identity dialog. Never register anything outside this disposable project.
    cmd(sys.executable,'-IB',Path(__file__).resolve(),'--guard',store)
    assert head()==initial
    assert len(read('files.json'))==402
    assert 'src/local.py' not in read('files.json')
    update=[tool,'projects','update','default','--add-scope','scripts','--json']
    (project/'scripts').mkdir()
    plan=json.loads(cmd(*update,'--dry-run'))
    assert plan['retained']==['src'] and plan['added']==['scripts']
    assert json.loads(cmd(*update,'--apply','--selection-check',plan['selection_check']))['applied']
    assert read('settings.json')['excluded_files']==['src/local.py'] and head()==initial
    assert json.loads(cmd(tool,'--project','default','collaboration','--status'))=={'last_checks':[]}
    assert json.loads(cmd(tool,'--project','default','collaboration','--schema'))['type']=='object'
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
    # The real platform entrypoint must return only the selected file names, never a prompt or a URL.
    raw=cmd(*cli,'timeline','archive')
    nodes=json.loads(raw)['rows']
    assert marker not in raw and [node['label'] for node in nodes]==['V01','V00']
    # No Git step for a self-reported note. Only an explicit reveal reads its text.
    guide=json.loads(cmd(tool,'timeline','guide'))['text']
    assert '--project default milestone' in guide and str(home) not in guide and str(project) not in guide
    assert ('trail-history.cmd' in guide)==host.WINDOWS
    # Run the copied command, not just the underlying JSON writer. The home
    # directory contains a space and the recorded path needs UTF-8 on Windows.
    lines=guide.splitlines()
    i,=[i for i,line in enumerate(lines) if line.startswith('{')]
    note=json.loads(lines[i])
    note.update(file='src/地图 [1].py',client='codex',role='main',model='gpt-5.4',
                goal='调整渲染',why='渲染使用稳定的光线',check='not checked')
    lines[i]=json.dumps(note,ensure_ascii=False)
    if host.WINDOWS:
        import base64
        assert lines[i-3]=='& {' and lines[i+2]=='}'
        assert '$env:USERPROFILE/.local/bin/trail-history.cmd' in lines[i+1]
        script='\n'.join(lines[i-3:i+3])
        encoded=base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        output=cmd('powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',encoded)
    else:
        assert lines[i+1]=='TRAIL'
        output=cmd('/bin/sh','-c','\n'.join(lines[i-1:i+2])+'\n')
    receipt=json.loads(output)
    assert receipt['stored'] and receipt['id']==nodes[0]['id'] and head()==before
    assert json.loads(cmd(tool,'milestone',stdin=lines[i].encode()))['duplicate']
    assert '稳定的光线' in json.loads(cmd(tool,'timeline','context','--id',nodes[0]['id']))['text']
    assert '稳定的光线' not in str(json.loads(cmd(tool,'timeline','archive')))
    assert '稳定的光线'.encode() not in cmd(*git,'log','--format=%B')
    print('Copied collaboration command, scoped milestone writer, duplicate receipt and on-demand reveal OK')
    args=['--source','archive','--base',nodes[1]['id'],'--id',nodes[0]['id']]
    assert len(json.loads(cmd(*cli,'timeline','compare',*args))['files'])==3
    diff=json.loads(cmd(*cli,'timeline','patch',*args,'--file','src/地图 [1].py'))['text']
    assert '+n=2' in diff and '-n=1' in diff
    assert json.loads(cmd(*cli,'timeline','patch',*args,'--file','src/local.py'))['text']==''
    assert json.loads(cmd(*cli,'timeline','git'))['available'] is False
    # Use only local commits and ordinary files. Configuration and other paths must never appear.
    repo=[shutil.which('git'),'-c','user.name=Example','-c','user.email=test@localhost','-c','core.autocrlf=false']
    cmd(*repo,'init','-qb','main')
    for n in (1,2):
        (src/'branch.py').write_bytes(f'val={n}\n'.encode())
        cmd(*repo,'add','--','src/branch.py','src/local.py','outside.py')
        cmd(*repo,'commit','-qm',marker.decode())
    cmd(*repo,'branch','release/test','HEAD~1')
    observed=cmd(*cli,'timeline','git')
    assert all(k not in observed for k in [marker,b'outside.py',b'local.py'])
    graph=json.loads(observed)
    assert graph['refs']==['main','release/test'] and len(graph['rows'])==2,graph
    git_args=['--source','git','--id',graph['rows'][0]['id'],'--base',graph['rows'][1]['id']]
    assert json.loads(cmd(*cli,'timeline','compare',*git_args))['files']==['M\tsrc/branch.py']
    assert '+val=2' in json.loads(cmd(*cli,'timeline','patch',*git_args,'--file','src/branch.py'))['text']
    (src/'branch.py').unlink()
    assert head()==before
    print('Scope-safe native timeline, local branches, tree comparison and file patches OK')
    cfg=read('settings.json')
    cmd(*setup,'upgrade')
    cmd(*setup,'check')
    assert head()==before and cfg==read('settings.json')
    cmd(*cli,'storage')
    cmd(*cli,'report','--standalone')
    report=next((store/'reports').glob('*-source'))
    assert not any(marker in f.read_bytes() for f in report.rglob('*') if f.is_file())
    assert read('settings.json')['repo']==''
    analysis=json.loads(cmd(*cli,'analyze','--json'))
    assert analysis==json.loads((report/'versions.json').read_bytes())
    assert analysis['format']=='trailhistory.versions/3' and not analysis['actions']
    assert not analysis['collaboration']['rounds'] and (report/'checks.csv').is_file()
    assert json.loads(cmd(*cli,'actions'))=={} and not (store/'actions.json').exists()
    assert b'Content-Security-Policy' in (report/'index.html').read_bytes()
    assert b'id="language"' in (report/'index.html').read_bytes()
    tasks=json.loads(cmd(*cli,'tasks','--json'))
    assert tasks==json.loads((report/'tasks.json').read_bytes())
    assert tasks['unassigned']==[1] and not tasks['tasks']
    quality=json.loads(cmd(*cli,'quality','--json'))
    assert quality==json.loads((report/'quality.json').read_bytes())
    assert not quality['tasks'] and quality['unassigned_steps']==1
    assert json.loads(cmd(*cli,'adapters','--json'))['external']==[]
    assert json.loads(cmd(*cli,'adapters','--schema'))['additionalProperties'] is False
    assert not (store/'share').exists() and not (store/'sync.json').exists()
    if os.environ.get('GITHUB_ACTIONS')=='true':shutil.copytree(report,SRC/'exchange')
    out=root/'重放 demo'
    cmd(sys.executable,'-IB',report/'replay.py','--out',out)
    for path in src.iterdir():
        restored=out/'src'/path.name
        if path.name in ('.env','local.py','保护 sample.dat'):assert not restored.exists()
        else:assert restored.read_bytes()==path.read_bytes()
    assert not (out/'src/other.js').exists() and not (out/'outside.py').exists()
    # A separate CLI process starts the watcher, then exits. Check a second project too.
    other=root/'second'
    other.mkdir()
    sample=other/'second.py'
    sample.write_bytes(b'baseline')
    cmd(*cli,'projects','add','second',other,'--scope','second.py','--deepseek')
    assert '--project second milestone' in json.loads(cmd(tool,'--project','second','timeline','guide'))['text']
    # Explicitly bind one parent session to a third, isolated project. The other two remain untouched.
    import datetime
    nested=root/'nested sample'
    nested.mkdir()
    test_file=nested/'module.py'
    test_file.write_bytes(b'baseline\n')
    cmd(*cli,'projects','add','nested',nested,'--scope','module.py','--codex')
    link_cli=cli+['--project','nested','associations']
    session=home/'.codex/sessions/rollout-2026-example.jsonl'
    session.parent.mkdir(parents=True,exist_ok=True)
    def append(kind,**data):
        event=dict(timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(),type=kind,payload=data)
        with session.open('ab') as f:f.write(json.dumps(event).encode()+b'\n')
    append('session_meta',id='example',cwd=str(root))
    assert json.loads(cmd(*link_cli,'--link',session))['linked']
    cmd(tool,'start')
    try:
        assert b'already running' in cmd(tool,'start')
        content='current_value = build_value_from_previous_revision()\noutput = format_sample_for_expected_check(current_value)\n'
        append('response_item',type='message',role='user',content=marker.decode())
        append('response_item',type='custom_tool_call',name='exec',input=str(test_file)+'\n'+content)
        test_file.write_bytes(content.encode())
        sample.write_bytes(b'new')
        until=time.monotonic()+40
        page=store/'projects/second/latest.html'
        while 'second.py' not in page.read_text(encoding='utf-8'):
            if time.monotonic()>until:raise TimeoutError('secondary project watcher')
            time.sleep(.3)
        local=store/'projects/nested'
        page=local/'latest.html'
        while not page.is_file() or b'badge candidate' not in page.read_bytes():
            if time.monotonic()>until:raise TimeoutError('cross-directory session match')
            time.sleep(.3)
        matches=json.loads(cmd(*link_cli,'--list'))
        assert matches['checked']==matches['candidates']==len(matches['matches'])==1,matches
        entry=matches['matches'][0]
        assert entry['evidence']=='patch' and entry['session'].encode() in page.read_bytes()
        assert all(marker not in (local/p).read_bytes() for p in ('candidates.json','association.json','latest.html'))
        assert not (local/'links').exists() and head()==before
        assert not json.loads(cmd(*link_cli,'--forget'))['linked']
        assert entry['session'].encode() not in page.read_bytes()
        assert entry['commit']==json.loads((local/'last.json').read_bytes())['head']
        print('Scoped parent-session match, prompt exclusion and unlink OK')
    finally:
        cmd(tool,'stop')
    # Check project isolation and accidental selection of a parent conversation.
    secondary=store/'projects/second'
    other_cli=cli+['--project','second']
    event=dict(cwd=str(root),session_id='outer',turn_id='one',prompt=marker.decode(),hook_event_name='UserPromptSubmit')
    for kind,extra in [('codex',{}),('deepseek',dict(hook_event_name='PostToolUse',tool_name='edit',
            tool_input=dict(file_path=str(sample)),tool_response={'output':marker.decode()}))]:
        if extra:sample.write_bytes(b'changed')
        subprocess.run([*cli,kind],input=json.dumps(event|extra).encode(),env=env,cwd=root,check=True)
    assert not (secondary/'links').exists()
    assert marker not in cmd(*other_cli,'log')
    current=json.loads(cmd(*other_cli,'cleanup'))
    assert current['steps']==2 and current['local']
    cmd(*other_cli,'cleanup','clear','--confirm','incorrect',fail=True)
    cmd(*other_cli,'cleanup','clear','--confirm',current['head'],fail=True)
    # Inject platform consent only in this disposable process. A kill immediately
    # after a rename must leave the journal recoverable by an ordinary read.
    interaction="""import sys,os,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import recorder as r
target=r.extension('projects').bind(r,'second')
target.extension('owner_check').verify=lambda *args,**kwargs:True
cleanup=target.extension('cleanup')
state=cleanup.preview(target)
assert state['head']==sys.argv[2]
rename=Path.rename
def interrupt(source,dest):
    result=rename(source,dest)
    if source==target.HOME/'reset-stage/history.git':os._exit(77)
    return result
if sys.argv[3]=='kill':Path.rename=interrupt
op='clear' if sys.argv[3]=='clear' else 'trim'
print(json.dumps(cleanup.apply(target,state,op,1,1,object(),'zh')))"""
    fixture=[sys.executable,'-IB','-c',interaction,store]
    killed=subprocess.run([*fixture,current['head'],'kill'],cwd=project,env=env,timeout=45)
    assert killed.returncode==77 and (secondary/'reset.json').exists()
    assert current['head'][:12].encode() in cmd(*other_cli,'status')
    assert not any((secondary/name).exists() for name in ('reset.json','reset-stage','undo-clear'))
    remaining=json.loads(cmd(*fixture,current['head'],'trim'))
    assert remaining['steps']==1 and not remaining['backup'] and head()==before
    assert sample.read_bytes()==b'changed' and report.exists()
    result=json.loads(cmd(*fixture,remaining['head'],'clear'))
    assert result['backup'] is None and result['steps']==0 and head()==before
    assert not any((secondary/name).exists() for name in ('reset.json','reset-stage','undo-clear'))
    print('Read-only CLI, interrupted trim, project isolation and removal OK')
    # A declared tool cannot impersonate a built-in client or reach a different project.
    cmd(*other_cli,'adapters','--enable','editor')
    row=dict(format='trailhistory.event/1',adapter='editor',event='check',cwd=str(other),
             session='marker-id-not-for-export',turn='once',check='unittest',exit_code=0)
    for entry,packet,expected in ((cli,row|dict(cwd=str(project)),False),(other_cli,row|dict(cwd=str(project)),False),
                                 (other_cli,row|dict(adapter='codex'),False),(other_cli,row,True)):
        sent=subprocess.run([*entry,'ingest'],input=json.dumps(packet).encode(),env=env,cwd=project,capture_output=True,timeout=45)
        assert (sent.returncode==0)==expected
        if expected:assert json.loads(sent.stdout)['status']=='recorded'
    review=json.loads(cmd(*other_cli,'quality','--json'))
    assert review['tasks'][0]['feedback']['unclear']==[1] and not review['tasks'][0]['privacy']['reviewed']
    assert b'marker-id-not-for-export' not in cmd(*other_cli,'analyze','--json')
    cmd(*other_cli,'adapters','--disable','editor')
    # A new empty source folder must be transportable even before its first edit.
    fresh=root/'fresh'
    (fresh/'src').mkdir(parents=True)
    cmd(*cli,'projects','add','fresh',fresh,'--scope','src')
    initial_store=store/'projects/fresh/history.git'
    cmd(git[0],'--git-dir='+str(initial_store),'fsck','--full','--no-dangling')
    assert not cmd(git[0],'--git-dir='+str(initial_store),'ls-tree','-r','main')

    cmd(*setup,'uninstall')
    assert not tool.exists() and head()==before
    cmd(*setup,'restore')
    assert b'Enabled' in cmd(tool,'status') and head()==before
    cmd(*setup,'uninstall')
    print('402 files, change batch, lock, upgrade, offline replay, background multi-project capture, crash recovery, segmented removal and restore OK')

def guard(store):
    import importlib.util
    from unittest.mock import patch
    assert store==Path.home()/'.local/share/trail-history' and Path.home().name=='sample account'
    spec=importlib.util.spec_from_file_location('recorder',store/'recorder.py')
    r=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=r
    spec.loader.exec_module(r)
    assert r.ROOT==Path.cwd() and r.ROOT.parent==Path.home().parent
    file=r.ROOT/'src/保护 sample.dat'
    file.write_bytes(b'preserve')
    manager=r.extension('file_guard').Manager(r,'zh')
    def current():return manager.load()['items'][0]
    window=object()
    with patch.object(r.extension('owner_check'),'verify',return_value=True) as check:
        key=manager.protect(file,window)
        file.write_bytes(b'changed')
        row=current()
        assert row['unread'] and row['watching']
        check.return_value=False
        try:manager.restore(key,row['revision'],window)
        except ValueError:pass
        else:raise AssertionError('Denied restoration was accepted')
        assert file.read_bytes()==b'changed'
        check.return_value=True
        manager.restore(key,row['revision'],window)
        assert file.read_bytes()==b'preserve' and current()['previous']
        manager.remove(key,current()['revision'],window)
        assert not current()['watching']
        manager.purge(key,current()['revision'],window)
        assert not manager.load()['items'] and file.read_bytes()==b'preserve'
        assert check.call_count==5

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--guard':guard(Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory() as tmp:run(Path(tmp).resolve())
