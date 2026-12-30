"""Select a single completed OpenCode main session. Never read the model or provider tables."""
import json,re

def require(ok):
    if not ok:raise ValueError

def select(r,link,db,indexed,digest_only):
    sid=link['session']
    cwd=str(r.ROOT/link['original']['cwd'])
    if link['original']['schema']==2:return select_v2(sid,cwd,indexed,digest_only)
    sql=('SELECT directory,parent_id,version,workspace_id,time_archived,time_compacting,revert '
         'FROM session WHERE id=? LIMIT 2')
    row,=indexed(sql,sid)
    require(row[:2]==(cwd,None) and re.fullmatch(r'1\.(?:18|19)\.\d+',row[2])
            and row[3:]==(None,None,None,None))
    require(not list(indexed('SELECT id FROM session_message WHERE session_id=? LIMIT 1',sid)))
    messages={}
    for mid,raw in indexed('SELECT id,data FROM message WHERE session_id=? ORDER BY time_created,id',sid):
        require(mid not in messages and isinstance(raw,str))
        messages[mid]=(None if digest_only else raw,[])
    # The real part index covers only session_id. Never sort the whole shared database.
    for mid,stamp,pid,raw in indexed('SELECT message_id,time_created,id,data FROM part WHERE session_id=?',sid):
        require(type(stamp) is int and isinstance(pid,str) and isinstance(raw,str))
        if not digest_only:messages[mid][1].append((stamp,pid,raw))
    return messages

def select_v2(sid,cwd,indexed,digest_only):
    sql=('SELECT directory,parent_id,version,workspace_id,time_archived,time_compacting,revert,'
         'fork_session_id,fork_boundary,time_suspended,time_busy,time_idle,idle_outcome FROM session_v2 WHERE id=? LIMIT 2')
    row,=indexed(sql,sid)
    require(row[:2]==(cwd,None) and re.fullmatch(r'2\.6\.\d+',row[2]) and row[3:10]==(None,)*7
            and type(row[10]) is int and type(row[11]) is int and 0<row[10]<=row[11] and row[12]=='succeeded')
    messages={}
    previous=-1
    for mid,seq,kind,raw in indexed('SELECT id,seq,type,data FROM session_message WHERE session_id=? ORDER BY seq',sid):
        require(type(seq) is int and seq>previous and mid not in messages and isinstance(raw,str)
                and kind in ('user','assistant','idle'))
        previous=seq
        messages[mid]=(kind,None if digest_only else raw,[])
    sql='SELECT message_id,ordinal,type,call_id,data FROM session_part WHERE session_id=? ORDER BY message_id,ordinal'
    for mid,ordinal,kind,cid,raw in indexed(sql,sid):
        role,_,parts=messages[mid]
        require(role=='assistant' and type(ordinal) is int and isinstance(raw,str))
        if not digest_only:
            require(ordinal==len(parts))
            parts.append((kind,cid,raw))
    return messages

def decode_v2(log,unique):
    # v2 keeps the real user text on the inbox message, and only assistant
    # parts in the part table. A background response is not a human turn.
    idle=True
    for mid,(role,raw,parts) in log.items():
        msg=json.loads(raw,object_pairs_hook=unique)
        if role=='idle':
            require(not idle and msg['outcome']=='succeeded')
            idle=True
            continue
        require(not any(msg.get(k) for k in ('synthetic','ignored','summary','error','compaction','revert')))
        if role=='user':
            require(idle and not msg.get('files') and isinstance(msg.get('text'),str))
            idle=False
            yield mid,role,msg,[dict(type='text',text=msg['text'])]
            continue
        require(not idle and not msg.get('content'))
        items=[]
        for kind,cid,body in parts:
            item=json.loads(body,object_pairs_hook=unique)
            require(item['type']==kind and kind in ('text','reasoning','tool'))
            if kind=='tool':
                require(not item.get('synthetic') and not item.get('ignored'))
                state=item['state']
                require(item['id']==cid and item['name']!='subagent' and state['status']=='completed')
                content=state['content']
                require(isinstance(content,list) and all(p['type']=='text' and isinstance(p['text'],str)
                        and not p.get('synthetic') and not p.get('ignored') for p in content))
                item=dict(type='tool',tool=item['name'],callID=cid,state=dict(status='completed',
                          input=state['input'],output=''.join(p['text'] for p in content)))
            items.append(item)
        yield mid,role,msg,items
    require(idle)

def decode_v1(log,unique):
    for mid,(raw,parts) in log.items():
        msg=json.loads(raw,object_pairs_hook=unique)
        require(not any(msg.get(k) for k in ('synthetic','ignored','summary','error','compaction','revert')))
        yield mid,msg['role'],msg,(json.loads(body,object_pairs_hook=unique) for _,_,body in sorted(parts))

def project(r,link,log,cwd,unique):
    yield dict(type='session',harness='opencode',cwd=str(cwd))
    last=None
    for last,msg in messages(link,log,cwd,unique):
        yield dict(type='message',message=msg)
    require(last is not None and r.turn_key('opencode',link['session'],last)==link['round'])

def messages(link,log,cwd,unique):
    user=None
    done=True
    calls=set()
    v2=link['original']['schema']==2
    decode=decode_v2 if v2 else decode_v1
    for mid,role,msg,parts in decode(log,unique):
        text=[]
        tools=[]
        outputs=[]
        for part in parts:
            if part.get('ignored') or part.get('synthetic'):continue
            if part['type'] in ('reasoning','step-start','step-finish','file','snapshot','patch'):continue
            if part['type']=='text':
                text.append(part['text'])
                continue
            require(role=='assistant' and part['type']=='tool')
            state=part['state']
            cid=part['callID']
            require(isinstance(cid,str) and cid and cid not in calls and state['status'] in ('completed','error'))
            calls.add(cid)
            output=state['output'] if state['status']=='completed' else state['error']
            require(isinstance(output,str) and isinstance(state['input'],dict) and isinstance(part['tool'],str))
            args=json.dumps(state['input'],ensure_ascii=False,allow_nan=False)
            tools.append(dict(id=cid,function=dict(name=part['tool'],arguments=args)))
            outputs.append(dict(type='message',message=dict(role='tool',toolCallId=cid,content=output)))
        content=''.join(text)
        if role=='user':
            require(done and content.strip())
            user,done=mid,False
        else:
            if not v2:require(msg['parentID']==user and msg['path']['cwd']==str(cwd))
            require(role=='assistant' and not done and type(msg['time']['completed']) is int and (tools or content.strip())
                    and msg['finish']==('tool-calls' if tools else 'stop'))
            done=not tools
        message=dict(role=role,content=content)
        if tools:message['toolCalls']=tools
        yield user,message
        for row in outputs:yield user,row['message']
    require(user and done)
