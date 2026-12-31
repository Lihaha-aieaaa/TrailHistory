"""Local per-project delivery and public verification receipts. Never sends a draft."""
import hashlib,json,os,re,time

FILE='publication.json'
FORMAT='trailhistory.publication/1'
LIMIT=2*1024**2
STATES=('draft','verified','unmatched','unavailable','detached')

def require(ok):
    if not ok:raise ValueError('请核对本项目的权限、轮次、清洗副本和公开编号。')

def _project(r):
    projects=r.extension('projects')
    return projects.project_key(projects.project_name(r),r.ROOT)

def read(r):
    path=r.HOME/FILE
    require(not r.host.linked(path) and path.resolve()==path)
    try:info=r.host.regular_file(path)
    except FileNotFoundError:return {}
    require(info.st_size<=LIMIT)
    data=json.loads(r.host.read_stable(path,info,LIMIT),object_pairs_hook=r.extension('trace_review').unique)
    require(isinstance(data,dict) and data.get('project')==_project(r) and data.get('format')==FORMAT)
    entries=data.get('entries')
    require(isinstance(entries,dict))
    for name,row in entries.items():
        require(r.extension('sent_reviews').NAME.fullmatch(name) and isinstance(row,dict)
                and set(row)=={'status','time','remote_id','proof','clean_sha256','linked'}
                and row['status'] in STATES and type(row['time'])==int and type(row['linked'])==bool
                and all(isinstance(row[k],str) and re.fullmatch('[0-9a-f]{64}',row[k]) for k in ('proof','clean_sha256'))
                and isinstance(row['remote_id'],str)
                and (row['remote_id']=='' if row['status']=='detached' else
                     r.extension('public_trace').ID.fullmatch(row['remote_id'])))
    return entries

def write(r,entries):
    data=dict(format=FORMAT,project=_project(r),entries=entries)
    require(len(json.dumps(data).encode())<=LIMIT)
    r.write(r.HOME/FILE,data)

def _proof(r,link,receipt):
    identity=[_project(r),link['agent'],link['session'],link['round'],receipt,
              r.extension('client_access').scope_digest(r.CFG)]
    return hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()

def remember(r,folder,link,receipt,item):
    """Caller holds push.lock. The site acknowledged a private draft only."""
    entries=read(r)
    require(folder.name not in entries and r.extension('public_trace').ID.fullmatch(item))
    entries[folder.name]=dict(status='draft',time=int(time.time()),remote_id=item,
            proof=_proof(r,link,receipt),clean_sha256=receipt['hashes'][1],linked=False)
    write(r,entries)

def review_names(r,key=None,*,include_local=False):
    # Local metadata only. Opening or linking a copy still requires full validation.
    root=r.HOME/'share'
    if not root.exists():return []
    require(not r.host.linked(root) and root.resolve()==root and root.is_dir())
    valid=r.extension('sent_reviews').NAME.fullmatch
    markers=['checks.json']
    if include_local:markers.extend(('local.json','blocked.json'))
    return sorted(p.name for p in root.iterdir() if valid(p.name) and (key is None or p.name.startswith(key+'-'))
                  and not r.host.linked(p) and p.resolve()==p and p.is_dir()
                  and any(not r.host.linked(p/m) and (p/m).is_file() for m in markers))

def select(r,key,name=None):
    require(isinstance(key,str) and re.fullmatch('[0-9a-f]{10}',key))
    root=r.HOME/'share'
    require(root.resolve()==root and root.is_dir())
    valid=r.extension('sent_reviews').NAME.fullmatch
    if not name:
        names=review_names(r,key)
        if len(names)!=1:raise ValueError('未找到唯一清洗副本，请用 --review 指定复核目录短名。')
        name=names[0]
    require(valid(name) and name.startswith(key+'-') and (root/name).resolve()==root/name)
    return root/name

def _guard(r,folder):
    require(r.scope.active(r) and folder.resolve()==folder and not r.host.linked(folder))
    share=r.extension('share')
    link,_=share.local_review(r,folder.name)
    receipt=share.receipt(r,folder)
    share.check_link(r,link,receipt.get('generation'))
    require(receipt.get('agent')==link['agent'] and link.get('prompt_reason') not in ('disabled','opt_out'))
    stamp=tuple(tuple(r.stamp(r.host.regular_file(folder/k))) for k in
                ('checks.json','trace.cleaned.jsonl','trace.review.json'))
    return link,receipt,stamp

def revision(r):
    # Atomic replacements change directory metadata even for link additions.
    state=[]
    for key in ('last.json','task-index.json','model-notes.json','verified-results.json','links','calls.json','current'):
        try:state.append(r.stamp((r.HOME/key).lstat()))
        except FileNotFoundError:state.append(None)
    if (r.HOME/'history.git').is_dir():state.append(r.head())
    return state

def history_blocks(r,links=None):
    # The current index can be stale or repaired. Compare it with independent
    # labels committed by the recorder, never with a second copy of the index.
    blocked=set()
    if not (r.HOME/'history.git').is_dir():return blocked
    title=r.extension('events').TITLE
    if links is None:links={}
    for line in r.git('log','--format=%s','main').splitlines():
        match=title.match(line)
        if not match:continue
        source,key,action=match.groups()
        if key=='local':continue
        detail=line[match.end():]
        # File examples and command names are not labels.
        if action in ('prompt','subagent','delegation-pending'):tags=detail
        elif ' | ' in detail:tags=detail.rsplit(' | ',1)[1]
        else:continue
        tokens=tags.split()
        private='scope=local_only' in tokens
        fields=[v.split('=',1) for v in tokens if '=' in v]
        if not private and not fields:continue
        link=r.relationship(key,cache=links)
        expected={'session':r.fingerprint(link['session']) if link.get('session') else None,
                  'parent':r.fingerprint(link['parent']) if link.get('parent') else None,
                  'from':link.get('parent_round'),'call':link.get('call_id')}
        if private or link.get('share_blocked') or link.get('agent')!=source or any(
                name in expected and value!=expected[name] for name,value in fields):
            blocked.add(key)
            if expected['session']:blocked.add((link.get('agent'),expected['session']))
            blocked.update((source,value) for name,value in fields if name=='session')
    return blocked

def local(r,folder,previous=None,*,blocked=None):
    """Check only the reviewed documents. No calls to list, prep or upload."""
    link,receipt,stamp=_guard(r,folder)
    if blocked is None:blocked=history_blocks(r)
    require(link['round'] not in blocked and (link['agent'],r.fingerprint(link['session'])) not in blocked)
    proof=_proof(r,link,receipt)
    if previous:require(previous['proof']==proof)
    r.extension('share').inspect_copy(r,link,folder,shown=tuple(receipt['hashes'][1:]))
    public=r.extension('public_trace')
    clean=folder/'trace.cleaned.jsonl'
    raw=r.host.read_stable(clean,r.host.regular_file(clean),public.LIMIT)
    require(hashlib.sha256(raw).hexdigest()==receipt['hashes'][1])
    harness=r.extension('trace_sources').HARNESSES[link['agent']]
    expected=public.fingerprint(raw,harness)
    require(_guard(r,folder)==(link,receipt,stamp))
    return dict(link=link,proof=proof,clean_sha256=receipt['hashes'][1],stamp=stamp,
                harness=harness,expected=expected,scope=receipt["scope"])

def confirm(r,folder,snapshot):
    link,receipt,stamp=_guard(r,folder)
    require(stamp==snapshot['stamp'] and snapshot['link']==link
            and snapshot['proof']==_proof(r,link,receipt))

def check_rules(r,snapshots):
    share=r.extension('share')
    rules=share.cli('folders')
    require(share.permitted(r.ROOT,rules) and all(share.permitted(r.ROOT/s['scope'],rules) and
            r.accepts_directory(r.ROOT/s['scope']) for s in snapshots))

def disconnect(r,names):
    # Caller holds push.lock. Keep the duplicate-send guard after unlinking.
    entries=read(r)
    changed=False
    for name in names:
        if name in entries and entries[name]['remote_id']:
            entries[name]=dict(entries[name],status='detached',time=int(time.time()),remote_id='',linked=False)
            changed=True
    if changed:write(r,entries)
    return changed

def check(r,key,value=None,*,name=None,detach=False,cancel=lambda:False):
    """Network operations hold no recorder locks. Compare the selection on commit."""
    if detach:
        require(isinstance(key,str) and re.fullmatch('[0-9a-f]{10}',key))
        with r.lock('push.lock'):
            names=[n for n,v in read(r).items() if n.startswith(key+'-') and v['remote_id'] and (not name or name==n)]
            require(len(names)==1 and disconnect(r,names))
        return 'detached',None
    folder=select(r,key,name)
    public=r.extension('public_trace')
    entry=read(r).get(folder.name)
    if value is None:
        require(entry and entry['remote_id'])
        item=entry['remote_id']
    else:item=public.identifier(value)
    if entry and entry['remote_id'] and item!=entry['remote_id']:
        raise ValueError('已记录其他编号，请先核对并断开原关联。')
    initial=revision(r)
    snapshot=local(r,folder,entry if entry and entry['remote_id'] else None)
    if cancel():raise InterruptedError()
    status=public.verify(item,snapshot['harness'],snapshot['expected'])
    if cancel():raise InterruptedError()
    if status!='verified' and not entry:return status,None
    if status=='verified':check_rules(r,[snapshot])
    with r.lock('readers.lock'),r.lock('push.lock'),r.lock('capture.lock'):
        entries=read(r)
        require(entries.get(folder.name)==entry and initial==revision(r))
        confirm(r,folder,snapshot)
        if cancel():raise InterruptedError()
        if status=='verified':
            require(not any(n!=folder.name and row['remote_id']==item for n,row in entries.items()))
        elif not entry['remote_id']:return status,None
        entries[folder.name]=dict(status=status,time=int(time.time()),remote_id=item,
                proof=snapshot['proof'],clean_sha256=snapshot['clean_sha256'],
                linked=status=='verified' or bool(entry and entry['linked']))
        write(r,entries)
    return status,snapshot if status=='verified' else None
