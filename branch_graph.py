"""On-demand local Git history. No project configuration, worktree or remote access."""
import contextlib,os,re,stat,subprocess,tempfile,threading
from pathlib import Path

SHA=re.compile('[0-9a-f]{40}(?:[0-9a-f]{24})?')
VERSION=re.compile(r'v?[0-9]{1,6}(?:[.][0-9]{1,6}){2}(?:-(?:alpha|beta|rc)[.]?[0-9]{1,5})?')
LIMIT=1000
FILES=100
DIFF_LIMIT=2*1024**2
OPTIONS=('--no-color','--no-ext-diff','--no-textconv','--no-renames','--no-abbrev',
         '--root','--diff-merges=first-parent')

def _require(ok):
    if not ok:raise ValueError('Unavailable local Git history')

def _directory(r,path):
    info=path.lstat()
    _require(stat.S_ISDIR(info.st_mode) and not r.host.linked_info(info))
    return info

def _read(r,path,limit=4096,optional=False):
    try:info=r.host.regular_file(path)
    except FileNotFoundError:
        if optional:return b''
        raise
    _require(info.st_size<=limit)
    with r.host.open_source(path,expected=info) as stream:data=stream.read(info.st_size+1)
    _require(len(data)==info.st_size)
    return data

def _objects(r,repo):
    """Reject shared stores, redirections and linked packs/loose objects before invoking Git."""
    root=repo/'objects'
    _directory(r,root)
    for name in ('commondir','gitdir'):
        if os.path.lexists(repo/name):raise ValueError('External Git directory')
    with os.scandir(root) as folders:
        for folder in folders:
            name=folder.name.lower()
            if name not in ('pack','info') and not re.fullmatch('[0-9a-f]{2}',name):continue
            _directory(r,Path(folder.path))
            with os.scandir(folder.path) as files:
                for file in files:
                    if name=='info' and file.name.lower() in ('alternates','http-alternates'):
                        raise ValueError('External Git objects')
                    _require(not file.is_symlink() and (os.name!='nt' or not r.host.linked_info(file.stat(follow_symlinks=False))))
                    _require(file.is_file(follow_symlinks=False) or (name,file.name) in
                             (('info','commit-graphs'),('pack','multi-pack-index.d')))
    return root

def _name(name):
    _require(name and len(name.encode())<=1024 and not name.endswith('.') and '..' not in name and '@{' not in name
             and not re.search(r'[\x00-\x20\x7f~^:?*\\\[]',name)
             and all(p and not p.startswith('.') and not p.endswith('.lock') for p in name.split('/')))
    return name

def _source(r,tags=None):
    root=r.ROOT
    info=_directory(r,root)
    identity=r.CFG.get('identity')
    _require(root.is_absolute() and root.resolve()==root and root==Path(r.CFG.get('root',root))
             and (identity is None or identity==[info.st_dev,info.st_ino]))
    repo=root/'.git'
    _directory(r,repo)
    _directory(r,repo/'refs')
    refs={}
    for line in _read(r,repo/'packed-refs',16*1024**2,True).splitlines():
        sha,_,ref=line.partition(b' ')
        if ref.startswith(b'refs/heads/'):
            name=_name(ref.removeprefix(b'refs/heads/').decode())
            _require(name not in refs)
            refs[name]=sha.decode('ascii')
        elif tags is not None and ref.startswith(b'refs/tags/') and len(tags)<1024:
            name=ref.removeprefix(b'refs/tags/').decode('ascii','replace')
            if VERSION.fullmatch(name):tags[name]=sha.decode('ascii','replace')
    # Tags decorate reachable rows only. They never become traversal or patch roots.
    directory=repo/'refs/tags'
    if tags is not None and os.path.lexists(directory):
        try:
            _directory(r,directory)
            with os.scandir(directory) as entries:
                for entry in entries:
                    if not VERSION.fullmatch(entry.name):continue
                    tags.pop(entry.name,None)
                    if len(tags)>=1024:break
                    try:tags[entry.name]=_read(r,Path(entry.path),128).decode('ascii').strip()
                    except (OSError,ValueError):pass
        except (ValueError,OSError):tags.clear()
    heads=repo/'refs/heads'
    pending=[heads] if os.path.lexists(heads) else []
    while pending:
        folder=pending.pop()
        _directory(r,folder)
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.endswith('.lock'):continue
                path=Path(entry.path)
                if entry.is_dir(follow_symlinks=False):pending.append(path)
                else:refs[_name(path.relative_to(heads).as_posix())]=_read(r,path).decode('ascii').rstrip('\r\n')
    head=_read(r,repo/'HEAD').decode().rstrip('\r\n')
    current=''
    if head.startswith('ref: refs/heads/'):
        current=_name(head.removeprefix('ref: refs/heads/'))
        head=refs.get(current,'')
    else:_require(SHA.fullmatch(head))
    shallow=set(_read(r,repo/'shallow',1024**2,True).decode('ascii').splitlines())
    ids=set(refs.values())|shallow|({head} if head else set())
    _require(len(refs)<=4096 and all(SHA.fullmatch(s) for s in ids) and len({len(s) for s in ids})<=1)
    return _objects(r,repo),refs,current,head,shallow

class MissingBranch(ValueError):pass

def _tips(refs,head,ref):
    if ref:
        if ref not in refs:raise MissingBranch('Unknown local branch')
        return [refs[ref]]
    return list(dict.fromkeys(([head] if head else [])+sorted(refs.values())))

@contextlib.contextmanager
def _git(r,objects,tips,shallow,tags=None):
    # This bare view contains only known object IDs. Even local Git config includes,
    # grafts, attributes, replace refs and promisor remotes are outside the view.
    with tempfile.TemporaryDirectory(prefix='trail-branches-') as tmp:
        view=Path(tmp)
        (view/'refs').mkdir()
        (view/'HEAD').write_bytes(b'ref: refs/heads/unborn\n')
        config=b'[core]\n bare = true\n'
        if len(tips[0])==64:config+=b' repositoryformatversion = 1\n[extensions]\n objectformat = sha256\n'
        (view/'config').write_bytes(config)
        if tags:
            packed=''.join(f'{sha} refs/tags/{name}\n' for name,sha in sorted(tags.items())
                           if len(sha)==len(tips[0]) and SHA.fullmatch(sha))
            (view/'packed-refs').write_bytes(packed.encode('ascii'))
        if shallow:(view/'shallow').write_bytes(''.join(v+'\n' for v in shallow).encode('ascii'))
        (view/'tips').write_bytes(''.join(v+'\n' for v in tips).encode('ascii'))
        env={key:os.environ[key] for key in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP') if key in os.environ}
        env.update(HOME=tmp,XDG_CONFIG_HOME=tmp,GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1',
                   GIT_ATTR_NOSYSTEM='1',GIT_OBJECT_DIRECTORY=str(objects),GIT_NO_REPLACE_OBJECTS='1',
                   GIT_ALLOW_PROTOCOL='',GIT_NO_LAZY_FETCH='1',GIT_TERMINAL_PROMPT='0',GIT_OPTIONAL_LOCKS='0')
        cmd=[r.GIT,'--git-dir=.','--literal-pathspecs','--no-pager','-c','core.hooksPath='+os.devnull,
             '-c','core.commitGraph=false','-c','core.multiPackIndex=false','-c','core.precomposeunicode=false']
        def run(*args,cap=16*1024**2):
            with (view/'tips').open('rb') as src,subprocess.Popen([*cmd,*args],cwd=view,env=env,
                    stdin=src,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as child:
                timer=threading.Timer(10,child.kill)
                timer.start()
                try:
                    data=child.stdout.read(cap+1)
                    if len(data)>cap:
                        child.kill()
                        raise OverflowError('Git output too large')
                    _require(child.wait()==0)
                    return data
                finally:timer.cancel()
        yield run

def _path(r,name):
    return (isinstance(name,str) and 0<len(name)<=1024 and not re.search(r'[\x00-\x1f\\:]',name)
            and all(p not in ('','.','..') for p in name.split('/')) and r.allowed(name))

def _change(r,meta,raw):
    old,new,_,_,status=meta[1:].split()
    if status not in (b'A',b'M',b'D') or {old,new}-{b'000000',b'100644',b'100755'}:return None
    try:name=raw.decode()
    except UnicodeDecodeError:return None
    if _path(r,name):return status.decode()+'\t'+name

def _rows(r,git,limit,shallow):
    args=('log','--date-order','--decorate=short','--decorate-refs=refs/tags/*','--no-notes','--no-show-signature','-z',
          '--format=%H%x09%P%x09%T%x09%ct%x09%D','--max-count='+str(limit+1))
    omitted=False
    try:raw=git(*args,*OPTIONS,'--raw','--stdin','--')
    except OverflowError:
        raw=git(*args,'--no-patch','--stdin','--')
        omitted=True
    rows=[]
    records=iter(raw.split(b'\0'))
    for record in records:
        record=record.lstrip(b'\n')
        if not record:continue
        if record.startswith(b':'):
            name=next(records,None)
            _require(rows and name)
            row=rows[-1]
            if row['id'] in shallow or row['files_truncated']:continue
            change=_change(r,record,name)
            if change:
                if len(row['files'])>=FILES:row['files_truncated']=True
                else:row['files'].append(change)
        else:
            if len(rows)==limit:return rows,True
            sha,parents,tree,when,labels=record.decode('ascii').split('\t')
            parents=parents.split()
            _require(all(SHA.fullmatch(v) for v in (sha,tree,*parents)))
            versions=[s[5:] for s in labels.split(', ') if s.startswith('tag: ') and VERSION.fullmatch(s[5:])]
            rows.append(dict(id=sha,parents=parents,tree=tree,time=int(when),files=[],refs=versions,
                             files_truncated=omitted,boundary=sha in shallow))
    return rows,False

def _layout(rows,refs,head,tip):
    """Each active lane waits for one specific parent, including through unrelated rows."""
    by_id={row['id']:row for row in rows}
    # With a topologically ordered prefix, every path between two visible commits
    # is also visible. A hidden HEAD or a shallow stop removes that guarantee.
    uncertain=head not in by_id or any(row['boundary'] for row in rows)
    if rows and tip not in by_id:tip=rows[0]['id']
    spine=tip
    labels={}
    for name in sorted(refs):labels.setdefault(refs[name],[]).append(name)
    active={}
    main=head
    reachable={head}
    for row in rows:
        sha=row['id']
        row['refs']=labels.get(sha,[])+row['refs']
        if sha in reachable:
            reachable.update(row['parents'])
            row['state']='head' if sha==head else ('mainline' if sha==main else 'merged')
            if sha==main:main=next(iter(row['parents']),'')
        else:row['state']='unknown' if uncertain else 'side'
        used=set(active.values())
        if spine in by_id:used.add(0)
        def free():
            return next(i for i in range(len(used)+1) if i not in used)
        lane=active.pop(sha,None)
        if lane is None:lane=0 if sha==spine else free()
        used.add(lane)
        row['lane']=lane
        through=active.copy()
        lines=[]
        for pos,parent in enumerate(row['parents']):
            if parent not in by_id:
                row['boundary']=True
                continue
            if parent==tip or (sha==spine and pos==0):
                active[parent]=0
            elif parent not in active:
                active[parent]=free() if pos else lane
                used.add(active[parent])
            target=active[parent]
            lines.append([lane,target,target if pos else lane])
        row['lines']=[[i,active[p],i] for p,i in through.items()]+lines
        if sha==spine:spine=next(iter(row['parents']),'')

def graph(r,ref='',limit=300):
    if not isinstance(ref,str) or type(limit) is not int or not 1<=limit<=LIMIT:raise ValueError('Invalid branch view')
    unavailable=dict(rows=[],refs=[],head='',current='',truncated=False,available=False)
    tags={}
    try:objects,refs,current,head,shallow=_source(r,tags)
    except (ValueError,OSError,RuntimeError):return unavailable
    tips=_tips(refs,head,ref)
    rows=[];truncated=False
    if tips:
        try:
            with _git(r,objects,tips,shallow,tags) as git:rows,truncated=_rows(r,git,limit,shallow)
        except (ValueError,OSError,OverflowError,subprocess.SubprocessError):return unavailable
    truncated=truncated or any(row['boundary'] for row in rows)
    _layout(rows,refs,head,refs[ref] if ref else head)
    return dict(rows=rows,refs=sorted(refs),head=head,current=current,truncated=truncated,available=True)

def _comparison(r,sha,base,ref,paths):
    _require(isinstance(ref,str) and isinstance(sha,str) and SHA.fullmatch(sha)
             and (base is None or isinstance(base,str) and SHA.fullmatch(base)))
    objects,refs,_,head,shallow=_source(r)
    tips=_tips(refs,head,ref)
    _require(tips and (base is not None or sha not in shallow))
    with _git(r,objects,tips,shallow) as git:
        visible=set(git('rev-list','--date-order','--max-count='+str(LIMIT),'--stdin','--').decode('ascii').splitlines())
        _require(sha in visible and (base is None or base in visible))
        args=('diff-tree','-r','--no-commit-id',*OPTIONS)
        targets=((base,sha) if base else (sha,))+('--',)+tuple(paths)
        try:
            # A literal Git pathspec can still match descendants of a directory.
            changes=iter(git(*args,'--raw','-z',*targets,cap=(1 if paths else 16)*1024**2).split(b'\0'))
            files=[]
            for meta in changes:
                if not meta:continue
                name=next(changes,None)
                _require(meta.startswith(b':') and name)
                change=_change(r,meta,name)
                if paths:_require(change and change[2:] in paths)
                if not change:continue
                if len(files)==FILES:
                    _require(not paths)
                    return dict(files=files,files_truncated=True)
                files.append(change)
            if not paths:return dict(files=files,files_truncated=False)
            _require({entry[2:] for entry in files}==set(paths))
            return git(*args,'-p',*targets,cap=DIFF_LIMIT)
        except OverflowError:raise ValueError('Git diff too large') from None

def compare(r,sha,base,*,ref=''):
    """List selected files changed between two visible commits, irrespective of ancestry."""
    _require(base is not None)
    return _comparison(r,sha,base,ref,())

def diff(r,sha,paths,base=None,*,ref=''):
    """Return only a bounded patch for exact regular-file changes in the visible local history."""
    _require(isinstance(paths,(list,tuple)) and 0<len(paths)<=FILES and all(_path(r,p) for p in paths)
             and sum(map(len,paths))<16000)
    return _comparison(r,sha,base,ref,paths)
