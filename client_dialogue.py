"""One completed turn from a registered local original. No search, export or client launch."""
import datetime,hashlib,json,os,re

CLIENTS=frozenset(('claude','gemini','opencode','deepseek','kimi','zcode'))
INJECTED=re.compile(r'<(?:task-notification|system-reminder|teammate-message|local-command-[\w-]+|'
                    r'command-name|command-message|session_context|ide_opened_file|ide_selection)\b',re.I)

class Ambiguous(ValueError):pass
class SourceLimit(ValueError):pass

def require(ok):
    if not ok:raise Ambiguous()

def eligible(r,agent,link,cfg,readers=None):
    """Metadata only, including when rendering an entire timeline."""
    if (agent not in CLIENTS or link.get('agent')!=agent or link.get('closed') is not True
            or link.get('prompt_reason')!='stored' or r.extension('lineage').role(link)!='main'
            or not re.fullmatch('[0-9a-f]{64}',str(link.get('accepted_prompt')))
            or not link.get('original') or type(link.get('time'))!=int
            or not r.extension('trace_sources').available(r,link,cfg,readers)):return False
    if 'cwd' not in link['original']:return False
    return agent=='gemini' or link.get('explicit_turn') is True

def prompt_key(text):
    return hashlib.sha256(text.replace('\r\n','\n').strip().encode()).hexdigest()

def body(content,kind):
    if isinstance(content,str):return content
    require(isinstance(content,list))
    parts=[]
    for item in content:
        require(isinstance(item,dict))
        if item.get('type','text')!='text' or item.get('thought') or item.get('synthetic'):continue
        if 'text' in item and (kind=='gemini' or item.get('type')=='text'):
            require(isinstance(item['text'],str))
            parts.append(item['text'])
    return '\n'.join(parts)

def claude(rows,sid,cwd,selected):
    """Propagate the prompt ID along the native parent chain, never by time or adjacency."""
    owners={}
    tips={}
    awaiting_reply=False
    for row in rows:
        kind=row.get('type')
        uid=row.get('uuid')
        parent=row.get('parentUuid')
        owner=owners.get(parent)
        if uid:require(isinstance(uid,str) and uid not in owners)
        if (row.get('isSidechain') or row.get('isMeta') or row.get('isCompactSummary')
                or kind not in ('user','assistant','attachment')):
            owner=None
        elif kind in ('user','assistant'):
            require(uid and row.get('sessionId')==sid and row['message']['role']==kind)
            content=row['message']['content']
            tool='toolUseResult' in row or isinstance(content,list) and any(p.get('type')=='tool_result' for p in content)
            prompt=row.get('promptId') or row.get('turnPromptId')
            if kind=='user' and not tool:
                owner=prompt if row.get('cwd')==str(cwd) else None
                if owner:require(row.get('turnPromptId',owner)==owner)
            elif prompt and prompt!=owner:
                owner=None
            if owner and selected(owner):
                # Some Stop hooks omit the last message. A tool result or
                # progress accompanying a tool invocation is not a final reply.
                if tool:awaiting_reply=True
                else:
                    text=body(content,'claude')
                    awaiting_reply=(kind=='user' or not text.strip() or
                                    row['message'].get('stop_reason') in ('tool_use','pause_turn') or
                                    isinstance(content,list) and any(p.get('type')=='tool_use' for p in content))
                    if kind=='user' or text.strip():yield owner,dict(role=kind,content=text)
        if uid:
            # Distinct assistant continuations of the same parent can represent
            # regenerated replies. Do not show them as one linear exchange.
            if owner:
                if owner in tips:require(tips[owner]==parent)
                tips[owner]=uid
            owners[uid]=owner
    require(not awaiting_reply)

def gemini(rows,adapter,sid,cwd):
    """CLI hook IDs are generated locally. Require a unique, unchanged stored prompt."""
    stamps={}
    def checked():
        # The sharing converter intentionally drops unneeded fields. Reject
        # structural edits before that projection for local turn matching.
        for row in rows:
            if row.get('type')=='gemini':stamps[row.get('id')]=row.get('timestamp')
            if '$patch' in row:
                change=row['$patch']
                for update in change.get('updates') or [change]:
                    require(not {'role','type','sessionId','projectHash','cwd','parentId'}.intersection(update))
            yield row
    messages={}
    seen=set()
    for row in adapter.gemini(checked(),sid,cwd):
        if '$patch' in row:
            patch=row['$patch']
            # Never shift answers across a removed or edited question.
            for key in patch['removeIds']:
                require(messages[key]['type']=='gemini')
                del messages[key]
            for change in patch['updates']:
                msg=messages[change['id']]
                if 'content' in change:
                    require(msg['type']=='gemini')
                    msg['content']=change['content']
        elif 'type' in row:
            require(row['id'] not in seen)
            seen.add(row['id'])
            messages[row['id']]=row
    key=None
    for row in messages.values():
        text=body(row.get('content',[]),'gemini')
        if row['type']=='user':
            key=prompt_key(text)
            yield key,dict(role='user',content=text)
        elif key and text.strip():yield key,dict(role='assistant',content=text,timestamp=stamps.get(row['id']))

def _source(r,link,adapter):
    agent=link['agent']
    ref=link['original']
    org=r.extension('originals')
    if agent=='deepseek':
        return org.deepseek_path(r,org.roots(r)[agent],link['session'],ref)
    rel=org.roots(r)[agent].name if agent in ('opencode','zcode') else ref['relative']
    return adapter.location(r,link,rel)

def _messages(r,link,adapter,path,info,cancel,selected):
    agent=link['agent']
    sid=link['session']
    cwd=r.ROOT/link['original']['cwd']
    unique=r.extension('trace_review').unique
    db=adapter.shared(agent,path)
    if db:
        _,log=r.extension('session_store').snapshot(r,link,path,info,adapter.LIMIT,cancel=cancel,
                                                    selected=selected if agent=='zcode' else None)
        if agent=='opencode':return r.extension('opencode_trace').messages(link,log,cwd,unique)
        if agent=='zcode':return r.extension('zcode_trace').messages(log,cwd,unique)
        rows=r.extension('harness_trace').events(r,log,unique,adapter.LIMIT)
    else:
        raw=r.host.read_stable(path,info,adapter.LIMIT)
        if path.name.endswith('.zstd'):raw=r.extension('harness_trace').decompress(r,raw,adapter.LIMIT)
        def records():
            for row in adapter.records(raw,unique,sid,cwd):
                if cancel and cancel():raise InterruptedError()
                yield row
        rows=records()
        if agent=='claude':return claude(rows,sid,cwd,selected)
        if agent=='gemini':return gemini(rows,adapter,sid,cwd)
        if agent=='kimi':return r.extension('kimi_trace').messages(link,rows,path.parents[3].name,cwd,selected=selected)
    require(agent=='deepseek')
    return r.extension('harness_trace').messages(rows,sid,cwd,selected=selected)

def read(r,link,span,cancel,*,backup=False):
    """Caller holds readers.lock. Reuse the bounded source readers, never re-enter the lock."""
    if cancel and cancel():raise InterruptedError()
    agent=link['agent']
    adapter=r.extension('trace_sources')
    path=_source(r,link,adapter)
    require(path and adapter.reference(r,link,path))
    if agent=='kimi':r.extension('sources').kimi_binding(r,link,path)
    if not adapter.shared(agent,path) and r.host.regular_file(path).st_size>adapter.LIMIT:raise SourceLimit()
    info=adapter.checked_info(r,link,path,r.accepts_directory)
    identity=(info.st_dev,info.st_ino)
    if span:require(identity==tuple(span['identity']))
    policy=r.extension('prompt_policy')
    common=r.extension('discussion')
    sid=link['session']
    key=link['round']
    def selected(turn):
        if agent=='gemini':return turn==link['accepted_prompt']
        require(isinstance(turn,str) and turn)
        token=sid+'|'+turn
        return key in (r.fingerprint(token),r.fingerprint(agent+'|'+token))
    automatic=agent=='gemini' and 'backup_scope' in link
    match=None
    rows=[]
    size=0
    last=None
    for turn,msg in _messages(r,link,adapter,path,info,cancel,selected):
        if cancel and cancel():raise InterruptedError()
        role=msg['role']
        if role=='tool':continue
        text=msg['content']
        require(isinstance(turn,str) and turn and isinstance(text,str))
        if not selected(turn):
            last=None
            continue
        if role=='user':
            require(not rows and policy.refusal(text)!='record')
            if backup:require(not r.extension('vault_store').veto(r,text))
            if agent!='gemini':require(prompt_key(text)==link['accepted_prompt'])
            match=turn
        else:
            require(role=='assistant' and match==turn and last==turn)
            if not text.strip():continue
            if automatic:
                # An unchanged Gemini journal may still contain a unique, older
                # answer to today's repeated question while the new turn flushes.
                stamp=msg.get('timestamp')
                if stamp is None:require(link.get('backup_reply')==prompt_key(text))
                else:
                    require(isinstance(stamp,str))
                    when=datetime.datetime.fromisoformat(stamp.replace('Z','+00:00'))
                    require(when.tzinfo and round(when.timestamp()*1000)>=link['backup_scope'][1])
        require(common.visible(text) and not INJECTED.search(text))
        size+=len(text)
        if len(rows)>=common.MAX_ROWS or size>common.TEXT_LIMIT:raise common.Wide()
        # Positions are local to this turn. The UI only displays the time of
        # the recorded step, never invented per-message timestamps.
        i=len(rows)
        rows.append(common.Message(i,i+1,None,role,text,key if agent!='gemini' else '','',0))
        last=turn
    require(len(rows)>=2)
    if link.get('backup_reply'):require(link['backup_reply']==prompt_key(rows[-1].text))
    current=r.host.regular_file(path)
    require(os.path.samestat(info,current) and r.stamp(info)==r.stamp(current))
    if agent=='kimi':r.extension('sources').kimi_binding(r,link,path)
    guard=hashlib.sha256(json.dumps([agent,sid,key,link['original'],rows[0].text],sort_keys=True).encode()).hexdigest()
    if span:
        require(span['header']==guard and 0<=span['start']<span['end']<=len(rows))
        rows=rows[span['start']:span['end']]
    return common.Window(tuple(rows),None if adapter.shared(agent,path) else info.st_size,0,identity,guard)
