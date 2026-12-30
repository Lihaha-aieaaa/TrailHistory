"""ZCode 0.18.4 main conversations. No model_io, inferred provider, or synthetic context."""
import json

def require(ok):
    if not ok:raise ValueError('无法确认 ZCode 会话及其所属目录。')

def select(r,link,db,indexed,digest_only,*,selected=None):
    sid=link['session']
    cwd=str(r.ROOT/link['original']['cwd'])
    sql=('SELECT directory,owner_project_path,parent_id,task_type,version,time_deleted,revert,last_outcome '
         'FROM session WHERE id=? LIMIT 2')
    session,=indexed(sql,sid)
    require(session[:-1]==(cwd,cwd,None,'interactive','0.18.4',None,None))
    turns={}
    newest=target=-1
    sql=('SELECT turn_id,user_message_id,started_at,status,completed_at FROM turn_usage '
         'WHERE session_id=? ORDER BY turn_id')
    for turn,user,start,status,end in indexed(sql,sid):
        require(type(start) is int)
        newest=max(newest,start)
        if selected is not None and not selected(turn):continue
        require(type(end) is int and end>=start>=link['original']['since']
                and status=='completed' and turn not in turns and turn and user)
        turns[turn]=user
        target=start
    require(turns and (selected is None or len(turns)==1))
    # Only a proven newer turn can explain a non-completed session outcome.
    require(session[-1]=='completed' or (selected is not None and newest>target))
    messages={}
    sql='SELECT id,sequence,data FROM message WHERE session_id=?'
    keys=[sid]
    if selected is not None:
        sql+=" AND json_extract(data,'$.anchor.turnId')=?"
        keys.append(next(iter(turns)))
    first=0
    for mid,seq,raw in indexed(sql+' ORDER BY sequence',*keys):
        require(type(seq) is int and seq>=0)
        if selected is not None and not messages:first=seq
        require(seq==first+len(messages) and mid not in messages and isinstance(raw,str))
        messages[mid]=(None if digest_only else raw,[])
    require(messages)
    # Do not load the text or tools of earlier or subsequent turns into a local read.
    def parts_for_turn():
        sql='SELECT message_id,sequence,data FROM part WHERE session_id=?'
        order=' ORDER BY message_id,sequence'
        if selected is None:
            yield from indexed(sql+order,sid)
            return
        ids=list(messages)
        for offset in range(0,len(ids),512):
            group=ids[offset:offset+512]
            placeholders=','.join('?' for _ in group)
            yield from indexed(sql+' AND message_id IN ('+placeholders+')'+order,sid,*group)
    for mid,seq,raw in parts_for_turn():
        parts=messages[mid][1]
        require(seq==len(parts) and isinstance(raw,str))
        parts.append(None if digest_only else raw)
    return turns,messages

def project(r,link,log,cwd,unique):
    yield dict(type='session',harness='zcode',cwd=str(cwd))
    last=None
    for last,msg in messages(log,cwd,unique):
        yield dict(type='message',message=msg)
    require(last is not None and r.turn_key('zcode',link['session'],last)==link['round'])

def messages(log,cwd,unique):
    turns,items=log
    current=None
    done=True
    user=None
    calls=set()
    for mid,(raw,parts) in items.items():
        msg=json.loads(raw,object_pairs_hook=unique)
        require(isinstance(msg,dict) and isinstance(msg.get('anchor'),dict) and not msg.get('ignored'))
        anchor=msg['anchor']
        turn=anchor['turnId']
        if msg.get('synthetic'):
            require(msg['role']=='user' and anchor['origin']=='synthetic' and current==turn)
            continue
        text=[]
        tools=[]
        outputs=[]
        for item in parts:
            p=json.loads(item,object_pairs_hook=unique)
            require(isinstance(p,dict))
            if p.get('synthetic') or p.get('ignored') or p['type'] in ('reasoning','step-start','step-finish','file'):continue
            if p['type']=='text':
                text.append(p['text'])
                continue
            require(p['type']=='tool' and msg['role']=='assistant')
            state=p['state']
            cid=p['callID']
            require(cid and cid not in calls and state['status'] in ('completed','error'))
            calls.add(cid)
            output=state['output'] if state['status']=='completed' else state['error']
            require(isinstance(output,str) and isinstance(state['input'],dict))
            args=json.dumps(state['input'],ensure_ascii=False,allow_nan=False)
            tools.append(dict(id=cid,function=dict(name=p['tool'],arguments=args)))
            outputs.append(dict(type='message',message=dict(role='tool',toolCallId=cid,content=output)))
        content=''.join(text)
        if msg['role']=='user':
            intent=msg['metadata']['conversationInputIntent']
            require(done and anchor['origin']=='realUser' and turns.pop(turn)==mid and intent['kind']=='sendText'
                    and msg['contextSnapshot']['envInfo']['cwd']==str(cwd) and content.strip() and intent['text']==content)
            current,user,done=turn,mid,False
            yield current,dict(role='user',content=content)
        else:
            require(not done and msg['role']=='assistant' and turn==current and msg['parentID']==user
                    and msg['path']['cwd']==str(cwd) and not msg.get('error')
                    and msg['finish']==('tool-calls' if tools else 'stop') and (tools or content.strip()))
            reply=dict(role='assistant',content=content)
            if tools:reply['toolCalls']=tools
            yield current,reply
            for row in outputs:yield current,row['message']
            done=not tools
    require(done and not turns)
