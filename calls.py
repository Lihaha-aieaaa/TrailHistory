"""Project-scoped rendezvous. A shell call can complete before or after its child starts.
Only digests, round keys and expiration times are kept. Caller holds capture.lock.
"""
import hashlib,re,time

def identifier(agent,sid,call):
    if not agent or not isinstance(sid,str) or not re.fullmatch(r'[\w-]{1,100}',sid,re.ASCII):return ''
    if not isinstance(call,str) or not re.fullmatch(r'[\w.:-]{12,180}',call,re.ASCII):return ''
    return hashlib.sha256(f'{agent}|{sid}|{call}'.encode()).hexdigest()

def connect(r,parent,child,cid):
    owner=r.relationship(parent)
    item=r.relationship(child)
    if not owner or not item or item.get('edge')!='root' or owner.get('edge')=='unresolved':return False
    if owner.get('agent')==item.get('agent') or owner.get('depth',0)>=64:return False
    if item.get('pending_call')!=cid or owner.get('trace')==child:return False
    # Do not join a cycle, even if an old environment survived several shells.
    node=owner
    for _ in range(65):
        if node.get('round')==child:return False
        if not node.get('parent_round'):break
        node=r.relationship(node['parent_round'])
    else:return False
    for field in ('pending_call','candidate_parent_session','candidate_parent_round'):item.pop(field,None)
    item.update(edge='call',confidence='confirmed',mode='terminal-child',call_id=cid[:16],
        parent_agent=owner['agent'],parent=owner['session'],parent_round=parent,
        depth=owner.get('depth',0)+1,trace=owner.get('trace') or parent,group=owner.get('group',''))
    r.write(r.HOME/'links'/(child+'.json'),item)
    # A late edge changes the visible graph even when the file tree and HEAD did not change.
    r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))
    return True

def observe(r,cid,side,task,launcher=None):
    if not cid:return
    path=r.HOME/'calls.json'
    now=time.time()
    records={k:v for k,v in r.read(path,{}).items() if 0<=now-v['time']<86400}
    row=records.setdefault(cid,dict(time=now))
    if row.get('done') or row.get('blocked'):return
    if launcher:row['launcher']=r.fingerprint(launcher)
    if row.get(side) and row[side]!=task:row['blocked']=True
    else:row[side]=task
    if not row.get('blocked') and row.get('child') and row.get('parent'):
        row['done']=connect(r,row['parent'],row['child'],cid)
    if len(records)>1024:
        records=dict(sorted(records.items(),key=lambda pair:pair[1]['time'])[-1024:])
    r.write(path,records)

def complete(r,link,data):
    """Resolve late Codex completions even if the hook has a different envelope ID.
    Inspect only IDs and the owning turn from the last 4 MiB of a known project rollout.
    """
    import json
    rollout=link.get('rollout')
    if not rollout or not (r.HOME/'calls.json').exists():return
    sid=link['session']
    turn=data.get('turn_id')
    if not turn:return
    try:
        path=(r.SESSIONS/rollout).resolve()
        if not path.is_relative_to(r.SESSIONS) or not path.name.endswith('-'+sid+'.jsonl'):return
        waiting={k for k,v in r.read(r.HOME/'calls.json',{}).items()
                 if v.get('child') and v.get('launcher')==r.fingerprint(sid) and not v.get('blocked') and not v.get('done') and not v.get('parent')}
        if not waiting:return
        with path.open('rb') as f:
            f.seek(max(0,path.stat().st_size-4194304))
            if f.tell():f.readline()
            for line in f:
                if b'item_completed' not in line or b'CommandExecution' not in line:continue
                try:
                    payload=json.loads(line)['payload']
                    item=payload['item']
                    if payload.get('type')!='item_completed' or payload.get('thread_id')!=sid:continue
                    if payload.get('turn_id')!=turn or item.get('type')!='CommandExecution':continue
                    cid=identifier('codex',sid,item.get('id'))
                    if cid in waiting:
                        with r.lock('capture.lock'):observe(r,cid,'parent',link['round'])
                        waiting.remove(cid)
                        if not waiting:return
                except (ValueError,TypeError,AttributeError,KeyError):continue
    except (OSError,ValueError,TypeError,AttributeError):return
