"""Preview a named project's selection. Apply replaces exactly one policy file."""
import hashlib,json,os,secrets,stat,time
from pathlib import Path
from types import SimpleNamespace

def options(r,parser):
    parser.add_argument('name')
    parser.add_argument('--scope',action='append',help='Replace the selection with these top-level entries. Repeatable.')
    parser.add_argument('--add-scope',action='append',default=[],help='Add a top-level file or directory.')
    parser.add_argument('--remove-scope',action='append',default=[],help='Stop recording a top-level entry. Retain its history.')
    parser.add_argument('--exclude-file',action='append',help='Add an exclusion. Existing exclusions are retained.')
    parser.add_argument('--extension',action='append',default=[],choices=r.scope.OPTIONAL_SUFFIXES)
    parser.add_argument('--remove-extension',action='append',default=[],choices=r.scope.OPTIONAL_SUFFIXES)
    action=parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--dry-run',action='store_true')
    action.add_argument('--apply',action='store_true')
    parser.add_argument('--selection-check',help='Required with --apply. Use the token from the matching preview.')
    parser.add_argument('--json',action='store_true')

def choices(existing,add,remove):
    if set(add).intersection(remove) or set(remove)-set(existing):
        raise ValueError('Conflicting additions or unknown removal')
    return sorted((set(existing)|set(add))-set(remove))

def inspect(project,cfg,names):
    """Check only selected top-level objects, never enumerate siblings or open source files."""
    root=project.ROOT
    st=root.lstat()
    identity=[st.st_dev,st.st_ino]
    if (not stat.S_ISDIR(st.st_mode) or project.host.linked_info(st) or root.resolve(strict=True)!=root
            or cfg.get('identity',identity)!=identity):
        raise ValueError('Project root unavailable or replaced')
    kinds={}
    pins={}
    previous=cfg.get('scope_types',{})
    if 'scope_types' in cfg and previous.keys()!=set(cfg['scope']):raise ValueError('Inconsistent project selection')
    for name in names:
        if (not name or Path(name).name!=name or any(c in name for c in '/\\:')
                or not (project.scope.eligible(project,name) or name in cfg['scope'] and
                        (project.repo_file(name) or name=='.github' and any(map(project.repo_file,project.EXTRA))))):
            raise ValueError('Invalid top-level source selection')
        item=(root/name).lstat()
        if project.host.linked_info(item):raise ValueError('Linked selection')
        if stat.S_ISDIR(item.st_mode):kind='directory'
        elif stat.S_ISREG(item.st_mode) and item.st_nlink==1 and item.st_size<=1024*1024:kind='file'
        else:raise ValueError('Expected an unlinked source file or directory')
        if previous.get(name,kind)!=kind:raise ValueError('Selected entry type changed')
        kinds[name]=kind
        pins[name]=[item.st_dev,item.st_ino,getattr(item,'st_birthtime',None)]
    if len({tuple(v) for v in pins.values()})!=len(names):raise ValueError('Duplicate selection')
    return identity,kinds,pins

def plan(r,project,a):
    path,settings,old=r.extension('client_access').project_settings(project,allow_archived=True)
    if old.get('demo') or (project.HOME/'reset.json').exists():raise ValueError('Project unavailable')
    if a.scope and (a.add_scope or a.remove_scope):raise ValueError('Use either --scope or incremental changes')
    if not (a.scope or a.add_scope or a.remove_scope or a.exclude_file or a.extension or a.remove_extension):
        raise ValueError('Specify a scope change')
    before=set(old['scope'])
    names=sorted(set(a.scope)) if a.scope else choices(before,a.add_scope,a.remove_scope)
    if not names:raise ValueError('Keep at least one selected source')
    removed=sorted(before-set(names))
    if old.get('include_top') and any(old.get('scope_types',{}).get(n)!='directory' for n in removed):
        raise ValueError('Legacy automatic top-level files cannot be removed individually')
    guard=r.extension('file_guard')
    combined=before|set(names)
    if len(set(map(guard.normalized,combined)))!=len(combined):raise ValueError('Ambiguous selection alias')
    identity,kinds,pins=inspect(project,old,names)
    cfg=dict(old,identity=identity,scope=names,scope_types=kinds)
    if a.extension or a.remove_extension:
        cfg['extensions']=choices(project.scope.extra_suffixes(old),a.extension,a.remove_extension)
    if a.exclude_file:
        project.scope.exclusions(cfg,a.exclude_file)
        cfg['excluded_files']=sorted(set(old.get('excluded_files',[]))|set(cfg['excluded_files']))
    if any(kind=='file' and not project.allowed(name,cfg=cfg) for name,kind in kinds.items()):
        raise ValueError('Select an eligible file or enable its extension')
    if os.path.lexists(project.HOME/guard.FOLDER):
        # File protection can include documents that are never source files.
        # Reuse its own enrollment rules. Only the owner can revoke a watch.
        selection=SimpleNamespace(ROOT=project.ROOT,CFG=cfg,SCOPE=set(names),scope=project.scope,
                                  BADNAME=project.BADNAME,SKIP=project.SKIP,allowed=lambda path:project.allowed(path,cfg=cfg))
        for item in guard.read_index(project.HOME).values():
            if item['watching']:
                try:guard.scope_name(selection,item['name'])
                except ValueError:raise ValueError('Review affected protected files in the desktop app first.') from None
    paused=os.path.lexists(project.HOME/'paused')
    token=hashlib.sha256(json.dumps([a.name,old,cfg,pins,paused],sort_keys=True).encode()).hexdigest()
    row=dict(name=a.name,project=r.extension('projects').project_key(a.name,project.ROOT),
             scope=kinds,retained=sorted(set(names)&before),added=sorted(set(names)-before),removed=removed,
             exclusions=cfg.get('excluded_files',[]),extensions=cfg.get('extensions',[]),
             selection_check=token,applied=a.apply,changed=cfg!=old,paused=paused,
             archived=bool(cfg.get('archived')),sync=bool(cfg.get('repo')),include_top=bool(cfg.get('include_top')))
    if a.apply:
        if a.selection_check!=token:raise ValueError('Selection or settings changed. Run --dry-run again.')
        if row['changed']:
            # Recheck the approved objects after checking all new exclusions. Cooperating
            # configuration writers use projects.lock, source editors do not.
            if (inspect(project,old,names)!=(identity,kinds,pins)
                    or r.extension('client_access').project_settings(project,allow_archived=True)[1]!=settings):
                raise ValueError('Selection or settings changed. Run --dry-run again.')
            # Fresh consent boundary even if a later edit returns to precisely the same selection.
            cfg.update(scope_revision=secrets.token_hex(16),scope_since=time.time_ns()//1_000_000+1)
            r.write(path,cfg if a.name=='default' else settings|{a.name:cfg})
    return row

def run(r,a):
    if a.apply!=bool(a.selection_check):raise ValueError('Pass --selection-check only with --apply')
    try:
        if a.name!='default':r.host.regular_file(r.BASE/'projects.json')
        project=r.extension('projects').bind(r,a.name)
        if a.apply:
            with (project.lock('readers.lock'),project.extension('redactions').worker_lock(project),
                  project.lock('push.lock'),project.host.locked(project.HOME/'capture.lock')):
                row=plan(r,project,a)
        else:row=plan(r,project,a)
    except OSError:raise ValueError('Project or selected entry unavailable. Check the selection and retry.') from None
    if a.json:return print(json.dumps(row,ensure_ascii=False))
    print('Applied' if a.apply else 'Preview',a.name)
    for key in ('added','removed','retained','extensions','exclusions'):
        print(key, json.dumps(row[key],ensure_ascii=False))
    if row['sync']:print('Existing remote sync also applies to newly captured files.')
    if not a.apply:print('Repeat with --apply --selection-check',row['selection_check'])
