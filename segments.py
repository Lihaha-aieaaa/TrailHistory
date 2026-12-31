"""Rebuild a retained linear source history in an empty private directory.

Only the archive is read. Source workspaces, original sessions and network
remotes are never consulted. The caller verifies consent, locks and swaps.
"""
import hashlib,re,secrets,time
from typing import NamedTuple

SHA=re.compile('[0-9a-f]{40}')
ROUND=re.compile('[0-9a-f]{10}')
LIMIT=10000

class Step(NamedTuple):
    sha:str
    tree:str
    time:int
    source:str
    turn:str
    action:str
    partial:bool=False

def history(r,repo=None,*,for_removal=True):
    """One metadata pass, with the same numbering as report.history()."""
    limit=['--max-count='+str(LIMIT+2)] if for_removal else []
    raw=r.git('log','--no-show-signature','--reverse',*limit,'-z',
              '--format=%H%x00%T%x00%at%x00%P%x00%s','main',repo=repo)
    title=r.extension('events').TITLE
    fields=raw.removesuffix('\0').split('\0')
    if len(fields)%5:raise ValueError('Invalid history')
    rows=[]
    previous=''
    for i in range(0,len(fields),5):
        sha,tree,ts,parent,subject=fields[i:i+5]
        match=title.match(subject)
        if (not match or not SHA.fullmatch(sha) or not SHA.fullmatch(tree)
                or parent!=previous or (rows and match[1]=='baseline')):
            raise ValueError('Unsupported or incomplete history')
        rows.append(Step(sha,tree,int(ts),*match.groups(),r.extension('capture').partial(subject)))
        previous=sha
    base=rows.pop(0) if rows[0].source=='baseline' else None
    if for_removal and len(rows)>LIMIT:raise ValueError('History too large for interactive removal')
    return base,rows

def _messages(r,steps):
    # Read bodies only for retained steps and only after verification.
    if not steps:return {}
    keys={row.sha for row in steps}
    raw=r.git('log','--no-walk','--no-show-signature','-z','--format=%H%x00%B','--stdin',
              stdin=('\n'.join(keys)+'\n').encode(),timeout=120)
    fields=raw.removesuffix('\0').split('\0')
    messages=dict(zip(fields[::2],fields[1::2],strict=True))
    if messages.keys()!=keys:raise ValueError('Missing retained messages')
    return messages

def _import(r,repo,records):
    # Pack unique retained trees and their reachable blobs only. No deleted
    # commits, reflogs, or orphaned objects are imported from the old store.
    trees=dict.fromkeys(step.tree for step,_ in records)
    r.git('pack-objects','--revs',str(repo/'objects/pack/pack'),
          stdin=('\n'.join(trees)+'\n').encode(),timeout=180)
    stream=bytearray()
    capture=r.extension('capture')
    for step,body in records:
        header,sep,detail=body.partition('\n')
        if step.partial and not capture.partial(header):body=header+capture.PARTIAL+sep+detail
        data=body.encode()
        stream.extend(f'commit refs/heads/main\ncommitter Trail History <history@localhost> {step.time} +0000\ndata {len(data)}\n'.encode())
        stream.extend(data)
        stream.extend(f'\nM 040000 {step.tree} ""\n\n'.encode())
    r.git('fast-import','--quiet','--date-format=raw','--done',repo=repo,stdin=stream+b'done\n',timeout=180)

def _local(r,repo,base,rows,lo,hi):
    # A gap may bridge two *retained* states. Never import the last deleted
    # tree as an intermediate state. At the tail the current source tree is
    # required for incremental capture; it carries no old event or prompt.
    boundary=rows[hi] if hi<len(rows) else rows[-1]
    first=boundary if lo==1 else base
    title=r.extension('events').TITLE
    retained=rows[:lo-1]+rows[hi:]
    messages=_messages(r,retained)
    # Recreate labels from retained local links, never from stale commit
    # metadata. A missing parent must not survive in the human-readable log.
    records=[(first,'[baseline local] retained\n')]
    for i,step in enumerate(retained):
        at_gap=i==lo-1 and rows[hi-1].tree!=records[-1][0].tree
        if at_gap and i and records[-1][0].tree!=step.tree:
            records.append((step._replace(sha=''),'[note local] boundary\n'))
        body=messages[step.sha]
        if at_gap and step.action in ('edit','shell','tool','change','checkpoint'):
            # File examples in the old title may name a file that only
            # existed in the removed interval, e.g. the deletion of that file.
            body=title.match(body)[0]+'\n'
        if step.turn!='local':
            header,sep,detail=body.partition('\n')
            header=header.partition(' | ')[0]
            if step.action in ('prompt','subagent','delegation-pending'):
                local=step.action=='prompt' and ' scope=local_only' in header
                header=title.match(header)[0]+(' scope=local_only' if local else '')
            body=header+sep+detail
        records.append((step,body))
    if hi==len(rows) and (records[-1][0].tree!=boundary.tree or records[-1][0].partial!=boundary.partial):
        records.append((boundary,'[note local] boundary\n'))
    _import(r,repo,records)
    newbase,new=history(r,repo)
    if not newbase or newbase.tree!=first.tree or newbase.partial!=first.partial or len(new)!=len(records)-1:
        raise ValueError('Rebuilt history mismatch')
    mapping={}
    for (original,body),written in zip(records[1:],new,strict=True):
        if original.tree!=written.tree or original.time!=written.time:
            raise ValueError('Rebuilt step mismatch')
        if original.sha in messages:
            if original[3:]!=written[3:]:raise ValueError('Rebuilt label mismatch')
            mapping[original.sha]=written.sha
    return newbase,new,mapping

def _synced(r,repo,rows,hi):
    # Local file transport keeps the exact remote commit IDs and the same
    # parent for the next push. Never fetch a URL from settings or force-push.
    kept=rows[hi:]
    r.git('fetch','--no-tags','--no-write-fetch-head','--depth='+str(len(kept)),
          (r.HOME/'history.git').as_uri(),'refs/heads/main:refs/heads/main',repo=repo,timeout=180)
    base,new=history(r,repo)
    if base or new!=kept:raise ValueError('Retained remote head mismatch')
    return base,new,{row.sha:row.sha for row in kept}

def rebuild(r,stage,base,rows,lo,hi,*,synced):
    stamp=time.time_ns()
    repo=stage/'history.git'
    r.execute([r.GIT,'init','--bare','--template=','-b','main',str(repo)])
    if synced:newbase,new,mapping=_synced(r,repo,rows,hi)
    else:newbase,new,mapping=_local(r,repo,base,rows,lo,hi)
    last=new[-1] if new else newbase
    if last.tree!=rows[-1].tree or last.partial!=rows[-1].partial:raise ValueError('Last source tree changed')
    r.git('fsck','--strict',repo=repo,timeout=180)
    r.write(stage/'last.json',dict(head=last.sha,time=last.time,step=last.action,tool=last.source,count=None,partial=last.partial))
    _metadata(r,stage,rows,mapping,last.sha,stamp)
    return last.sha

def _retained_links(r,stage,removed,prompts,mapping,changed):
    """Prune only removed turns. Detached descendants keep their own identities."""
    links=r.HOME/'links'
    current=r.HOME/'current'
    retained={}
    incomplete=set()
    blocked=set()
    pointers={}
    cache={}
    def session_key(row):return r.fingerprint(row['agent']+'|'+row['session'])
    for folder in (links,current):
        if folder.exists() and (r.host.linked(folder) or not folder.is_dir()):raise ValueError('Invalid link folder')
    if links.exists():
        for path in links.iterdir():
            key=path.stem
            if path.name!=key+'.json' or not ROUND.fullmatch(key):raise ValueError('Unknown link data')
            r.host.regular_file(path)
            row=r.read(path)
            if row.get('round',key)!=key:raise ValueError('Unexpected link')
            # A late refusal can be inherited through a parent about to be detached.
            if row.get('share_blocked') or (row.get('parent_round') and r.relationship(key,cache=cache).get('share_blocked')):
                blocked.add(session_key(row))
            if removed is None or key in removed:
                if not row.get('closed'):incomplete.add((row.get('agent'),row.get('session')))
                continue
            retained[key]=row
    # A veto protects the entire original, including turns on either side of
    # a removed interval. Keep no round ID when its pointer was removed.
    if current.exists():
        for path in current.iterdir():
            if not ROUND.fullmatch(path.name):raise ValueError('Unknown current pointer')
            r.host.regular_file(path)
            state=r.read(path)
            if state.get('round') in retained:pointers[path.name]=dict(round=state['round'])
            if state.get('share_blocked'):blocked.add(path.name)
    for name in blocked:pointers.setdefault(name,{})['share_blocked']=True
    if pointers:
        (stage/'current').mkdir(mode=0o700,exist_ok=True)
        for name,entry in pointers.items():r.write(stage/'current'/name,entry)
    if not retained:return
    # A current round can legitimately have no Git events (e.g. a skipped
    # prompt). Do not turn its older, closed sibling into a share candidate.
    calls={}
    for cid,call in r.read(r.HOME/'calls.json',{}).items():
        if not isinstance(call,dict):continue
        keys={call[side] for side in ('parent','child') if side in call}
        if keys and keys<=retained.keys() and not keys & prompts:calls[cid]=call
    if calls:r.write(stage/'calls.json',calls)
    launches=[v for v in r.read(r.HOME/'launches.json',[]) if v.get('task') in retained and v['task'] not in prompts]
    if launches:r.write(stage/'launches.json',launches)
    latest=r.read(r.HOME/'prompt.json',{})
    if latest.get('task') in retained and latest['task'] not in prompts:r.write(stage/'prompt.json',latest)
    for key,row in retained.items():
        if key in changed:
            row.pop('reported_model',None)
            row.pop('model_filtered',None)
        steps=row.pop('model_steps',None)
        if isinstance(steps,dict):
            kept={mapping[sha]:value for sha,value in steps.items() if sha in mapping}
            if kept:row['model_steps']=kept
            if key in changed:
                for value in kept.values():r.extension('adapters').merge_model(row,value)
        if blocked and session_key(row) in blocked:row['share_blocked']=True
        if row.get('pending_call') not in calls:row.pop('pending_call',None)
        if (row.get('agent'),row.get('session')) in incomplete:row.pop('closed',None)
        if key in prompts:
            for field in ('accepted_prompt','prompt_reason','attempts','attempts_truncated','child_check'):row.pop(field,None)
        if key in prompts or row.get('trace') in prompts or row.get('parent_round') in prompts:
            for field in ('group','role'):row.pop(field,None)
        if any(row.get(field) and row[field] not in retained for field in ('parent_round','trace')):
            for field in ('call_id','parent','parent_round','parent_agent','group','role','child_check'):row.pop(field,None)
            row.update(edge='unresolved',confidence='unknown',trace=key,depth=0)
        if row.get('candidate_parent_round') in removed:
            row.pop('candidate_parent_round',None)
            row.pop('candidate_parent_session',None)
        dest=stage/'links'
        dest.mkdir(mode=0o700,exist_ok=True)
        r.write(dest/(key+'.json'),row)

def _marker(salt,source,turn):
    return hashlib.sha256(f'{salt}:{source}:{turn}'.encode()).hexdigest()[:20]

def dismissed(r,source,turn):
    meta=r.read(r.HOME/'trimmed.json',{})
    return bool(meta.get('ignored') and _marker(meta['salt'],source,turn) in meta['ignored'])

def _metadata(r,stage,rows,mapping,head,stamp):
    retained={row.turn for row in rows if row.sha in mapping}
    dropped=[row for row in rows if row.sha not in mapping]
    prompts={row.turn for row in dropped if row.action=='prompt'}
    removed={row.turn for row in dropped}-retained if mapping else None
    _retained_links(r,stage,removed,prompts,mapping,{row.turn for row in dropped}&retained)
    # Stable turn IDs suppress retried prompts, even after a further trim.
    # No session paths, raw round IDs, prompt text or prompt hashes.
    old=r.read(r.HOME/'trimmed.json',{})
    salt=old.get('salt') or secrets.token_hex(16)
    ignored=set(old.get('ignored',()))
    ignored.update(_marker(salt,row.source,row.turn) for row in dropped
                   if row.turn!='local' and row.action in ('prompt','subagent','delegation-pending'))
    r.write(stage/'trimmed.json',dict(generation=stamp,salt=salt,ignored=sorted(ignored)))
    for name in ('verified-results.json','candidates.json','discussion.json'):
        mapped={}
        for key,value in r.read(r.HOME/name,{}).items():
            sha,sep,suffix=key.partition(':')
            if sha in mapping:mapped[mapping[sha]+sep+suffix]=value
        if mapped:r.write(stage/name,mapped)
    labels=r.extension('model_notes')
    # Removing a model switch must never revive an earlier preference across the gap.
    kept={mapping[sha]:labels.anchor(value) if labels.scope(value)=='session' else value
          for sha,value in labels.read(r).items() if sha in mapping}
    if kept:r.write(stage/labels.FILE,kept)
    r.extension('milestones').retain(r,stage,mapping)
    r.extension('task_index').retain(r,stage,mapping)
    info=r.extension('associations').local(r,'association.json')
    if info:r.write(stage/'association.json',dict(info,after=head))
    actions=r.extension('actions').load(r)
    if actions:
        trees={row.tree for row in rows if row.sha in mapping}
        r.write(stage/'actions.json',dict(actions,runs=[v for v in actions['runs'] if v['tree'] in trees]))
    # Keep Kimi byte offsets, but expire in-flight calls and ZCode retry cursors.
    # A new since cutoff also prevents re-import of earlier local activity.
    since=stamp//1000000
    sources=r.read(r.HOME/'sources.json',{})
    updated={}
    for label,state in sources.items():
        item=dict(since=max(state['since'],since))
        if 'files' in state:
            item['files']={key:{k:v for k,v in c.items() if k not in ('pending','turn','ignored_turns')}
                           for key,c in state['files'].items()}
        updated[label]=item
    if updated:r.write(stage/'sources.json',updated)
    r.write(stage/'resumed.json',dict(since=since))
    r.write(stage/'graph.json',dict(revision=stamp))
