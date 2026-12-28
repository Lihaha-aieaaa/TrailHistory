"""Standalone offline verifier. No imports from an archive, no checkout filters or project commands."""
import argparse,hashlib,json,os,re,stat,subprocess,sys,tempfile,unicodedata
from pathlib import Path

INVENTORY='trailhistory.environment/1'
PARTIAL_WARNING='Partial capture. Some files may be absent or out of date.'
LOCKS={'package-lock.json','yarn.lock','pnpm-lock.yaml','uv.lock','requirements.txt','Cargo.lock'}
DEPENDENCIES=LOCKS|{'package.json','pyproject.toml','Cargo.toml'}
RUNTIME={'project.godot','tsconfig.json','Info.plist'}
ID=re.compile('[0-9a-f]{40}')
DEVICES=re.compile(r'(?i)(?:aux|con|prn|nul|conin\$|conout\$|(?:lpt|com)[0-9¹²³])')
MAX_TREE=32*1024**2
MAX_FILE=1024**2

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as src:
        for part in iter(lambda:src.read(1024*1024),b''):h.update(part)
    return h.hexdigest()

def require(ok,reason):
    if not ok:raise ValueError(reason)

def coverage(steps,*,first=1,retained_start=False,initial=None):
    """Capture is independent of patch continuity and of the identity of a source tree."""
    base=steps[0].get('capture' if retained_start else 'parent_capture') if steps else initial
    partial=[n for n,item in enumerate(steps,first) if item.get('capture')=='partial']
    if base=='partial' or partial:status='partial'
    elif base=='complete' and all(item.get('capture')=='complete' for item in steps):status='complete'
    else:status='unknown'
    return dict(capture=status,base_capture=base or 'unknown',partial_steps=partial)

def checked_coverage(obj,environment,step):
    """Older packages can verify archived bytes without proving capture completeness."""
    rows=obj['steps']
    summaries=[obj]
    if obj['format']>=4:summaries.append(environment)
    fields=('capture','base_capture','partial_steps')
    if not (any(key in source for source in summaries for key in fields) or
            any('capture' in row or 'parent_capture' in row for row in rows)):
        return dict(capture='unknown',base_capture='unknown',partial_steps=[],selected_capture='unknown')
    retained=obj['format']==5
    info=coverage(rows,retained_start=retained)
    require(info['base_capture'] in ('partial','complete'),'invalid capture metadata')
    previous=None if retained else info['base_capture']
    for row in rows:
        require(row.get('capture') in ('partial','complete') and row.get('parent_capture')==previous,
                'invalid capture metadata')
        previous=row['capture']
    for source in summaries:
        require(all(source.get(k)==info[k] for k in fields) and all(type(n)==int for n in source['partial_steps']),
                'invalid capture metadata')
    return dict(info,selected_capture=rows[step-1]['capture'] if step else info['base_capture'])

def portable(name,seen):
    """Every path including intermediate directories must be unambiguous on all targets."""
    prefix=''
    for pos,part in enumerate(name.split('/')):
        require(part and part not in ('.','..') and not re.search(r'[\x00-\x1f\\:*?"<>|]',part)
                and not part.endswith((' ','.')) and not DEVICES.fullmatch(part.partition('.')[0].rstrip(' '))
                and not re.fullmatch(r'(?i)(?:\.git|\.?git~[0-9]+)',part),'unsafe source path')
        if pos:require(seen[unicodedata.normalize('NFC',prefix).casefold()][1],'file/directory conflict')
        prefix=(prefix+'/' if prefix else '')+part
        key=unicodedata.normalize('NFC',prefix).casefold()
        is_dir=prefix!=name
        require(key not in seen or (is_dir and seen[key]==(prefix,True)),'ambiguous source path')
        seen[key]=(prefix,is_dir)

def command(executable,directory):
    env={k:os.environ[k] for k in ('PATH','SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(HOME=str(directory),GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1',GIT_ATTR_NOSYSTEM='1',
               GIT_NO_REPLACE_OBJECTS='1',GIT_TERMINAL_PROMPT='0',GIT_OPTIONAL_LOCKS='0')
    def git(*args,stdin=None):
        return subprocess.check_output([executable,'-c','core.hooksPath='+os.devnull,
            '-c','core.precomposeunicode=false','-c','core.autocrlf=false','-c','core.ignorecase=false',*args],
            input=stdin,cwd=directory,env=env,timeout=120)
    return git

def trees(git,targets):
    """Read each unique blob once in a batch, only from the specified Git object store."""
    sizes={};entries={};seen_trees={}
    for label,tree in targets.items():
        require(isinstance(tree,str) and ID.fullmatch(tree),'invalid tree')
        if tree not in seen_trees:
            names={};listing={};size=0
            raw=git('ls-tree','-r','-l','-z',tree)
            for line in raw.split(b'\0'):
                if not line:continue
                meta,_,path=line.partition(b'\t')
                mode,kind,oid,length=meta.decode('ascii').split()
                require(mode in ('100644','100755') and kind=='blob' and ID.fullmatch(oid),'non-regular file')
                size+=int(length)
                require(0<=int(length)<=MAX_FILE and size<=MAX_TREE,'tree exceeds source limits')
                sizes[oid]=int(length)
                name=path.decode('utf-8')
                portable(name,names)
                listing[name]=(oid,mode)
            seen_trees[tree]=listing
        entries[label]=seen_trees[tree]
    blobs={}
    if sizes:
        values=git('cat-file','--batch',stdin=''.join(k+'\n' for k in sizes).encode('ascii'))
        pos=0
        for oid,size in sizes.items():
            header=f'{oid} blob {size}\n'.encode()
            require(values.startswith(header,pos),'unexpected blob header')
            pos+=len(header)
            body=values[pos:pos+size]
            pos+=size
            require(len(body)==size and values[pos:pos+1]==b'\n','truncated blob')
            blobs[oid]=(body,hashlib.sha256(body).hexdigest())
            pos+=1
        require(pos==len(values),'unexpected trailing data')
    sections={}
    for label,listing in entries.items():
        files={}
        for name,(oid,mode) in listing.items():
            leaf=name.rsplit('/',1)[-1]
            role='dependency' if leaf in DEPENDENCIES else 'runtime' if leaf in RUNTIME else 'source'
            files[name]=dict(sha256=blobs[oid][1],bytes=sizes[oid],mode=mode,role=role)
        sections[label]=dict(tree=targets[label],files=files)
    return sections,{key:{name:blobs[oid][0] for name,(oid,_) in listing.items()} for key,listing in entries.items()}

def load(raw):
    def unique(pairs):
        values=dict(pairs)
        require(len(pairs)==len(values),'duplicate manifest field')
        return values
    return json.loads(raw.decode('utf-8'),object_pairs_hook=unique)

def is_link(p):
    return p.is_symlink() or (hasattr(p,'is_junction') and p.is_junction())

def unlinked(path):
    root=Path(os.path.abspath(path))
    if sys.platform=='darwin' and root.parts[1:2] in (('tmp',),('var',)):
        root=Path('/private',*root.parts[1:])
    require(not is_link(root) and root.resolve()==root,'linked output parent')
    return root

def destination(output):
    output=Path(os.path.abspath(output))
    require(not output.exists() and not is_link(output),'choose a new output directory')
    root=unlinked(output.parent)
    require(root.is_dir(),'invalid output parent')
    return root/output.name

def restore(dest,inventory,files):
    # Materialize raw bytes directly. Git checkout may apply attributes or line-ending conversions.
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix='.trail-') as tmp:
        staging=Path(tmp)/'tree'
        staging.mkdir(mode=0o700)
        for name,meta in inventory.items():
            path=staging/name
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with path.open('xb') as f:f.write(files[name])
            path.chmod(0o700 if meta['mode']=='100755' else 0o600)
            require(digest(path)==meta['sha256'],'restored file differs')
        require(not dest.exists() and not is_link(dest),'output already exists')
        staging.rename(dest)

def checked_files(folder,*,reuse=False,standalone=True):
    """Hash files only once. Replay checks patch data as it is applied."""
    folder=Path(folder)
    require(not is_link(folder) and folder.is_dir(),'unsafe report directory')
    folder=folder.resolve(strict=True)
    def file(name):
        require(isinstance(name,str) and re.fullmatch(r'[a-zA-Z0-9_.-]+',name) and name not in ('.','..'),'invalid file name')
        f=folder/name
        require(f.is_file() and not is_link(f) and f.lstat().st_nlink==1,'missing or unsafe file: '+name)
        return f
    def data(name,limit):
        f=file(name)
        require(f.stat().st_size<=limit,'file too large: '+name)
        raw=f.read_bytes()
        if name!='SHA256.json':require(hashlib.sha256(raw).hexdigest()==manifest.get(name),'checksum mismatch: '+name)
        return raw
    manifest=load(data('SHA256.json',16*1024**2))
    required={'base.patch','timeline.json','environment.json','replay.py'} if standalone else {'timeline.json','index.html'}
    require(isinstance(manifest,dict) and required<=manifest.keys(),'incomplete manifest')
    if reuse:
        require({p.name for p in folder.iterdir()}==set(manifest)|{'SHA256.json'} and 'index.html' in manifest,
                'Unexpected report contents. Choose a fresh output folder.')
    for name,checksum in manifest.items():
        require(name!='SHA256.json' and isinstance(checksum,str) and re.fullmatch('[0-9a-f]{64}',checksum),'invalid checksum')
        if not standalone or (not name.endswith('.patch') and name not in ('timeline.json','environment.json')):
            require(digest(file(name))==checksum,'checksum mismatch: '+name)
    return manifest,data

def receipt(folder,output=None,*,executable=None,step=None,reuse=False):
    dest=destination(output) if output is not None else None
    manifest,data=checked_files(folder,reuse=reuse)
    obj=load(data('timeline.json',64*1024**2))
    environment=load(data('environment.json',64*1024**2))
    require(isinstance(obj,dict) and type(obj.get('format'))==int and obj['format'] in (1,2,3,4,5),'unsupported timeline')
    require(obj.get('complete_range') is True and obj.get('source_replay') is True
            and obj.get('environment_verified',False) is False and isinstance(obj.get('steps'),list) and obj['steps'],'missing baseline')
    require(all(isinstance(obj.get(k),str) and ID.fullmatch(obj[k]) for k in ('base','base_tree','head')),'invalid baseline')
    if executable is None:
        executable='/usr/bin/git' if sys.platform=='darwin' else next(
            (str(Path(d)/('git.exe' if os.name=='nt' else 'git')) for d in os.get_exec_path()
             if Path(d).is_absolute() and (Path(d)/('git.exe' if os.name=='nt' else 'git')).is_file()),None)
    require(executable and Path(executable).is_absolute(),'Git missing from PATH')
    total=len(obj['steps'])
    require(step is None or (type(step)==int and 0<=step<=total),'step outside range')
    step=total if step is None else step
    with tempfile.TemporaryDirectory() as td:
        git=command(executable,Path(td).resolve())
        git('init','--quiet','--template=')
        git('read-tree','--empty')
        patches=set()
        def apply(name,tree,prior=None):
            require(isinstance(tree,str) and ID.fullmatch(tree),'invalid tree')
            if name is None:
                require(prior==tree,'tree changed without a patch')
                return
            require(isinstance(name,str) and name in manifest and name.endswith('.patch') and name not in patches,'unlisted or repeated patch')
            patches.add(name)
            patch=data(name,MAX_TREE*5)
            if patch:git('apply','--cached','--whitespace=nowarn','-',stdin=patch)
            require(git('write-tree').decode().strip()==tree,'tree mismatch: '+name)
        apply('base.patch',obj['base_tree'])
        previous=obj['base']
        prior=selected=obj['base_tree']
        if obj['format']==5:
            first=obj['steps'][0]
            require(obj.get('retained_start') is True and isinstance(first,dict) and first.get('parent') is None
                    and first.get('commit')==previous and first.get('tree')==prior and not first.get('files')
                    and 'patch' not in first,'invalid retained start')
            previous=None
        for index,item in enumerate(obj['steps'],1):
            require(isinstance(item,dict) and item.get('parent')==previous and not item.get('unconfirmed')
                    and not item.get('patch_omitted') and isinstance(item.get('commit'),str)
                    and ID.fullmatch(item['commit']),'discontinuous history')
            apply(item.get('patch'),item.get('tree'),prior)
            previous=item['commit'];prior=item['tree']
            if index==step:selected=prior
        require(previous==obj['head'],'head mismatch')
        require(patches=={n for n in manifest if n.endswith('.patch')},'unreferenced patch')
        targets=dict(baseline=obj['base_tree'],final=prior)
        if selected not in targets.values():targets['requested']=selected
        label=next(k for k,v in targets.items() if v==selected)
        sections,contents=trees(git,targets)
        if obj['format']>=4:
            require(isinstance(environment,dict) and environment.get('format')==INVENTORY
                    and environment.get('runtime_verified') is False and
                    environment.get('source')=={k:sections[k] for k in ('baseline','final')},'source inventory mismatch')
            for key in ('baseline','final'):
                expected=[p for p in sections[key]['files'] if p.rsplit('/',1)[-1] in LOCKS]
                require(environment.get(key+'_locks')==expected,'dependency inventory mismatch')
        info=checked_coverage(obj,environment,step)
        inventory=sections[label]['files']
        if dest:restore(dest,inventory,contents[label])
        return dict(format='trailhistory.replay/1',steps=total,selected_step=step,tree=selected,files=len(inventory),
                    source_verified=True,inventory_verified=obj['format']>=4,materialized=bool(dest),
                    environment_verified=False,project_tests_run=False,**info)

def verify(folder,output=None,*,executable=None,step=None):
    return receipt(folder,output,executable=executable,step=step)['steps']

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Verify archived source snapshots offline')
    parser.add_argument('--from-dir',type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument('--out',type=Path,help='also materialize sources in a new directory')
    parser.add_argument('--step',type=int,help='select this step, 0 for baseline')
    parser.add_argument('--json',action='store_true')
    args=parser.parse_args()
    try:result=receipt(args.from_dir,args.out,step=args.step)
    except (ValueError,OSError,subprocess.SubprocessError) as error:raise SystemExit(str(error))
    if args.json:print(json.dumps(result))
    else:
        print('Verified the archived baseline and',result['steps'],'source trees. Project tests were not run.')
        if result['capture']=='unknown':print('Capture completeness is unknown for this legacy package.')
        elif result['capture']=='partial':
            print(PARTIAL_WARNING,'Replay covers archived files only.')
            partial=result['partial_steps']
            sample=', '.join(f'#{n}' for n in partial[:12]) or 'none'
            if len(partial)>12:sample+=f' ... ({len(partial)} total)'
            print('Baseline:',result['base_capture'],'| Partial steps:',sample,
                  '| Selected step',result['selected_step'],result['selected_capture'])
