"""Bound local growth without removing commits, exports or review files."""
import argparse,contextlib,json,os,re,stat,time
from pathlib import Path

class QuotaReached(RuntimeError):pass

def blocked(r):
    return os.path.lexists(r.HOME/'storage.issue')

def threshold(r):
    if r.REPO and 'limit_mib' not in r.CFG:return None
    limit=r.CFG.get('limit_mib',256)
    if type(limit) not in (int,float) or not 0<=limit<float('inf'):raise ValueError('Invalid storage threshold')
    return limit

def usage(home,only=None,*,split_files=False,cancel=None):
    # A removal preview counts precisely the local state that can be swapped.
    # Even quota checks exclude other projects and installer rollback copies.
    totals={}
    def fail(e):raise e
    for directory,dirs,files in os.walk(home,onerror=fail):
        if cancel and cancel():raise InterruptedError()
        root=Path(directory)
        if root==home:
            dirs[:]=[d for d in dirs if d not in ('projects','rollback') and (only is None or d in only)]
        # Windows directory junctions are not always reported as symlinks.
        if os.name=='nt':
            dirs[:]=[d for d in dirs if not (root/d).lstat().st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT]
        for i,name in enumerate(files):
            if cancel and i and i%256==0 and cancel():raise InterruptedError()
            if root==home and only is not None and name not in only:continue
            path=root/name
            label=path.relative_to(home).parts[0] if root!=home or only is not None or split_files else 'runtime'
            try:info=path.lstat()
            except FileNotFoundError:continue
            totals[label]=totals.get(label,0)+(info.st_blocks*512 if hasattr(info,'st_blocks') else info.st_size)
    return totals

def cached_usage(r):
    stamp=r.cached(r.HOME/'usage.json',{})
    if (type(stamp.get('time')) in (float,int) and type(stamp.get('used')) is int
            and stamp['used']>=0 and 0<=time.time()-stamp['time']<60):
        return stamp['used']

def measure(r,limit):
    totals=usage(r.HOME)
    used=sum(totals.values())
    if limit is not None:r.write(r.HOME/'usage.json',dict(time=time.time(),used=used))
    return totals,used

def over_limit(r,used,limit):
    if limit is not None and used>=limit*1048576:
        if not blocked(r):
            r.notice('storage',QuotaReached('Storage threshold reached. Run storage --compact or move reviewed exports.'))
        return True
    if blocked(r):r.notice('storage')
    return False

def guard(r,refresh=False):
    limit=threshold(r)
    used=None if refresh or limit is None else cached_usage(r)
    if limit is not None and used is None:
        # Hooks, workers and exports can all arrive at expiry. Only the
        # first one walks this store. A cache hit never takes another lock.
        with r.lock('usage.lock'):
            if not refresh:used=cached_usage(r)
            if used is None:_,used=measure(r,limit)
    if over_limit(r,used,limit):raise QuotaReached('Storage threshold reached; run storage')

def review_references(r):
    """Protect even older review copies outside the bounded recent list. No trace reads."""
    data=r.extension('redactions').read(r)
    turns={item['round'] for item in data['pending'].values()}
    if data['job']:turns.add(data['job']['round'])
    root=r.HOME/'share'
    if r.host.linked(root):raise ValueError('Linked review folder')
    if root.is_dir():
        names=r.extension('sent_reviews').NAME
        turns.update(p.name[:10] for p in root.iterdir() if names.fullmatch(p.name))
    return turns

def stale(r):
    cutoff=time.time()-90*86400
    keep=set(re.findall(r'\[\w+ ([0-9a-f]{10})\]',r.git('log','--format=%s','main')))
    links={}
    if any(r.host.linked(r.HOME/d) for d in ('current','links')):raise ValueError('Linked cursor folder')
    reviews=review_references(r)
    keep.update(reviews)
    sessions=set()
    for p in (r.HOME/'links').glob('*.json'):
        if r.host.linked(p) or not re.fullmatch('[a-f0-9]{10}',p.stem):continue
        row=r.read(p)
        if row.get('round')!=p.stem:continue
        links[p.stem]=p
        if p.stem in reviews and row.get('agent') in r.extension('trace_sources').HARNESSES and row.get('session'):
            sessions.add(r.fingerprint(row['agent']+'|'+row['session']))
        if p.stat().st_mtime>=cutoff:keep.add(p.stem)
        keep.update(row.get(k) for k in ('parent_round','trace','candidate_parent_round') if row.get(k)!=p.stem)
    for p in (r.HOME/'current').glob('*'):
        if not re.fullmatch('[a-f0-9]{10}',p.name) or r.host.linked(p) or not p.is_file():continue
        row=r.read(p)
        if p.name not in sessions and p.stat().st_mtime<cutoff and set(row)=={'round'}:yield p
        else:keep.add(row.get('round'))
    for k in links.keys()-keep:yield links[k]

def main(r,argv):
    p=argparse.ArgumentParser(prog='storage',description='Usage and maintenance. No history or report deletion.')
    p.add_argument('--compact',action='store_true',help='lossless git gc')
    p.add_argument('--prune',action='store_true',help='remove only stale cursors and unreferenced links older than 90 days')
    p.add_argument('--json',action='store_true',help='refresh and print only storage usage and quota status')
    a=p.parse_args(argv)
    idle=r.extension('redactions').worker_lock(r) if a.prune else contextlib.nullcontext()
    with idle,r.lock('push.lock'),r.lock('capture.lock'):
        if a.compact:
            head=r.head()
            r.git('gc','--no-prune',timeout=300)
            if head!=r.head():raise RuntimeError('unexpected HEAD change')
        if a.prune or not a.json:
            items=list(stale(r))
            if a.prune:
                for path in items:path.unlink()
            if not a.json:print('Removed' if a.prune else 'Eligible stale metadata',len(items))
        limit=threshold(r)
        with r.lock('usage.lock'):
            totals,used=measure(r,limit)
            reached=over_limit(r,used,limit)
        if a.json:return print(json.dumps(dict(usedBytes=used,limitMiB=limit,storageBlocked=reached)))
        for name,size in sorted(totals.items(),key=lambda x:-x[1])[:10]:print(name,round(size/1048576,2),'MiB')
        print('Total',round(used/1048576,2),'MiB · threshold',('remote retention' if limit is None else str(limit)+' MiB'))
        if reached:print('Storage threshold reached. Capture paused until space is available.')
