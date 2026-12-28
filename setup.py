"""TrailHistory multi-project installer. Run with Python 3.10+."""
import contextlib,time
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
def loader():
    spec=importlib.util.spec_from_file_location('trail',runtime)
    r=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=r
    spec.loader.exec_module(r)
    return r
def job(cfg):
    return plistlib.dumps(dict(Label=label,ProgramArguments=[cfg['python'],'-IB',str(runtime),'watch'],
        RunAtLoad=True,KeepAlive=True,ThrottleInterval=30,EnvironmentVariables={'PATH':'/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin'}))
def atomic(path,data,mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
    os.chmod(f.name,mode)
    os.replace(f.name,path)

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

def install_files(cfg,tx,upgrade=False):
    for name in [*manifest['runtime'],'setup.py','manifest.json']:
        require(Path(name).name==name,'Invalid manifest')
        if (name=='gitleaks.toml' and upgrade) or src==base:continue
        replace(tx,base/name,(src/name).read_bytes())
    cfg.update(version=manifest['version'],schema=1)
    replace(tx,base/'settings.json',json.dumps(cfg).encode())
    replace(tx,base/'LICENSE',(src/'LICENSE').read_bytes())
    if host.WINDOWS:
        # The entrypoint is relative to .local/bin and does not need symlink privileges.
        data=b'@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n'+('"'+cfg['python'].replace('%','%%')+'" -IB "%~dp0..\\share\\trail-history\\recorder.py" %*\r\n').encode()
    else:
        cmd=shlex.join([cfg['python'],'-IB',str(runtime)])
        data=('#!/bin/sh\nexec '+cmd+' "$@"\n').encode()
    replace(tx,command,data,0o700)
    r=loader()
    require(r.VERSION==cfg['version'] and list(r.RUNTIME)==manifest['runtime'],'Runtime mismatch')
    for name in r.RUNTIME:
        if name.endswith('.py') and name!='recorder.py':r.extension(name[:-3])
    # Older updaters accept new Python modules but only one legacy .mjs file.
    # Materialize the separately versioned OpenCode adapter in the private runtime.
    replace(tx,base/'opencode.mjs',r.extension('opencode_plugin').BRIDGE)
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

def register(r,*,restoring=False):
    cfg=r.CFG
    require(not binary.exists() and not binary.is_symlink(),'Command already exists')
    with contextlib.ExitStack() as tx:
        r.extension('hooks').update(cfg,runtime,tx)
        r.extension('projects').hooks(r,tx)
        binary.parent.mkdir(parents=True,exist_ok=True)
        if host.WINDOWS:
            with binary.open('xb') as f:
                tx.callback(binary.unlink)
                f.write(command.read_bytes())
        else:
            binary.symlink_to(command)
            tx.callback(binary.unlink)
        if hasattr(r.extension('startup'),'shortcut'):r.extension('startup').shortcut(r,home,tx)
        if restoring:
            # Watchers reject 'uninstalled'. Allow only their heartbeat while
            # paused + maintenance still gate hooks, sources and other workers.
            marker=base/'uninstalled'
            maintenance=base/'maintenance'
            require(not maintenance.exists() and not host.linked(maintenance),'Installation busy')
            with host.open_source(marker) as f:resume=f.read(8)==b'resume\n'
            marker.rename(maintenance)
            tx.callback(maintenance.rename,marker)
        if cfg.get('autostart'):
            r.extension('startup').register(home,cfg,base,tx)
            host.background(r,'start')
            tx.callback(host.background,r,'stop')
        if not cfg['manual']:
            plist.parent.mkdir(parents=True,exist_ok=True)
            with plist.open('xb') as f:
                tx.callback(plist.unlink)
                f.write(job(cfg))
            start(tx,r)
        if restoring:
            restore_readers(r,tx)
            if resume:
                tx.callback((base/'paused').touch)
                r.command(['resume'])
            maintenance.unlink()
        tx.pop_all()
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
    scope.exclusions(cfg,a.exclude_file)
    if a.autostart:
        require(not host.MAC and not a.no_start,'Autostart is for Windows and Linux desktop installations')
        cfg['autostart']=True
    if a.updates:cfg['updates']=True
    if a.github:remote.configure(cfg,a.github)
    base.mkdir(parents=True,mode=0o700)
    try:
        with contextlib.ExitStack() as tx:
            r=install_files(cfg,tx)
            tx.pop_all()
        r.extension('client_access').initial_readers(r,a)
        items=r.inventory()
        scope.validate_initial(r,items)
        print('Eligible files:',len(items))
        r.snapshot('baseline','local','initial',initial=items)
        if a.github:remote.empty(r)
        r.extension('report').build(r,None,base,True)
        register(r)
    except BaseException:
        host.remove_tree(base)
        raise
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

def upgrade(claude=False,github=None,expected=None,enable=()):
    cfg=json.loads((base/'settings.json').read_text())
    require(cfg.get('schema',0) in (0,1) and cfg.get('version','0.3.0') in ('0.3.0','0.4.0','0.5.0','0.5.1','0.6.0','0.6.1','0.7.0-beta.1','0.7.0-beta.2','0.7.0-beta.3','0.7.0-beta.4','0.7.0-beta.5','0.7.0-beta.6','0.7.0','0.8.0','0.9.0','1.0.0-rc.1','1.0.0-rc.2','1.0.0-rc.3','1.0.0-rc.4',manifest['version']),'Unsupported version')
    require(owned(),'Restore before upgrading')
    if not cfg['manual']:
        require(not plist.is_symlink() and plist.read_bytes()==job(cfg),'LaunchAgent changed')
    if github:
        require(not cfg.get('repo'),'Already bound to a repository')
        require(not any((base/p).exists() for p in ('undo-clear','reset-stage','reset.json')),
                'Resolve the existing recovery state before enabling remote sync')
        require(not (base/'history.git/shallow').exists(),'Cannot bind partial history')
        remote.configure(cfg,github,expected)
    paused=base/'paused'
    already_paused=paused.exists()
    with contextlib.ExitStack() as tx:
        maintenance=base/'maintenance'
        maintenance.touch()
        tx.callback(maintenance.unlink,missing_ok=True)
        if not paused.exists():
            paused.touch()
            tx.callback(paused.unlink,missing_ok=True)
        if not cfg['manual'] and active():
            stop()
            tx.callback(launch,'bootstrap',domain,str(plist))
        with host.locked(base/'watch.lock',timeout=4):
            old=loader()
            # Keep each archive's own journal format, but recover under the
            # installer's locks and read-only cleanup before swapping files.
            old.host=host
            with contextlib.ExitStack() as stores,old.lock('push.lock'),old.lock('capture.lock'):
                check_redaction(stores,base)
                if (base/'projects.json').exists():
                    registry=old.extension('projects')
                    records=registry.entries(old)
                    upgraded={}
                    for name,record in records.items():
                        project=registry.bind(old,name)
                        project.host=host
                        check_redaction(stores,project.HOME)
                        for key in ('watch.lock','push.lock','capture.lock'):
                            stores.enter_context(project.lock(key))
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
                if added:r.extension('hooks').update(dict(root=cfg['root'],python=cfg['python'],**added),runtime,tx)
                r.git('fsck','--no-dangling')
                with tempfile.TemporaryDirectory(dir=base) as tmp:
                    (Path(tmp)/'sample.py').write_text('x=1')
                    r.scan(Path(tmp))
                if host.WINDOWS:replace(tx,binary,command.read_bytes())
                elif binary.readlink()==runtime:
                    binary.unlink()
                    tx.callback(binary.symlink_to,runtime)
                    binary.symlink_to(command)
                    tx.callback(binary.unlink)
        if not cfg['manual']:start(tx,r)
        maintenance.unlink()
        if not already_paused:paused.unlink()
        tx.pop_all()
    print('Upgraded',r.VERSION,r.build_id(),'Restart any active DeepSeek client to reload the bridge.')

def main():
    host.cli_stdio()
    require(sys.platform in ('darwin','linux','win32') and sys.version_info>=(3,10),'Requires macOS, Linux or Windows and Python 3.10+')
    parser=argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='action',required=True)
    p=commands.add_parser('install')
    p.add_argument('project')
    p.add_argument('--selection-check',help=argparse.SUPPRESS)
    p.add_argument('--scope',action='append',required=True,help='One top-level source folder or file. Repeatable.')
    p.add_argument('--exclude-file',action='append',help='Exclude an exact file under a selected folder, e.g. src/local.py')
    p.add_argument('--scanner',default='gitleaks')
    catalog.add_flags(p)
    p.add_argument('--github',default='',help='Auto-sync to an empty private OWNER/REPO')
    p.add_argument('--no-start',action='store_true')
    p.add_argument('--autostart',action='store_true',help='Start now and at desktop login (Windows / Linux XDG)')
    p.add_argument('--updates',action='store_true',help='Allow checked updates at login or launcher startup')
    u=commands.add_parser('upgrade')
    u.add_argument('--github')
    u.add_argument('--expected-id',type=int)
    u.add_argument('--enable',choices=catalog.hooks(),action='append',default=[])
    u.add_argument('--claude',action='store_true',help='Also enable Claude Code for the default project')
    for command in ['check','uninstall','restore']:commands.add_parser(command)
    a=parser.parse_args()
    if a.action=='install':return install(a)
    require(runtime.is_file(),'No installation')
    if a.action=='upgrade':
        with host.locked(base/'setup.lock',timeout=0):
            cfg=json.loads((base/'settings.json').read_bytes())
            restart=cfg.get('autostart') and host.stop_watcher(base,for_upgrade=True)
            try:return upgrade(a.claude,a.github,a.expected_id,a.enable)
            finally:
                if restart:host.background(loader(),'start')
    require((base/'run').exists(),'Run setup.py upgrade first')
    if a.action in ('uninstall','restore'):
        with host.locked(base/'setup.lock',timeout=0):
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
            require(marker.is_file() and paused.is_file() and not plist.exists() and not plist.is_symlink(),'Uninstall first')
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
