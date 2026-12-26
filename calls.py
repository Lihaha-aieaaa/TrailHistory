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
    if not owner or not item or owner.get('edge')=='unresolved':return False
    if owner.get('depth',0)>=64 or owner.get('trace')==child:return False
    native=cid.startswith('spawn:')
    if native:
        if (item.get('mode')!='subagent' or item.get('edge')!='unresolved'
            or item.get('agent')!='codex' or owner.get('agent')!='codex'
            or cid!='spawn:'+item['session']):return False
    elif (item.get('edge')!='root' or owner.get('agent')==item.get('agent')
          or item.get('pending_call')!=cid):return False
    # Do not join a cycle, even if an old environment survived several shells.
    node=owner
    for _ in range(65):
        if node.get('round')==child:return False
        if not node.get('parent_round'):break
        node=r.relationship(node['parent_round'])
    else:return False
    for field in ('pending_call','candidate_parent_session','candidate_parent_round'):item.pop(field,None)
    if native:item.update(edge='native')
    else:item.update(edge='call',mode='terminal-child',call_id=cid[:16])
    item.update(confidence='confirmed',
        parent_agent=owner['agent'],parent=owner['session'],parent_round=parent,
        depth=owner.get('depth',0)+1,trace=owner.get('trace') or parent,group=owner.get('group',''))
    r.write(r.HOME/'links'/(child+'.json'),item)
    # A late edge changes the visible graph even when the file tree and HEAD did not change.
    r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))
    return True

def recent(r):
    now=time.time()
    return {k:v for k,v in r.read(r.HOME/'calls.json',{}).items()
            if isinstance(v,dict) and type(v.get('time')) in (int,float) and 0<=now-v['time']<86400}

def observe(r,cid,side,task,launcher=None):
    if not cid:return
    path=r.HOME/'calls.json'
    now=time.time()
    records=recent(r)
    row=records.setdefault(cid,dict(time=now))
    if row.get('blocked'):return
    if row.get('done'):
        # A second start in the same child session is not another spawn.
        # Contradictory launch receipts invalidate the previously attached edge.
        if cid.startswith('spawn:') and side=='parent' and task!=row['parent']:
            item=r.relationship(row['child'])
            if item.get('edge')=='native' and item.get('parent_round')==row['parent']:
                item.update(edge='unresolved',confidence='unknown',parent='',parent_agent='',parent_round='',
                            trace=row['child'],group='',depth=0)
                r.write(r.HOME/'links'/(row['child']+'.json'),item)
                r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))
            row.update(done=False,blocked=True)
            r.write(path,records)
        return
    if launcher:row['launcher']=r.fingerprint(launcher)
    if row.get(side) and row[side]!=task:row['blocked']=True
    else:row[side]=task
    if not row.get('blocked') and row.get('child') and row.get('parent'):
        row['done']=connect(r,row['parent'],row['child'],cid)
        if row['done']:
            # A grandchild's event and its spawn may both precede the
            # parent's own attachment. Revisit only waiting descendants.
            waiting={}
            for key,value in records.items():
                if value.get('child') and value.get('parent') and not value.get('done') and not value.get('blocked'):
                    waiting.setdefault(value['parent'],[]).append((key,value))
            queue=[row['child']]
            while queue:
                owner=queue.pop()
                for key,value in waiting.pop(owner,()):
                    value['done']=connect(r,owner,value['child'],key)
                    if value['done']:queue.append(value['child'])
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
        path=r.SESSIONS/rollout
        launcher=r.fingerprint(sid)
        waiting={k for k,v in recent(r).items()
                 if not k.startswith('spawn:') and v.get('child') and v.get('launcher')==launcher and not v.get('blocked') and not v.get('done') and not v.get('parent')}
        if not waiting:return
        with r.open_rollout(path,sid) as f:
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
    except (OSError,ValueError,TypeError,AttributeError,RuntimeError):return
