"""Explicit local timeline reset. Only recorder-owned state may be moved."""
import argparse,json,shutil,time

STATE=('history.git','last.json','links','current','calls.json','launches.json','graph.json',
       'prompt.json','verified-results.json','latest.html','sources.json','resumed.json')
MARK='clear.json'

def inspect(r):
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
    usage=r.extension('storage').usage(home)
    return dict(project=str(r.ROOT),head=head,steps=int(r.git('rev-list','--count','main'))-1,
                local=not (r.REPO or (home/'sync.json').exists() or r.CFG.get('archived')),
                archive_bytes=sum(usage.get(name,0) for name in STATE),
                backup_bytes=usage.get('undo-clear',0),backup=info.get('previous'),
                can_undo=info.get('baseline')==head and not any((home/k).exists() for k in
                    ('links','current','prompt.json','calls.json','launches.json')))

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

def exchange(home,src,dest):
    moved=[]
    try:
        for origin,target in ((home,dest),(src,home)):
            for name in STATE:
                if (origin/name).exists():
                    (origin/name).rename(target/name)
                    moved.append((origin/name,target/name))
    except BaseException:
        for old,new in reversed(moved):new.rename(old)
        raise

def run(r,op='preview',confirm=None):
    home=r.HOME
    backup=home/'undo-clear'
    with r.lock('push.lock'),r.lock('capture.lock'):
        before=inspect(r)
        if op=='preview':return before
        if not before['local']:raise ValueError('Only local projects without sync history can be reset')
        if op not in ('clear','undo','purge'):raise ValueError('Invalid action')
        key=before['head'] if op=='clear' else before['backup']
        if not key or confirm!=key:raise ValueError('Preview again and confirm the full commit ID')
        if op=='purge':
            if r.git('rev-parse','main',repo=backup/'history.git')!=key:raise ValueError('Unexpected backup')
            shutil.rmtree(backup)
        else:
            if op=='clear' and not before['steps']:raise ValueError('Timeline already empty')
            if op=='clear' and before['backup']:raise ValueError('Undo or purge the existing backup first')
            if op=='undo' and not before['can_undo']:raise ValueError('New steps recorded. Undo would overwrite them.')
            if op=='undo' and r.git('rev-parse','main',repo=backup/'history.git')!=key:raise ValueError('Unexpected backup')
            stage=home/'reset-stage'
            stage.mkdir(mode=0o700)
            try:
                if op=='clear':
                    new=baseline(r,stage,key)
                    r.write(stage/'resumed.json',dict(since=int(time.time()*1000)))
                    backup.mkdir(mode=0o700)
                    r.write(backup/MARK,dict(previous=key,baseline=new))
                    exchange(home,stage,backup)
                else:
                    try:exchange(home,backup,stage)
                    except BaseException:
                        if not any(stage.iterdir()):stage.rmdir()
                        raise
                    (backup/MARK).unlink()
                    backup.rmdir()
            except BaseException:
                if op=='clear' and (home/'history.git').exists() and r.head()==key and not (backup/'history.git').exists():
                    (backup/MARK).unlink(missing_ok=True)
                    if backup.exists():backup.rmdir()
                    shutil.rmtree(stage)
                raise
            shutil.rmtree(stage)
        try:r.extension('storage').guard(r,True)
        except RuntimeError:pass
        return inspect(r)

def main(r,argv):
    p=argparse.ArgumentParser(prog='cleanup',allow_abbrev=False,
        description='Preview by default. Clear keeps the last tracked tree and one undo copy. Purge permanently removes that copy only.')
    p.add_argument('operation',nargs='?',choices=['preview','clear','undo','purge'],default='preview')
    p.add_argument('--confirm',help='full head for clear or full backup ID for undo/purge')
    args=p.parse_args(argv)
    print(json.dumps(run(r,args.operation,args.confirm),ensure_ascii=False,indent=2))
