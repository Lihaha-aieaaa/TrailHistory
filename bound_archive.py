"""Binding consent, metadata-only checkpoints and independent encrypted copies."""
import hashlib,json,math,os,re,secrets,time
from pathlib import Path

FILE='bound-archive.json'
LIMIT=2*1024**2

class Changed(ValueError):pass
class IndexFull(ValueError):pass

def binding(r):
    a=r.extension('associations')
    return a.local(r,a.BINDING)

def _scope(r,b):
    stamp=b['since']
    if (type(stamp) not in (int,float) or not math.isfinite(stamp) or stamp<0 or
            type(b['size'])!=int or b['size']<=0 or type(b['offset'])!=int or b['offset']<0):raise Changed()
    fields=[b['alias'],b['file'],b['identity'],stamp,b['size'],r.extension('client_access').scope_digest(r.CFG)]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()

def state(r):
    s=r.extension('associations').local(r,FILE)
    if s and (s.get('mode') not in ('related','full') or s.get('version')!=1 or
              any(type(s.get(key))!=bool for key in ('ready','paused','follow')) or
              type(s.get('cursor'))!=int or s['cursor']<0 or type(s.get('items'))!=list):raise Changed()
    return s

def _live(r,b):
    access=r.extension('client_access')
    cfg=access.project_settings(r)[2]
    if (not access.same_scope(r,cfg) or cfg.get('demo') or not r.scope.active(r)
            or not r.extension('adapters').enabled('codex',cfg)
            or r.extension('prompt_policy').disabled(r) or not b or not r.extension('associations').current(r,b) or b.get('role')=='subagent'
            or _scope(r,binding(r))!=_scope(r,b)):raise Changed()
    r.require_root()
    cutoff=b['since']
    for file,field in [('resumed.json','since'),('prompts.since','ms')]:
        if os.path.lexists(r.HOME/file):
            value=r.extension('associations').local(r,file).get(field)
            if type(value)!=int or value<=0:raise Changed()
            cutoff=max(cutoff,(value+1)/1000)
    return cutoff

def _path(r,b):
    rel=r.extension('originals').relative_path(b['file'])
    if not rel:raise Changed()
    return r.SESSIONS/rel

def _capacity(s):
    if len(json.dumps(s,ensure_ascii=False).encode())>LIMIT:raise IndexFull()

def _write(r,s):
    _capacity(s)
    r.write(r.HOME/FILE,s)

def revision(r,b,s):
    return [_scope(r,b) if b else None,s.get('revision')]

def configure(r,mode,*,expected,approved=False,confirm_full=False,follow=False):
    """Change policy only for the binding and revision shown to the user."""
    with r.lock('readers.lock'),r.lock('capture.lock'):
        b=binding(r)
        s=state(r)
        if expected!=revision(r,b,s):raise Changed()
        if mode=='evidence':
            forget(r)
            return
        if mode=='pause':
            if not s:raise Changed()
            s.update(paused=True,revision=secrets.token_hex(12))
        else:
            if (approved is not True or mode not in ('related','full') or type(follow)!=bool
                    or mode=='full' and confirm_full is not True):raise Changed()
            cutoff=_live(r,b)
            if not r.extension('vault_store').settings(r):raise Changed()
            info=r.extension('patch_match').describe(r,_path(r,b),b)
            resume=bool(s and (s['paused'] or cutoff!=s['cutoff']))
            if not s or s['mode']!=mode or s['scope']!=_scope(r,b):
                s=dict(version=1,mode=mode,scope=_scope(r,b),resume=s.get('resume',0),cursor=0,items=[],patches={},blocked=0,turns=0,seen=0)
            if resume:
                s.update(cursor=0,seen=0,resume=info['size'])
            s.update(ready=False,paused=False,follow=follow,revision=secrets.token_hex(12),cutoff=cutoff)
        _write(r,s)
        r.notice('bound')
        return revision(r,b,s)

def forget(r):
    path=r.HOME/FILE
    if r.host.linked(path):raise Changed()
    path.unlink(missing_ok=True)
    r.notice('bound')

def view(r):
    b=binding(r)
    s=state(r)
    result=dict(alias=b.get('alias'),revision=revision(r,b,s),mode='evidence',items=[],matches={},patches={})
    if b:
        suffix=Path(b['file']).stem[-12:]
        result.update(since=b['since'],suffix=suffix if re.fullmatch('[a-zA-Z0-9_-]+',suffix) else '—')
    if b and not r.extension('associations').current(r,b):return dict(result,mode='stale',suspended=True)
    if not s:return result
    if not b or s['scope']!=_scope(r,b):return dict(result,mode='stale')
    result.update({k:s[k] for k in ('mode','paused','follow','turns','blocked','seen','cursor','ready')})
    ids=set()
    vault=r.extension('vault_store')
    if vault.exists(r):
        with vault.database(r) as db:ids={row[0] for row in db.execute('SELECT uid FROM copies')}
    # Patch provenance is independent of excerpt selection or vault availability.
    # Never copy a question, text hash or preview decision into a task.
    result['patches']=s['patches']
    hits={}
    for item in s['items']:
        status='pending' if not item.get('uid') else 'saved' if item['uid'] in ids else 'missing'
        result['items'].append(dict(item,status=status))
        for sha in item['hits']:
            hits.setdefault(sha,set()).add(item['group'] if status=='saved' else None)
    result['matches']={sha:next(iter(keys)) for sha,keys in hits.items() if len(keys)==1 and s['patches'].get(sha) in keys and None not in keys}
    return result

# These words may narrow an already grounded patch, never establish a link.
ENGINEERING=re.compile(r'开发|程序|代码|项目|模型|版本|功能|插件|对话|记录|留档|备份|客户端|源码|测试|验收|构建|设计|界面|需求|重试|修复|发布|回归|分支|提交|安装|修改|实现|支持|兼容|升级|错误|命令|\b(?:code|build|release|design|tests?|fix|patch|backup|archive|feature|project|client|git|rc[.\d]+)\b',re.I)
PERSONAL=re.compile(r'家庭|住址|病历|医院|工资|薪资|银行卡|私人|私事|日记|机票|酒店|账单|购物|晚饭|晚餐|旅游|旅行|\b(?:personal|private|family|salary|diary|medical|shopping|dinner|hotel|vacation)\b',re.I)

def _other_names(r):
    cfg=r.read(r.BASE/'projects.json',{})
    paths=[Path(v['root']) for v in cfg.values()]
    if r.HOME!=r.BASE:paths.append(Path(r.read(r.BASE/'settings.json')['root']))
    return {p.name.casefold() for p in paths if p!=r.ROOT and p.name}

def _select(r,block,mode,others):
    rows=block['rows']
    marker=r.ROOT.name.casefold()
    name=re.compile(r'(?<![a-z0-9_.-])'+re.escape(marker)+r'(?![a-z0-9_-])')
    def named(row):return len(marker)>=3 and name.search(row.text.casefold())
    def foreign(row):
        text=row.text.casefold()
        return PERSONAL.search(text) or any(name in text for name in others)
    if not rows or any(foreign(row) for row in rows):return None
    patch=bool(block['hits'])
    if mode=='related' and not (patch or any(map(named,rows))):return None
    policy=r.extension('prompt_policy')
    def safe(row):
        text,reason=policy.candidate(r,row.text,veto='')
        return reason=='stored' and text==row.text.strip().replace('\r\n','\n')
    if not safe(rows[0]):return None
    replies=[row for row in rows[1:] if safe(row)]
    auto=(mode=='full' or named(rows[0]) and (patch or len(marker)>=6 and ENGINEERING.search(rows[0].text) and any(map(named,replies)))
          or patch and ENGINEERING.search(rows[0].text) and any(map(named,replies)))
    if mode=='related' and auto:
        replies=[row for row in replies if named(row) or ENGINEERING.search(row.text)]
    selected=[rows[0],*replies]
    if len(selected)<2 and mode!='full':return None
    if sum(len(row.text) for row in selected)>r.extension('discussion').TEXT_LIMIT:return None
    return selected,bool(auto)

def _copy(r,settings,b,rows,digest):
    v=r.extension('vault_store')
    r.extension('storage').guard(r)
    return v.seal(r,settings['epoch'],'codex',b['alias'],digest,
                  [(row.role,row.text) for row in rows],manual=True,approved=True,reuse=True)

def _anchor(f,pos,floor):
    previous=f.tell()
    start=max(floor,pos-4096)
    f.seek(start)
    data=f.read(pos-start)
    f.seek(previous)
    if len(data)!=pos-start:raise Changed()
    return hashlib.sha256(data).hexdigest()

def _check(r,s,b,background):
    if (not s or s['paused'] or background and not s['follow'] or
            s['scope']!=_scope(r,b) or s['cutoff']!=_live(r,b)):raise Changed()

def _verify(r,s,b,path,st,cancel,stamp):
    if cancel():raise InterruptedError()
    now=r.host.regular_file(path)
    if (not os.path.samestat(st,now) or now.st_size<st.st_size or
            now.st_size==st.st_size and now.st_mtime_ns!=st.st_mtime_ns):raise Changed()
    if r.stamp((r.HOME/FILE).lstat())!=stamp:raise Changed()
    _check(r,s,b,False)

def _noop(*args):pass

def process(r,*,expected=None,background=False,cancel=lambda:False,progress=_noop,preview=None,save=False):
    """Checkpoints stop at a turn boundary. An interrupted insert retries by stable UID."""
    with r.host.locked(r.HOME/'bound.lock',timeout=0):
        with r.lock('readers.lock'):
            b=binding(r)
            s=state(r)
            stamp=r.stamp((r.HOME/FILE).lstat()) if s else None
            if not background and expected!=revision(r,b,s):raise Changed()
            _check(r,s,b,background)
            settings=r.extension('vault_store').settings(r)
            if not settings:raise Changed()
            path=_path(r,b)
            rd=r.extension('bound_codex')
            info=r.extension('patch_match').describe(r,path,b)
            end=info['size']
            if end<s['seen']:raise Changed()
            if preview:
                item=next(i for i in s['items'] if i['digest']==preview and not i.get('uid'))
                end=item['end']
            elif save:raise Changed()
            others=_other_names(r)
        with r.open_rollout(path) as stream:
            with r.lock('readers.lock'):
                _verify(r,s,b,path,os.fstat(stream.fileno()),cancel,stamp)
                sid,cwd,header,st=rd.header(r,stream,b)
                if header!=s.get('header',header):raise Changed()
                s['header']=header
                floor=max(stream.tell(),b['size'] if b['since'] else 0,s.get('resume',0) if not preview else 0)
                if not preview and s['cursor'] and (s['cursor']<floor or _anchor(stream,s['cursor'],floor)!=s['anchor']):raise Changed()
                if not preview and s['seen']==end:
                    if not s.get('ready'):
                        s['ready']=True
                        _write(r,s)
                    return
                start=item['start'] if preview else s['cursor'] or floor
                if not floor<=start<=end<=st.st_size:raise Changed()
                # A growing unfinished turn may contain hundreds of MiB. Probe only
                # new envelopes until a complete closing record becomes available.
                if not preview and s['seen']>start and not rd.has_end(r,stream,s['seen'],end,cancel):
                    s.update(seen=end,ready=True)
                    _write(r,s)
                    return
                stream.seek(start)
                if start==floor and not s['cursor'] and (b['since'] or s.get('resume')):
                    stream.seek(start-1)
                    if stream.read(1)!=b'\n':
                        while stream.tell()<end:
                            if cancel():raise InterruptedError()
                            tail=stream.readline(min(65536,end-stream.tell()))
                            if not tail:raise Changed()
                            if tail.endswith(b'\n'):break
            # No recorder or reader lock while Git produces patch windows.
            head=r.head()
            after=s.get('head')
            patches=None if preview or head==after else rd.Patches(r,b,after,head)
            iterator=rd.turns(r,stream,end,sid,cwd,s['cutoff'],patches,cancel,progress)
            def verify():
                _verify(r,s,b,path,st,cancel,stamp)
            while True:
                batch=[]
                origins={}
                total=0
                count=0
                deferred=False
                while total<256*1024 and count<32:
                    with r.lock('readers.lock'):
                        verify()
                        turn=next(iterator,None)
                        if turn:
                            anchor=_anchor(stream,turn['end'],floor)
                    if turn is False:continue
                    if turn is None:break
                    if (not preview and s['follow'] and not background and
                            turn['closed']+35>time.time()):
                        # Leave recent windows to the watcher after capture and
                        # association.refresh have both reached the same head.
                        s.update(ready=True,seen=turn['start'])
                        deferred=True
                        break
                    if preview:
                        if turn['start']!=start or turn['end']!=end:raise Changed()
                        block=turn['blocks'][item['index']]
                        block['hits']=set(item['hits'])
                        chosen=_select(r,block,s['mode'],others)
                        if not chosen:raise Changed()
                        rows=chosen[0]
                        if r.extension('discussion').selection_digest(rows)!=preview:raise Changed()
                        r.scan(_payload(rows))
                        with r.lock('readers.lock'),r.lock('capture.lock'):
                            verify()
                            if rd.excluded(r,sid,turn['turn']):raise Changed()
                            if not save:return [(x.role,x.text) for x in rows]
                            item['uid']=_copy(r,settings,b,rows,preview)
                            _write(r,s)
                            return
                    group=hashlib.sha256((b['alias']+'|'+turn['turn']).encode()).hexdigest()[:12]
                    for n,block in enumerate(turn['blocks']):
                        if cancel():raise InterruptedError()
                        for sha in block['hits']:
                            if s['patches'].setdefault(sha,group)!=group:s['patches'][sha]='conflict'
                        chosen=_select(r,block,s['mode'],others)
                        if not chosen:continue
                        rows,auto=chosen
                        digest=r.extension('discussion').selection_digest(rows)
                        row=dict(start=turn['start'],end=turn['end'],index=n,group=group,time=int(rows[0].time),
                                 aborted=turn['aborted'],hits=sorted(block['hits']),digest=digest,count=len(rows))
                        if auto:row['uid']='0'*32
                        origins[digest]=turn['turn']
                        batch.append((row,rows))
                        total+=sum(len(x.text.encode()) for x in rows)
                    count+=1
                    s['cursor']=turn['end']
                    s['anchor']=anchor
                    s['turns']+=1
                    s['blocked']+=int(turn['blocked'])
                if turn is None:
                    if preview:raise Changed()
                    s.update(seen=end,ready=True)
                    if s['cursor']==end:s['head']=head
                accepted=list(_screen(r,batch,cancel))
                s['items'].extend(item for item,rows in accepted)
                _capacity(s)
                for item,rows in accepted:
                    if 'uid' in item:
                        with r.lock('readers.lock'),r.lock('capture.lock'):
                            verify()
                            if rd.excluded(r,sid,origins[item['digest']]):raise Changed()
                            item['uid']=_copy(r,settings,b,rows,item['digest'])
                with r.lock('readers.lock'),r.lock('capture.lock'):
                    verify()
                    _write(r,s)
                    stamp=r.stamp((r.HOME/FILE).lstat())
                progress(end if turn is None else s['cursor'],end)
                if turn is None or background or deferred:return

def _payload(rows):
    return '\n'.join(row.text for row in rows).encode()

def _screen(r,batch,cancel):
    """One local scanner per batch. Bisect hits and retain fail-closed behavior."""
    if not batch:return
    if cancel():raise InterruptedError()
    try:r.scan(b'\n\n'.join(_payload(rows) for item,rows in batch))
    except r.SourceBlocked:
        if len(batch)>1:
            mid=len(batch)//2
            yield from _screen(r,batch[:mid],cancel)
            yield from _screen(r,batch[mid:],cancel)
        return
    yield from batch

class Worker:
    """Use the watcher's existing executor. No transcript polling before opt-in."""
    def __init__(self,r):
        self.r=r
        self.task=None
        self.retry=0
        self.stamp=None

    def tick(self,jobs):
        r=self.r
        try:
            if self.task:
                if not self.task.done():return
                task,self.task=self.task,None
                task.result()
                r.notice('bound')
                self.stamp=None
            if not (r.HOME/FILE).is_file():return
            stamp=r.stamp((r.HOME/FILE).lstat())
            if self.stamp!=stamp:
                self.s=state(r)
                self.stamp=stamp
                self.retry=0
            if time.monotonic()<self.retry:return
            s=self.s
            if s and s.get('ready') and s['follow'] and not s['paused']:
                b=binding(r)
                _check(r,s,b,True)
                info=r.host.regular_file(_path(r,b))
                if [info.st_dev,info.st_ino]!=b['identity']:raise Changed()
                if info.st_size!=s['seen'] and time.time()-info.st_mtime>35 and b.get('after')==r.head():
                    self.task=jobs.submit(process,r,background=True)
        except IndexFull:
            self.retry=float('inf')
            r.notice('bound',IndexFull())
        except TimeoutError:self.retry=time.monotonic()+10
        except Exception:
            self.retry=time.monotonic()+120
            r.notice('bound',ValueError())
