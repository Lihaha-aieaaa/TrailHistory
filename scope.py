"""One source selection for file discovery, hook routing and optional client readers."""
import os,stat
from pathlib import Path

def selected(root,names):
    """Pin kinds, not inodes. Editors routinely save by renaming a new file."""
    kinds={}
    for name in names:
        path=root/name
        mode=path.lstat().st_mode
        if stat.S_ISDIR(mode):kinds[name]='directory'
        elif stat.S_ISREG(mode):kinds[name]='file'
        else:raise ValueError('Choose regular files or directories')
    return kinds

def migrate(cfg,old):
    """Only inspect archived tree metadata during a legacy installation's first upgrade."""
    if 'scope_types' in cfg:return cfg
    names=set(cfg['scope'])
    first=old.git('rev-list','--max-parents=0','main')
    kinds={}
    for row in old.git('ls-tree','-z',first).split('\0'):
        if not row:continue
        meta,name=row.split('\t',1)
        if name in names:kinds[name]='directory' if meta.split()[1]=='tree' else 'file'
    if set(kinds)!=names:
        raise ValueError('Cannot confirm the original scope types. Check the retained baseline.')
    for rel in old.read(old.HOME/'files.json'):
        name,sep,_=rel.partition('/')
        if name in kinds and kinds[name]!=('directory' if sep else 'file'):
            raise ValueError('Scope type differs from the first retained tree. Review the previous archive.')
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
        if r.host.linked(path):raise RuntimeError('linked scope')
        try:mode=path.lstat().st_mode
        except FileNotFoundError:continue
        is_dir=stat.S_ISDIR(mode)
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
