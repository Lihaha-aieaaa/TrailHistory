"""Visible Codex events only. No discovery, prompt imports, response items or stored text."""
import hashlib,json,os,re
from pathlib import Path
from typing import NamedTuple

# The search is bounded separately from the selected time interval. Very long
# output/image records cannot turn a seek into a read of the entire rollout.
MIB=1024**2
SEEK_LIMIT=8*MIB
WINDOW_LIMIT=24*MIB
ROW_LIMIT=512*1024
MAX_ROWS=400
TEXT_LIMIT=600_000
MESSAGE=re.compile(rb'"type"\s*:\s*"event_msg"')
VISIBLE=re.compile(rb'"type"\s*:\s*"(?:user_message|agent_message|item_completed)"')
ITEM=re.compile(rb'"type"\s*:\s*"(?:UserMessage|AgentMessage)"')
CONTROL=re.compile(r'[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]')
IMAGE=re.compile(r'data:\s*image/|<image(?:\s|>)|\[Image #\d+\]',re.I)
CONTEXT=re.compile(r'^\s*(?:<[/!]?(?:environment_context|session_context|developer|system|permissions|app-context|instructions|subagent_notification|turn_aborted)\b|#\s*AGENTS\.md\b)',re.I)
class Wide(ValueError):pass

class Message(NamedTuple):
    offset:int
    end:int
    time:float
    role:str
    text:str
    turn:str
    phase:str
    question:int
    steps:tuple=()

class Window(NamedTuple):
    rows:tuple
    bytes_read:int
    skipped:int
    identity:tuple
    header:str

def message(data,sid):
    """Prefer the actual event stream. response_item includes injected user context
    and is a second copy of real messages. Do not use it even for partial rows."""
    if data.get('thread_id',sid)!=sid:return
    event=data.get('type')
    turn=data.get('turn_id','')
    if not isinstance(turn,str) or (turn and not re.fullmatch('[a-zA-Z0-9_-]{1,128}',turn)):return
    if event=='item_completed':
        item=data.get('item')
        if not isinstance(item,dict) or not turn or data.get('thread_id')!=sid:return
        role={'UserMessage':'user','AgentMessage':'assistant'}.get(item.get('type'))
        if not role or item.get('turn_id',turn)!=turn:return
        parts=item.get('content')
        if not isinstance(parts,list):return
        text='\n'.join(x['text'] for x in parts if isinstance(x,dict) and
                       x.get('type') in ('text','Text') and isinstance(x.get('text'),str))
    elif event in ('user_message','agent_message'):
        role='user' if event=='user_message' else 'assistant'
        item=data
        text=data.get('message')
    else:return
    phase=item.get('phase') or data.get('phase')
    if (phase not in (None,'commentary','final_answer') or not isinstance(text,str) or not text.strip()
            or CONTROL.search(text) or CONTEXT.match(text) or IMAGE.search(text)):return
    return role,text,turn,phase or ''

class Budget:
    def __init__(self,stream):
        self.stream=stream
        self.read=0
        self.limit=SEEK_LIMIT
    def tell(self):return self.stream.tell()
    def seek(self,pos):return self.stream.seek(pos)
    def readline(self,size):
        if self.read>=self.limit:raise Wide()
        row=self.stream.readline(min(self.limit-self.read,size))
        self.read+=len(row)
        return row

def records(f,end,stamp,lower,upper,cancel):
    """Do not materialize large non-message rows. Leave a trailing partial row alone."""
    while f.tell()<end:
        if cancel and cancel():raise InterruptedError()
        pos=f.tell()
        prefix=f.readline(min(768,end-pos))
        if not prefix:raise ValueError('Truncated session')
        when=stamp(prefix)
        if when is not None and when>=upper:break
        wanted=(when is not None and lower<=when and MESSAGE.search(prefix) and VISIBLE.search(prefix)
                and (b'item_completed' not in prefix[:160] or ITEM.search(prefix)))
        line=prefix if wanted else b''
        tail=prefix
        while not tail.endswith(b'\n'):
            if f.tell()>=end:return
            tail=f.readline(min(65536,end-f.tell()))
            if not tail:raise ValueError('Truncated session')
            if wanted:
                if len(line)+len(tail)>ROW_LIMIT:raise Wide()
                line+=tail
        if wanted:yield pos,f.tell(),when,line

def read(r,path,source,lower,upper,*,cancel=None,span=None):
    match=r.extension('patch_match')
    policy=r.extension('prompt_policy')
    unique=r.extension('turn_evidence').fields
    with r.open_rollout(path,source.get('sid')) as stream:
        before=os.fstat(stream.fileno())
        end=before.st_size
        identity=(before.st_dev,before.st_ino)
        f=Budget(stream)
        first=f.readline(match.ROW_LIMIT+1)
        if len(first)>match.ROW_LIMIT or not first.endswith(b'\n'):raise ValueError('Invalid header')
        meta=json.loads(first,object_pairs_hook=unique)
        if not isinstance(meta,dict) or meta.get('type')!='session_meta':raise ValueError('Invalid session')
        payload=meta.get('payload')
        if not isinstance(payload,dict):raise ValueError('Invalid metadata')
        sid=payload.get('id')
        alias=r.extension('associations').token(r,'codex',sid)
        if not alias or alias!=source['alias'] or not r.extension('originals').valid('codex',path,sid):
            raise ValueError('Wrong session')
        cwd=payload.get('cwd')
        if not isinstance(cwd,str):raise ValueError('Invalid folder')
        if source['kind']=='parent':
            root=Path(cwd)
            if (not root.is_absolute() or root==Path.home() or not root.name or root.resolve()!=root or
                    not (r.ROOT.is_relative_to(root) or r.accepts_directory(root))
                    or identity!=tuple(source['identity']) or end<source['size']):
                raise ValueError('Changed source')
        elif sid!=source['sid'] or not r.accepts_directory(cwd):raise ValueError('Wrong project')
        digest=hashlib.sha256(first).hexdigest()
        floor=source.get('floor',0)
        if type(floor)!=int or floor<0 or floor>end:raise ValueError('Invalid session boundary')
        # Time alone cannot constrain a skewed client clock. Never include
        # a row straddling the original user-approved byte boundary.
        if floor>f.tell():
            f.seek(floor-1)
            if f.readline(1)!=b'\n':
                while f.tell()<end and not f.readline(min(end-f.tell(),65536)).endswith(b'\n'):pass
        if span:
            if (tuple(span['identity'])!=identity or digest!=span['header'] or
                    not f.tell()<=span['guard']<=span['start']<span['end']<=end
                    or span['end']-span['guard']>WINDOW_LIMIT):
                raise ValueError('Stale range')
            f.seek(span['guard']-1)
            if f.readline(1)!=b'\n':raise ValueError('Invalid boundary')
            end=span['end']
        else:match.seek_time(f,f.tell(),end,lower)
        f.limit=f.read+WINDOW_LIMIT
        rows=[]
        vetoed=set()
        questions={}
        size=skipped=0
        for start,stop,when,line in records(f,end,match.timestamp,lower,upper,cancel):
            try:
                event=json.loads(line,object_pairs_hook=unique)
                if (not isinstance(event,dict) or event.get('type')!='event_msg'
                        or not isinstance(event.get('payload'),dict)):continue
                msg=message(event['payload'],sid)
            except (ValueError,TypeError,RecursionError):
                raise ValueError('Unrecognized message') from None
            if not msg:continue
            role,text,turn,phase=msg
            if role=='user':
                if not turn:questions.pop('',None)
                if policy.refusal(text)=='record':
                    if turn:vetoed.add(turn)
                else:questions.setdefault(turn,start)
            # A reply at the start of a time window may refer to an opted-out
            # request. Never seek beyond consent to retrieve a missing prompt.
            if turn in vetoed or turn not in questions:
                skipped+=1
                continue
            if turn and any(source['ignored'](r.fingerprint(prefix+sid+'|'+turn)) for prefix in ('','codex|')):
                skipped+=1
                continue
            if span and start<span['start']:continue
            size+=len(text)
            if size>TEXT_LIMIT or len(rows)>=MAX_ROWS:raise Wide()
            rows.append(Message(start,stop,when,role,text,turn,phase,questions[turn]))
        if vetoed:
            visible=[row for row in rows if row.turn not in vetoed]
            skipped+=len(rows)-len(visible)
            rows=visible
        after=os.fstat(stream.fileno())
        if (r.stamp(before)!=r.stamp(after) or not os.path.samestat(after,r.host.regular_file(path))):
            raise ValueError('Session changed')
        return Window(tuple(rows),f.read,skipped,identity,digest)
