"""Explicit local timeline reset. Only recorder-owned state may be moved."""
import argparse,contextlib,hashlib,json,re,time

STATE=('history.git','last.json','links','current','calls.json','launches.json','graph.json','actions.json',
       'prompt.json','verified-results.json','latest.html','sources.json','resumed.json','association.json','candidates.json','discussion.json','task-index.json','bound-archive.json','trimmed.json','milestones','model-notes.json','model-reminders.json')
MARK='clear.json'
MEASURE=(*STATE,'undo-clear')
VISIBLE_ACTIONS={'boundary','prompt','subagent','delegation-pending','test','edit','shell','tool','checkpoint','change','request'}

def _identity(path):
    s=path.lstat()
    return s.st_dev,s.st_ino

def _store_id(r):
    # The approved view belongs to these directories, not a replacement
    # archive at the same path with an identical set of Git commits.
    paths=(r.ROOT,r.HOME,r.HOME/'history.git',r.HOME/'undo-clear',r.HOME/'undo-clear/history.git')
    parts=[_identity(p) if p.exists() else None for p in paths]
    for name in ('milestones','model-notes.json','discussion.json','task-index.json','bound-archive.json'):
        notes=r.HOME/name
        if notes.exists():parts.append((_identity(notes),notes.stat().st_mtime_ns))
    return hashlib.sha256(repr(parts).encode()).hexdigest()

def _check_repo(r,repo):
    if any((repo/key).exists() or r.host.linked(repo/key) for key in
           ('objects/info/alternates','info/grafts','worktrees')):
        raise ValueError('Unsupported shared history')
    if r.git('for-each-ref','--format=%(refname)',repo=repo)!='refs/heads/main':
        raise ValueError('Unexpected archive references')

def _inspect(r,totals=None):
    """Separate displayed facts from Git internals. Never return prompts or commit messages."""
    home=r.HOME
    backup=home/'undo-clear'
    for root in (home,backup):
        if root.resolve()!=root or any(r.host.linked(p) for p in [root,root/MARK,*(root/k for k in STATE)]):
            raise ValueError('Linked archive state')
    if any((home/p).exists() or r.host.linked(home/p) for p in ('reset-stage','previous.git')):
        raise ValueError('Incomplete recovery')
    info=r.read(backup/MARK,{})
    if backup.exists() and (not isinstance(info,dict) or not (backup/'history.git').is_dir() or
            any(not re.fullmatch('[0-9a-f]{40}',str(info.get(k))) for k in ('previous','baseline')) or
            any(p.name not in (*STATE,MARK) for p in backup.iterdir())):
        raise ValueError('Incomplete backup')
    if any(r.host.linked(home/p) for p in ('sync.json','usage.json')):raise ValueError('Linked settings')
    _check_repo(r,home/'history.git')
    if backup.exists():_check_repo(r,backup/'history.git')
    base,rows=r.extension('segments').history(r)
    # Classify only the display rows. Rebuilds always use the untouched Git
    # records below, and a changed classification invalidates the preview.
    links={}
    for v in rows:
        if v.source=='codex' and v.action=='prompt':r.relationship(v.turn,cache=links)
    suggestions=r.extension('report').suggestion_turns(r,links,steps=(base,rows))
    def display(n,v):
        if v.turn in suggestions:return dict(n=n,time=v.time,source='background',action='suggestion')
        return dict(n=n,time=v.time,source=v.source,action=v.action if v.action in VISIBLE_ACTIONS else 'event')
    latest=rows[-1] if rows else base
    head=latest.sha
    active=not r.CFG.get('archived')
    local=active and not r.REPO and not (home/'sync.json').exists() and base is not None and not (home/'history.git/shallow').exists()
    synced=bool(active and r.REPO and not backup.exists() and r.synced()==head)
    if totals is None:totals=r.extension('storage').usage(home,MEASURE)
    state=dict(project=str(r.ROOT),store_id=_store_id(r),head=head,steps=len(rows),local=local,synced=synced,
               generation=r.read(home/'trimmed.json',{}).get('generation',0),
               rows=[display(i,v) for i,v in enumerate(rows,1)],
               archive_bytes=sum(totals.get(name,0) for name in STATE),
               backup_bytes=totals.get('undo-clear',0),backup=info.get('previous'),
               can_undo=info.get('baseline')==head and not any((home/k).exists() for k in
                    ('links','current','prompt.json','calls.json','launches.json','actions.json','association.json','candidates.json','discussion.json','task-index.json','bound-archive.json','milestones','model-notes.json')))
    return state,base,rows

def preview(r):
    with r.lock('capture.lock'):
        return _inspect(r)[0]

def move(src,dest):
    """Idempotent half of an exchange. Never replace a conflicting state file."""
    for name in STATE:
        if (src/name).exists():
            if (dest/name).exists():raise ValueError('Conflicting reset state')
            (src/name).rename(dest/name)

def recover(r):
    """Called under capture.lock. Roll back until the commit marker, then finish cleanup."""
    home=r.HOME
    journal,stage,backup=(home/key for key in ('reset.json','reset-stage','undo-clear'))
    if r.host.linked(journal):raise ValueError('Linked reset journal')
    data=r.read(journal,{})
    op,phase=data.get('op'),data.get('phase')
    if (op not in ('clear','trim','undo','purge') or phase not in ('preparing','saving','installing','committed')
            or (op=='purge' and phase in ('saving','installing'))
            or any(not re.fullmatch('[a-f0-9]{40}',str(data.get(key))) for key in ('before','after'))):
        raise ValueError('Invalid reset journal. Keep all recovery files.')
    for folder in (home,stage,backup):
        if r.host.linked(folder):raise ValueError('Linked reset folder')
        if folder==home or not folder.exists():continue
        for p in folder.iterdir():
            temp=re.fullmatch(r'\.(.+\.json)\.\d+\.\d+\.new',p.name)
            temp=temp and temp[1] in (*STATE,MARK)
            if (p.name not in (*STATE,MARK) and not temp) or r.host.linked(p):
                raise ValueError('Unexpected recovery file. Keep it for review.')
    if any(r.host.linked(home/name) for name in STATE):raise ValueError('Linked archive state')
    committed=phase=='committed'
    if op=='purge':
        if not committed and stage.exists():
            if backup.exists():raise ValueError('Conflicting undo copies')
            stage.rename(backup)
    else:
        src,dest=(stage,backup) if op in ('clear','trim') else (backup,stage)
        if phase=='installing':
            move(home,src)
            data['phase']=phase='saving'
            r.write(journal,data)
        if phase=='saving':move(dest,home)
    if r.head()!=data['after' if committed else 'before']:
        raise ValueError('Unexpected reset HEAD. Keep all recovery files.')
    if op=='trim' and committed and backup.exists():r.host.remove_tree(backup)
    if (op in ('clear','trim') and not committed) or (op=='undo' and committed):
        if backup.exists():
            for p in backup.iterdir():
                if p.name!=MARK and not p.name.endswith('.new'):raise ValueError('Unexpected undo files')
                p.unlink()
            backup.rmdir()
    if stage.exists():r.host.remove_tree(stage)
    journal.unlink()

def _exchange(r,op,before,base,rows,lo,hi):
    """Until committed, undo-clear is the journal's rollback area, never a user backup."""
    home=r.HOME
    journal,stage,backup=(home/name for name in ('reset.json','reset-stage','undo-clear'))
    if any(r.host.linked(p) or p.exists() for p in (journal,stage)):raise ValueError('Unsafe reset paths')
    data=dict(op=op,before=before['head'],after=before['head'])
    def mark(phase):
        data['phase']=phase
        r.write(journal,data)
    mark('preparing')
    try:
        if op=='purge':backup.rename(stage)
        else:
            stage.mkdir(mode=0o700)
            if op=='trim':
                data['after']=r.extension('segments').rebuild(r,stage,base,rows,lo,hi,synced=before['synced'])
                backup.mkdir(mode=0o700)
                src,dest=stage,backup
            else:
                data['after']=before['backup']
                src,dest=backup,stage
            mark('saving')
            move(home,dest)
            mark('installing')
            move(src,home)
            if r.head()!=data['after']:raise ValueError('Unexpected new archive')
        mark('committed')
    finally:recover(r)

def _request(state,op,lo,hi):
    if type(lo)!=int or type(hi)!=int:raise ValueError('Invalid steps')
    if op in ('undo','purge'):
        if not state['local'] or not state['backup'] or (lo,hi)!=(0,0):raise ValueError('Invalid legacy backup')
        if op=='undo' and not state['can_undo']:raise ValueError('New work after reset')
        return
    if op not in ('clear','trim') or state['backup'] or not 1<=lo<=hi<=state['steps']:
        raise ValueError('Invalid steps')
    if (op=='clear')!=((lo,hi)==(1,state['steps'])):raise ValueError('Invalid full selection')
    if not (state['local'] or (state['synced'] and lo==1 and hi<state['steps'])):
        raise ValueError('Only an already synced prefix may be discarded')

def _binding(r):
    path,_,cfg=r.extension('client_access').project_settings(r)
    if (str(r.ROOT)!=cfg.get('root') or r.ROOT.resolve()!=r.ROOT or not r.ROOT.is_dir()
            or r.HOME.resolve()!=r.HOME or r.BASE.resolve()!=r.BASE or not r.HOME.is_relative_to(r.BASE)
            or (cfg.get('repo') or '')!=r.REPO or cfg.get('repo_id')!=r.CFG.get('repo_id')
            or any((r.BASE/p).exists() for p in ('maintenance','uninstalled'))):
        raise ValueError('stale')
    root=r.ROOT.stat()
    if cfg.get('identity',[root.st_dev,root.st_ino])!=[root.st_dev,root.st_ino]:raise ValueError('stale')
    return path,_identity(path),_store_id(r)

def apply(r,state,op,lo,hi,window,language):
    """One operation, one view, one fresh OS challenge. No lock during human interaction."""
    _request(state,op,lo,hi)
    if state['project']!=str(r.ROOT) or window is None:raise ValueError('stale')
    identity=_binding(r)
    if state['head']!=r.head() or state.get('store_id')!=_store_id(r):raise ValueError('stale')
    started=time.monotonic()
    if r.extension('owner_check').verify(op,window=window,language=language) is not True:
        raise ValueError('cancelled')
    with contextlib.ExitStack() as locks:
        for path in (r.BASE/'setup.lock',r.BASE/'projects.lock',r.HOME/'readers.lock',
                     r.HOME/'redacting.lock',r.HOME/'push.lock',r.HOME/'capture.lock'):
            if r.host.linked(path):raise ValueError('stale')
            try:locks.enter_context(r.host.locked(path,timeout=2))
            except TimeoutError:raise ValueError('busy') from None
        if ((r.HOME/'reset.json').exists() or identity!=_binding(r)
                or time.monotonic()-started>60):raise ValueError('stale')
        before,base,rows=_inspect(r,totals={})
        if any(state.get(k)!=v for k,v in before.items() if k not in ('archive_bytes','backup_bytes')):
            raise ValueError('stale')
        _request(before,op,lo,hi)
        if before['backup'] and r.git('rev-parse','main',repo=r.HOME/'undo-clear/history.git')!=before['backup']:
            raise ValueError('stale')
        _exchange(r,'trim' if op=='clear' else op,before,base,rows,lo,hi)
        # The next quota check must calculate the overall total afresh. It
        # would be incorrect to cache the much narrower panel measurement.
        (r.HOME/'usage.json').unlink(missing_ok=True)
        return _inspect(r)[0]

def run(r,op='preview',confirm=None):
    if op!='preview' or confirm is not None:raise ValueError('Use the desktop app for changes')
    return preview(r)

def main(r,argv):
    p=argparse.ArgumentParser(prog='cleanup',allow_abbrev=False,
        description='Read-only preview. Removal requires personal confirmation in the desktop app.')
    p.add_argument('operation',nargs='?',choices=['preview'],default='preview')
    p.parse_args(argv)
    print(json.dumps(preview(r),ensure_ascii=False,indent=2))
