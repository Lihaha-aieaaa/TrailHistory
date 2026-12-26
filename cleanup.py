"""Explicit local timeline reset. Only recorder-owned state may be moved."""
import argparse,json,re,time

STATE=('history.git','last.json','links','current','calls.json','launches.json','graph.json','actions.json',
       'prompt.json','verified-results.json','latest.html','sources.json','resumed.json','association.json','candidates.json')
MARK='clear.json'

def inspect(r,totals=None):
    home=r.HOME
    backup=home/'undo-clear'
    if any(r.host.linked(p) for root in (home,backup) for p in [root,root/MARK,*(root/k for k in STATE)]):
        raise ValueError('Linked archive state')
    info=r.read(backup/MARK,{})
    if (home/'reset-stage').exists():raise ValueError('Inspect interrupted reset-stage first')
    if backup.exists() and (not info or not (backup/'history.git').is_dir() or
            any(p.name not in (*STATE,MARK) for p in backup.iterdir())):
        raise ValueError('Incomplete backup. Keep undo-clear for recovery.')
    head=r.head()
    usage=totals if totals is not None else r.extension('storage').usage(home)
    return dict(project=str(r.ROOT),head=head,steps=int(r.git('rev-list','--count','main'))-1,
                local=not (r.REPO or (home/'sync.json').exists() or r.CFG.get('archived')),
                archive_bytes=sum(usage.get(name,0) for name in STATE),
                backup_bytes=usage.get('undo-clear',0),backup=info.get('previous'),
                can_undo=info.get('baseline')==head and not any((home/k).exists() for k in
                    ('links','current','prompt.json','calls.json','launches.json','actions.json','association.json','candidates.json')))

def baseline(r,stage,head):
    # Copy only the current tree and reachable blobs. Never read the working directory.
    tree=r.git('rev-parse',head+'^{tree}')
    repo=stage/'history.git'
    r.execute([r.GIT,'init','--bare','--template=','-b','main',str(repo)])
    r.git('pack-objects','--revs',str(repo/'objects/pack/pack'),stdin=(tree+'\n').encode(),timeout=120)
    new=r.git('commit-tree',tree,stdin=b'[baseline local] reset\n',repo=repo)
    r.git('update-ref','refs/heads/main',new,repo=repo)
    r.git('fsck','--strict',repo=repo)
    r.write(stage/'last.json',dict(head=new,time=int(time.time()),step='reset',tool='baseline',count=0))
    return new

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
    if (op not in ('clear','undo','purge') or phase not in ('preparing','saving','installing','committed')
            or (op=='purge' and phase in ('saving','installing'))
            or any(not re.fullmatch('[a-f0-9]{40}',str(data.get(key))) for key in ('before','after'))):
        raise ValueError('Invalid reset journal. Keep all recovery files.')
    for folder in (home,stage,backup):
        if r.host.linked(folder):raise ValueError('Linked reset folder')
        if folder==home or not folder.exists():continue
        for p in folder.iterdir():
            temp=re.fullmatch(r'\.(?:last|resumed|clear)\.json\.\d+\.\d+\.new',p.name)
            if (p.name not in (*STATE,MARK) and not temp) or r.host.linked(p):
                raise ValueError('Unexpected recovery file. Keep it for review.')
    if any(r.host.linked(home/name) for name in STATE):raise ValueError('Linked archive state')
    committed=phase=='committed'
    if op=='purge':
        if not committed and stage.exists():
            if backup.exists():raise ValueError('Conflicting undo copies')
            stage.rename(backup)
    else:
        src,dest=(stage,backup) if op=='clear' else (backup,stage)
        if phase=='installing':
            move(home,src)
            data['phase']=phase='saving'
            r.write(journal,data)
        if phase=='saving':move(dest,home)
    if r.head()!=data['after' if committed else 'before']:
        raise ValueError('Unexpected reset HEAD. Keep all recovery files.')
    if (op=='clear' and not committed) or (op=='undo' and committed):
        if backup.exists():
            for p in backup.iterdir():
                if p.name!=MARK and not p.name.endswith('.new'):raise ValueError('Unexpected undo files')
                p.unlink()
            backup.rmdir()
    if stage.exists():r.host.remove_tree(stage)
    journal.unlink()

def exchange(r,op,head,key):
    home=r.HOME
    journal,stage,backup=(home/name for name in ('reset.json','reset-stage','undo-clear'))
    if any(r.host.linked(p) for p in (journal,stage)) or stage.exists():raise ValueError('Unsafe reset paths')
    data=dict(op=op,before=head,after=head)
    def mark(phase):
        data['phase']=phase
        r.write(journal,data)
    mark('preparing')
    try:
        if op=='purge':backup.rename(stage)
        else:
            stage.mkdir(mode=0o700)
            if op=='clear':
                data['after']=baseline(r,stage,head)
                r.write(stage/'resumed.json',dict(since=int(time.time()*1000)))
                backup.mkdir(mode=0o700)
                r.write(backup/MARK,dict(previous=head,baseline=data['after']))
                src,dest=stage,backup
            else:
                data['after']=key
                src,dest=backup,stage
            mark('saving')
            move(home,dest)
            mark('installing')
            move(src,home)
            if r.head()!=data['after']:raise ValueError('Unexpected new archive')
        mark('committed')
    finally:recover(r)

def run(r,op='preview',confirm=None):
    home=r.HOME
    backup=home/'undo-clear'
    with r.lock('readers.lock'),r.lock('push.lock'),r.lock('capture.lock'):
        before=inspect(r)
        if op=='preview':return before
        if not before['local']:raise ValueError('Only local projects without sync history can be reset')
        if op not in ('clear','undo','purge'):raise ValueError('Invalid action')
        key=before['head'] if op=='clear' else before['backup']
        if not key or confirm!=key:raise ValueError('Preview again and confirm the full commit ID')
        if op=='clear' and not before['steps']:raise ValueError('Timeline already empty')
        if op=='clear' and before['backup']:raise ValueError('Undo or purge the existing backup first')
        if op=='undo' and not before['can_undo']:raise ValueError('New steps recorded. Undo would overwrite them.')
        if op!='clear' and r.git('rev-parse','main',repo=backup/'history.git')!=key:raise ValueError('Unexpected backup')
        exchange(r,op,before['head'],key)
        storage=r.extension('storage')
        totals=storage.usage(home)
        try:storage.guard(r,True,totals=totals)
        except RuntimeError:pass
        return inspect(r,totals)

def main(r,argv):
    p=argparse.ArgumentParser(prog='cleanup',allow_abbrev=False,
        description='Preview by default. Clear keeps the last tracked tree and one undo copy. Purge permanently removes that copy only.')
    p.add_argument('operation',nargs='?',choices=['preview','clear','undo','purge'],default='preview')
    p.add_argument('--confirm',help='full head for clear or full backup ID for undo/purge')
    args=p.parse_args(argv)
    print(json.dumps(run(r,args.operation,args.confirm),ensure_ascii=False,indent=2))
