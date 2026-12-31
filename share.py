"""Optional CommonTraces adapter. Only this explicit command can request a draft."""
import argparse,contextlib,fnmatch,hashlib,io,json,os,re,subprocess,sys,tempfile
from pathlib import Path

def require(ok,msg):
    if not ok:raise ValueError(msg)

SITE='https://commontraces.org'
WHEEL='https://files.pythonhosted.org/packages/83/86/24baa8da8e241627cf612fa4182d852348d737846094f16689a47ec04ab9/commontraces-0.4.9-py3-none-any.whl'
SHA='a74959184b9e4175402de7b3dddba4ec9d8fe3bcafa5a5a13428f24df326e427'
TOOLS=Path.home()/'.local/share/trail-history-tools'
LOCAL=TOOLS/'commontraces/commontraces.py'

def install(fetch):
    import zipfile
    TOOLS.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TOOLS) as tmp,zipfile.ZipFile(fetch(WHEEL,SHA)) as wheel:
        dest=Path(tmp)/'ct'
        dest.mkdir()
        (dest/'commontraces.py').write_bytes(wheel.read('commontraces.py'))
        (dest/'LICENSE').write_bytes(wheel.read('commontraces-0.4.9.dist-info/licenses/LICENSE'))
        dest.rename(LOCAL.parent)

def executable():
    if LOCAL.is_file():return [sys.executable,'-IB','-X','utf8',str(LOCAL)]
    name='commontraces.exe' if os.name=='nt' else 'commontraces'
    for d in [Path.home()/'.local/bin',*map(Path,os.get_exec_path())]:
        if d.is_absolute() and (d/name).is_file() and os.access(d/name,os.X_OK):return [str(d/name)]
    return []

# SHA-256 of commontraces.py in the verified PyPI wheels. Run only these
# modules in the model environment, avoiding the plaintext spans-*/in.txt
# handoff if the machine loses power while the model is reading.
MODEL_MODULES={
    'b280f499785027ae35293a5f690c0420a00fbdcaff5e4f52af0cbf2ebcc4d49f',  # 0.4.9
    '56877dfd982be31190bfe3ce1719e1db39079628312aa4138615508b439e8195',  # 0.4.13
}
MODEL_CACHE=Path((os.getenv('LOCALAPPDATA') or Path.home()) if os.name=='nt' else
                 (os.getenv('XDG_CACHE_HOME') or Path.home()/'.cache'))/'commontraces'

def model_command(cmd):
    python=MODEL_CACHE/'model-env'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not python.is_file() or not os.access(python,os.X_OK):return cmd
    try:
        if cmd[-1]==str(LOCAL):
            source=LOCAL
        elif len(cmd)==1 and Path(cmd[0]).is_absolute():
            # Only this launcher's own virtual environment, never project paths.
            exe=Path(cmd[0]).resolve(strict=True)
            if exe.name not in ('commontraces','commontraces.exe') or exe.parent.name not in ('bin','Scripts'):return cmd
            root=exe.parent.parent
            if not (root/'pyvenv.cfg').is_file():return cmd
            files=list(root.glob('Lib/site-packages/commontraces.py' if os.name=='nt' else
                                 'lib/python*/site-packages/commontraces.py'))
            if len(files)!=1:return cmd
            source=files[0]
        else:return cmd
        if source.stat().st_size<=1024**2 and digest(source) in MODEL_MODULES:
            return [str(python),'-IB','-X','utf8',str(source)]
    except (OSError,ValueError):pass
    return cmd

def model_process(command,env,progress,input_data=None):
    """Consume only CommonTraces' numeric model signals. Never log stderr or the command."""
    import threading
    with subprocess.Popen(command,stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,cwd=Path.home(),stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE,env=dict(env,COMMONTRACES_PROGRESS='lines')) as proc:
        def report():
            last=-1
            for line in proc.stderr:
                signal=re.fullmatch(rb'@progress ([0-9]{1,16}) ([0-9]{1,16})',line.strip())
                if not signal:continue
                done,total=map(int,signal.groups())
                if not 0<=done<=total or not total:continue
                percent=done*100//total
                if percent<=last:continue
                last=percent
                # A failed UI refresh must not interrupt the model or its cleanup.
                try:progress(percent)
                except Exception:pass
        reader=threading.Thread(target=report)
        reader.start()
        if input_data is not None:
            with proc.stdin:proc.stdin.write(input_data)
        out=proc.stdout.read()
        reader.join()
        return subprocess.CompletedProcess([],proc.wait(),out)

def cli(action,*args,progress=None,input_data=None):
    cmd=executable()
    require(cmd,'请先在管理界面安装 CommonTraces')
    env=dict(os.environ,COMMONTRACES_NO_UPDATE='1',PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
    if args!=('install',):env['HF_HUB_OFFLINE']='1'
    if action=='prep' and '--model' in args:
        cmd=model_command(cmd)
        env.setdefault('HF_HUB_DISABLE_TELEMETRY','1')
        env.setdefault('TOKENIZERS_PARALLELISM','false')
    if input_data is not None:
        require(action=='prep' and len(cmd)==5 and cmd[1:4]==['-IB','-X','utf8'] and
                Path(cmd[-1]).name=='commontraces.py' and cmd[0]==str(MODEL_CACHE/'model-env'/(
                    'Scripts/python.exe' if os.name=='nt' else 'bin/python')),
                '跨客户端清洗需要已核验的 CommonTraces 和本机模型。')
        sha=digest(Path(cmd[-1]))
        require(sha in MODEL_MODULES,'请检查 CommonTraces 版本。')
        cmd=[*cmd[:-1],str(Path(__file__).with_name('trace_input.py')),cmd[-1],sha]
    if progress:env.setdefault('COMMONTRACES_THREADS','4')
    scanner=TOOLS/('scanner/gitleaks.exe' if os.name=='nt' else 'scanner/gitleaks')
    if scanner.is_file():env['COMMONTRACES_GITLEAKS']=str(scanner)
    raw=action=='include' or args==('install',)
    # Local redaction can take much longer than a network request. Killing just
    # the CLI strands its model subprocess and prevents its scratch-file cleanup.
    timeout=None if action in ('prep','check') else 900 if raw else 90
    command=[*cmd,'--site',SITE,action,*args,*([] if raw else ['--json'])]
    try:
        if action=='prep' and progress:
            proc=model_process(command,env,progress,input_data)
        else:
            proc=subprocess.run(command,stdin=subprocess.DEVNULL if input_data is None else None,input=input_data,cwd=Path.home(),
                                capture_output=True,timeout=timeout,env=env)
    except (subprocess.TimeoutExpired,OSError):
        raise ValueError('上传结果不明，请先核对网站，勿重复上传' if action=='upload' else
                         '本机工具未响应或无法启动，未发送会话。请检查工具状态。') from None
    if action=='whoami' and proc.returncode==1 and proc.stdout:
        state=json.loads(proc.stdout)
        if state.get('logged_in') is False:return state
    if input_data is not None and proc.returncode==3:
        raise ValueError('原始会话格式不支持、记录未结束或跨越了已确认的范围。')
    failure='上传结果不明，请先核对网站，勿重复上传' if action=='upload' else '失败，未发送会话，请检查连接与本地工具'
    require(proc.returncode==0,'CommonTraces '+action+' '+failure)
    if not raw:return json.loads(proc.stdout)

def matches(folder,rule):
    def norm(path):
        return os.path.normcase(os.path.normpath(os.path.expanduser(str(path)))).replace(chr(92),'/')
    pat=norm(rule).rstrip('/')
    value=norm(folder)
    return bool(rule) and (fnmatch.fnmatchcase(value,pat) or fnmatch.fnmatchcase(value,pat+'/*'))

def permitted(folder,cfg):
    if not isinstance(cfg,dict):return False
    include,exclude=cfg.get('include'),cfg.get('exclude',[])
    # Iterating a string as a list of rules would allow every absolute
    # path when the first "rule" is the root separator.
    for rules in (include,exclude):
        if not isinstance(rules,list) or not all(isinstance(x,str) and x.strip() for x in rules):return False
    return any(matches(folder,x) for x in include) and not any(matches(folder,x) for x in exclude)

def rows(r):
    root,sessions=r.ROOT,r.SESSIONS
    cfg=cli('folders')
    require(permitted(root,cfg),'请先检查 CommonTraces 目录允许及排除列表')
    for row in cli('list','--folder',str(root),'--agent','codex','--all','--no-read'):
        if row.get('harness')!='codex' or not row.get('folder'):continue
        folder=Path(row['folder']).expanduser()
        path=Path(row['path'])
        if (r.accepts_directory(folder) and permitted(folder,cfg) and path.is_file()
                and path.resolve()==path and path.is_relative_to(sessions)):yield row

def current_round(r,sid,agent='codex',*,sharing=False):
    marker=r.HOME/'current'/r.fingerprint(agent+'|'+sid)
    if not os.path.lexists(marker):return None
    with r.host.open_source(marker) as f:
        value=json.loads(f.read(4097))
        task=value.get('round') if isinstance(value,dict) else None
    require(isinstance(task,str) and re.fullmatch('[a-f0-9]{10}',task),'当前轮次无效')
    if sharing:require(not value.get('share_blocked'),'会话已排除提示词记录或分享')
    return task

def require_project(r):
    """Check the current registration, even if a review window outlived it."""
    message='项目已归档或目录已改变，请重新核对项目。'
    try:_,_,cfg=r.extension('client_access').project_settings(r)
    except (OSError,ValueError,RecursionError):raise ValueError(message) from None
    require(r.extension('client_access').same_scope(r,cfg)
            and not r.CFG.get('archived') and not (r.BASE/'uninstalled').exists() and
            r.ROOT.resolve()==r.ROOT and r.ROOT.is_dir() and not r.host.linked(r.ROOT),message)
    if cfg.get('identity'):
        st=r.ROOT.stat()
        require([st.st_dev,st.st_ino]==cfg['identity'],message)
    return cfg

def require_closed(r,link,*,reviewed_index=None):
    require(not r.CFG.get('demo'),'演示项目不支持清洗或发送会话')
    cfg=require_project(r)
    sources=r.extension('trace_sources')
    sid=link.get('session')
    agent=link.get('agent')
    require(sources.available(r,link,cfg) and r.extension('adapters').enabled(agent,r.CFG) and isinstance(sid,str) and sid,
            '请选择有原始记录且已授权的会话。')
    current=current_round(r,sid,agent,sharing=True)
    if current:
        latest=r.relationship(current)
    elif reviewed_index is not None:
        # The worker already resolved this legacy cursorless archive. Any new
        # link or atomic replacement invalidates that decision. Never enumerate
        # the archive again in the UI callback.
        require(r.stamp((r.HOME/'links').stat())==reviewed_index,'会话已变化，请重新核对。')
        latest=r.relationship(link['round'])
    else: # Older archives have no current cursor.
        latest=next((row for row in closed_sessions(r) if row['session']==sid and row['agent']==agent),{})
    require(not (link.get('share_blocked') or latest.get('share_blocked') or
            r.extension('prompt_policy').disabled(r)),'会话已排除提示词记录或分享')
    require(latest.get('round')==link.get('round') and latest.get('agent')==agent
            and latest.get('original')==link.get('original') and latest.get('rollout')==link.get('rollout')
            and latest.get('session')==sid and latest.get('closed') is True and not latest.get('retrospective'),
            '请选择已结束会话的最新轮次，可用 privacy --plan 查看')

def closed_sessions(r,skipped=None):
    if r.CFG.get('demo'):return []
    sources=r.extension('trace_sources')
    clients=r.extension('adapters').names()
    readers=None
    cache={}
    latest={}
    invalid=set()
    background=set()
    withheld=set()
    disabled=r.extension('prompt_policy').disabled(r)
    for path in (r.HOME/'links').glob('*.json'):
        row=r.relationship(path.stem,cache=cache)
        agent=row.get('agent')
        if agent not in clients or row.get('retrospective'):continue
        sid=row.get('session')
        stamp=row.get('time')
        if not isinstance(sid,str) or not sid or type(stamp)!=int or not 0<stamp<32503680000:continue
        key=agent,sid
        if row.get('share_blocked'):withheld.add(key)
        if agent=='opencode' and row.get('background_task'):background.add(key)
        previous=latest.get(key,{})
        if previous.get('time')==stamp:
            # Timestamp resolution is one second. Prefer the actual cursor to directory order.
            try:current=current_round(r,sid,agent)
            except (OSError,ValueError,RecursionError):
                invalid.add(key)
                continue
            if current:
                if current==row['round']:latest[key]=row
                continue
            invalid.add(key)
        if (stamp,not row.get('closed'))>(previous.get('time',0),not previous.get('closed')):
            latest[key]=row
    # Open turns can never be sent. Only the optional diagnostics need
    # to distinguish a background suggestion from a conversation in progress.
    suggestions=r.extension('report').suggestion_turns(r,cache,complete=True) if skipped is not None else set()
    result=[]
    for key,row in latest.items():
        if row['round'] in suggestions:continue
        agent=key[0]
        if agent in ('kimi','zcode') and readers is None:
            try:readers=r.extension('client_access').readers(r)
            except (OSError,ValueError,RecursionError):readers={}
        reason=sources.reason(r,row,readers=readers)
        if key in background and not reason:reason='background'
        if key in invalid:reason='ambiguous'
        elif not row.get('closed') and reason!='index_only':reason='open'
        if key in withheld or disabled:reason='withheld'
        if not reason:result.append(row)
        elif skipped is not None:
            counts=skipped.setdefault(agent,{})
            counts[reason]=counts.get(reason,0)+1
    return sorted(result,key=lambda x:(-x['time'],x['round']))

def locate(r,link):
    require(not link.get('retrospective'),'补录仅作项目证据，不支持清洗整个原会话')
    require(not link.get('share_blocked') and not r.extension('prompt_policy').disabled(r),'会话已排除提示词记录或分享')
    if link.get('agent')!='codex':
        require_closed(r,link)
        rules=cli('folders')
        require(permitted(r.ROOT,rules),'项目目录不允许分享')
        return r.extension('trace_sources').resolve(r,link,lambda p:r.accepts_directory(p) and permitted(p,rules))
    if link.get('rollout'):
        rules=cli('folders')
        require(permitted(r.ROOT,rules),'项目目录不允许分享')
        hit=r.extension('originals').verify(r,link,True,scope=lambda p:permitted(p,rules))
        require(hit.get('status')=='matched' and hit.get('path'),'原始会话或工作目录无法核对')
        return Path(hit['path'])
    # Compatibility only for old Codex links without an exact original.
    hits=[Path(row['path']) for row in rows(r) if row['path'].endswith('-'+link['session']+'.jsonl')]
    require(len(hits)==1,'原始会话缺失或不唯一')
    return hits[0]

def digest(path):
    require(path.is_file() and path==path.resolve() and path.stat().st_nlink==1,'文件缺失或链接异常')
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def original_digest(r,link,source):
    if not link or link['agent']=='codex':return digest(source)
    sources=r.extension('trace_sources')
    rules=cli('folders')
    require(permitted(r.ROOT,rules),'项目目录不允许分享')
    with r.extension('client_access').permission(r,link['agent']) as grant:
        require(grant,'请重新核对来源。')
        info=sources.checked_info(r,link,source,lambda p:r.accepts_directory(p) and permitted(p,rules))
        if sources.shared(link['agent'],source):
            return r.extension('session_store').snapshot(r,link,source,info,sources.LIMIT,digest_only=True)[0]
        with r.host.open_source(source,expected=info) as f:
            h=hashlib.sha256()
            for chunk in iter(lambda:f.read(1048576),b''):
                require(f.tell()<=info.st_size,'原始会话有更新，请待会话结束后重新清洗')
                h.update(chunk)
            require(f.tell()==info.st_size and os.fstat(f.fileno()).st_mtime_ns==info.st_mtime_ns,
                    '原始会话有更新，请待会话结束后重新清洗')
            return h.hexdigest()

def check(path,r,*,local_only=False):
    result=cli('check',str(path))
    require(result['path']==str(path) and result.get('folder') and r.accepts_directory(result['folder']) and
            (Path(result['folder'])==r.ROOT if local_only else result.get('allowed') is True),
            '原会话目录无法核对')
    check_tools()
    return Path(result['folder'])

def check_tools():
    for tool in ('model','gitleaks'):
        status=cli(tool)
        require(status.get('installed') and not status.get('off') and not status.get('error'),tool+' 不可用')

def review_files(folder,source):
    require(not os.path.lexists(folder/'trace.images'),'检测到图片目录')
    return [source,folder/'trace.cleaned.jsonl',folder/'trace.review.json']

def review_text(audit,original,unsure,initial,terms,offset,structure=None):
    # The preview and committed copy must run exactly the same transformation.
    checker=audit.r.extension('trace_review')
    limit=10*1024**2
    changed=[]
    revised=bytearray()
    for n,line in enumerate(io.BytesIO(original),1):
        obj=json.loads(line.decode('utf-8'),object_pairs_hook=checker.unique)
        require(isinstance(obj,dict) and not checker.contains_media(obj),'检测到附件或编码数据')
        before=audit.counts['masked']
        audit.accept(obj,n)
        if structure and not audit.findings:checker.update_shape(structure,obj)
        if audit.counts['masked']!=before:
            changed.append(n)
            line=(json.dumps(obj,ensure_ascii=False)+'\n').encode()
        if audit.mask:
            require(len(revised)+len(line)<=limit,'替换后文本过大')
            revised.extend(line)
    result=audit.summary(unsure)
    require(result['responded'] or (initial and result['blocked']),'缺少用户请求之后的模型文字回复，请选择有实际问答的原始会话。')
    require(initial or not result['blocked'],'清洗副本仍有敏感内容，请重新清洗并逐行核对。')
    if terms:require(result['masked'] and audit.counts['LOCAL']-offset==len(terms),'所选内容没有全部匹配，请核对后重试')
    if structure:result['structure']=structure.hexdigest()
    return result,revised,changed

def attempted(folder):
    return any(os.path.lexists(folder/name) for name in ('draft.attempt','draft.sent'))

def screened(data):
    """Require affirmative evidence in both CLI output and the review sidecar."""
    return (isinstance(data,dict) and data.get('secret_lines')==[] and
            all(isinstance(data.get(k),dict) and data[k].get('ran') is True for k in ('model','gitleaks'))
            and not data['gitleaks'].get('left'))

def preview_mask(r,folder,body,terms,*,shown):
    # User-selected values only. No log access, model, CLI, disk rewrite or scratch copy.
    require(terms and shown and folder.parent==r.HOME/'share' and folder.resolve()==folder and
            not attempted(folder),'该副本无法修改，请重新打开。')
    state=receipt(r,folder,shown)
    require(state.get('generation')==generation(r),'请重新核对原件')
    raw=body.encode()
    require(len(raw)<=10*1024**2 and hashlib.sha256(raw).hexdigest()==shown[0],'复核文件已改变')
    offset=state.get('local_masks',0)
    audit=r.extension('trace_review').Review(r,True,terms)
    audit.counts['LOCAL']=offset
    result,revised,changed=review_text(audit,raw,[],False,terms,offset)
    return dict(body=revised.decode(),digest=hashlib.sha256(revised).hexdigest(),lines=changed,count=result['masked'])

def validate(r,folder,source,*,link=None,mask=False,summary=None,index=None,terms=(),expected=None,offset=0,external=None,
             preview_hash=None,before_commit=None,view_structure=None):
    """Ordinary inspection uses the receipt. Explicit external edits rehash the selected source."""
    _,clean,review=review_files(folder,source)
    checker=r.extension('trace_review')
    if view_structure is not None:
        require(expected and not (mask or terms or external or preview_hash),'复核文件已改变')
        audit=checker.VerifiedView(r,index)
    else:audit=checker.Review(r,mask or bool(terms),terms,index)
    audit.counts['LOCAL']=offset
    with r.host.open_source(review) as f:raw=f.read(16*1024**2+1)
    require(len(raw)<=16*1024**2,'复核文件过大')
    data=json.loads(raw,object_pairs_hook=checker.unique)
    require(screened(data) and data.get('session')==str(source) and data.get('cleaned')==str(clean)
        and 'pictures' in data and not data['pictures'] and isinstance(data.get('unsure'),list),'未通过清洗检查')
    # Bound memory to one no-image copy. No staging directory or second disk write
    # when cleaning did not actually change it.
    hashes=[expected[0] if expected is not None else original_digest(r,link,source),None,hashlib.sha256(raw).hexdigest()]
    structure=hashlib.sha256() if mask or external or view_structure is not None else None
    if external:
        require(hashes[::2]==external['hashes'][::2],'原始会话或复核报告已变化，请重新清洗')
    limit=10*1024**2
    with r.host.open_source(clean) as stream:
        original=stream.read(limit+1)
    require(len(original)<=limit,'文本过大，无法整份复核')
    hashes[1]=hashlib.sha256(original).hexdigest()
    if external and hashes[1]!=external['hashes'][1]:
        require(external.get('refusal_policy')==r.extension('prompt_policy').REFUSAL_VERSION,
                '旧副本未经当前拒绝规则核对，请重新清洗后再做外部遮盖。')
    if expected:
        require(hashes==expected,'复核文件已改变。若仅补充了遮盖，请选择「复核外部脱敏」或 --recheck。')
    result,revised,_=review_text(audit,original,data['unsure'],mask,terms,offset,structure)
    if view_structure is not None:
        require(result.pop('structure')==view_structure,'复核文件已改变')
    if preview_hash is not None:
        require(terms and hashlib.sha256(revised).hexdigest()==preview_hash,'预览已变化，请重新核对。')
    if external:
        require(result['structure']==external.get('structure'),'会话结构已变化或旧副本缺少结构校验，请重新清洗')
    rewrite=audit.mask and result['masked']
    if rewrite or (external and hashes[1]!=external['hashes'][1]):
        with tempfile.TemporaryDirectory(dir=folder) as work:
            tmp=Path(work)/clean.name
            tmp.write_bytes(revised if rewrite else original)
            r.scan(tmp.parent)
            output=hashlib.sha256(revised).hexdigest() if rewrite else hashes[1]
            require(digest(tmp)==output and digest(review)==hashes[2] and digest(clean)==hashes[1],
                    '复核期间文件已改变，请重试')
            if before_commit:before_commit()
            if rewrite:
                os.replace(tmp,clean)
                hashes[1]=output
    if summary is not None:summary.update(result)
    return hashes,len(data['unsure'])

def generation(r):
    path=r.HOME/'trimmed.json'
    require(not r.host.linked(path) and not (r.HOME/'reset.json').exists(),'请等待本地清理完成')
    if not path.exists():return 0
    value=r.read(path,{}).get('generation')
    require(type(value)==int and value>0,'无法核对留档状态')
    return value

def check_link(r,link,stamp):
    require(stamp==generation(r),'本地留档已清理，请重新清洗复核整个原始会话')
    require_closed(r,link)

def prepare(r,base,source,task,*,summary=None,index=None,progress=None,local_only=False):
    require(re.fullmatch('[0-9a-f]{10}',task) and base==r.HOME/'share'
            and source.resolve()==source and not source.name.endswith('.cleaned.jsonl'),'无效的清洗来源或目标')
    stamp=generation(r)
    link=r.relationship(task)
    require_closed(r,link)
    sources=r.extension('trace_sources')
    agent=link['agent']
    relative=sources.reference(r,link,source)
    options={'progress':lambda percent:progress('cleaning',percent=percent)} if progress else {}
    if local_only:
        require(agent=='codex' and progress and link.get('rollout') and link.get('edge')=='root'
                and link.get('confidence')=='independent','本机清洗范围未确认')
    else:
        rules=cli('folders')
        require(permitted(r.ROOT,rules),'项目目录不允许分享')
    if agent=='codex':
        scoped=check(source,r,local_only=local_only)
        if not local_only:require(permitted(scoped,rules),'会话目录不允许分享')
        before=digest(source)
    else:
        check_tools()
        scoped,before,options['input_data']=sources.read(r,link,source,lambda p:r.accepts_directory(p) and permitted(p,rules))
    base.mkdir(mode=0o700,exist_ok=True)
    require(base.resolve()==base,'无效输出路径')
    folder=Path(tempfile.mkdtemp(dir=base,prefix=task+'-'))
    clean=folder/'trace.cleaned.jsonl'
    if progress:progress('cleaning',folder=folder.name)
    result=cli('prep',str(source),'--model','--no-images','-o',str(clean),**options)
    options.clear()
    if progress:progress('validating')
    require(screened(result) and result.get('source')==str(source) and result.get('path')==str(clean)
        and result.get('harness')==sources.HARNESSES[agent] and type(result.get('images')) is int and result['images']==0
        and (agent=='codex' or result.get('folder')==str(scoped))
        and 'image_dir' in result and not result['image_dir'] and not result.get('not_a_session'),'清洗未通过')
    if summary is None:summary={}
    check_link(r,link,stamp)
    hashes,unsure=validate(r,folder,source,link=link,mask=True,summary=summary,index=index)
    require(before==hashes[0],'原始会话有更新，请待会话结束后重新清洗')
    check_link(r,link,stamp)
    # Keep old check lists usable only on never-trimmed archives.
    if summary['blocked'] or local_only:
        # Viewer receipts contain only the hashes of the two local documents.
        # They cannot stand in for a source-bound, sendable receipt.
        summary.pop('structure',None)
        if local_only:summary['local_only']=True
        r.write(folder/('local.json' if local_only else 'blocked.json'),
                dict(agent=agent,hashes=hashes[1:],generation=stamp,summary=summary,scope=scoped.relative_to(r.ROOT).as_posix()))
        if sys.stdout is not None and not progress:print('仍有敏感内容，无法发送。请检查行号',summary['blocked'][:20],folder)
        return folder
    r.write(folder/'checks.json',dict(agent=agent,hashes=hashes,structure=summary.pop('structure'),generation=stamp,
                              refusal_policy=r.extension('prompt_policy').REFUSAL_VERSION,
                              source=relative,
                              scope=scoped.relative_to(r.ROOT).as_posix()))
    if sys.stdout is not None and not progress:print('仅本机，整个会话。需逐行复核 trace.cleaned.jsonl 和 trace.review.json，疑点',unsure,folder)
    return folder

def coverage(r,events,items):
    """Only project evidence. Suppress command text, filenames and original session IDs."""
    by_session={}
    known=r.extension('adapters').names()
    edges={}
    for n,e in enumerate(events,1):
        if e.get('retrospective') or e.get('source') not in known:continue
        if e.get('session'):by_session.setdefault((e['source'],e['session']),[]).append((n,e))
        parent=e.get('parent_round')
        if (e.get('edge') in ('call','native') and e.get('parent_agent') in known
                and all(isinstance(v,str) and re.fullmatch('[0-9a-f]{10}',v) for v in (parent,e.get('round')))):
            owner=(e['parent_agent'],parent)
            child=(e['source'],e['round'])
            edges.setdefault(child,set()).add((*owner,'parent'))
            edges.setdefault(owner,set()).add((*child,'child'))
    records=[]
    for link in items:
        agent=link.get('agent','codex')
        steps=by_session.get((agent,r.fingerprint(link['session'])),[])
        if not steps:continue
        selected=[n for n,e in steps if e['round']==link['round']]
        changes=[n for n,e in steps if e['files']]
        checks=[]
        contexts={}
        for n,e in steps:
            if e['action']=='prompt' or e['files']:
                if e['files'] or e['round'] not in contexts:contexts[e['round']]=n
            if e['action']!='test':continue
            test=r.extension('versions').test_event(e,n)
            checks.append({k:test[k] for k in ('step','exit_code','result','evidence')})
        last=checks[-1] if checks else None
        later=[n for n in changes if last and n>last['step']]
        related={edge for _,e in steps for edge in edges.get((agent,e['round']),())}
        records.append(dict(round=link['round'],agent=agent,selected_round_steps=selected,
                            related=[dict(agent=k,round=t,relation=role) for k,t,role in sorted(related)],
                            other_round_steps=[n for n,e in steps if e['round']!=link['round']],
                            prompt_steps=[n for n,e in steps if e['action']=='prompt'],context_steps=sorted(contexts.values()),
                            changes=len(changes),edit_steps=changes,checks=len(checks),check_steps=checks,
                            changed_after_check=bool(later),edits_after_check=later))
    return records

def plan(r,events,items=None,skipped=None):
    """Compare selected rounds with whole sessions, never inspect a raw trace."""
    rules=cli('folders')
    if skipped is None:skipped={}
    if items is None:items=closed_sessions(r,skipped)
    return dict(format='trailhistory.share-plan/1',permitted=permitted(r.ROOT,rules),
                excluded=any(matches(r.ROOT,x) for x in rules.get('exclude',[])),
                basis='archive_only',scope='whole_session',session_reviewed=False,
                candidates=[dict(agent=x['agent'],round=x['round']) for x in items],skipped=skipped,
                sessions=coverage(r,events,items))

def local_review(r,name):
    require(isinstance(name,str) and re.fullmatch('[a-f0-9]{10}-[A-Za-z0-9_-]{6,40}',name),
            '请选择本项目的复核目录')
    link=r.relationship(name[:10])
    folder=r.HOME/'share'/name
    require(link and r.extension('trace_sources').available(r,link) and link.get('closed')
            and folder.is_dir() and folder.resolve()==folder,'无法核对项目与轮次')
    return link,folder

def receipt(r,folder,shown=None):
    require(not any(os.path.lexists(folder/name) for name in ('blocked.json','local.json')),
            '只允许在本机查看这份副本。')
    with r.host.open_source(folder/'checks.json') as f:
        raw=f.read(4097)
    require(len(raw)<=4096,'请重新清洗')
    item=json.loads(raw,object_pairs_hook=r.extension('trace_review').unique)
    if isinstance(item,list):item=dict(hashes=item,generation=0)
    require(isinstance(item,dict) and isinstance(item.get('hashes'),list) and len(item['hashes'])==3 and
            all(isinstance(v,str) and re.fullmatch('[0-9a-f]{64}',v) for v in item['hashes']),'请重新清洗')
    if shown is not None:
        require(tuple(item['hashes'][1:])==shown,'其他窗口已更改副本，请重新打开并逐行复核。')
    return item

def display_copy(r,folder,blocked,*,local_only=False):
    # Bind the two displayed documents to the reviewed bytes. No second disk scan.
    docs={}
    for name,mib in [('trace.cleaned.jsonl',10),('trace.review.json',16)]:
        with r.host.open_source(folder/name) as stream:raw=stream.read(mib*1024**2+1)
        require(len(raw)<=mib*1024**2,'复核文件过大')
        docs[name]=raw
    shown=tuple(hashlib.sha256(raw).hexdigest() for raw in docs.values())
    if not (blocked or local_only):receipt(r,folder,shown)
    else:
        state=viewer_receipt(r,folder,local_only)
        require(list(shown)==state.get('hashes'),'复核文件已改变')
    return {name:raw.decode('utf-8') for name,raw in docs.items()},shown

def viewer_receipt(r,folder,local_only):
    name='local.json' if local_only else 'blocked.json'
    with r.host.open_source(folder/name) as f:raw=f.read(1024*1024+1)
    require(len(raw)<=1024*1024 and not os.path.lexists(folder/'checks.json') and
            not os.path.lexists(folder/('blocked.json' if local_only else 'local.json')),'无效复核记录')
    state=json.loads(raw,object_pairs_hook=r.extension('trace_review').unique)
    summary=state.get('summary',{})
    hashes=state.get('hashes')
    require(state.get('generation')==generation(r) and isinstance(hashes,list) and len(hashes)==2 and
            all(isinstance(v,str) and re.fullmatch('[0-9a-f]{64}',v) for v in hashes) and
            isinstance(summary,dict) and summary.get('local_only',False) is local_only and
            (summary.get('blocked') or local_only) and
            all(isinstance(summary.get(k),list) and all(type(n)==int and n>0 for n in summary[k])
                for k in ('blocked','unsure','gap_lines')) and
            all(type(summary.get(k))==int and summary[k]>=0 for k in
                ('user','assistant','pairs','unmatched','aliases','unsure_count')) and
            all(type(summary.get(k))==bool for k in ('reply_after_request','reply_after_tools')),
            '无效复核记录')
    return state

def inspect_copy(r,link,folder,*,index=None,terms=(),shown=None,recheck=False,allow_blocked=False,preview_hash=None):
    """Default to read-only, with no raw access. Only an explicit recheck may rebind edited text."""
    actual,expected=local_review(r,folder.name)
    require(expected==folder and actual['session']==link['session'] and actual['round']==link['round']
            and actual['agent']==link['agent'],'轮次已改变')
    local_only=os.path.lexists(folder/'local.json')
    viewer=local_only or os.path.lexists(folder/'blocked.json')
    if viewer:
        require(allow_blocked and not (recheck or terms or shown),'只允许在本机查看这份副本。')
    state=viewer_receipt(r,folder,local_only) if viewer else receipt(r,folder,shown)
    require(state.get('agent','codex')==actual['agent'],'无法核对客户端')
    # A new turn invalidates sharing but not a local, read-only look at the
    # reviewed bytes. Re-check the project, generation and directory regardless.
    previous=False
    if allow_blocked and not (terms or shown or recheck):
        current=current_round(r,actual['session'],actual['agent'])
        if current and current!=actual['round']:
            cfg=require_project(r)
            latest=r.relationship(current)
            require(not r.CFG.get('demo') and r.extension('trace_sources').available(r,actual,cfg) and latest.get('agent')==actual['agent'] and
                    latest.get('session')==actual['session'] and state.get('generation')==generation(r),
                    '无法核对原会话与项目')
            previous=True
    if not previous:check_link(r,actual,state.get('generation'))
    scope=state.get('scope')
    require(isinstance(scope,str) and scope and not Path(scope).is_absolute() and '..' not in Path(scope).parts,
            '无法核对原目录')
    if local_only:
        require(scope=='.' and r.accepts_directory(r.ROOT),'无法核对原目录')
    else:
        rules=cli('folders')
        require(permitted(r.ROOT,rules) and permitted(r.ROOT/scope,rules) and r.accepts_directory(r.ROOT/scope),
                '请检查目录允许及排除列表')
    if viewer:
        return dict(state['summary'],superseded=previous,reviewed_sha256=state['hashes'][0],
                    report_sha256=state['hashes'][1])
    # Use a path *reference* recorded at prep time, never the path in trace.review.json.
    source=r.extension('trace_sources').location(r,actual,state.get('source'))
    summary={}
    if terms or recheck:
        require(not attempted(folder),'该副本已尝试发送，请先核对网站状态')
    if recheck:
        require(not terms and state.get('structure'),'旧副本缺少结构校验，请重新清洗后再做外部遮盖')
        if actual['agent']!='codex':require(locate(r,actual)==source,'原始会话已变化')
    def guard_edit():
        require(not attempted(folder) and receipt(r,folder)==state,'复核记录已改变，请重试')
        check_link(r,actual,state['generation'])
    hashes,_=validate(r,folder,source,link=actual,summary=summary,expected=None if recheck else state['hashes'],
                      terms=terms,index=index,offset=state.get('local_masks',0),external=state if recheck else None,
                      preview_hash=preview_hash,before_commit=guard_edit,
                      view_structure=state.get('structure') if allow_blocked and not (terms or shown or recheck) else None)
    summary.update(reviewed_sha256=hashes[1],report_sha256=hashes[2])
    if previous:
        require(state['generation']==generation(r),'请重新核对原件')
        return dict(summary,superseded=True)
    check_link(r,actual,state['generation'])
    if recheck:summary.pop('structure')
    if hashes!=state['hashes']:
        require(receipt(r,folder)==state,'复核记录已改变，请重试')
        if terms:state['local_masks']=state.get('local_masks',0)+len(terms)
        r.write(folder/'checks.json',dict(state,hashes=hashes))
    return summary

def authorize_batch(r,link,folder,reader,shown,packet,*,consent=False):
    """Verify this copy once off-thread. Return a single-use guard for the clipboard."""
    error='本次选择已失效，请重新核对。'
    require(consent is True and r.scope.active(r) and not attempted(folder),error)
    tool=r.extension('review_batch')
    lines=list(tool.index(packet))
    require(packet==tool.make(reader,lines,review=packet['review'])
            and hashlib.sha256(reader.body.encode()).hexdigest()==shown[0],error)
    # A viewer may have opened an older receipt using older text rules. Reuse
    # the normal read-only check once, only for an explicitly requested handoff.
    # The CLI is the authority on allowed directories. Watch only the metadata
    # of its settings between that check and copy, never read account details.
    base=(os.getenv('APPDATA') or Path.home()) if os.name=='nt' else (os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')
    config=Path(base)/'commontraces'/'config.json'
    cursor=r.HOME/'current'/r.fingerprint(link['agent']+'|'+link['session'])
    def marker(path):
        try:return r.stamp(path.lstat())
        except FileNotFoundError:return None
    def stamp():
        _,clean,report=review_files(folder,None)
        return (r.stamp(r.host.regular_file(clean)),r.stamp(r.host.regular_file(report)),
                marker(cursor),marker(r.HOME/'prompts.since'),marker(config))
    legacy=None
    before=stamp()
    if not os.path.lexists(cursor):legacy=r.stamp((r.HOME/'links').stat())
    summary=inspect_copy(r,link,folder,shown=shown)
    require((summary['reviewed_sha256'],summary['report_sha256'])==shown,error)
    def confirm():
        nonlocal before
        expected,before=before,None
        require(expected and r.scope.active(r) and not attempted(folder) and stamp()==expected,error)
        require(receipt(r,folder,shown).get('generation')==generation(r),error)
        require_closed(r,link,reviewed_index=legacy)
        return True
    return confirm

def recheck_local(r,link,folder,*,index=None):
    with r.host.locked(r.HOME/'push.lock',timeout=5):
        return inspect_copy(r,link,folder,index=index,recheck=True)

def redact_local(r,link,folder,terms,*,index=None,shown=None,preview_hash=None):
    require(bool(terms),'请先提供要替换的内容')
    with r.host.locked(r.HOME/'push.lock',timeout=5):
        return inspect_copy(r,link,folder,terms=terms,index=index,shown=shown,preview_hash=preview_hash)

def account():
    state=cli('whoami')
    name=state.get('name')
    require(state.get('logged_in') is True and state.get('site')==SITE and isinstance(name,str)
            and 0<len(name)<=120 and name.strip()==name and name.isprintable(),'请重新核对 CommonTraces 登录账号')
    return name

def draft(r,link,folder,meta,confirm=None,*,shown=None,model_notes=()):
    require(confirm is not None or sys.stdin.isatty(),'仅支持交互复核')
    prompt,dispatch=prepare_draft(r,link,folder,meta,shown=shown,model_notes=model_notes)
    if confirm is None:print(folder)
    url=dispatch((confirm or input)(prompt))
    if confirm is None:print('私有草稿',url)
    return url

def prepare_draft(r,link,folder,meta,*,shown=None,model_notes=(),tr=str):
    """Check on a worker, ask on the UI thread, recheck again before dispatch."""
    require(folder.parent==r.HOME/'share' and folder.resolve()==folder and folder.name.startswith(link['round']+'-'),'请指定同一轮清洗目录名称')
    require((folder/'checks.json').is_file(),'缺少有效复核记录，请重新检查隐私。')
    reviewed=receipt(r,folder,shown)
    def unsent():
        require(not attempted(folder) and folder.name not in r.extension('publication').read(r),
                '这份副本已尝试发送。请先在网站核对草稿，避免重复上传。')
    unsent()
    meta=dict(meta)
    link=dict(link)
    models=r.extension('draft_models')
    model_notes=tuple(model_notes)
    require(meta.get('notes','').strip(),'请填写交付和验证情况。')
    meta['notes']=models.compose(meta['notes'],model_notes)
    require(len(meta['notes'])<=models.LIMIT,'备注含型号说明最多 4000 个字符，请缩短后重试。')
    require(4<=len(meta['title'].strip()) and len(meta['title'])<=120,'标题请填写 4 到 120 个字符')
    require(meta.get('outcome') in ('worked','partly','failed','unsure'),'请检查结果')
    stamp=reviewed.get('generation')
    check_link(r,link,stamp)
    agent=link['agent']
    require(reviewed.get('agent','codex')==agent,'请重新核对来源。')
    def selected():
        path=locate(r,link)
        if agent!='codex':
            scope=reviewed.get('scope')
            require(r.extension('trace_sources').location(r,link,reviewed.get('source'))==path and
                    isinstance(scope,str) and scope and not Path(scope).is_absolute() and
                    r.accepts_directory(r.ROOT/scope) and permitted(r.ROOT/scope,cli('folders')),'请重新核对来源。')
        return path
    source=selected()
    if agent=='codex':check(source,r)
    else:check_tools()
    quality={}
    hashes,unsure=validate(r,folder,source,link=link,summary=quality)
    require(hashes[::2]==reviewed['hashes'][::2],'原始会话或复核报告已变化，请重新清洗')
    require(hashes==reviewed['hashes'],'副本已改变。若仅补充了遮盖，请先使用「复核外部脱敏」或 --recheck。')
    rules=r.extension('trace_review')
    require(all(v.strip() and not v.startswith('-') and not rules.unsafe(r,v) and v.isprintable() for v in meta.values()),
            '请检查标题、备注和结果')
    # Scan exactly the final fields without writing personal notes to disk.
    if model_notes:
        with r.host.locked(r.HOME/'capture.lock',timeout=5):models.verify(r,link,model_notes)
    r.scan(json.dumps(meta,ensure_ascii=False).encode())
    owner=account()
    code=os.urandom(6).hex()
    lines=['CommonTraces · '+owner,
           tr('仅提交本人有权分享的真实会话。请勿把合成记录当成真实会话。'),
           tr('草稿会离开本机。公开后 CC0 仅适用于你的权利，第三方内容仍受原许可约束。')]
    if stamp:lines.append(tr('本地已清理，原始会话仍可能包含已清理的步骤。'))
    if quality['gap_lines']:lines.append(tr('有未配对的工具记录或缺少后续回复，请在备注说明缺口。'))
    lines.extend([tr('来源')+'  '+r.extension('adapters').CLIENTS[agent].title+' · '+link['round'],
                  tr('清洗副本')+' SHA-256  '+hashes[1][:16]+'…',
                  tr('按本次任务填写结果。失败也有价值，请写明交付、验证证据和未测范围。'),
                  tr('待核对项')+' '+str(unsure),'',tr('任务标题')+'  '+meta['title'],
                  tr('任务结果')+'  '+meta['outcome'],
                  tr('最终备注')+'  '+str(len(meta['notes']))+'/4000',meta['notes'],'',
                  tr('已逐行核对会话、疑点和备注并移除隐私。仅发送无图私有草稿请输入')+' DRAFT '+code+' > '])
    prompt='\n'.join(lines)
    def dispatch(answer):
        nonlocal code
        expected=code
        code=None
        require(expected is not None and answer=='DRAFT '+expected,'已取消')
        with r.lock('push.lock'):
            unsent()
            require(account()==owner,'CommonTraces 账号已变化，发送已停止')
            _,clean,review=review_files(folder,source)
            require(selected()==source and [original_digest(r,link,source),digest(clean),digest(review)]==hashes,
                    '复核后内容或权限已变化')
            check_link(r,link,stamp)
            # A review can be withdrawn or become local-only without changing
            # either document while the confirmation dialog is open.
            require(receipt(r,folder,shown)==reviewed,'复核记录已改变，请重新核对。')
            # Claim exactly this reviewed copy before dispatch. A timeout can still
            # mean the server accepted it. Keep no account, URL or trace data here.
            with r.host.locked(r.HOME/'capture.lock',timeout=5) if model_notes else contextlib.nullcontext():
                if model_notes:models.verify(r,link,model_notes)
                with (folder/'draft.attempt').open('xb'):pass
            result=cli('upload',str(folder/'trace.cleaned.jsonl'),'--no-images','--yes',
                       '--title',meta['title'],'--notes',meta['notes'],'--outcome',meta['outcome'])
            item=result.get('id') if isinstance(result,dict) else None
            require(type(item) in (str,int) and re.fullmatch('[a-zA-Z0-9]{1,40}',str(item))
                and result.get('uploaded') is True and type(result.get('images')) is int and result['images']==0
                and result.get('anonymous') is False and result.get('published',False) is False and not result.get('url')
                and result.get('review_url') in (SITE+'/item/'+str(item),SITE+'/draft/'+str(item)),
                '草稿状态不明，请在网站核对，不要重复上传')
            try:
                r.extension('sent_reviews').delivered(r,folder,hashes)
                r.extension('publication').remember(r,folder,link,reviewed,str(item))
            except (ValueError,OSError):
                raise ValueError('草稿已发送，本地回执保存失败。请核对网站，不要重复发送。') from None
        return result['review_url']
    return prompt,dispatch

def main(r,argv):
    p=argparse.ArgumentParser(prog='share',allow_abbrev=False)
    p.add_argument('round')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--prep',action='store_true')
    mode.add_argument('--recheck',metavar='REVIEW_DIR_NAME',help='仅核对本轮外部脱敏副本，保留原件和复核报告，不发送')
    mode.add_argument('--draft',metavar='REVIEW_DIR_NAME')
    mode.add_argument('--link-public',metavar='ID_OR_URL',help='只核对指定公开条目与本项目复核文件，不上传')
    mode.add_argument('--check-public',action='store_true',help='用已有编号重新核对公开状态')
    mode.add_argument('--unlink-public',action='store_true',help='仅断开本机编号关联，保留防重送标记')
    p.add_argument('--review',metavar='REVIEW_DIR_NAME',help='存在多份清洗副本时指定目录短名')
    p.add_argument('--with-model-notes',action='store_true',help='仅与 --draft 使用。交互选择本会话的型号说明，核对后写入备注。')
    p.add_argument('--title')
    p.add_argument('--notes')
    p.add_argument('--outcome',choices=['worked','partly','failed','unsure'])
    a=p.parse_args(argv)
    if a.with_model_notes and a.draft is None:p.error('--with-model-notes 仅用于 --draft')
    require(re.fullmatch('[a-f0-9]{10}',a.round),'无效轮次')
    if a.link_public is not None or a.check_public or a.unlink_public:
        if a.title or a.notes or a.outcome:p.error('请单独核对公开编号')
        try:
            status,_=r.extension('publication').check(r,a.round,a.link_public,name=a.review,detach=a.unlink_public)
        except (OSError,ValueError,KeyError,TypeError,RuntimeError,subprocess.TimeoutExpired):
            p.error('核对失败。请检查编号、当前权限和复核副本，多份副本请用 --review 指定。未上传。')
        print(json.dumps(dict(status=status)))
        if status not in ('verified','detached'):raise SystemExit(1)
        return
    if a.review is not None:p.error('--review 只用于公开编号核对或断开')
    link=r.relationship(a.round)
    if not link:p.error('需要有效轮次')
    link.setdefault('round',a.round)
    try:
        if a.recheck is not None:
            _,folder=local_review(r,a.recheck)
            summary=recheck_local(r,link,folder)
            print('仅本机复核，未发送。请逐行核对修改后的副本。疑点',summary['unsure_count'],'SHA-256',summary['reviewed_sha256'])
            return
        print(r.collaboration(a.round))
        print('仅关联项目证据，作者未确认。清洗范围为整个原会话，可能含其他轮次，需检查跨项目内容。')
        if a.prep:require_closed(r,link)
        if a.draft is not None:
            if not all([a.title,a.notes,a.outcome]):p.error('需要标题、备注和结果')
            choices=()
            if a.with_model_notes:
                require(sys.stdin.isatty(),'仅支持交互复核')
                require_closed(r,link)
                choices=r.extension('draft_models').choose(r,link)
            return draft(r,link,r.HOME/'share'/a.draft,dict(title=a.title,notes=a.notes,outcome=a.outcome),
                         model_notes=choices)
        path=locate(r,link)
        if a.prep:
            with r.extension('redactions').worker_lock(r):
                require(not (r.BASE/'maintenance').exists(),'正在更新，请稍后再试。')
                r.extension('storage').guard(r)
                prepare(r,r.HOME/'share',path,a.round)
        else:print('已定位原会话，未清洗或上传。')
    except (ValueError,RuntimeError,KeyError,OSError,subprocess.TimeoutExpired,EOFError) as exc:
        failure='核对失败，若已发起上传请先核对网站状态' if a.draft is not None else '核对失败，未发送会话'
        p.error(str(exc) if type(exc)==ValueError else failure)
