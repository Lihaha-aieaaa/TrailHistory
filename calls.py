"""Project-scoped rendezvous. A shell call can complete before or after its child starts.
Only digests, round keys and expiration times are kept. Caller holds capture.lock.
"""
import hashlib,json,os,re,time
from pathlib import Path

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
    else:
        adapters=r.extension('adapters')
        if any(k not in adapters.CLIENTS or not adapters.enabled(k,r.CFG)
               for k in (owner.get('agent'),item.get('agent'))):return False
    # Do not join a cycle, even if an old environment survived several shells.
    node=owner
    for _ in range(65):
        if node.get('round')==child:return False
        if not node.get('parent_round'):break
        node=r.relationship(node['parent_round'])
    else:return False
    for field in ('pending_call','candidate_parent_session','candidate_parent_round'):item.pop(field,None)
    if native:item.update(edge='native')
    else:
        # Keep the child's own verified entry point when assigning the invocation role.
        if item.get('mode') in ('cli','desktop/IDE','kimi-cli','kimi-app'):item['client_mode']=item['mode']
        item.update(edge='call',mode='terminal-child',call_id=cid[:16])
    if owner.get('share_blocked'):
        item['share_blocked']=True
        r.extension('prompt_policy').restrict_session(r,item)
    item.update(confidence='confirmed',
        parent_agent=owner['agent'],parent=owner['session'],parent_round=parent,
        depth=owner.get('depth',0)+1,trace=owner.get('trace') or parent,group=owner.get('group',''))
    r.write(r.HOME/'links'/(child+'.json'),item)
    # A late edge changes the visible graph even when the file tree and HEAD did not change.
    r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))
    return True

def recent(r,records=None):
    now=time.time()
    if records is None:records=r.read(r.HOME/'calls.json',{})
    return {k:v for k,v in records.items()
            if isinstance(v,dict) and type(v.get('time')) in (int,float) and 0<=now-v['time']<86400}

def inherited(r,cid,kind,sid,task):
    """A confirmed first child may leave its launch ID in the shell for later turns."""
    row=recent(r,r.cached(r.HOME/'calls.json',{})).get(cid)
    if (not row or row.get('done') is not True or row.get('blocked')
            or not row.get('parent') or row.get('child')==task):return False
    first=r.relationship(row.get('child'))
    return (first.get('agent')==kind and first.get('session')==sid and first.get('edge')=='call'
            and first.get('confidence')=='confirmed' and first.get('call_id')==cid[:16]
            and first.get('parent_round')==row['parent'])

def pending_spawn(cid,row):
    """Shape of a dispatch awaiting its first child. Apply recent() for age."""
    return bool(isinstance(cid,str) and cid.startswith('spawn:') and isinstance(row,dict)
                and re.fullmatch('spawn:agent-[0-9a-f]{24}',cid)
                and isinstance(row.get('parent'),str) and re.fullmatch('[0-9a-f]{10}',row['parent'])
                and not (row.get('blocked') or row.get('child') or row.get('done')))

def observe(r,cid,side,task,launcher=None,*,attempt=None):
    if not cid:return
    path=r.HOME/'calls.json'
    saved=r.read(path,{})
    records=recent(r,saved)
    pruned=len(records)!=len(saved)
    previous=saved.get(cid)
    row=records[cid]=records[cid].copy() if cid in records else dict(time=time.time())
    _receive(r,records,cid,side,task,launcher)
    child=None
    if attempt and side=='parent' and not row.get('blocked') and row.get('parent')==task:
        if r.extension('invocations').observe(r,task,cid,attempt) and row.get('done'):
            child=row.get('child')
        row['attempt']=True
    if len(records)>1024:
        records=dict(sorted(records.items(),key=lambda pair:pair[1]['time'])[-1024:])
        pruned=True
    changed=row!=previous
    if not changed and not pruned:return child
    r.write(path,records)
    if changed and row.get('done'):return child  # connect() already notified the graph.
    # Check unrelated rows only when a receipt expired or was evicted. An
    # ordinary shell call must not refresh the tree or the offline HTML report.
    if ((changed and (pending_spawn(cid,previous) or pending_spawn(cid,row))) or
            (pruned and any(pending_spawn(k,v) for k,v in saved.items() if k not in records))):
        links=r.HOME/'links'
        if links.is_dir() and links.resolve()==links:os.utime(links,None)

def _receive(r,records,cid,side,task,launcher):
    row=records[cid]
    if row.get('blocked'):return
    if row.get(side) and row[side]!=task:
        native=cid.startswith('spawn:')
        # A follow-up in the same session can inherit the original shell
        # environment. It neither consumes nor contradicts the first start.
        if side=='child' and native:return  # The key already identifies one child.
        item=r.relationship(row.get('child',''))
        if side=='child':
            later=r.relationship(task)
            if item and later and (item['agent'],item['session'])==(later['agent'],later['session']):return
        # A conflicting parent turn or a second child session makes the
        # receipt ambiguous even when the first pair has already joined.
        if (row.get('done') and item.get('edge')==('native' if native else 'call')
                and item.get('parent_round')==row['parent'] and (native or item.get('call_id')==cid[:16])):
            item.update(edge='unresolved',confidence='unknown',parent='',parent_agent='',parent_round='',
                        trace=row['child'],group='',depth=0)
            if not native:
                item.pop('call_id',None)
                item.pop('child_check',None)
                item['mode']='unresolved'
            r.write(r.HOME/'links'/(row['child']+'.json'),item)
            r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))
        row.update(done=False,blocked=True)
        return
    if row.get('done'):return
    if launcher:row['launcher']=r.fingerprint(launcher)
    row[side]=task
    if row.get('child') and row.get('parent'):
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

def direct_child(r,link):
    """Shared consent and identity gate for Stop and an independently timed parent receipt."""
    catalog=r.extension('adapters')
    return (link.get('agent')=='codex' and link.get('edge')=='call'
            and link.get('mode')=='terminal-child' and link.get('confidence')=='confirmed'
            and link.get('parent_agent')=='deepseek' and isinstance(link.get('rollout'),str) and link['rollout']
            and not any(link.get(k) for k in ('child_check','interrupted','end_only','retrospective'))
            and catalog.enabled('codex',r.CFG) and catalog.enabled('deepseek',r.CFG) and r.scope.active(r))

def child_scope(r,link,data):
    """Only the first stop of an identified, direct Harness child may recover a check."""
    if (data.get('hook_event_name')!='Stop' or link.get('closed') or data.get('_bridge_revoked') or not direct_child(r,link)
            or data.get('session_id')!=link['session'] or not r.accepts_directory(data.get('cwd'))
            or r.turn_key('codex',link['session'],data['turn_id'])!=link.get('round')):return
    return Path(data['cwd'])

def complete(r,link,data):
    """One bounded read for late edges and missing child check receipts, never a directory walk."""
    rollout=link.get('rollout')
    if not rollout or not (r.HOME/'calls.json').exists():return
    sid=link['session']
    turn=data.get('turn_id')
    if not turn:return
    try:
        launcher=r.fingerprint(sid)
        waiting={k for k,v in recent(r).items()
                 if not k.startswith('spawn:') and v.get('child') and v.get('launcher')==launcher and not v.get('blocked') and not v.get('done') and not v.get('parent')}
        cwd=child_scope(r,link,data)
        if not waiting and not cwd:return
        return read_completions(r,link,waiting,turn,cwd)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError):return

def reconcile_child(r,child,parent,cid):
    """The direct launcher returned after Stop. Retry only its confirmed, closed child."""
    def eligible(link):
        return (direct_child(r,link) and link.get('parent_round')==parent
                and link.get('call_id')==cid[:16] and link.get('closed') is True)
    link=r.relationship(child)
    if not eligible(link):return
    # No capture lock during the bounded read. Revalidate the exact edge before writing.
    check=read_completions(r,link,set(),None,None)
    if not check:return
    with r.lock('capture.lock'):
        current=r.relationship(child)
        if (not eligible(current) or
                any(current.get(k)!=link.get(k) for k in ('session','rollout','parent'))):return
        path=r.HOME/'links'/(child+'.json')
        raw=r.read(path)
        r.write(path,dict(raw,child_check=check))

def read_completions(r,link,waiting,turn,cwd):
    """A late launcher has no raw child turn ID. Match the stored turn key, never a time window."""
    late=turn is None
    sid=link['session']
    try:
        path=r.SESSIONS/link['rollout']
        with r.open_rollout(path,sid) as f:
            size=os.fstat(f.fileno()).st_size
            if size>4194304:
                if not waiting:return
                cwd=None  # A partial turn cannot establish a single command.
                f.seek(size-4194304)
                f.readline(4194304)
            if cwd or late:
                header=json.loads(f.readline(min(size,2097152)),object_pairs_hook=r.extension('events').unique_fields)
                meta=header['payload']
                if late:
                    if not r.accepts_directory(meta.get('cwd')):return
                    cwd=Path(meta['cwd'])
                if (header.get('type')!='session_meta' or meta.get('id')!=sid or meta.get('source')!='exec'
                        or meta.get('cwd')!=str(cwd)):return
            check=execution=None
            for line in f.read(max(0,size-f.tell())).splitlines():
                if b'item_completed' not in line or b'CommandExecution' not in line:continue
                try:
                    row=json.loads(line,object_pairs_hook=r.extension('events').unique_fields)
                    payload=row['payload']
                    item=payload['item']
                    if payload.get('type')!='item_completed' or payload.get('thread_id')!=sid:continue
                    if item.get('type')!='CommandExecution':continue
                    if late and turn is None:
                        # Only the child's own session and exact local turn can qualify.
                        value=payload.get('turn_id')
                        if (not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',value)
                                or r.turn_key('codex',sid,value)!=link['round']):return
                        turn=value
                    if payload.get('turn_id')!=turn:continue
                    cid=identifier('codex',sid,item.get('id'))
                    if cwd and row.get('type')=='event_msg':
                        # Duplicate delivery is safe only for the same typed command and result.
                        # Never include output in the comparison or in the saved evidence.
                        identity=(cid,item.get('command'),item.get('cwd'),item.get('status'),
                                  type(item.get('exit_code')),item.get('exit_code'))
                        if not cid or (execution and execution!=identity):cwd=None
                        elif not execution:
                            execution=identity
                            check=r.extension('events').child_check(r,item,cwd)
                            if not check:cwd=None
                    if cid in waiting:
                        with r.lock('capture.lock'):observe(r,cid,'parent',link['round'])
                        waiting.remove(cid)
                    if not waiting and not cwd:return
                except (ValueError,TypeError,AttributeError,KeyError):cwd=None
            if cwd and os.fstat(f.fileno()).st_size==size:return check
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError,RecursionError):return
