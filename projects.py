"""An installation owns one legacy root and independent, opt-in project stores.
Each process runs a single recorder context. No project switch mutates another context.
"""
import argparse,contextlib,importlib.util,json,os,re,subprocess,sys,time
from pathlib import Path

def entries(r):
    return r.read(r.HOME/'projects.json',{})

def directory(r,name):
    if not re.fullmatch('[a-z][a-z0-9_-]{0,31}',name) or name=='default':
        raise ValueError('Use a unique lowercase project name (1–32 characters)')
    home=r.HOME/'projects'/name
    if home.resolve()!=home:raise ValueError('Refusing linked storage')
    return home

def registered(r):
    return {'default':r.ROOT,**{key:Path(v['root']) for key,v in entries(r).items()}}

def select(r,cwd):
    if not cwd or not Path(cwd).is_absolute():return None
    path=Path(cwd).resolve()
    roots=registered(r)
    hits=[name for name,root in roots.items() if path.is_relative_to(root)]
    return hits[0] if len(hits)==1 else None

def bind(r,name,cfg=None):
    if name=='default':return r
    if cfg is None:cfg=entries(r).get(name)
    if not cfg:raise ValueError('Unknown project')
    store=directory(r,name)
    if not store.is_dir():raise ValueError('Missing project store')
    spec=importlib.util.spec_from_file_location('trail_project_'+name,r.BASE/'recorder.py')
    module=importlib.util.module_from_spec(spec)
    # Inherit executable paths only; the default remote and source policy must never leak.
    module.project_config=dict(cfg,home=str(store),scanner=str(r.SCANNER),python=r.CFG['python'],
                               gh='',git=r.GIT,repo='',repo_id=None)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module

def hooks(r,tx,remove=False):
    for cfg in entries(r).values():
        if not any(cfg.get(k) for k in r.extension('hooks').PROJECT_HOOKS) or cfg.get('archived'):continue
        root=Path(cfg['root'])
        if not root.is_dir() or [root.stat().st_dev,root.stat().st_ino]!=cfg['identity']:
            raise ValueError('Registered root unavailable or replaced')
        r.extension('hooks').update(dict(cfg,python=r.CFG['python']),r.BASE/'recorder.py',tx,remove)

def add(r,a):
    root=Path(a.path).expanduser().resolve(strict=True)
    records=entries(r)
    store=directory(r,a.name)
    if a.name in records or store.exists():raise ValueError('Project name in use')
    roots=[r.ROOT,r.HOME,r.BASE,*(Path(c['root']) for c in records.values())]
    if (not root.is_dir() or root==root.parent or root==Path.home() or
            any(root.is_relative_to(p) or p.is_relative_to(root) for p in roots)):
        raise ValueError('Choose a separate project, outside all registered roots and archives')
    for item in a.scope:
        if not r.host.scope_ok(root,item):
            raise ValueError('Invalid top-level scope')
    cfg=dict(root=str(root),scope=sorted(set(a.scope)),scope_types=r.scope.selected(root,a.scope,a.selection_check),identity=[root.stat().st_dev,root.stat().st_ino],
             codex=a.codex,claude=a.claude,gemini=a.gemini,antigravity=a.antigravity,deepseek=a.deepseek)
    r.scope.exclusions(cfg,a.exclude_file)
    with contextlib.ExitStack() as tx:
        store.mkdir(parents=True,mode=0o700)
        tx.callback(r.host.remove_tree,store)
        project=bind(r,a.name,cfg)
        r.extension('adapters').initial_readers(project,a)
        items=project.inventory()
        r.scope.validate_initial(project,items)
        project.snapshot('baseline','local','initial',initial=items)
        project.extension('report').build(project,None,store,True)
        r.extension('hooks').update(project.CFG,r.BASE/'recorder.py',tx)
        records[a.name]=cfg
        r.write(r.HOME/'projects.json',records)
        tx.pop_all()
    print('Local only',a.name,len(items),'files',store/'latest.html')
    if a.claude:print('Review .claude/settings.local.json and restart Claude Code.')
    if a.codex:print('Review the three project hooks in Codex.')

def overview(r,records):
    # All values come from installed state. Do not inspect source folders or invoke Git.
    rows=[]
    adapters=r.extension('adapters')
    for name,cfg in {'default':r.CFG,**records}.items():
        home=r.HOME if name=='default' else directory(r,name)
        beat=r.read(home/'heartbeat.json',{})
        health='running' if 0<=time.time()-beat.get('time',0)<16 else 'offline'
        if (any(home.glob('*.issue')) or (home/'reset.json').exists()
                or (health=='running' and beat.get('version')!=r.VERSION)):health='attention'
        if (home/'paused').exists():health='paused'
        if cfg.get('archived'):health='archived'
        hooks=[k for k in r.extension('hooks').PROJECT_HOOKS if cfg.get(k)]
        try:readers=adapters.readers(r,home)
        except (OSError,ValueError):
            readers={}
            if health not in ('paused','archived'):health='attention'
        optional=[k for k in adapters.OPTIONAL if k in readers or (k=='deepseek' and adapters.enabled(k,cfg))]
        seen={}
        for hook in hooks+[label for label,kind in adapters.LABELS.items() if kind in optional]:
            stamp=r.read(home/(hook+'.seen'),{}).get('time')
            if type(stamp) in (int,float) and 0<stamp<32503680000:seen[hook]=stamp
        rows.append(dict(name=name,root=cfg['root'],hooks=hooks,scope=cfg.get('scope_types') or dict.fromkeys(cfg['scope'],'unknown'),
                         exclusions=cfg.get('excluded_files',[]),clientEvents=seen,optionalClients=optional,
                         include_top=bool(cfg.get('include_top')),sync=bool(cfg.get('repo')),state=health,
                         files=len(r.read(home/'files.json',{})),mode=beat.get('mode'),
                         counts=beat.get('counts'),updated=beat.get('time'),build=beat.get('build'),
                         sources=bool(readers),lastChange=r.read(home/'last.json',{}).get('time'),
                         associated=(home/'association.json').is_file()))
    return rows

def main(r,argv):
    p=argparse.ArgumentParser(prog='projects')
    sub=p.add_subparsers(dest='op')
    sub.add_parser('list').add_argument('--json',action='store_true')
    new=sub.add_parser('add')
    new.add_argument('name')
    new.add_argument('path')
    new.add_argument('--selection-check',help=argparse.SUPPRESS)
    new.add_argument('--scope',action='append',required=True)
    new.add_argument('--exclude-file',action='append',help='Exclude an exact file under a selected folder, e.g. src/local.py')
    new.add_argument('--claude',action='store_true')
    new.add_argument('--gemini',action='store_true')
    new.add_argument('--antigravity',action='store_true')
    new.add_argument('--codex',action='store_true')
    new.add_argument('--sources',action='store_true')
    for key in r.extension('adapters').OPTIONAL:new.add_argument('--'+key,action='store_true')
    sub.add_parser('archive').add_argument('name')
    sub.add_parser('restore').add_argument('name')
    a=p.parse_args(argv)
    with r.lock('projects.lock'):
        if a.op=='add':return add(r,a)
        records=entries(r)
        if a.op=='restore':
            project=bind(r,a.name)
            if not project.CFG.get('archived'):raise ValueError('Expected an archived project')
            project.inventory()
            with contextlib.ExitStack() as tx,project.lock('capture.lock'):
                r.extension('hooks').update(project.CFG,r.BASE/'recorder.py',tx)
                records[a.name].pop('archived')
                if not records[a.name].pop('paused_before_archive',False):
                    project.write(project.HOME/'resumed.json',dict(since=int(time.time()*1000)))
                    (project.HOME/'paused').unlink(missing_ok=True)
                    tx.callback((project.HOME/'paused').touch)
                r.write(r.HOME/'projects.json',records)
                tx.pop_all()
            return
        if a.op=='archive':
            project=bind(r,a.name)
            if project is r or project.CFG.get('archived'):raise ValueError('Expected an active additional project')
            with contextlib.ExitStack() as tx,project.lock('capture.lock'):
                if (project.HOME/'paused').exists():records[a.name]['paused_before_archive']=True
                else:
                    (project.HOME/'paused').touch()
                    tx.callback((project.HOME/'paused').unlink)
                if any(project.CFG.get(k) for k in r.extension('hooks').PROJECT_HOOKS):
                    root=project.ROOT
                    if [root.stat().st_dev,root.stat().st_ino]!=project.CFG['identity']:raise ValueError('Root replaced')
                    r.extension('hooks').update(project.CFG,r.BASE/'recorder.py',tx,True)
                records[a.name]['archived']=True
                r.write(r.HOME/'projects.json',records)
                tx.pop_all()
            print('Archive retained',project.HOME)
            return
        rows=overview(r,records)
        if getattr(a,'json',False):return print(json.dumps(rows,ensure_ascii=False))
        for row in rows:
            print(row['name'],row['state'],'private sync' if row['sync'] else 'local',row['root'])

class Workers:
    """One watcher per extra root. Reconcile on the existing monitor heartbeat."""
    def __init__(self,r):
        self.r=r
        self.children={}
        self.next=0
    def tick(self):
        if (self.r.HOME/'uninstalled').exists() or (self.r.HOME/'stop.request').exists():return False
        if time.monotonic()<self.next or (self.r.HOME/'maintenance').exists():return True
        self.next=time.monotonic()+3
        r=self.r
        try:
            records=entries(r)
            for name,child in list(self.children.items()):
                if child.poll() is not None:self.children.pop(name)
            for name,cfg in records.items():
                if name in self.children or cfg.get('archived'):continue
                directory(r,name)
                self.children[name]=subprocess.Popen([r.CFG['python'],'-IB',str(r.BASE/'recorder.py'),
                    '--project',name,'watch-worker',str(os.getpid())],stdin=subprocess.DEVNULL)
            r.notice('projects')
        except (OSError,ValueError,KeyError) as exc:r.notice('projects',exc)
        return True
    def close(self):
        # A cooperative stop is visible to all project workers. Keep watch.lock
        # until their current writes finish. The controller bounds its own wait.
        draining=(self.r.HOME/'stop.request').exists()
        for child in self.children.values():
            if draining:
                child.wait()
                continue
            try:child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=5)

def parent_edit(r,kind,event):
    """Use only an explicit scoped target. Never register the outer conversation."""
    pair=r.extension('associations').target(event)
    if not pair:return
    cwd=Path(event['cwd'])
    if '..' in cwd.parts or cwd.resolve()!=cwd:return
    hits=[key for key,root in registered(r).items() if root.is_relative_to(cwd) and pair[0].is_relative_to(root)]
    if len(hits)!=1:return
    target=bind(r,hits[0])
    with target.extension('adapters').permission(target,kind) as allowed:
        if not allowed:return
        try:target.extension('associations').hook(target,kind,event,outer=True)
        except Exception as exc:target.notice('association',exc)

def dispatch(r,args):
    adapters=r.extension('adapters')
    if args[:1]==['projects']:return main(r,args[1:])
    if args and args[0] in adapters.CLIENTS and adapters.CLIENTS[args[0]].delivery=='hook':
        if (r.HOME/'uninstalled').exists() or (r.HOME/'maintenance').exists():return
        try:
            event=adapters.hook(args[0],json.load(sys.stdin.buffer),os.environ)
            name=select(r,event.get('cwd'))
            if not name:return parent_edit(r,args[0],event)
            target=bind(r,name)
            if args[0] in ('gemini','antigravity'):
                event=adapters.google_round(target,args[0],event)
                if not event:return
            if not target.CFG.get('archived'):
                with adapters.permission(target,args[0]) as allowed:
                    if allowed:target.record(args[0],event)
        except (OSError,ValueError,KeyError,TypeError,AttributeError):return
        finally:
            if args[0] in ('gemini','antigravity'):print('{}')
        return
    implicit=False
    if args[:1]==['--project']:
        if len(args)<2:raise ValueError('Expected project name')
        name=args[1]
        args=args[2:]
    elif args[:1] and args[0] in ('watch','start','stop'):name='default'
    else:
        implicit=True
        name=select(r,Path.cwd())
        if not name:name='default'
    target=bind(r,name)
    if (implicit and args and args[0] not in ('status','-h','--help') and args!=['clients']
            and not target.accepts_directory(Path.cwd())):
        raise ValueError('Outside the selected folders. Use --project default or --project NAME.')
    if (target.HOME/'reset.json').exists():
        with target.lock('capture.lock'):pass
    if target.CFG.get('archived') and args[:1] not in ([],['status'],['tree'],['collab'],['log'],['report'],['diff'],['analyze'],['tasks'],['quality'],['timeline']):
        raise ValueError('Archived project')
    if args[:1]==['watch-worker']:
        if name=='default' or len(args)!=2 or os.getppid()!=int(args[1]):return
        parent=int(args[1])
        def live():
            if os.getppid()!=parent or any((r.HOME/f).exists() for f in ('stop.request','uninstalled','maintenance')):return False
            if r.host.WINDOWS and not r.host.running(r.HOME):return False
            return not entries(r).get(name,{'archived':True}).get('archived')
        with target.lock('watch.lock'):
            if live():target.extension('monitor').run(target,live)
        return
    if args[:1]==['watch'] and name!='default':raise ValueError('Use watch once for all projects')
    target.command(args)
