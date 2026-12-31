"""Streaming reader for one pinned Codex rollout. No discovery or result text."""
import bisect,hashlib,json,os,re
from pathlib import Path

MIB=1024**2
CALL=re.compile(rb'"type"\s*:\s*"(?:function_call|custom_tool_call)"')
ITEM=re.compile(rb'"item"\s*:\s*\{\s*"type"\s*:\s*"(\w+)"')
PUBLIC=re.compile(rb'"item"\s*:\s*\{\s*"type"\s*:\s*"(?:UserMessage|AgentMessage)"')
START=(b'task_started',b'turn_started')
END=(b'task_complete',b'turn_completed',b'turn_aborted')
VISIBLE=(b'user_message',b'agent_message',b'item_completed')

class Patches:
    """Only reconsider accepted patch candidates inside their original windows."""
    def __init__(self,r,binding,after,head):
        self.r=r
        self.api=r.extension('patch_match')
        self.times=[]
        self.windows=[]
        a=r.extension('associations')
        hints=a.local(r,a.INDEX)
        for when,sha,files in sorted(self.api.patches(r,after,head)):
            keep={}
            for name,lines in files.items():
                hint=hints.get(a.file_key(sha,name)) or {}
                if (hint.get('session')==binding['alias'] and hint.get('client')=='codex'
                        and hint.get('evidence')=='patch'):
                    keep[name]=lines
            if keep:
                self.times.append(when)
                self.windows.append((sha,keep))

    def find(self,when,line):
        lo=bisect.bisect_left(self.times,int(when))
        hi=bisect.bisect_right(self.times,when+self.api.WINDOW)
        if lo==hi:return set()
        text=self.api.command(line)
        if not text:return set()
        return {sha for sha,files in self.windows[lo:hi] if self.api.overlap(text,files,self.r.ROOT)}

def envelopes(r,stream,limit,cancel,progress):
    """Bound each row. Skip images, tool output and reasoning by prefix."""
    ev=r.extension('turn_evidence')
    stamp=r.extension('patch_match').timestamp
    last=stream.tell()
    while stream.tell()<limit:
        start=stream.tell()
        if cancel():raise InterruptedError()
        if start-last>=4*MIB:
            progress(start,limit)
            yield start,None,b'yield',None,None
            last=start
        prefix=stream.readline(min(1024,limit-start))
        if not prefix:raise ValueError()
        match=ev.EVENT.match(prefix)
        if match:
            kind=match[1]
            if kind==b'item_completed' and not PUBLIC.search(prefix):
                item=ITEM.search(prefix,match.end())
                if not item:yield start,None,b'invalid',None,None
                if receipt:=ev.DONE.match(prefix,match.end()):
                    yield start,None,b'receipt',tuple(x.decode('ascii') for x in receipt.groups()),None
                kind=None
            elif kind not in START+END+VISIBLE+(b'thread_rolled_back',):kind=None
        elif ev.CONTEXT.match(prefix):kind=b'context'
        elif b'"response_item"' in prefix[:150] and CALL.search(prefix[:256]):kind=b'call'
        else:
            # A reordered/unknown event envelope could conceal a later veto.
            top=re.match(ev.BASE+rb'"(\w+)"',prefix)
            if not top or top[1] in (b'event_msg',b'turn_context',b'session_meta'):
                yield start,None,b'invalid',None,None
            kind=None
        line=prefix
        tail=prefix
        while not tail.endswith(b'\n'):
            if stream.tell()>=limit:return
            if cancel():raise InterruptedError()
            tail=stream.readline(min(65536,limit-stream.tell()))
            if not tail:raise ValueError()
            if kind:
                if len(line)+len(tail)>2*MIB:
                    if kind!=b'call':raise ValueError()
                    kind=None
                else:line+=tail
        if not kind:continue
        when=stamp(prefix)
        if when is None:raise ValueError()
        data=json.loads(line,object_pairs_hook=ev.fields)['payload']
        if not isinstance(data,dict):raise ValueError()
        yield start,stream.tell(),kind,data,(when,line)

def turns(r,stream,limit,sid,cwd,cutoff,patches,cancel,progress):
    """Emit closed turns only. Later refusals invalidate the whole buffered turn."""
    ev=r.extension('turn_evidence')
    api=r.extension('discussion')
    reader=r.extension('codex_dialogue')
    vault=r.extension('vault_store')
    active=None
    for start,stop,kind,data,raw in envelopes(r,stream,limit,cancel,progress):
        if kind==b'yield':
            yield False  # Let the caller release the permission barrier.
            continue
        if kind in START:
            duplicate=active and data.get('turn_id')==active
            active=ev.key(data.get('turn_id'))
            begin=start
            attribution=data.get('turn_attribution') or {}
            blocked=(bool(duplicate) or not active or raw[0]<cutoff or data.get('thread_id',sid)!=sid
                     or not isinstance(attribution,dict) or attribution.get('turn_id',active)!=active)
            blocks=[]
            context=False
            guard=None
            calls={}
            size=0
            continue
        if not active:continue
        if kind==b'invalid':
            blocked=True
            continue
        if kind==b'receipt':
            thread,turn,call=data
            if call in calls:
                entry=calls[call]
                entry[2]=1 if thread==sid and turn==active and not entry[2] else -1
            continue
        when,line=raw
        if (when<cutoff or data.get('thread_id',sid)!=sid or
                data.get('turn_id',active)!=active or kind==b'thread_rolled_back'):blocked=True
        if kind==b'context':
            guard=start
            context=data.get('turn_id')==active and data.get('cwd') in (cwd,str(r.ROOT))
            if not context:blocked=True
        elif kind in END:
            if data.get('turn_id')!=active:raise ValueError()
            for index,hits,ok in calls.values():
                if ok>=0:blocks[index]['hits'].update(hits)
            if not blocked and context and excluded(r,sid,active):blocked=True
            yield dict(start=begin,end=stop,closed=when,turn=active,aborted=kind==b'turn_aborted',
                       blocks=[] if blocked or not context else blocks,blocked=blocked or not context)
            active=None
        elif not blocked and kind in VISIBLE:
            msg=reader.message(data,sid,api.visible)
            if not msg or not context:
                if kind==b'user_message' or data.get('item',{}).get('type')=='UserMessage':blocked=True
                continue
            role,text,turn,phase=msg
            if turn and turn!=active:
                blocked=True
                continue
            if role=='user':
                if vault.veto(r,text) or len(blocks)>=512:
                    blocked=True
                    continue
                blocks.append(dict(rows=[],hits=set()))
            if not blocks:continue
            rows=blocks[-1]['rows']
            size+=len(text)
            if size>4*MIB or len(rows)>=api.MAX_ROWS:
                blocked=True
                continue
            rows.append(api.Message(start,stop,when,role,text,turn,phase,rows[0].question if rows else guard))
        elif not blocked and kind==b'call' and blocks and patches:
            call=ev.key(data.get('call_id'))
            if not call:continue
            if call in calls:calls[call][2]=-1
            elif hits:=patches.find(when,line):calls[call]=[len(blocks)-1,hits,0]

def excluded(r,sid,turn):
    for prefix in ('','codex|'):
        key=r.fingerprint(prefix+sid+'|'+turn)
        if (r.extension('segments').dismissed(r,'codex',key) or
                r.relationship(key).get('prompt_reason') in ('disabled','opt_out')):return True
    return False

def header(r,stream,binding):
    raw=stream.readline(2*MIB+1)
    if len(raw)>2*MIB or not raw.endswith(b'\n'):raise ValueError()
    data=json.loads(raw,object_pairs_hook=r.extension('turn_evidence').fields)
    meta=data['payload']
    sid=meta['id']
    st=os.fstat(stream.fileno())
    if (data['type']!='session_meta' or r.extension('associations').token(r,'codex',sid)!=binding['alias']
            or [st.st_dev,st.st_ino]!=binding['identity'] or st.st_size<max(binding['size'],binding['offset'])
            or not r.extension('originals').valid('codex',Path(binding['file']),sid)):raise ValueError()
    return sid,meta['cwd'],hashlib.sha256(raw).hexdigest(),st

def has_end(r,stream,seen,end,cancel):
    """A partial closing envelope can straddle the last observed byte."""
    stream.seek(seen-1)
    if stream.read(1)!=b'\n':return True
    event=r.extension('turn_evidence').EVENT
    while stream.tell()<end:
        if cancel():raise InterruptedError()
        part=stream.readline(min(1024,end-stream.tell()))
        if not part:raise ValueError()
        match=event.match(part)
        if match and match[1] in END:return True
        while not part.endswith(b'\n') and stream.tell()<end:
            if cancel():raise InterruptedError()
            part=stream.readline(min(65536,end-stream.tell()))
            if not part:raise ValueError()
    return False
