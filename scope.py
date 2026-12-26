"""One source selection for file discovery, hook routing and optional client readers."""
import hashlib,json,os,stat
from pathlib import Path

def selection_stamp(root,rows,identity=None):
    """Bind UI choices to the previewed project and entry types, not to file contents."""
    if identity is None:
        info=root.stat()
        identity=[info.st_dev,info.st_ino]
    return hashlib.sha256(json.dumps([str(root),identity,sorted(rows)]).encode()).hexdigest()

def selected(root,names,expected=None):
    """Pin kinds, not inodes. Editors routinely save by renaming a new file."""
    kinds={}
    for name in names:
        path=root/name
        mode=path.lstat().st_mode
        if stat.S_ISDIR(mode):kinds[name]='directory'
        elif stat.S_ISREG(mode):kinds[name]='file'
        else:raise ValueError('Choose regular files or directories')
    if expected is not None:
        rows=[(k,v=='directory') for k,v in kinds.items()]
        if selection_stamp(root,rows)!=expected:
            raise ValueError('The project or scope type changed. Select it again.')
    return kinds

def missing_kinds(old,names):
    """Backfilled histories can start empty. Read just the retained Git path metadata once."""
    if (old.HOME/'history.git/shallow').exists():
        raise ValueError('Cannot infer missing scope types from a shallow archive')
    # Keep the command small on Windows. Never expand a glob in an archived file name.
    selected=sorted(names) if sum(len(n)+3 for n in names)<12000 else []
    raw=old.git('--literal-pathspecs','log','--format=','--no-renames','--raw','--root','-z',
                '--diff-filter=AT','main','--',*selected)
    records=iter(raw.rstrip('\0').split('\0') if raw else ())
    result={}
    for meta in records:
        path=next(records,None)
        if not path or not meta.startswith(':') or len(meta.split())!=5:
            raise ValueError('Unrecognized archived scope metadata')
        name,sep,_=path.partition('/')
        if name not in names:continue
        kind='directory' if sep else 'file'
        if meta.split()[1] not in ('100644','100755') or result.setdefault(name,kind)!=kind:
            raise ValueError('Conflicting or unsafe archived scope types')
    return result

def migrate(cfg,old):
    """Only inspect archived tree metadata during a legacy installation's first upgrade."""
    if 'scope_types' in cfg:return cfg
    names=set(cfg['scope'])
    first=old.git('rev-list','--max-parents=0','main')
    kinds={}
    for row in old.git('ls-tree','-z',first).split('\0'):
        if not row:continue
        meta,name=row.split('\t',1)
        if name not in names:continue
        mode=meta.split()[0]
        if mode not in ('040000','100644','100755'):raise ValueError('Unsafe retained scope type')
        kinds[name]='directory' if mode=='040000' else 'file'
    if names-kinds.keys():kinds.update(missing_kinds(old,names-kinds.keys()))
    if set(kinds)!=names:
        raise ValueError('Cannot confirm the original scope types. Check the retained baseline.')
    for rel in old.read(old.HOME/'files.json'):
        name,sep,_=rel.partition('/')
        if name in kinds and kinds[name]!=('directory' if sep else 'file'):
            raise ValueError('Scope type differs from archived types. Review the previous archive.')
    return dict(cfg,scope_types=kinds)

def eligible(r,part):
    return (part not in ('','.','..') and not part.startswith('.') and not r.BADNAME.search(part)
            and part.lower() not in r.SKIP and not part.lower().endswith(('.app','.bundle','.framework')))

def directory(r,folder):
    if not isinstance(folder,(str,Path)) or not folder:return False
    path=Path(folder)
    if not path.is_absolute() or not path.is_relative_to(r.ROOT):return False
    rel=path.relative_to(r.ROOT)
    if rel.parts:
        name=rel.parts[0]
        if name not in r.SCOPE or r.CFG.get('scope_types',{}).get(name,'directory')!='directory':return False
        if not all(eligible(r,part) for part in rel.parts):return False
    return path.resolve()==path

def accepts(r,event):
    cwd=event.get('cwd')
    if not directory(r,cwd):return False
    args=event.get('tool_input') or {}
    if not isinstance(args,dict):return True
    for key in ('file_path','path','workdir'):
        if key not in args:continue
        name=args[key]
        if not isinstance(name,str) or not name:return False
        path=Path(cwd)/name
        if key=='workdir':
            if not directory(r,path):return False
        elif (not path.is_relative_to(r.ROOT) or not r.allowed(path.relative_to(r.ROOT).as_posix())
                or path.resolve()!=path):return False
    return True

def folders(r):
    """Only walk selected directories. Legacy top-level opt-in never adds directories."""
    root=r.ROOT
    kinds=r.CFG.get('scope_types')
    if kinds is not None and set(kinds)!=r.SCOPE:raise RuntimeError('inconsistent scope types')
    if r.CFG.get('include_top'):
        with os.scandir(root) as top:
            yield root,[e.name for e in top if e.name not in r.SCOPE and not e.is_dir(follow_symlinks=False) and r.allowed(e.name)]
    def fail(error):raise error
    for name in sorted(r.SCOPE):
        if name in ('','.','..') or Path(name).name!=name or '/' in name or '\\' in name:
            raise RuntimeError('invalid scope')
        workflow=name=='.github' and any(r.repo_file(x) for x in r.EXTRA)
        if not (eligible(r,name) or workflow or r.repo_file(name)):continue
        path=root/name
        try:info=path.lstat()
        except FileNotFoundError:continue
        if r.host.linked_info(info):raise RuntimeError('linked scope')
        is_dir=stat.S_ISDIR(info.st_mode)
        if kinds is not None and kinds[name]!=('directory' if is_dir else 'file'):
            raise RuntimeError('selected scope type changed')
        if not is_dir:
            yield root,[name]
        elif workflow:
            for rel in r.EXTRA:
                if rel.startswith('.github/') and r.repo_file(rel):
                    file=root/rel
                    if r.host.linked(file.parent):raise RuntimeError('linked workflow directory')
                    if file.exists():yield file.parent,[file.name]
        else:
            for folder,dirs,files in os.walk(path,onerror=fail,followlinks=False):
                current=Path(folder)
                dirs[:]=[d for d in dirs if eligible(r,d) and not r.host.linked(current/d)]
                yield current,files
