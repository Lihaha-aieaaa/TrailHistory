"""In-memory Codex turn evidence for explicitly selected patch windows only."""
import json,re

# No messages, reasoning, result bodies, or tool arguments. These envelopes
# precede the potentially large command output / reply in a session record.
BASE=rb'^\{\s*"timestamp"\s*:\s*"[^"]+"\s*,\s*(?:"ordinal"\s*:\s*\d+\s*,\s*)?"type"\s*:\s*'
EVENT=re.compile(BASE+rb'"event_msg"\s*,\s*"payload"\s*:\s*\{\s*"type"\s*:\s*"(\w+)"')
CONTEXT=re.compile(BASE+rb'"turn_context"\s*,\s*"payload"\s*:\s*\{')
IDENT=rb'"([a-zA-Z0-9_-]{1,128})"'
TURN=rb'\s*,\s*"turn_id"\s*:\s*'+IDENT
DONE=re.compile(rb'\s*,\s*"thread_id"\s*:\s*'+IDENT+TURN+
                rb'\s*,\s*"item"\s*:\s*\{\s*"type"\s*:\s*"(?:CommandExecution|FileChange|DynamicToolCall)"\s*,\s*"id"\s*:\s*'+IDENT)
KEY=re.compile('[a-zA-Z0-9_-]{1,128}')
LIMIT=4096
LOOKBACK=1024*1024

def key(value):
    return value if isinstance(value,str) and KEY.fullmatch(value) else ''

def fields(items):
    row=dict(items)
    if len(row)!=len(items):raise ValueError('Ambiguous event')
    return row

class Turns:
    """Reset at every seek. Never extrapolate from another log or a preceding turn."""
    def __init__(self,r,f,cfg,cutoff):
        self.select=r.extension('adapters').selection
        raw=f.readline(2*1024*1024)
        meta=json.loads(raw,object_pairs_hook=fields)
        payload=meta['payload']
        self.sid=key(payload.get('id'))
        self.cwd=payload.get('cwd')
        if (meta.get('type')!='session_meta' or not self.sid or not isinstance(self.cwd,str)
                or r.extension('associations').token(r,'codex',self.sid)!=cfg['alias']):
            raise ValueError('Invalid session')
        self.lower=max(cutoff,cfg['model_since'])
        self.floor=max(f.tell(),cfg['model_offset'])
        self.reset()

    def seek(self,f):
        # Only at a nonempty patch window. No second pass over a session,
        # never before consent and never across an already processed window.
        boundary=f.tell()
        start=max(self.floor,boundary-LOOKBACK)
        if start<boundary:
            f.seek(start-1)
            if f.read(1)!=b'\n':f.readline(boundary-start)
        if f.tell()>self.floor:self.active=self.started=''

    def reset(self):
        self.active=self.started=''
        self.choices={}
        self.receipts={}
        self.seen=set()
        self.full=False

    def header(self,prefix):
        """Read complete rows only for the two types of turn metadata."""
        if CONTEXT.match(prefix):
            self.active=''
            return True
        m=EVENT.match(prefix)
        if not m:return False
        kind=m[1]
        if kind in (b'task_started',b'turn_started'):
            self.active=''
            self.started=None
            return True
        elif kind in (b'task_complete',b'turn_aborted',b'turn_completed',b'thread_rolled_back'):
            self.active=self.started=''
        elif kind==b'item_completed' and (ids:=DONE.match(prefix,m.end())):
            sid,turn,call=(v.decode('ascii') for v in ids.groups())
            if call in self.seen:
                if call in self.receipts or sid!=self.sid:turn=''
                self.receipts[call]=turn
        return False

    def context(self,line):
        try:
            row=json.loads(line,object_pairs_hook=fields)
            data=row['payload']
            turn=key(data.get('turn_id'))
            if data.get('thread_id',self.sid)!=self.sid:return
            if row['type']=='event_msg':
                # Newer Codex includes turn_attribution ahead of turn_id.
                # A nested ID never substitutes for the owning turn.
                attribution=data.get('turn_attribution')
                if isinstance(attribution,dict) and attribution.get('turn_id',turn)!=turn:return
                if turn:self.started=turn
                return
            if not turn or self.started not in ('',turn):return
            if len(self.choices)>=LIMIT:
                self.full=True
                return
            model=self.select(data.get('model')) if data.get('cwd')==self.cwd else ''
            if turn in self.choices and model!=self.choices[turn]:model=''
            self.choices[turn]=model
            self.active=turn
        except (KeyError,TypeError,AttributeError,ValueError,RecursionError):
            self.active=''

    def call(self,args):
        call=key(args.get('call_id'))
        turn=key(args.get('turn_id'))
        if not call or len(self.seen)>=LIMIT or call in self.seen:
            if len(self.seen)>=LIMIT:self.full=True
            if call in self.seen:self.receipts[call]=''
            return None
        self.seen.add(call)
        if not self.active or ('turn_id' in args and turn!=self.active):return None
        return call,self.active

    def resolve(self,candidate):
        if not candidate or self.full:return ''
        call,turn=candidate
        receipt=self.receipts.get(call,turn)
        if not receipt or (turn and turn!=receipt):return ''
        return self.choices.get(receipt,'')
