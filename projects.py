"""An installation owns one legacy root and independent, opt-in project stores.
Each process runs a single recorder context. No project switch mutates another context.
"""
import argparse,contextlib,hashlib,importlib.util,json,os,re,subprocess,sys,tempfile,time
from collections import Counter
from pathlib import Path

def project_name(r):
    return r.HOME.name if r.HOME.parent==r.BASE/'projects' else 'default'

def project_key(name,root):
    """Same local route as ModelTarget.projectKey. Short badges are display-only."""
    return hashlib.sha256((name+'\0'+str(root)).encode('utf-8')).hexdigest()[:24]

def badges(keys):
    if len(keys)<2:return {}
    result={}
    for size in range(6,25,2):
        counts=Counter(key[:size] for key in keys.values())
        for name,key in keys.items():
            if name not in result and counts[key[:size]]==1:result[name]=key[:size].upper()
        if len(result)==len(keys):break
    return result

def project_codes(default,records):
    roots={'default':default,**{name:cfg['root'] for name,cfg in records.items()}}
    return badges({name:project_key(name,root) for name,root in roots.items()})

def display_title(root,code):
    return (f'[{code}] ' if code else '')+Path(root).name

def panel_title(r):
    records=r.read(r.BASE/'projects.json',{})
    if not records:return r.ROOT.name
    default=r.ROOT if r.HOME==r.BASE else r.read(r.BASE/'settings.json')['root']
    return display_title(r.ROOT,project_codes(default,records).get(project_name(r)))

def command_prefix(r):
    """A copyable, explicitly scoped command with no absolute path or user content."""
    project=project_name(r)
    if not re.fullmatch('[a-z][a-z0-9_-]{0,31}',project):raise ValueError('Invalid project')
    # The old per-user installation uses a different command. Never interpolate
    # an absolute path, a client-provided string or any archived data.
    cmd='trail-history'
    if not r.host.WINDOWS and r.BASE.name!=cmd and re.fullmatch('[a-z][a-z0-9-]{0,31}',r.BASE.name):
        entry=Path.home()/'.local/bin'/r.BASE.name
        if entry.is_symlink() and entry.resolve()==r.BASE/'recorder.py':cmd=r.BASE.name
    entry=('& "$env:USERPROFILE/.local/bin/'+cmd+'.cmd"') if r.host.WINDOWS else '"$HOME/.local/bin/'+cmd+'"'
    return entry+' --project '+project

def entries(r):
    return r.read(r.HOME/'projects.json',{})

def set_prompts(r,enabled):
    """Finish in-flight transcript reads before reporting a consent change."""
    marker=r.HOME/'prompts.disabled'
    with r.lock('readers.lock'),r.lock('capture.lock'):
        if enabled:
            if not os.path.lexists(marker):return
            # Do not backfill queued reader prompts received while recording was off.
            r.write(r.HOME/'prompts.since',dict(ms=time.time_ns()//1_000_000))
            marker.unlink()
        elif not os.path.lexists(marker):marker.touch(mode=0o600,exist_ok=False)

def prompts(r,args):
    if args.on or args.off:set_prompts(r,args.on)
    print('Prompt recording:', 'off' if os.path.lexists(r.HOME/'prompts.disabled') else 'on')
    if args.off:print('Session redaction and draft sending paused for this project. Sessions received while disabled stay excluded from sharing.')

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

def bind(r,name,cfg=None,*,staged=None):
    if name=='default' and cfg is None:return r
    if cfg is None:cfg=entries(r).get(name)
    if not cfg:raise ValueError('Unknown project')
    store=r.HOME if name==project_name(r) else staged or directory(r,name)
    if not store.is_dir():raise ValueError('Missing project store')
    spec=importlib.util.spec_from_file_location('trail_project_'+name,r.BASE/'recorder.py')
    module=importlib.util.module_from_spec(spec)
    # Inherit executable paths only; the default remote and source policy must never leak.
    module.project_config=cfg if name=='default' else dict(cfg,home=str(store),scanner=str(r.SCANNER),
        python=r.CFG['python'],gh='',git=r.GIT,repo='',repo_id=None)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module

def hooks(r,tx,remove=False,*,retry=False,adapter=None):
    adapter=adapter or r.extension('hooks')
    for cfg in entries(r).values():
        if not any(cfg.get(k) for k in adapter.PROJECT_HOOKS) or cfg.get('archived'):continue
        root=Path(cfg['root'])
        if not root.is_dir() or [root.stat().st_dev,root.stat().st_ino]!=cfg['identity']:
            raise ValueError('Registered root unavailable or replaced')
        adapter.update(dict(cfg,python=r.CFG['python']),r.BASE/'recorder.py',tx,remove,retry=retry)

def baseline(project,items,*,retry):
    """Resume after a hard exit without ever replacing a committed starting point."""
    if retry and (project.HOME/'history.git').exists() and project.git('for-each-ref','--format=%(refname)','refs/heads'):
        project.head()
        project.git('fsck','--no-dangling')
        with project.lock('capture.lock'):project.reconcile()
    else:
        project.scope.validate_initial(project,items)
        project.snapshot('baseline','local','initial',initial=items)

def skip_offline_events(project):
    if (project.HOME/'sources.enabled').is_file() or (project.HOME/'association.json').is_file():
        project.write(project.HOME/'resumed.json',dict(since=int(time.time()*1000)))

def addition_key(r,cfg,a,folder):
    # Match both the requested scope/consent and the actual reader cutoff files.
    fields=[cfg,a.no_prompts,sorted(r.extension('adapters').requested_readers(a)),
            r.extension('update').policy(folder,r.host)]
    return hashlib.sha256(json.dumps(fields,sort_keys=True).encode()).hexdigest().encode()

def add(r,a):
    root=Path(a.path).expanduser().resolve(strict=True)
    records=entries(r)
    store=directory(r,a.name)
    if a.name in records:raise ValueError('Project name in use')
    roots=[r.ROOT,r.HOME,r.BASE,*(Path(c['root']) for c in records.values())]
    if (not root.is_dir() or root==root.parent or root==Path.home() or
            any(root.is_relative_to(p) or p.is_relative_to(root) for p in roots)):
        raise ValueError('Choose a separate project, outside all registered roots and archives')
    for item in a.scope:
        if not r.host.scope_ok(root,item):
            raise ValueError('Invalid top-level scope')
    cfg=dict(root=str(root),scope=sorted(set(a.scope)),scope_types=r.scope.selected(root,a.scope,a.selection_check),identity=[root.stat().st_dev,root.stat().st_ino],
             **r.extension('adapters').grants(a))
    r.scope.configure(cfg,a)
    with contextlib.ExitStack() as tx:
        marker=store/'adding'
        retry=os.path.lexists(store)
        if retry:
            if not marker.is_file():raise ValueError('Project name in use')
            key=r.host.read_stable(marker,r.host.regular_file(marker),64)
            if key!=addition_key(r,cfg,a,store):
                raise ValueError('Retry using the original project folder, scope and permissions')
        else:
            # Make privacy settings and the recovery marker visible together,
            # before copying any source or registering a hook.
            store.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(dir=store.parent) as temp:
                staged=Path(temp)/a.name
                staged.mkdir(mode=0o700)
                project=bind(r,a.name,cfg,staged=staged)
                if a.no_prompts:set_prompts(project,False)
                r.extension('client_access').initial_readers(project,a)
                (staged/marker.name).write_bytes(addition_key(r,cfg,a,staged))
                staged.rename(store)
            tx.callback(r.host.remove_tree,store)
        project=bind(r,a.name,cfg)
        items=project.inventory()
        baseline(project,items,retry=retry)
        if not (store/'latest.html').is_file():project.extension('report').build(project,None,store,True)
        r.extension('hooks').update(project.CFG,r.BASE/'recorder.py',tx,retry=retry)
        if retry:skip_offline_events(project)
        records[a.name]=cfg
        r.write(r.HOME/'projects.json',records)
        tx.pop_all()
    with contextlib.suppress(OSError):marker.unlink()
    print('Local only',a.name,len(items),'files',store/'latest.html')
    if a.claude:print('Review .claude/settings.local.json and restart Claude Code.')
    if a.codex:print('Review the three project hooks in Codex.')

def backup_status(r,home,cfg):
    if cfg.get('demo'):return None
    from types import SimpleNamespace
    return r.extension('vault_store').summary(SimpleNamespace(HOME=home,host=r.host))

def overview(r,records):
    # All values come from installed state. Do not inspect source folders or invoke Git.
    rows=[]
    codes=project_codes(r.CFG['root'],records)
    adapters=r.extension('adapters')
    package_build=r.package_build()
    for name,cfg in {'default':r.CFG,**records}.items():
        home=r.HOME if name=='default' else directory(r,name)
        # A torn per-project display cache cannot suppress other projects or
        # silently turn a broken policy file into an empty authorization.
        damaged=False
        def display(path):
            nonlocal damaged
            obj=r.cached(path) if path.name=='files.json' else r.diagnostic(path)
            if obj is None:
                if os.path.lexists(path):damaged=True
                return {}
            return obj
        beat=display(home/'heartbeat.json')
        inventory=display(home/'files.json')
        count=len(inventory)
        changed=display(home/'last.json').get('time')
        health=r.worker_state(beat,package_build)
        if any(home.glob('*.issue')) or (home/'reset.json').exists():health='attention'
        if (home/'paused').exists():health='paused'
        if cfg.get('archived'):health='archived'
        try:readers=r.extension('client_access').readers(r,home)
        except (OSError,ValueError):
            readers={}
            if health not in ('paused','archived'):health='attention'
        guard=r.extension('file_guard').summary(home)
        backups=backup_status(r,home,cfg)
        blocked=os.path.lexists(home/'capture.issue')
        isolated=display(home/'capture.issue').get('isolated') if blocked else None
        if type(isolated) is not int or not 0<isolated<=sys.maxsize:isolated=0
        try:
            extensions=sorted(r.scope.extra_suffixes(cfg))
            if cfg.get('scope_revision'):count=sum(r.allowed(path,cfg=cfg) for path in inventory)
        except ValueError:
            extensions=[]
            damaged=True
        hooks,optional=adapters.selected(cfg,readers)
        seen={}
        summary=[]
        for key in hooks+optional:
            received=[]
            for label,_ in adapters.surfaces(key):
                stamp=display(home/(label+'.seen')).get('time')
                if stamp is not None:
                    seen[label]=stamp
                    received.append(stamp)
            summary.append(dict(id=key,title=adapters.CLIENTS[key].title,received=max(received,default=None)))
        if damaged and health not in ('paused','archived'):health='attention'
        problem=display(home/'watch.issue').get('problem') if health=='attention' else None
        missing=problem in ('project directory replaced','project not accessible or wrong root')
        code=codes.get(name)
        rows.append(dict(name=name,root=cfg['root'],displayTitle=display_title(cfg['root'],code),displayCode=code,
                         hooks=hooks,protection=guard,discussionBackup=backups,rootUnavailable=missing,storageBlocked=os.path.lexists(home/'storage.issue'),
                         traceReview=not (cfg.get('demo') or cfg.get('archived')),
                         scope=cfg.get('scope_types') or dict.fromkeys(cfg['scope'],'unknown'),
                         exclusions=cfg.get('excluded_files',[]),clientEvents=seen,optionalClients=optional,clientSummary=summary,
                         include_top=bool(cfg.get('include_top')),sync=bool(cfg.get('repo')),state=health,
                         files=count,mode=beat.get('mode'),
                         counts=beat.get('counts'),updated=beat.get('time'),build=beat.get('build'),
                         sources=bool(readers),lastChange=changed,
                         promptRecording=not os.path.lexists(home/'prompts.disabled'),extensions=extensions,
                         captureBlocked=blocked,isolated=isolated,associated=(home/'association.json').is_file()))
    return rows

def main(r,argv):
    p=argparse.ArgumentParser(prog='projects')
    sub=p.add_subparsers(dest='op')
    sub.add_parser('list').add_argument('--json',action='store_true')
    sub.add_parser('backup-status').add_argument('names',nargs='+')
    new=sub.add_parser('add')
    new.add_argument('name')
    new.add_argument('path')
    r.scope.add_options(new)
    r.extension('adapters').add_flags(new)
    r.extension('scope_update').options(r,sub.add_parser('update',allow_abbrev=False))
    sub.add_parser('archive').add_argument('name')
    sub.add_parser('restore').add_argument('name')
    a=p.parse_args(argv)
    preview=a.op=='update' and a.dry_run
    with contextlib.nullcontext() if preview else r.lock('projects.lock'):
        if a.op in ('add','archive','restore','update') and any(os.path.lexists(r.BASE/key) for key in ('maintenance','uninstalled')):
            raise ValueError('Installation in progress')
        if a.op=='add':return add(r,a)
        if a.op=='update':return r.extension('scope_update').run(r,a)
        records=entries(r)
        if a.op=='backup-status':
            wanted=set(a.names)
            result={name:backup_status(r,r.HOME if name=='default' else directory(r,name),cfg)
                    for name,cfg in {'default':r.CFG,**records}.items() if name in wanted}
            return print(json.dumps(result))
        if a.op=='restore':
            project=bind(r,a.name)
            if not project.CFG.get('archived'):raise ValueError('Expected an archived project')
            project.inventory()
            with contextlib.ExitStack() as tx,project.lock('readers.lock'),project.lock('capture.lock'):
                r.extension('hooks').update(project.CFG,r.BASE/'recorder.py',tx,retry=True)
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
            r.extension('file_guard').ensure_cancellable(project.HOME)
            with contextlib.ExitStack() as tx,project.lock('readers.lock'),project.lock('capture.lock'):
                pause=project.HOME/'paused'
                if os.path.lexists(pause):
                    # An interrupted archive created its own pause. Old and
                    # explicit pause files always keep the user's preference.
                    with r.host.open_source(pause) as stream:
                        if stream.read(10)!=b'"archive"':records[a.name]['paused_before_archive']=True
                else:
                    project.write(pause,'archive')
                    tx.callback(pause.unlink)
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
        if time.monotonic()<self.next or os.path.lexists(self.r.HOME/'maintenance'):return True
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
    evidence=r.extension('associations')
    if event.get('_failed'):return
    pair=evidence.target(event)
    targets={pair[0]} if pair else evidence.edit_targets(event)
    if not targets:return
    cwd=Path(event['cwd'])
    if '..' in cwd.parts or cwd.resolve()!=cwd:return
    hits=[key for key,root in registered(r).items() if root.is_relative_to(cwd)
          and any(path.is_relative_to(root) for path in targets)]
    if len(hits)!=1:return
    target=bind(r,hits[0])
    with target.extension('client_access').permission(target,kind) as allowed:
        if not allowed:return
        if (not pair or pair[1]=='file') and (target.HOME/'file-guard').is_dir():
            target.extension('file_guard').check_tool(target,kind,event,outer=True)
        if not pair:return  # Never snapshot or import an outer multi-file patch.
        try:target.extension('associations').hook(target,kind,event,outer=True)
        except Exception as exc:target.notice('association',exc)

def deliver(r,adapters,kind,raw):
    if (r.HOME/'uninstalled').exists() or os.path.lexists(r.BASE/'maintenance'):return
    try:
        event=adapters.hook(kind,raw,os.environ)
        name=select(r,event.get('cwd'))
        if not name:
            if kind!='opencode':return parent_edit(r,kind,event)
            return
        target=bind(r,name)
        if target.CFG.get('archived'):return
        if kind=='opencode' and Path(event['_project'])!=target.ROOT:return
        with target.extension('client_access').permission(target,kind,event=event) as allowed:
            if not allowed:return
            if kind in ('gemini','antigravity'):
                event=adapters.google_round(target,kind,event)
                if not event:return
            target.record(kind,event)
    except (OSError,ValueError,KeyError,TypeError,AttributeError):return

def dispatch(r,args):
    adapters=r.extension('adapters')
    if args and args[0] in adapters.CLIENTS and adapters.CLIENTS[args[0]].delivery=='hook':
        if args==['opencode','--stream']:
            return r.extension('opencode_plugin').stream(r,lambda row:deliver(r,adapters,'opencode',row))
        try:deliver(r,adapters,args[0],json.load(sys.stdin.buffer))
        except (ValueError,RecursionError):return
        finally:
            if args[0] in ('gemini','antigravity'):print('{}')
        return
    # A worker may supply its health heartbeat, and a stop must always
    # override a temporary upgrade restart. Other commands await repair.
    if os.path.lexists(r.BASE/'maintenance') and args not in (['watch'],['stop'],['--project','default','stop']):
        if args[:1]==['--project'] and args[2:3]==['watch-worker']:return
        raise ValueError('Installation in progress')
    if args[:1]==['projects']:return main(r,args[1:])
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
    if os.path.lexists(r.BASE/'uninstalled') and args not in ([],['status'],['stop'],['log'],['prompts'],['-h'],['--help']):
        raise ValueError('Restore this installation first')
    target=bind(r,name)
    if (implicit and args and args[0] not in ('status','-h','--help') and args not in (['clients'],['prompts'])
            and not target.accepts_directory(Path.cwd())):
        raise ValueError('Outside the selected folders. Use --project default or --project NAME.')
    if (target.HOME/'reset.json').exists():
        if args[:1]==['privacy']:raise ValueError('Local maintenance in progress')
        with target.lock('capture.lock'):pass
    if target.CFG.get('archived') and args!=['prompts'] and args[:1] not in ([],['status'],['tree'],['collab'],['log'],['report'],['diff'],['analyze'],['tasks'],['quality'],['timeline']):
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
