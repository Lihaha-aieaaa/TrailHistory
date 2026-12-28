"""Screen the selected delta once, then stage only files which passed both checks."""
import hashlib,json,os,tempfile,time
from pathlib import Path

PARTIAL=' | capture=partial'
# Never keep names or bytes of newly rejected sources in persistent metadata.
# The bounded hint cache can only *skip* a file, never approve it.
HINTS=4096
LIMIT=320*1024

def partial(subject):
    return subject.endswith(PARTIAL)

def suffix(r,previous):
    return PARTIAL if previous.get('partial') or os.path.lexists(r.HOME/'capture.issue') else ''

def findings(data,stage):
    """A finding can isolate a file only when the complete report maps unambiguously."""
    def unique(pairs):
        value=dict(pairs)
        if len(value)!=len(pairs):raise ValueError('Duplicate scanner field')
        return value
    try:
        values=json.loads(data,object_pairs_hook=unique)
        if not isinstance(values,list) or not values:return None
        names=set()
        for value in values:
            name=value['File']
            if not isinstance(name,str) or not name:return None
            path=Path(name)
            if '..' in path.parts:return None
            rel=path.relative_to(stage) if path.is_absolute() else path
            if not rel.parts or rel.anchor:return None
            names.add(rel.as_posix())
        return names
    except (KeyError,TypeError,ValueError,RecursionError):return None

def hint(name,stamp):
    return hashlib.sha256(json.dumps([name,stamp]).encode()).hexdigest()

def known(r,marker,items,delta):
    keys=marker.get('held')
    if (type(keys) is not list or not 0<len(keys)<=HINTS or not all(type(v) is str for v in keys)
            or marker.get('policy')!=r.rejection_key({})):return set()
    keys=set(keys)
    return {name for name in delta if hint(name,items[name]) in keys}

def warning(r,now,held=(),problem='sensitive pattern in selected source'):
    issue=dict(time=int(time.time()),problem=problem,rejected=r.rejection_key(now))
    if held:
        issue.update(isolated=len(held),policy=r.rejection_key({}),
                     held=[hint(name,now[name]) for name in sorted(held)[:HINTS]])
    return issue

def checked(r,stage,now,delta,held):
    account=r.account_rule()
    # Gitleaks excludes lockfiles, selected directory names and minified JS by
    # path. Give every input a neutral, unique name, retaining language rules.
    # Move approved bytes (no copy) into a separate Git work tree only afterwards.
    inputs=stage.parent/'review'
    inputs.mkdir(mode=0o700)
    mapped={}
    for name in delta:
        if name in held:continue
        raw=r.read_selected(name,now[name])
        try:text=raw.decode('utf-8')
        except UnicodeError:
            held.add(name)
            continue
        if (r.blocked_source(name,text) or r.BLOCK.search(name)
                or (account and (account.search(text) or account.search(name)))):
            held.add(name)
            continue
        suffix=Path(name).suffix.lower()
        alias='source'+str(len(mapped))+(suffix if suffix in ('.php','.yaml','.yml','.tf','.hcl') else '.txt')
        mapped[alias]=name
        with (inputs/alias).open('xb') as f:f.write(raw)
    if mapped:
        r.COUNTS['source_scans']+=1
        try:r.scan(inputs)
        except r.SourceBlocked as exc:
            if not exc.paths or not exc.paths.issubset(mapped):raise
            for alias in exc.paths:held.add(mapped.pop(alias))
    if r.inventory()!=now:raise RuntimeError('unstable file set, retry')
    for alias,name in mapped.items():
        dest=stage/name
        dest.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        # The archive and the project may use different case or Unicode rules.
        if os.path.lexists(dest):raise RuntimeError('Source paths collide in staging')
        (inputs/alias).rename(dest)
        dest.chmod(0o700 if now[name][3]&0o111 else 0o600)
    return list(mapped.values())

def paths_input(names):
    return b''.join(name.encode('utf-8')+b'\0' for name in names)

def tree(r,base,now,delta,removed,held):
    """A disposable Git index never receives unapproved pathspecs or contents."""
    if not base and not now:return r.git('mktree',stdin=b''),[]
    with tempfile.TemporaryDirectory(dir=r.HOME,prefix='scan-') as tmp:
        stage=Path(tmp)/'files'
        stage.mkdir(mode=0o700)
        def stage_git(*args,stdin=None):
            return r.git('--work-tree='+str(stage),*args,stdin=stdin,index=Path(tmp)/'index')
        accepted=checked(r,stage,now,delta,held) if delta else []
        if held and not (accepted or removed):return None,[]
        stage_git('read-tree',base or '--empty')
        if removed:stage_git('update-index','--force-remove','-z','--stdin',stdin=paths_input(sorted(removed)))
        if accepted:
            stage_git('--literal-pathspecs','add','-f','--pathspec-from-file=-','--pathspec-file-nul',stdin=paths_input(accepted))
        tree=stage_git('write-tree')
    paths=accepted if not base else [p for p in r.git('diff','--no-renames','--name-only','-z',base,tree).split('\x00') if p]
    if not set(paths).issubset(set(accepted)|removed) or not all(r.allowed(p) for p in paths):
        raise RuntimeError('unexpected staged path')
    return tree,paths

def inventory(prev,now,held):
    if not held:return now
    items=now.copy()
    for name in held:
        if name in prev:
            # An interrupted capture may have left only the prior Git path.
            # This non-file stamp forces a check when the warning is cleared.
            items[name]=prev[name] or [0]*5
        else:items.pop(name)
    return items
