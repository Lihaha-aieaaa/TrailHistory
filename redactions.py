"""Project-local redaction jobs. No uploader, account, browser or client discovery."""
import contextlib,datetime,json,math,os,re,secrets,shutil,subprocess,threading,time
from pathlib import Path

STATE='redactions.json'
MODES=('off','daily','count','either')
QUIET=600
RETRY_DELAY=120
DAY=86400
MAX_PENDING=256
MAX_RESULTS=64
ROUND=re.compile('[0-9a-f]{10}')
BUSY=('starting','locating','checking','cleaning','validating')

def now():return int(time.time())

def empty():
    return dict(mode='off',threshold=5,pending={},results=[],job=None,local_only=False)

def valid_turn(value):
    return isinstance(value,str) and bool(ROUND.fullmatch(value))

def valid_time(value):
    return type(value)==int and 0<value<32503680000

def valid_folder(job):
    return (isinstance(job.get('folder'),str) and valid_turn(job.get('round')) and
            bool(re.fullmatch(job['round']+'-[A-Za-z0-9_-]{6,40}',job['folder'])))

def read(r):
    path=r.HOME/STATE
    if not os.path.lexists(path):return empty()
    with r.host.open_source(path) as f:raw=f.read(128*1024+1)
    if len(raw)>128*1024:raise ValueError('Invalid local redaction state')
    state=json.loads(raw,object_pairs_hook=r.extension('trace_review').unique)
    if (not isinstance(state,dict) or state.get('mode') not in MODES or
            type(state.get('threshold'))!=int or not 1<=state['threshold']<=100 or
            type(state.get('local_only',False))!=bool or type(state.get('generation',0))!=int or
            state.get('generation',0)<0 or 'job' not in state or
            not isinstance(state.get('pending'),dict) or len(state['pending'])>MAX_PENDING or
            not isinstance(state.get('results'),list) or len(state['results'])>MAX_RESULTS):
        raise ValueError('Invalid local redaction state')
    if state['mode']!='off':
        root=state.get('root_id')
        if (not valid_time(state.get('enabled')) or not valid_time(state.get('last')) or
                not isinstance(root,list) or len(root)!=3 or not valid_turn(root[2]) or
                type(root[0])!=int or type(root[1])!=int):
            raise ValueError('Unverified schedule')
    # Reject invalid consent or active ownership. Isolate individual non-authoritative
    # queue pointers so a damaged item cannot stop other independently verified jobs.
    def item(row):
        return isinstance(row,dict) and valid_turn(row.get('round')) and valid_time(row.get('time'))
    waiting={k:v for k,v in state['pending'].items() if valid_turn(k) and item(v)
             and type(v.get('retry_at',0))==int}
    results=[v for v in state['results'] if item(v) and isinstance(v.get('state'),str)
             and ('folder' not in v or valid_folder(v))]
    batch=state.get('batch',[])
    if not isinstance(batch,list):
        batch=[]
        state['damaged']=True
    if len(waiting)!=len(state['pending']) or len(results)!=len(state['results']):
        state['damaged']=True
    state.update(pending=waiting,results=results,batch=[k for k in batch if valid_turn(k) and k in waiting])
    job=state['job']
    if job is not None and (not isinstance(job,dict) or not valid_turn(job.get('round')) or
            job.get('phase') not in BUSY or not isinstance(job.get('token'),str) or
            not re.fullmatch('[0-9a-f]{32}',job['token']) or type(job.get('automatic'))!=bool or
            not valid_time(job.get('started')) or ('folder' in job and not valid_folder(job)) or
            type(job.get('size',0))!=int or type(job.get('percent',0))!=int or
            (job['automatic'] and (not valid_turn(job.get('key')) or not valid_time(job.get('enabled')) or
                                  type(job.get('local_only'))!=bool))):
        raise ValueError('Invalid redaction job')
    return state

@contextlib.contextmanager
def edit(r):
    # Only for short metadata transactions. No Git, CLI or model calls under this lock.
    path=r.HOME/'redactions.lock'
    if r.host.linked(path):raise ValueError('Invalid redaction lock')
    with r.host.locked(path,timeout=2):
        data=read(r)
        before=json.dumps(data)
        stamp=r.extension('share').generation(r)
        if data.get('generation',0)!=stamp:
            # Forget stale pointers on trim without silently broadening or losing the opt-in.
            keep={k:data[k] for k in ('mode','threshold','enabled','last','local_only','root_id') if k in data}
            data=empty()|keep|dict(generation=stamp)
        yield data
        if before!=json.dumps(data):r.write(r.HOME/STATE,data)

def finish(data,state,folder=None):
    job=data['job']
    entry=dict(round=job['round'],state=state,time=now(),automatic=job['automatic'])
    if job.get('agent'):entry['agent']=job['agent']
    if folder:entry['folder']=folder
    if job['automatic'] and state!='retry':
        key=job['key']
        if data['pending'].get(key,{}).get('round')==job['round']:
            del data['pending'][key]
        data['batch']=[k for k in data.get('batch',[]) if k!=key]
    data['results']=[entry,*data['results'][:MAX_RESULTS-1]]
    data['job']=None

def worker_lock(r):
    path=r.HOME/'redacting.lock'
    if r.host.linked(path):raise ValueError('Invalid redaction lock')
    return r.host.locked(path,timeout=0)

def completed(r,job,stamp):
    # The review receipt is the commit point. Do not infer success from output
    # files or a model percentage, and never issue a new receipt during recovery.
    if job['phase']!='validating' or not job.get('folder'):return
    folder=r.HOME/'share'/job['folder']
    try:
        if os.path.lexists(folder/'trace.images'):return
        share=r.extension('share')
        local=job.get('local_only',False)
        blocked=(folder/'blocked.json').is_file()
        if local or blocked:
            info=share.viewer_receipt(r,folder,local)
        else:
            info=share.receipt(r,folder)
        if info.get('generation')!=stamp:return
        for name,limit in [('trace.cleaned.jsonl',10),('trace.review.json',16)]:
            if not 0<r.host.regular_file(folder/name).st_size<=limit*1024**2:return
        # One rare recovery read, never read the original or invoke the model.
        share.display_copy(r,folder,blocked,local_only=local)
        return 'local' if local else 'blocked' if blocked else 'ready'
    except (OSError,ValueError,KeyError,TypeError):return

def recover(r,data):
    job=data['job']
    if not job or (job['phase']=='starting' and 0<=now()-job['started']<60):return
    try:
        with worker_lock(r):
            if job.get('folder'):
                folder=r.HOME/'share'/job['folder']
                if folder.resolve()!=folder or r.extension('share').attempted(folder):
                    finish(data,'check_sent')
                    return
            result=completed(r,job,data.get('generation',0))
            if result:
                finish(data,result,job['folder'])
                return
            if job['automatic'] and active(r,data,job):
                key=job['key']
                request=data['pending'].get(key)
                if request and request['round']==job['round'] and 'retry_at' not in request:
                    request['retry_at']=now()+RETRY_DELAY
                    if 'source_stat' in job:request['source_stat']=job['source_stat']
                    finish(data,'retry')
                    return
            finish(data,'interrupted')
    except TimeoutError:pass

def status(r):
    data=read(r)
    if not (r.HOME/STATE).exists():return data
    if data['job'] or data.get('generation',0)!=r.extension('share').generation(r):
        with edit(r) as data:recover(r,data)
    return data

def identity(r):
    info=r.ROOT.stat()
    return [info.st_dev,info.st_ino,r.fingerprint(str(r.ROOT))]

def configure(r,mode,threshold,*,local_only=False):
    if mode not in MODES or type(threshold)!=int or not 1<=threshold<=100 or type(local_only)!=bool:
        raise ValueError('Invalid redaction schedule')
    if mode!='off':
        r.extension('share').require_project(r)
        if r.CFG.get('demo') or not r.extension('adapters').enabled('codex',r.CFG):
            raise ValueError('Codex unavailable')
    with edit(r) as data:
        if mode=='off':
            data.update(mode='off',pending={},batch=[],overflow=False,local_only=False)
        else:
            root_id=identity(r)
            if data['mode']=='off' or local_only!=data.get('local_only',False) or data.get('root_id')!=root_id:
                data.update(enabled=now(),last=now(),generation=r.extension('share').generation(r),
                            pending={},batch=[],overflow=False,root_id=root_id,local_only=local_only)
            data.update(mode=mode,threshold=threshold)

def eligible(link):
    return (not link.get('share_blocked') and link.get('agent')=='codex' and link.get('closed') is True and
            link.get('edge')=='root' and link.get('confidence')=='independent' and
            link.get('mode') in ('cli','desktop/IDE') and not any(link.get(k) for k in
            ('retrospective','end_only','interrupted','parent','parent_round','parent_agent',
             'candidate_parent_round','candidate_parent_session','pending_call','local_launcher')) and
            valid_turn(link.get('round')) and type(link.get('time'))==int and
            isinstance(link.get('rollout'),str) and link['rollout'] and link.get('session'))

def closed(r,link):
    # Called only for a recorded Stop. Coalesce all turns of a single session.
    if not eligible(link) or not (r.HOME/STATE).is_file() or r.extension('prompt_policy').disabled(r):return
    with edit(r) as data:
        if (data['mode']=='off' or link['time']<=data['enabled'] or data.get('root_id')!=identity(r)
                or link['time']*1000<r.CFG.get('scope_since',0)):return
        key=r.fingerprint(link['session'])
        queue=data['pending']
        if key not in queue and len(queue)>=MAX_PENDING:
            data['overflow']=True
            return
        if any(x['round']==link['round'] for x in data['results']):return
        if (data['job'] or {}).get('round')==link['round']:return
        if queue.get(key,{}).get('round')==link['round']:return
        if key in queue and r.extension('share').current_round(r,link['session'])!=link['round']:return
        if key in data.get('batch',[]):data['batch'].remove(key)
        queue[key]=dict(round=link['round'],time=now())

def spawn(r,token):
    name=r.HOME.name if r.HOME.parent==r.BASE/'projects' else 'default'
    options={'creationflags':subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP} if r.host.WINDOWS else {'start_new_session':True}
    # Only an opaque, single-use job key crosses the process boundary.
    proc=subprocess.Popen([r.CFG['python'],'-IB',str(r.BASE/'recorder.py'),'--project',name,'redaction-worker',token],
                          stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,cwd=r.HOME,**options)
    threading.Thread(target=proc.wait,daemon=True).start()
    return proc

def reserve(r,data,turn,automatic):
    if data['job'] or not valid_turn(turn) or any((r.BASE/k).exists() for k in ('maintenance','uninstalled')):
        raise ValueError('Cannot start local redaction')
    token=secrets.token_hex(16)
    data['generation']=r.extension('share').generation(r)
    data['job']=dict(round=turn,token=token,started=now(),phase='starting',automatic=automatic)
    if automatic:data['job'].update(agent='codex',enabled=data['enabled'],local_only=data.get('local_only',False))
    return token

def launch(r,token):
    try:return spawn(r,token)
    except OSError:
        with edit(r) as data:
            if (data['job'] or {}).get('token')==token:finish(data,'failed')
        raise ValueError('Cannot start local redaction') from None

def start(r,turn):
    if not valid_turn(turn):raise ValueError('Invalid turn')
    share=r.extension('share')
    link=r.relationship(turn)
    share.require_closed(r,link)
    with edit(r) as data:
        recover(r,data)
        token=reserve(r,data,turn,False)
        data['job']['agent']=link['agent']
        if link['agent']=='codex':data['pending'].pop(r.fingerprint(link['session']),None)
    return launch(r,token)

def model_slot(r):
    slot=r.BASE/'redaction-slot.lock'
    if r.host.linked(slot):raise ValueError('Invalid model lock')
    return r.host.locked(slot,timeout=0)

def tick(r):
    """Run at most one item on an existing idle heartbeat, never enumerate old sessions."""
    if not (r.HOME/STATE).is_file() or not r.scope.active(r):return
    # Even a manual job or the last item can lose its worker while the UI is closed.
    preview=status(r)
    if preview['job'] or preview['mode']=='off' or not preview['pending'] or r.extension('prompt_policy').disabled(r):return
    # Avoid a new child every minute during a long job in a different project.
    if not any(now()-v['time']>=QUIET for v in preview['pending'].values()):return
    try:
        with model_slot(r):pass
    except TimeoutError:return
    with edit(r) as data:
        recover(r,data)
        if data['job'] or data['mode']=='off' or data.get('root_id')!=identity(r):return
        queue=data['pending']
        ready={k:v['time'] for k,v in queue.items() if now()-v['time']>=QUIET}
        if not ready:return
        # Keep an admitted turn if its last write postponed the quiet period.
        batch=[k for k in data.get('batch',[]) if k in ready]
        if not batch:
            by_time=data['mode'] in ('daily','either') and now()-data['last']>=DAY
            by_count=data['mode'] in ('count','either') and len(ready)>=data['threshold']
            if not (by_time or by_count):return
            batch=sorted(ready,key=ready.get)
            data['last']=now()
        # Keep the request until the receipt is durable. A delayed retry never
        # blocks the rest of the batch, nor does it need to reach the threshold again.
        data['batch']=batch+[k for k in data.get('batch',[]) if k not in ready]
        key=next((k for k in batch if queue[k].get('retry_at',0)<=now()),None)
        if key is None:return
        token=reserve(r,data,queue[key]['round'],True)
        data['job']['key']=key
    return launch(r,token)

def auto_source(r,link,share,job):
    # No "list --all": automatic work may inspect only this project's exact recorded reference.
    if (not eligible(link) or link['time']*1000<r.CFG.get('scope_since',0) or r.fingerprint(link['session'])!=job['key'] or
            share.current_round(r,link['session'])!=link['round']):return
    rules=share.cli('folders')
    if not job['local_only'] and not share.permitted(r.ROOT,rules):return
    originals=r.extension('originals')
    relative=originals.relative_path(link['rollout'])
    if not relative or not originals.valid('codex',relative,link['session']):return
    path=r.SESSIONS/relative
    info=r.host.regular_file(path)
    with r.host.open_source(path,expected=info) as f:
        line=f.readline(originals.LIMIT+1)
    if len(line)>originals.LIMIT:return
    header=json.loads(line,object_pairs_hook=r.extension('trace_review').unique)
    meta=header.get('payload',{})
    cwd=meta.get('cwd')
    # Resuming an old conversation must never enqueue its old history as new.
    def created(value):
        if not isinstance(value,str):return False
        stamp=datetime.datetime.fromisoformat(value.replace('Z','+00:00'))
        return (stamp.tzinfo and job['enabled']<stamp.timestamp()<=now()
                and stamp.timestamp()*1000>=r.CFG.get('scope_since',0))
    stamp=header.get('timestamp')
    if (header.get('type')!='session_meta' or meta.get('id')!=link['session'] or
        not created(stamp) or not created(meta.get('timestamp',stamp)) or
        r.extension('adapters').codex_origin(meta)[0]!=link['mode'] or not r.accepts_directory(cwd) or
        (Path(cwd)!=r.ROOT if job['local_only'] else not share.permitted(Path(cwd),rules))):return
    return path

def active(r,data,job):
    return (data['mode']!='off' and not r.extension('prompt_policy').disabled(r) and data.get('root_id')==identity(r) and
            job['enabled']==data['enabled'] and job['local_only']==data.get('local_only',False) and
            r.scope.active(r) and r.extension('adapters').enabled('codex',r.CFG))

def run(r,token):
    if not re.fullmatch('[0-9a-f]{32}',token):return
    try:
        with worker_lock(r),contextlib.ExitStack() as pool:
            job=read(r)['job']
            if not job or job['token']!=token:return
            if job['automatic']:
                try:pool.enter_context(model_slot(r))
                except TimeoutError:
                    with edit(r) as data:
                        if (data['job'] or {}).get('token')==token:data['job']=None
                    return
            process(r,token)
    except TimeoutError:return

def process(r,token):
    def update(phase,**extra):
        if 'percent' in extra and extra['percent']%5:return
        with edit(r) as data:
            if (data['job'] or {}).get('token')!=token:raise ValueError('Stale job')
            if (data['job']['automatic'] and data['job']['phase'] not in ('cleaning','validating')
                    and not active(r,data,data['job'])):
                raise ValueError('Schedule disabled')
            data['job'].update(phase=phase,**extra)
    with edit(r) as data:
        job=data['job']
        if not job or job['token']!=token or job['phase']!='starting':return
        if any((r.BASE/k).exists() for k in ('maintenance','uninstalled')):
            finish(data,'skipped')
            return
        if job['automatic']:
            key=job['key']
            if not active(r,data,job) or data['pending'].get(key,{}).get('round')!=job['round']:
                finish(data,'skipped')
                return
            request=data['pending'][key]
        job['phase']='locating'
    state='failed'
    folder=None
    deferred=None
    try:
        share=r.extension('share')
        turn=job['round']
        link=r.relationship(turn)
        share.require_closed(r,link)
        source=auto_source(r,link,share,job) if job['automatic'] else share.locate(r,link)
        if not source:
            state='skipped'
            return
        info=r.host.regular_file(source)
        stamp=[info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns]
        if job['automatic'] and request.get('source_stat',stamp)!=stamp:
            state='changed'
            return
        if job['automatic'] and now()-info.st_mtime<QUIET:
            # Stop can precede the final flush. Postpone this exact turn without
            # consuming the one retry reserved for a genuine worker interruption.
            deferred=min(now(),math.ceil(info.st_mtime))
            return
        shared=r.extension('trace_sources').shared(link['agent'],source)
        update('checking',**({} if shared else dict(size=info.st_size,source_stat=stamp)))
        if shutil.disk_usage(r.HOME).free<max(512*1024**2,(0 if shared else info.st_size)+128*1024**2):
            state='space'
            return
        r.extension('storage').guard(r)
        summary={}
        folder=share.prepare(r,r.HOME/'share',source,turn,summary=summary,progress=update,
                             local_only=job.get('local_only',False))
        state='blocked' if summary['blocked'] else 'local' if job.get('local_only') else 'ready'
    except ValueError as exc:
        state={'检测到附件或编码数据':'media','检测到图片目录':'media','Unexpected media field':'media',
               '原始会话格式不支持、记录未结束或跨越了已确认的范围。':'format',
               '无法核对原始会话、所属项目或客户端权限。':'format','原始会话超过本机转换限制。':'size',
               '跨客户端清洗需要已核验的 CommonTraces 和本机模型。':'version','请检查 CommonTraces 版本。':'version',
               '读取 DeepSeek 压缩记录需要 zstd 或支持 Zstandard 的 Node.js。':'decoder',
               '未通过清洗检查':'unsafe','清洗未通过':'unsafe','复核文件过大':'size','文本过大，无法整份复核':'size','替换后文本过大':'size',
               '原始会话有更新，请待会话结束后重新清洗':'changed','Schedule disabled':'skipped'}.get(str(exc),'failed')
    except Exception:
        # Never persist command strings, paths, rollout data or third-party stderr.
        state='failed'
    finally:
        with edit(r) as data:
            if (data['job'] or {}).get('token')==token:
                if deferred is None:
                    finish(data,state,folder.name if folder else None)
                else:
                    waiting=data['pending'].get(key)
                    if waiting and waiting['round']==turn:waiting['time']=deferred
                    data['job']=None
