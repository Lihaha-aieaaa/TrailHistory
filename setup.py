"""TrailHistory multi-project installer. Run with Python 3.10+."""
import contextlib,time,shutil
import argparse,importlib.util,json,os,plistlib,re,shlex,subprocess,sys,tempfile
from pathlib import Path
os.umask(0o077)
src=Path(__file__).resolve().parent

def bundled(name):
    spec=importlib.util.spec_from_file_location(name,src/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

host=bundled('host')
remote=bundled('remote')
scope=bundled('scope')
catalog=bundled('adapters')
updater=bundled('update')
home=Path.home()
base=home/'.local/share/trail-history'
binary=home/'.local/bin'/('trail-history.cmd' if host.WINDOWS else 'trail-history')
label='org.local.trail-history'
plist=home/'Library/LaunchAgents'/(label+'.plist')
domain='gui/'+str(os.getuid()) if host.MAC else None
runtime=base/'recorder.py'
command=base/'run'
manifest=json.loads((src/'manifest.json').read_text())
def require(ok,message):
    if not ok:raise SystemExit(message)
def launch(*args):
    subprocess.run(['/bin/launchctl',*args],check=True)
def loader(folder=None,cfg=None):
    spec=importlib.util.spec_from_file_location('trail',(folder or base)/'recorder.py')
    r=importlib.util.module_from_spec(spec)
    if cfg is not None:r.project_config=cfg
    sys.modules[spec.name]=r
    spec.loader.exec_module(r)
    return r
def job(cfg):
    return plistlib.dumps(dict(Label=label,ProgramArguments=[cfg['python'],'-IB',str(runtime),'watch'],
        RunAtLoad=True,KeepAlive=True,ThrottleInterval=30,EnvironmentVariables={'PATH':'/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin'}))
def atomic(path,data,mode=0o600):
    f=tempfile.NamedTemporaryFile(dir=path.parent,delete=False)
    try:
        with f:f.write(data)
        os.chmod(f.name,mode)
        os.replace(f.name,path)
    finally:Path(f.name).unlink(missing_ok=True)

def replace(tx,path,data,mode=0o600):
    require(not host.linked(path),'Refusing linked file '+path.name)
    if path.exists():tx.callback(atomic,path,path.read_bytes(),path.stat().st_mode&0o777)
    else:tx.callback(path.unlink,missing_ok=True)
    atomic(path,data,mode)

def active():
    return subprocess.run(['/bin/launchctl','print',domain+'/'+label],capture_output=True).returncode==0

def stop():
    if active():launch('bootout',domain+'/'+label)

def health(r,since):
    expected=r.build_id()
    for _ in range(60):
        beat=r.cached(base/'heartbeat.json',{})
        if (type(beat.get('time')) in (int,float) and beat['time']>=since and beat.get('build')==expected
            and beat.get('version')==r.VERSION and type(beat.get('pid')) is int and beat['pid']>0):
            os.kill(beat['pid'],0)
            return
        time.sleep(.2)
    raise RuntimeError('Background service did not load this build')

def start(tx,r):
    require(not active(),'LaunchAgent name in use')
    since=time.time()
    launch('bootstrap',domain,str(plist))
    tx.callback(stop)
    health(r,since)

def install_libraries(dest,tx):
    """Ship offline dependencies with full installers. Source-only updates leave them alone."""
    libs=src/'vault-libs-1'
    target=dest/libs.name
    if dest==src or not libs.is_dir():return
    require(libs.resolve()==libs and all(not host.linked(p) for p in libs.rglob('*')),'Linked crypto package')
    if not os.path.lexists(target):
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            staged=Path(tmp)/libs.name
            shutil.copytree(libs,staged)
            staged.rename(target)
            tx.callback(host.remove_tree,target)
        return
    require(target.is_dir() and target.resolve()==target,'Invalid crypto package')
    # Older or interrupted installations may still have a partial directory.
    # Repair only shipped components, keeping unrelated files and undoing
    # each change if the subsequent watcher/install verification fails.
    for item in sorted(libs.rglob('*')):
        if '__pycache__' in item.parts:continue
        out=target/item.relative_to(libs)
        require(not host.linked(out) and out.resolve()==out,'Linked crypto component')
        if item.is_dir():
            if not out.exists():
                out.mkdir(mode=0o700)
                tx.callback(out.rmdir)
            require(out.is_dir(),'Invalid library directory')
        else:
            data=item.read_bytes()
            if out.exists():
                host.regular_file(out)
                if out.read_bytes()==data:continue
            replace(tx,out,data)

def install_files(cfg,tx,upgrade=False,folder=None):
    dest=folder or base
    # Install dependencies before switching the entry point. Hold new grants
    # in memory until verification (including the remote check) has succeeded.
    for name in [*(n for n in manifest['runtime'] if n!='recorder.py'),'recorder.py','setup.py']:
        require(Path(name).name==name,'Invalid manifest')
        if (name=='gitleaks.toml' and upgrade) or src==dest:continue
        replace(tx,dest/name,(src/name).read_bytes())
    install_libraries(dest,tx)
    cfg.update(version=manifest['version'],schema=1)
    cfg.pop('updates',None)  # Old launchers must not treat this as renewed consent.
    replace(tx,dest/'manifest.json',(src/'manifest.json').read_bytes())
    if not upgrade:replace(tx,dest/'settings.json',json.dumps(cfg).encode())
    replace(tx,dest/'LICENSE',(src/'LICENSE').read_bytes())
    if host.WINDOWS:
        # The entrypoint is relative to .local/bin and does not need symlink privileges.
        data=b'@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n'+('"'+cfg['python'].replace('%','%%')+'" -IB "%~dp0..\\share\\trail-history\\recorder.py" %*\r\n').encode()
    else:
        cmd=shlex.join([cfg['python'],'-IB',str(runtime)])
        data=('#!/bin/sh\nexec '+cmd+' "$@"\n').encode()
    replace(tx,dest/'run',data,0o700)
    r=loader(dest,cfg)
    require(r.VERSION==cfg['version'] and list(r.RUNTIME)==manifest['runtime'],'Runtime mismatch')
    for name in r.RUNTIME:
        if name.endswith('.py') and name!='recorder.py':r.extension(name[:-3])
    # Older updaters accept new Python modules but only one legacy .mjs file.
    # Materialize the separately versioned OpenCode adapter in the private runtime.
    replace(tx,dest/'opencode.mjs',r.extension('opencode_plugin').BRIDGE)
    return r

def owned():
    if host.WINDOWS:
        return not host.linked(binary) and binary.is_file() and binary.read_bytes()==command.read_bytes()
    return binary.is_symlink() and binary.readlink() in (runtime,command)

def restore_readers(r,tx):
    # Only the registered stores with optional readers need a cutoff. Do not
    # inspect project files or open any client history while restoring.
    registry=r.extension('projects')
    since=json.dumps(dict(since=int(time.time()*1000))).encode()
    for name,cfg in registry.entries(r).items():
        if cfg.get('archived'):continue
        store=registry.directory(r,name)
        if any((store/f).is_file() for f in ('sources.enabled','association.json')) and not (store/'paused').exists():
            replace(tx,store/'resumed.json',since)

def intent(op,restart,folder=None):
    state=dict(op=op,version=manifest['version'],build=manifest['build'],restart=restart)
    if op!='upgrade':state['policy']=updater.policy(folder or base,host)
    return json.dumps(state).encode()

def register(r,*,restoring=False,retry=False):
    cfg=r.CFG
    maintenance=base/'maintenance'
    marker=base/'uninstalled'
    present=os.path.lexists(binary)
    # Restore may follow a hard exit halfway through uninstall. Reuse only
    # this installation's unchanged registration, never another command.
    reuse=retry or restoring
    require(not present or (reuse and owned()),'Command already exists')
    with contextlib.ExitStack() as tx:
        if restoring:
            # Durable permission to restore a previously active project. This
            # also covers a hard exit between writing hooks and launching the job.
            if retry:
                resume=updater.pending(base,host)['restart']
            else:
                require(not os.path.lexists(maintenance),'Installation busy')
                with host.open_source(marker) as f:resume=f.read(8)==b'resume\n'
                replace(tx,maintenance,intent('restore',resume))
        if reuse:
            adapter=bundled('hooks')
            adapter.update(cfg,runtime,tx,retry=True)
            bundled('projects').hooks(r,tx,retry=True,adapter=adapter)
        else:
            r.extension('hooks').update(cfg,runtime,tx)
            r.extension('projects').hooks(r,tx)
        binary.parent.mkdir(parents=True,exist_ok=True)
        if not present:
            if host.WINDOWS:
                with binary.open('xb') as f:
                    tx.callback(binary.unlink)
                    f.write(command.read_bytes())
            else:
                binary.symlink_to(command)
                tx.callback(binary.unlink)
        if hasattr(r.extension('startup'),'shortcut'):r.extension('startup').shortcut(r,home,tx)
        if restoring and marker.exists():
            with host.open_source(marker) as f:previous=f.read(8)
            marker.unlink()
            tx.callback(atomic,marker,previous)
        if cfg.get('autostart'):
            startup=bundled('startup')
            path,data=startup.entry(home,cfg['python'],base)
            if reuse and os.path.lexists(path):
                require(not host.linked(path) and path.read_bytes()==data,'Login entry changed')
            else:startup.register(home,cfg,base,tx)
            host.background(r,'start')
            tx.callback(host.background,r,'stop')
        if not cfg['manual']:
            plist.parent.mkdir(parents=True,exist_ok=True)
            if reuse and os.path.lexists(plist):
                require(not host.linked(plist) and plist.read_bytes()==job(cfg),'LaunchAgent changed')
                stop()
            else:
                with plist.open('xb') as f:
                    tx.callback(plist.unlink)
                    f.write(job(cfg))
            start(tx,r)
        if restoring:restore_readers(r,tx)
        if retry and not restoring:bundled('projects').skip_offline_events(r)
        if restoring and resume:
            tx.callback((base/'paused').touch)
            r.command(['resume'])
        maintenance.unlink()
        tx.pop_all()

def installed(cfg):
    print('Installed:',binary,'\nProject:',cfg['root'],'\nSync:',cfg['repo'] or 'local only')
    if cfg['manual'] and not cfg.get('autostart'):print('Start in background:',binary,'start','\nRun in foreground:',binary,'watch')
    if cfg.get('opencode'):print('Review .opencode/plugins/trailhistory.js and reopen the project in OpenCode.')
    if cfg.get('claude'):print('Review .claude/settings.local.json and restart Claude Code.')
    if cfg['codex']:print('Inspect and trust the three project hooks in Codex.')
    if catalog.enabled('deepseek',cfg):
        print('DeepSeek Harness → Discover → Add index:',catalog.DEEPSEEK_INDEX)
        print('Manual alternative (register only once):',base/'bridge.mjs')
def install(a):
    root=Path(a.project).expanduser().resolve(strict=True)
    require(root.is_dir() and root!=home and root.parent!=root and not base.is_relative_to(root) and not root.is_relative_to(base),'Choose a project folder')
    require(not base.exists() and not base.is_symlink(),'An archive already exists. Use check or restore.')
    require(not binary.exists() and not binary.is_symlink() and not plist.exists() and not plist.is_symlink(),'Existing command or LaunchAgent')
    for item in a.scope:
        require(host.scope_ok(root,item),'Invalid top-level scope: '+item)
    cfg=dict(root=str(root),scope=sorted(set(a.scope)),scope_types=scope.selected(root,a.scope,a.selection_check),identity=[root.stat().st_dev,root.stat().st_ino],
        gh='',git=host.git_exe(),repo=a.github,repo_id=None,scanner=host.find_tool(a.scanner),python=sys.executable,
        manual=a.no_start or not host.MAC,**catalog.grants(a))
    scope.configure(cfg,a)
    if a.autostart:
        require(not host.MAC and not a.no_start,'Autostart is for Windows and Linux desktop installations')
        cfg['autostart']=True
    if a.updates:print('Automatic updates are disabled. Check for updates manually in Settings.')
    if a.github:remote.configure(cfg,a.github)
    # An incomplete executable or privacy preference must never look installed.
    # No project source is copied to the temporary staging directory.
    with tempfile.TemporaryDirectory(dir=base.parent,prefix='.trail-install-') as folder:
        staged=Path(folder)/'runtime'
        staged.mkdir(mode=0o700)
        with contextlib.ExitStack() as tx:
            r=install_files(cfg,tx,folder=staged)
            tx.pop_all()
        if a.no_prompts:r.extension('projects').set_prompts(r,False)
        r.extension('client_access').initial_readers(r,a)
        atomic(staged/'maintenance',intent('install',False,staged))
        require(not os.path.lexists(base),'An archive already exists')
        staged.rename(base)
    # Failure to acquire the lock does not confer ownership of another
    # process's files. Remove only this attempt's unpublished directory.
    created=base.lstat()
    rollback=False
    try:
        with host.locked(base/'setup.lock',timeout=0):
            try:
                r=loader()
                finish_install(r,r.inventory())
            except BaseException:
                rollback=True
                raise
    except BaseException:
        if (rollback and base.is_dir() and os.path.samestat(created,base.lstat())
                and (base/'maintenance').is_file() and not os.path.lexists(binary)):
            host.remove_tree(base)
        raise
    installed(cfg)

def finish_install(r,items,*,retry=False):
    print('Eligible files:',len(items))
    r.extension('projects').baseline(r,items,retry=retry)
    if r.CFG.get('repo'):remote.empty(r)
    if not (base/'latest.html').is_file():r.extension('report').build(r,None,base,True)
    register(r,retry=retry)

def uninstall(cfg):
    if cfg.get('autostart'):loader().extension('startup').unregister(home,cfg,base)
    if host.MAC and plist.exists():
        require(not plist.is_symlink() and plist.read_bytes()==job(cfg),'LaunchAgent changed. Inspect it manually.')
        stop()
        plist.unlink()
    if owned():binary.unlink()
    r=loader()
    with contextlib.ExitStack() as tx:
        r.extension('hooks').update(cfg,runtime,tx,True)
        r.extension('projects').hooks(r,tx,True)
        if hasattr(r.extension('startup'),'shortcut'):r.extension('startup').shortcut(r,home,tx,remove=True)
        tx.pop_all()
    print('Archive preserved and paused:',base,'\nRemove any manually registered DeepSeek plugin separately.')
def check_redaction(stores,folder):
    # Do not swap modules under a running worker. Older releases have no lock.
    path=folder/'redacting.lock'
    require(not host.linked(path),'Linked redaction lock')
    try:stores.enter_context(host.locked(path,timeout=0))
    except TimeoutError:raise SystemExit('本机正在清洗会话，请完成后再升级。') from None

def lock_store(stores,project):
    stores.enter_context(project.lock('readers.lock'))
    check_redaction(stores,project.HOME)
    stores.enter_context(project.lock('push.lock'))
    stores.enter_context(project.lock('capture.lock'))

def switch_command(target):
    with tempfile.TemporaryDirectory(dir=binary.parent) as tmp:
        link=Path(tmp)/'command'
        link.symlink_to(target)
        link.replace(binary)

@contextlib.contextmanager
def upgrading(cfg,state,manage):
    """Publish stop intent before draining. Open the gate only after the last undo succeeds."""
    path=base/'maintenance'
    prior=path.read_bytes() if state else None
    restart=False
    def mark(was_running):
        nonlocal restart
        restart=state['restart'] if state else was_running
        atomic(path,intent('upgrade',restart))
    if cfg['manual']:
        if manage or cfg.get('autostart') or state:
            host.stop_watcher(base,for_upgrade=True,before_stop=mark)
        else:mark(False)
    else:
        running=active()
        mark(running)
        if running:stop()
    tx=contextlib.ExitStack()
    try:
        yield tx,restart
        path.unlink()
    except BaseException:
        # An undo can fail too (e.g. ENOSPC). Keep the gate and do not start
        # a mixture of old and new modules in that case.
        tx.close()
        if prior is not None:atomic(path,prior)
        else:
            if restart:
                if cfg['manual']:host.background(loader(),'start')
                else:launch('bootstrap',domain,str(plist))
            path.unlink()
        raise
    tx.pop_all()

def upgrade(claude=False,github=None,expected=None,enable=(),*,manage=False,repairing=False):
    state=updater.check_repair(base,src,host)
    require(not os.path.lexists(base/'uninstalled'),'Restore before upgrading')
    require(not repairing or state,'No interrupted upgrade')
    if state:
        require(state['op']=='upgrade' and src!=base and not (github or enable or claude),
                'Use a complete installer to repair before applying new settings')
    cfg=json.loads((base/'settings.json').read_bytes())
    require(type(cfg.get('schema',0)) is int and cfg.get('schema',0) in (0,1) and
            updater.migratable(cfg.get('version','0.3.0'),manifest['version']),'Unsupported version')
    previous=base/'manifest.json'
    if previous.is_file():
        require(updater.revision(json.loads(previous.read_bytes()))<=updater.revision(manifest),
                'Use the same or a newer installer')
    require(owned(),'Restore before upgrading')
    if not cfg['manual']:
        require(not host.linked(plist) and plist.read_bytes()==job(cfg),'LaunchAgent changed')
    if github:
        require(not cfg.get('repo'),'Already bound to a repository')
        require(not any((base/p).exists() for p in ('undo-clear','reset-stage','reset.json')),
                'Resolve the existing recovery state before enabling remote sync')
        require(not (base/'history.git/shallow').exists(),'Cannot bind partial history')
        remote.configure(cfg,github,expected)
    with upgrading(cfg,state,manage) as (tx,restart):
        with host.locked(base/'watch.lock',timeout=4),host.locked(base/'projects.lock',timeout=4):
            # A hard exit can leave half of the installed modules at either
            # version. Only the full installer is trusted to resume migration.
            old=loader(src,dict(cfg,home=str(base))) if state else loader()
            old.host=host
            with contextlib.ExitStack() as stores:
                lock_store(stores,old)
                if github:
                    require(not scope.has_local_only_prompts(old),'Archive contains local-only prompts. Cannot enable remote sync.')
                if (base/'projects.json').exists():
                    registry=old.extension('projects')
                    records=registry.entries(old)
                    upgraded={}
                    for name,record in records.items():
                        project=registry.bind(old,name)
                        project.host=host
                        stores.enter_context(project.lock('watch.lock'))
                        lock_store(stores,project)
                        upgraded[name]=scope.migrate(record,project)
                    if upgraded!=records:replace(tx,base/'projects.json',json.dumps(upgraded).encode())
                cfg=scope.migrate(cfg,old)
                requested=set(enable)|({'claude'} if claude else set())
                added={key:True for key in requested if not cfg.get(key)}
                cfg.update(added)
                r=install_files(cfg,tx,True)
                r.extension('startup').shortcut(r,home,tx)
                if github:remote.empty(r)
                r.inventory()
                r.git('fsck','--no-dangling')
                with tempfile.TemporaryDirectory(dir=base) as tmp:
                    (Path(tmp)/'sample.py').write_text('x=1')
                    r.scan(Path(tmp))
                if host.WINDOWS:replace(tx,binary,command.read_bytes())
                elif binary.readlink()==runtime:
                    switch_command(command)
                    tx.callback(switch_command,runtime)
                if added:
                    # Only a fresh, explicit grant can adopt an exact hook left by
                    # an interruption just before the settings commit.
                    r.extension('hooks').update(dict(root=cfg['root'],python=cfg['python'],**added),runtime,tx,retry=True)
                # This is the only persistent grant change. It follows validation.
                replace(tx,base/'settings.json',json.dumps(cfg).encode())
        if restart:
            if cfg['manual']:
                host.background(r,'start')
                tx.callback(host.background,r,'stop')
            else:start(tx,r)
    print('Upgraded',r.VERSION,r.build_id(),'Restart any active DeepSeek client to reload the bridge.')

def repair():
    state=updater.check_repair(base,src,host)
    require(state,'No interrupted installation')
    require(src!=base,'Use a complete installer for recovery')
    if state['op']=='upgrade':return upgrade(manage=True,repairing=True)
    cfg=json.loads((base/'settings.json').read_bytes())
    require(updater.migratable(cfg['version'],state['version']),'Incomplete installation')
    r=loader()
    items=r.inventory()
    if state['op']=='restore':
        register(r,restoring=True,retry=True)
    else:
        require(not os.path.lexists(base/'uninstalled'),'Restore before installing')
        finish_install(r,items,retry=True)
    installed(r.CFG)

def main():
    host.cli_stdio()
    require(sys.platform in ('darwin','linux','win32') and sys.version_info>=(3,10),'Requires macOS, Linux or Windows and Python 3.10+')
    parser=argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='action',required=True)
    p=commands.add_parser('install')
    p.add_argument('project')
    scope.add_options(p)
    p.add_argument('--scanner',default='gitleaks')
    catalog.add_flags(p)
    p.add_argument('--github',default='',help='Auto-sync to an empty private OWNER/REPO')
    p.add_argument('--no-start',action='store_true')
    p.add_argument('--autostart',action='store_true',help='Start now and at desktop login (Windows / Linux XDG)')
    p.add_argument('--updates',action='store_true',help=argparse.SUPPRESS)
    u=commands.add_parser('upgrade')
    u.add_argument('--github')
    u.add_argument('--expected-id',type=int)
    u.add_argument('--enable',choices=catalog.hooks(),action='append',default=[])
    u.add_argument('--claude',action='store_true',help='Also enable Claude Code for the default project')
    u.add_argument('--manage-watcher',action='store_true',help=argparse.SUPPRESS)
    for command in ['check','uninstall','restore','repair']:commands.add_parser(command)
    a=parser.parse_args()
    if a.action=='install':
        base.parent.mkdir(parents=True,exist_ok=True)
        with host.locked(base.parent/'.trail-history-install.lock',timeout=0):return install(a)
    require(runtime.is_file(),'No installation')
    if a.action in ('upgrade','repair'):
        with host.locked(base/'setup.lock',timeout=0):
            if a.action=='repair':
                # A failed first install can only remove its directory after
                # dropping setup.lock on Windows. Exclude recovery until then.
                with host.locked(base.parent/'.trail-history-install.lock',timeout=0):return repair()
            return upgrade(a.claude,a.github,a.expected_id,a.enable,manage=a.manage_watcher)
    require(not os.path.lexists(base/'maintenance'),'Repair the interrupted installation first')
    require((base/'run').exists(),'Run setup.py upgrade first')
    if a.action in ('uninstall','restore'):
        with host.locked(base/'setup.lock',timeout=0):
            require(not os.path.lexists(base/'maintenance'),'Repair the interrupted installation first')
            r=loader()
            marker=base/'uninstalled'
            paused=base/'paused'
            require(not host.linked(marker) and not host.linked(paused),'Linked installation state')
            if a.action=='uninstall':
                if (base/'file_guard.py').is_file():r.extension('file_guard').before_shutdown(r)
                if r.CFG['manual']:host.stop_watcher(base)
                # Keep the original intent on retry. Old empty markers do not
                # establish that the user wanted recording to resume.
                if not marker.exists():atomic(marker,b'paused\n' if paused.exists() else b'resume\n')
                if not paused.exists():paused.touch(exist_ok=False)
                return uninstall(r.CFG)
            require(marker.is_file(),'Uninstall first')
            if not paused.exists():paused.touch(exist_ok=False)
            r.inventory()
            return register(r,restoring=True)
    r=loader()
    r.inventory()
    r.git('fsck','--no-dangling')
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        (Path(tmp)/'sample.py').write_text('x = 1')
        r.scan(Path(tmp))
    subprocess.run([r.CFG['python'],'-IB',str(runtime),'--project','default','status'],check=True)
    if not r.CFG['manual']:health(r,time.time()-15)
    print('Archive, scanner and source checks passed. Timeline:',base/'latest.html')
if __name__=='__main__':main()
