"""Local links from retained steps to explicitly reviewed, visible messages.

Only the interactive timeline calls this module. A link pins reviewed boundaries in
one original. It carries neither transcript text nor an export permission.
"""
import hashlib,json,math,os,re,time
from typing import NamedTuple

FILE='discussion.json'
MAX_LINKS=2048

MAX_ROWS=400
TEXT_LIMIT=600_000
CONTROL=re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]|\r(?!\n)')
IMAGE=re.compile(r'data:\s*image/|<image(?:\s|>)|\[Image #\d+\]',re.I)
CONTEXT=re.compile(r'^\s*(?:<[/!]?(?:environment_context|session_context|developer|system|permissions|app-context|instructions|subagent_notification|turn_aborted)\b|#\s*AGENTS\.md\b)',re.I)
class Wide(ValueError):pass

class Message(NamedTuple):
    offset:int
    end:int
    time:float|None
    role:str
    text:str
    turn:str
    phase:str
    question:int
    steps:tuple=()

class Window(NamedTuple):
    rows:tuple
    bytes_read:int|None
    skipped:int
    identity:tuple
    header:str

def visible(text):
    return (isinstance(text,str) and text.strip() and not CONTROL.search(text)
            and not CONTEXT.match(text) and not IMAGE.search(text))

class Page(NamedTuple):
    kind:str
    rows:tuple
    steps:dict
    bytes_read:int|None
    skipped:int
    identity:tuple
    header:str

class Unavailable(ValueError):pass

def _local(r):
    return r.extension('associations').local(r,FILE)

def _write(r,links):
    if links:r.write(r.HOME/FILE,links)
    else:(r.HOME/FILE).unlink(missing_ok=True)
    r.write(r.HOME/'graph.json',dict(revision=time.time_ns()))

def disconnect(r):
    """Called inside the association reader and writer barriers."""
    current=_local(r)
    keep={k:v for k,v in current.items() if isinstance(v,dict) and v.get('kind')=='round'}
    if keep!=current:_write(r,keep)

def _direct(link):
    return (link.get('agent')=='codex' and bool(link.get('rollout')) and bool(link.get('session'))
            and not link.get('retrospective') and link.get('prompt_reason') not in ('disabled','opt_out'))

def _parent(source,turn):
    return source in ('filesystem','codex') and turn=='local'

def decorate(r,events,links):
    """Timeline hint only. Never open, locate by search or stat any transcript."""
    saved=_local(r)
    active=not r.CFG.get('demo') and r.scope.active(r) and not r.extension('prompt_policy').disabled(r)
    codex=active and r.extension('adapters').enabled('codex',r.CFG)
    parent=codex and (r.HOME/'association.json').is_file()
    adapter=r.extension('client_dialogue')
    readers=None
    for e in events:
        if e['commit'] in saved:
            e['discussion']='saved'
            continue
        if not active:continue
        kind=e['source']
        if kind in ('kimi','zcode') and readers is None:
            try:readers=r.extension('client_access').readers(r)
            except (ValueError,OSError,RecursionError):readers={}
        link=links.get(e['round'],{})
        if codex and kind=='codex' and _direct(link):e['discussion']='round'
        elif parent and _parent(kind,e['round']):e['discussion']='parent'
        elif adapter.eligible(r,kind,link,r.CFG,readers):e['discussion']='round'

def selection_digest(rows):
    if not rows:raise Unavailable()
    h=hashlib.sha256()
    for x in rows:
        h.update(json.dumps(x[:-1],ensure_ascii=False,separators=(',',':')).encode())
    return h.hexdigest()

def _pin(page,rows):
    digest=selection_digest(rows)
    return dict(kind=page.kind,identity=list(page.identity),header=page.header,
                guard=min(x.question for x in rows),start=rows[0].offset,end=rows[-1].end,digest=digest)

class Discussion:
    def __init__(self,r,sha):
        self.r=r
        self.sha=sha
        self._page=None
        self._window=None
        if not isinstance(sha,str) or not r.extension('segments').SHA.fullmatch(sha):raise Unavailable()
        with r.lock('capture.lock'):
            self._index()
            self._saved=_local(r).get(sha)
            self._bound=self._binding()
            if not self._bound and not self.saved:raise Unavailable()
            self.kind=self._bound.get('kind') or self._saved['kind']
            self.client='codex' if self.kind=='parent' else self._step.source
            adapters=r.extension('adapters')
            self.title=adapters.CLIENTS[self.client].title
            surface=adapters.environment(self.client,self._bound.get('link',{}))
            if surface in ('cli','kimi-cli') and not self.title.endswith(' CLI'):self.title+=' CLI'
            elif surface in ('desktop','kimi-app'):self.title+=' Desktop'

    @property
    def saved(self):return self._saved is not None

    def _index(self):
        _,rows=self.r.extension('segments').history(self.r)
        self._turns={}
        self._step=None
        for n,row in enumerate(rows,1):
            if row.sha==self.sha:self._step,self.number,self.time=row,n,row.time
            if row.turn!='local':
                self._turns.setdefault((row.source,row.turn),{})[n]=row.sha
        if not self._step:raise Unavailable()
        self._head=rows[-1].sha

    def _binding(self):
        r=self.r
        row=self._step
        assoc=r.extension('associations')
        if _parent(row.source,row.turn):
            cfg=assoc.local(r,assoc.BINDING)
            if not cfg or not assoc.current(r,cfg):return {}
            return dict(kind='parent',**{k:cfg[k] for k in ('file','identity','alias','since','size')})
        link=r.relationship(row.turn)
        if row.source=='codex':
            if _direct(link):
                sid=link['session']
                return dict(kind='round',file=link['rollout'],sid=sid,alias=assoc.token(r,'codex',sid),
                            receipt=row.turn if link.get('explicit_turn') is True else None)
        elif r.extension('client_dialogue').eligible(r,row.source,link,r.CFG):
            fields=('agent','session','round','mode','original','time','closed','local_launcher','accepted_prompt')
            return dict(kind='round',link={k:link[k] for k in fields if k in link})
        return {}

    def _check(self):
        """Under capture.lock. Refresh active client and project scope, not file inventories."""
        r=self.r
        r.require_root()
        access=r.extension('client_access')
        cfg=access.project_settings(r)[2]
        if (not access.same_scope(r,cfg) or cfg.get('demo') or not r.scope.active(r)
                or not r.extension('adapters').enabled(self.client,cfg)
                or r.extension('prompt_policy').disabled(r)):raise Unavailable()
        if r.head()!=self._head:self._index()
        if (not self._bound or self._binding()!=self._bound
                or _local(r).get(self.sha)!=self._saved):raise Unavailable()
        source=self._bound.copy()
        cutoff=source.get('since',0)
        if type(cutoff) not in (float,int) or cutoff<0 or not math.isfinite(cutoff):raise Unavailable()
        if self.kind=='parent':
            cfg=r.extension('associations').local(r,'association.json')
            source['floor']=cfg['size'] if cutoff else 0
            source['size']=max(cfg['size'],cfg['offset'])
        if os.path.lexists(r.HOME/'prompts.since'):
            ms=r.extension('associations').local(r,'prompts.since').get('ms')
            if type(ms)!=int or ms<=0:raise Unavailable()
            cutoff=max(cutoff,math.nextafter(ms/1000,math.inf))
        if 'link' in source and source['link']['time']<cutoff:raise Unavailable()
        return source,cutoff

    def _page_for(self,source,window):
        r=self.r
        if 'link' in source:
            lookup=(self.client,self._step.turn)
            exact={} if self.client=='gemini' else self._turns.get(lookup,{})
            rows=tuple(line._replace(steps=tuple(exact)) for line in window.rows)
            return Page(self.kind,rows,dict(exact),window.bytes_read,window.skipped,window.identity,window.header)
        links={}
        steps={}
        lines=[]
        skipped=window.skipped
        for line in window.rows:
            key=line.turn
            if key not in links:
                links[key]={}
                if key and source['kind']=='round':
                    token=source['sid']+'|'+key
                    for raw in (token,'codex|'+token):
                        task=r.fingerprint(raw)
                        link=r.relationship(task)
                        if link.get('session')!=source['sid'] or link.get('agent')!='codex':continue
                        if link.get('prompt_reason') in ('opt_out','disabled'):
                            links[key]=None
                            break
                        if (_direct(link) and link['rollout']==source['file'] and link.get('explicit_turn') is True):
                            links[key]=self._turns.get(('codex',task),{})
                            break
            exact=links[key]
            if exact is None:
                skipped+=1
                continue
            steps.update(exact)
            lines.append(line._replace(steps=tuple(exact)))
        return Page(self.kind,tuple(lines),steps,window.bytes_read,skipped,window.identity,window.header)

    def _read(self,lower,upper,span,cancel,*,backup=False):
        """Called with readers.lock. Never block capture.lock during a log seek."""
        r=self.r
        with r.lock('capture.lock'):
            source,cutoff=self._check()
            trim=r.extension('associations').local(r,'trimmed.json')
            ignored=set(trim.get('ignored',()))
            marker=r.extension('segments')._marker
            def excluded(key):return bool(ignored and marker(trim['salt'],self.client,key) in ignored)
            if 'link' in source:
                if excluded(self._step.turn):raise Unavailable()
            else:
                path=r.extension('originals').relative_path(source['file'])
                if not path:raise Unavailable()
                source['ignored']=excluded
        extra={'backup':True} if backup else {}
        if 'link' in source:
            window=r.extension('client_dialogue').read(r,source['link'],span,cancel,**extra)
        else:
            window=r.extension('codex_dialogue').read(r,r.SESSIONS/path,source,max(lower,cutoff),upper,
                                                     span=span,cancel=cancel,**extra)
        with r.lock('capture.lock'):
            _,new_cutoff=self._check()
            if new_cutoff!=cutoff or (cancel and cancel()):raise Unavailable()
            page=self._page_for(source,window)
            if span and _pin(page,page.rows)!=span:raise Unavailable()
            return page

    def preview(self,*,approved=False,cross=False,minutes=10,shift=0,saved=False,cancel=None):
        self._page=None
        if (approved is not True or (self.kind=='parent' and cross is not True)
                or type(minutes)!=int or not 1<=minutes<=60
                or type(shift)!=int or abs(shift)>7*1440 or (self.client!='codex' and (shift or minutes!=10))):raise Unavailable()
        if saved:
            if not self.saved:raise Unavailable()
            span=self._saved
            lower,upper=0,math.inf
        else:
            span=None
            lower,upper=self.time+60*(shift-minutes),self.time+60*(shift+minutes)
        try:
            with self.r.lock('readers.lock'):
                self._page=self._read(lower,upper,span,cancel)
                # A saved byte range authorizes opening only that excerpt. It
                # cannot stand in for a time window when checking later opt-outs.
                self._window=None if saved and self.client=='codex' else (lower,upper)
                return self._page
        except (OSError,KeyError,TypeError,RuntimeError,OverflowError,AttributeError,NotImplementedError):raise Unavailable() from None

    def pin(self,page,first,last,*,approved=False,cancel=None):
        """Re-read just the reviewed span. A newer selection cannot be overwritten silently."""
        r=self.r
        if (approved is not True or page is not self._page or not page or type(first)!=int
                or type(last)!=int or not 0<=first<=last<len(page.rows)):raise Unavailable()
        candidate=_pin(page,page.rows[first:last+1])
        try:
            with r.lock('readers.lock'):
                self._read(0,math.inf,candidate,cancel)
                with r.lock('capture.lock'):
                    self._check()
                    current=_local(r)
                    if len(current)>=MAX_LINKS and not self.saved:raise Unavailable()
                    if cancel and cancel():raise Unavailable()
                    current[self.sha]=candidate
                    _write(r,current)
                    self._saved=candidate
        except (OSError,KeyError,TypeError,RuntimeError,OverflowError,AttributeError,NotImplementedError):raise Unavailable() from None

    @property
    def can_backup(self):
        return self._page is not None and self._window is not None

    def backup(self,page,first,last,*,approved=False,cancel=None):
        """Copy the selection only after an explicit decision and a fresh boundary check."""
        r=self.r
        if (approved is not True or not self.can_backup or page is not self._page or not page or type(first)!=int
                or type(last)!=int or not 0<=first<=last<len(page.rows)):raise Unavailable()
        selected=page.rows[first:last+1]
        span=_pin(page,selected)
        vault=r.extension('vault_store')
        config=vault.settings(r)
        if not config:raise Unavailable()
        try:
            with r.lock('readers.lock'):
                self._read(*self._window,span,cancel,backup=True)
                with r.lock('capture.lock'):
                    source,_=self._check()
                    if cancel and cancel():raise Unavailable()
                    sid=source['link']['session'] if 'link' in source else source['alias']
                    r.extension('storage').guard(r)
                    return vault.seal(r,config['epoch'],self.client,sid,span['digest'],
                                      [(x.role,x.text) for x in selected],manual=True,approved=True)
        except (OSError,KeyError,TypeError,OverflowError,AttributeError):raise Unavailable() from None

    def forget(self):
        r=self.r
        with r.lock('readers.lock'),r.lock('capture.lock'):
            self._page=None
            current=_local(r)
            if not self.saved or current.get(self.sha)!=self._saved:raise Unavailable()
            del current[self.sha]
            _write(r,current)
            self._saved=None
