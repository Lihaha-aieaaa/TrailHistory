"""On-demand, project-local GitHub Actions evidence. Never fetch logs or upload tree IDs."""
import argparse,hashlib,json,re,time

LIMIT=500
RESULTS=('success','failure','cancelled','timed_out','skipped','neutral','action_required','stale','startup_failure')
QUERY='''[.workflow_runs[] | {id,run_attempt,workflow_id,head_sha,status,conclusion,event,
 commit:.head_commit.id,tree:.head_commit.tree_id,repo:.repository.full_name,
 repo_id:.repository.id,origin:.head_repository.id}]'''

def valid_repo(name):
    return (isinstance(name,str) and
            re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}',name)
            and name.split('/')[1] not in ('.','..'))

def number(n):return type(n) is int and 0<n<2**63
def sha(s):return isinstance(s,str) and re.fullmatch('[a-f0-9]{40}',s)

def load(r):
    path=r.HOME/'actions.json'
    if r.host.linked(path):raise ValueError('Linked Actions cache')
    if not path.exists():return {}
    if not path.is_file() or path.stat().st_size>512*1024:raise ValueError('Invalid Actions cache')
    data=r.read(path)
    if (not isinstance(data,dict) or not valid_repo(data.get('repo')) or not number(data.get('repo_id'))
            or not isinstance(data.get('runs'),list) or len(data['runs'])>LIMIT):
        raise ValueError('Invalid Actions repository')
    for row in data['runs']:
        if (not isinstance(row,dict) or not all(number(row.get(k)) for k in ('id','attempt','workflow'))
                or not sha(row.get('tree')) or not sha(row.get('commit')) or row.get('result') not in RESULTS):
            raise ValueError('Invalid Actions run')
    return data

def fetch(r,repo):
    gh=r.extension('remote').executable()
    # One fixed GET. Do not use a project directory as cwd or run a shell.
    payload=r.execute([gh,'api','--hostname','github.com','--method','GET',
                       'repos/'+repo+'/actions/runs?per_page=100','--jq',QUERY],timeout=25)
    items=json.loads(payload)
    if not isinstance(items,list) or len(items)>100:raise ValueError('Invalid workflow response')
    return items

def select(row,repo):
    if not isinstance(row,dict) or not isinstance(row.get('repo'),str):return
    if (row['repo'].lower()!=repo or not number(row.get('repo_id')) or row.get('origin')!=row['repo_id']
            or row.get('event') not in ('push','workflow_dispatch','schedule')
            or row.get('status')!='completed' or row.get('conclusion') not in RESULTS
            or not sha(row.get('tree')) or not sha(row.get('commit')) or row.get('head_sha')!=row['commit']
            or not all(number(row.get(k)) for k in ('id','run_attempt','workflow_id'))):return
    return dict(tree=row['tree'],commit=row['commit'],id=row['id'],attempt=row['run_attempt'],
                workflow=row['workflow_id'],result=row['conclusion'])

def refresh(r,repo):
    if not valid_repo(repo):raise ValueError('Expected OWNER/REPO')
    repo=repo.lower()
    def current():
        data=load(r)
        if data and data['repo']!=repo:raise ValueError('Forget the previous repository before switching')
        return data
    with r.lock('capture.lock'):
        initial=current()
        generation=(r.HOME/'history.git').stat().st_ino
    items=fetch(r,repo)
    # No lock or watcher stall while waiting for the network.
    with r.lock('capture.lock'):
        if current()!=initial or generation!=(r.HOME/'history.git').stat().st_ino:
            raise ValueError('Local history or Actions cache changed during refresh. Retry.')
        pinned=initial.get('repo_id')
        trees=set(r.git('log','--format=%T','main').splitlines())
        prior={(v['id'],v['attempt']):v for v in initial.get('runs',[]) if v['tree'] in trees}
        matched=set()
        for item in items:
            row=select(item,repo)
            if not row:continue
            if pinned and pinned!=item['repo_id']:raise ValueError('GitHub repository ID changed')
            pinned=item['repo_id']
            if row['tree'] not in trees:continue
            key=(row['id'],row['attempt'])
            if key in prior and prior[key]!=row:raise ValueError('Conflicting evidence for the same run attempt')
            matched.add(key)
            prior[key]=row
        runs=[prior[k] for k in sorted(prior,reverse=True)[:LIMIT]]
        updated=dict(repo=repo,repo_id=pinned,runs=runs) if runs else {}
        if updated!=initial:
            if updated:r.write(r.HOME/'actions.json',updated)
            else:(r.HOME/'actions.json').unlink()
            r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))
        return dict(matched=len(matched),retained=len(runs),changed=updated!=initial)

def forget(r):
    with r.lock('capture.lock'):
        path=r.HOME/'actions.json'
        if r.host.linked(path):raise ValueError('Linked Actions cache')
        if path.exists():
            path.unlink()
            r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))

def evidence(r):
    # Broken optional CI metadata must never manufacture a passing result.
    # Its owner can still inspect or replace it using the strict load path.
    try:return project(load(r))
    except (OSError,ValueError,KeyError,TypeError,RecursionError):return {}

def project(data):
    """Export opaque run/workflow keys only. The source repository and commits stay local."""
    def key(kind,n):
        return hashlib.sha256(f"{data['repo_id']}|{kind}|{n}".encode()).hexdigest()[:16]
    result={}
    for row in data.get('runs',[]):
        result.setdefault(row['tree'],[]).append(dict(run_ref=key('run',row['id']),workflow=key('job',row['workflow']),
            attempt=row['attempt'],result=row['result']))
    return result

def main(r,argv):
    parser=argparse.ArgumentParser(prog='actions',allow_abbrev=False,
        description='Local Actions metadata. Only --refresh contacts GitHub. No prompts, logs or files are sent.')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--refresh',metavar='OWNER/REPO',help='request the latest 100 runs and match exact trees offline')
    group.add_argument('--forget',action='store_true',help='remove cached CI metadata, keeping existing exports')
    a=parser.parse_args(argv)
    if a.refresh is not None:return print(json.dumps(refresh(r,a.refresh)))
    if a.forget:return forget(r)
    with r.lock('capture.lock'):print(json.dumps(load(r),indent=2))
