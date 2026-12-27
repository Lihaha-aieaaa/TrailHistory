"""Optional CommonTraces adapter. Only this explicit command can request a draft."""
import argparse,fnmatch,hashlib,io,json,os,re,subprocess,sys,tempfile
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

def cli(action,*args):
    cmd=executable()
    require(cmd,'请先在管理界面安装 CommonTraces')
    env=dict(os.environ,COMMONTRACES_NO_UPDATE='1',PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
    if args!=('install',):env['HF_HUB_OFFLINE']='1'
    scanner=TOOLS/('scanner/gitleaks.exe' if os.name=='nt' else 'scanner/gitleaks')
    if scanner.is_file():env['COMMONTRACES_GITLEAKS']=str(scanner)
    raw=action=='include' or args==('install',)
    proc=subprocess.run([*cmd,'--site',SITE,action,*args,*([] if raw else ['--json'])],
        stdin=subprocess.DEVNULL,cwd=Path.home(),capture_output=True,timeout=900 if raw or action=='prep' else 90,env=env)
    if action=='whoami' and proc.returncode==1 and proc.stdout:
        state=json.loads(proc.stdout)
        if state.get('logged_in') is False:return state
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
    return any(matches(folder,x) for x in cfg.get('include',[])) and not any(matches(folder,x) for x in cfg.get('exclude',[]))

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

def current_round(r,sid):
    marker=r.HOME/'current'/r.fingerprint('codex|'+sid)
    if not os.path.lexists(marker):return None
    with r.host.open_source(marker) as f:
        task=json.loads(f.read(4097)).get('round')
    require(isinstance(task,str) and re.fullmatch('[a-f0-9]{10}',task),'当前轮次无效')
    return task

def require_project(r):
    """Check the current registration, even if a review window outlived it."""
    message='项目已归档或目录已改变，请重新核对项目。'
    cfg=r.CFG
    if r.HOME.parent==r.BASE/'projects':
        cfg=r.read(r.BASE/'projects.json',{}).get(r.HOME.name)
        require(cfg and cfg.get('root')==str(r.ROOT) and cfg.get('identity')==r.CFG.get('identity'),message)
    require(not cfg.get('archived') and not (r.BASE/'uninstalled').exists() and
            r.ROOT.resolve()==r.ROOT and r.ROOT.is_dir() and not r.host.linked(r.ROOT),message)
    if cfg.get('identity'):
        st=r.ROOT.stat()
        require([st.st_dev,st.st_ino]==cfg['identity'],message)

def require_closed(r,link):
    require_project(r)
    require(not r.CFG.get('demo'),'演示项目不支持清洗或发送会话')
    sid=link.get('session')
    require(link.get('agent')=='codex' and not link.get('retrospective') and isinstance(sid,str) and sid,
            '请选择已结束的 Codex 会话')
    current=current_round(r,sid)
    if current:
        latest=r.relationship(current)
    else: # Older archives have no current cursor.
        latest=next((row for row in closed_sessions(r) if row['session']==sid),{})
    require(latest.get('round')==link.get('round') and latest.get('agent')=='codex'
            and latest.get('session')==sid and latest.get('closed') is True and not latest.get('retrospective'),
            '请选择已结束会话的最新轮次，可用 privacy --plan 查看')

def closed_sessions(r):
    if r.CFG.get('demo'):return []
    latest={}
    for path in (r.HOME/'links').glob('*.json'):
        row=r.relationship(path.stem)
        if row.get('agent')!='codex' or row.get('retrospective'):continue
        sid=row.get('session')
        stamp=row.get('time')
        if not isinstance(sid,str) or not sid or type(stamp)!=int or not 0<stamp<32503680000:continue
        previous=latest.get(sid,{})
        if previous.get('time')==stamp:
            # Timestamp resolution is one second. Prefer the actual cursor to directory order.
            current=current_round(r,sid)
            if current:
                if current==row['round']:latest[sid]=row
                continue
        if (stamp,not row.get('closed'))>(previous.get('time',0),not previous.get('closed')):
            latest[sid]=row
    return sorted((row for row in latest.values() if row.get('closed') is True),key=lambda x:-x['time'])

def locate(r,link):
    require(not link.get('retrospective'),'补录仅作项目证据，不支持清洗整个原会话')
    require(link.get('agent')=='codex','此客户端只有本地证据，不能用补丁或索引合成原始会话')
    hits=[Path(row['path']) for row in rows(r) if row['path'].endswith('-'+link['session']+'.jsonl')]
    require(len(hits)==1 and (not link.get('rollout') or r.SESSIONS/link['rollout']==hits[0]),'原始会话缺失或不唯一')
    return hits[0]

def digest(path):
    require(path.is_file() and path==path.resolve() and path.stat().st_nlink==1,'文件缺失或链接异常')
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def check(path,r):
    result=cli('check',str(path))
    require(result.get('allowed') is True and result['path']==str(path) and result.get('folder')
            and r.accepts_directory(result['folder']),'原会话目录无法核对')
    for tool in ('model','gitleaks'):
        status=cli(tool)
        require(status.get('installed') and not status.get('off') and not status.get('error'),tool+' 不可用')
    return Path(result['folder'])

def review_files(folder,source):
    require(not os.path.lexists(folder/'trace.images'),'检测到图片目录')
    return [source,folder/'trace.cleaned.jsonl',folder/'trace.review.json']

def validate(r,folder,source,*,mask=False,summary=None,index=None,terms=(),expected=None,offset=0,external=None):
    """Ordinary inspection uses the receipt. Explicit external edits rehash the selected source."""
    _,clean,review=review_files(folder,source)
    checker=r.extension('trace_review')
    audit=checker.Review(r,mask or bool(terms),terms,index)
    audit.counts['LOCAL']=offset
    with r.host.open_source(review) as f:raw=f.read(16*1024**2+1)
    require(len(raw)<=16*1024**2,'复核文件过大')
    data=json.loads(raw,object_pairs_hook=checker.unique)
    require(data['session']==str(source) and data['cleaned']==str(clean) and not data['pictures']
        and data['secret_lines']==[] and data['model']['ran'] is True and data['gitleaks']['ran'] is True
        and not data['gitleaks'].get('left') and isinstance(data['unsure'],list),'未通过清洗检查')
    # Bound memory to one no-image copy. No staging directory or second disk write
    # when cleaning did not actually change it.
    hashes=[expected[0] if expected is not None else digest(source),None,hashlib.sha256(raw).hexdigest()]
    structure=hashlib.sha256() if mask or external else None
    if external:
        require(hashes[::2]==external['hashes'][::2],'原始会话或复核报告已变化，请重新清洗')
    limit=10*1024**2
    with r.host.open_source(clean) as stream:
        original=stream.read(limit+1)
    require(len(original)<=limit,'文本过大，无法整份复核')
    hashes[1]=hashlib.sha256(original).hexdigest()
    if expected:
        require(hashes==expected,'复核文件已改变。若仅补充了遮盖，请选择「复核外部脱敏」或 --recheck。')
    revised=bytearray()
    for n,line in enumerate(io.BytesIO(original),1):
        obj=json.loads(line.decode('utf-8'),object_pairs_hook=checker.unique)
        require(isinstance(obj,dict) and not checker.MEDIA.search(json.dumps(obj)),'检测到附件或编码数据')
        before=audit.counts['masked']
        audit.accept(obj,n)
        if structure and not audit.findings:checker.update_shape(structure,obj)
        if audit.counts['masked']!=before:line=(json.dumps(obj,ensure_ascii=False)+'\n').encode()
        if audit.mask:
            require(len(revised)+len(line)<=limit,'替换后文本过大')
            revised.extend(line)
    result=audit.summary(data['unsure'])
    require(result['responded'] or (mask and result['blocked']),'缺少用户请求之后的模型文字回复，请选择有实际问答的原始会话。')
    require(mask or not result['blocked'],'清洗副本仍有敏感内容，请重新清洗并逐行核对。')
    if terms:require(result['masked'] and audit.counts['LOCAL']-offset==len(terms),'所选内容没有全部匹配，请核对后重试')
    if structure:result['structure']=structure.hexdigest()
    if external:
        require(result['structure']==external.get('structure'),'会话结构已变化或旧副本缺少结构校验，请重新清洗')
    rewrite=audit.mask and result['masked']
    if rewrite or (external and hashes[1]!=external['hashes'][1]):
        with tempfile.TemporaryDirectory(dir=folder) as work:
            tmp=Path(work)/clean.name
            tmp.write_bytes(revised if rewrite else original)
            r.scan(tmp.parent)
            require(digest(clean)==hashes[1],'复核期间文件已改变，请重试')
            if rewrite:
                os.replace(tmp,clean)
                hashes[1]=hashlib.sha256(revised).hexdigest()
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

def prepare(r,base,source,task,*,summary=None,index=None):
    require(re.fullmatch('[0-9a-f]{10}',task) and base==r.HOME/'share' and source.is_relative_to(r.SESSIONS)
            and source.resolve()==source and not source.name.endswith('.cleaned.jsonl'),'无效的清洗来源或目标')
    stamp=generation(r)
    link=r.relationship(task)
    require_closed(r,link)
    require(source.name.endswith('-'+link['session']+'.jsonl') and
            (not link.get('rollout') or r.SESSIONS/link['rollout']==source),'原始会话与轮次不匹配')
    rules=cli('folders')
    require(permitted(r.ROOT,rules),'项目目录不允许分享')
    scoped=check(source,r)
    require(permitted(scoped,rules),'会话目录不允许分享')
    before=digest(source)
    base.mkdir(mode=0o700,exist_ok=True)
    require(base.resolve()==base,'无效输出路径')
    folder=Path(tempfile.mkdtemp(dir=base,prefix=task+'-'))
    clean=folder/'trace.cleaned.jsonl'
    result=cli('prep',str(source),'--model','--no-images','-o',str(clean))
    require(result['source']==str(source) and result['path']==str(clean) and result['harness']=='codex'
        and result['images']==0 and not result['image_dir'] and not result.get('not_a_session')
        and result['secret_lines']==[] and result['model']['ran'] and result['gitleaks']['ran'],'清洗未通过')
    if summary is None:summary={}
    hashes,unsure=validate(r,folder,source,mask=True,summary=summary,index=index)
    require(before==hashes[0],'原始会话有更新，请待会话结束后重新清洗')
    check_link(r,link,stamp)
    # Keep old check lists usable only on never-trimmed archives.
    if summary['blocked']:
        if sys.stdout is not None:print('仍有敏感内容，无法发送。请检查行号',summary['blocked'][:20],folder)
        return folder
    r.write(folder/'checks.json',dict(hashes=hashes,structure=summary.pop('structure'),generation=stamp,
                              source=source.relative_to(r.SESSIONS).as_posix(),
                              scope=scoped.relative_to(r.ROOT).as_posix()))
    if sys.stdout is not None:print('仅本机，整个会话。需逐行复核 trace.cleaned.jsonl 和 trace.review.json，疑点',unsure,folder)
    return folder

def coverage(r,events,items):
    """Only project evidence. Suppress command text, filenames and original session IDs."""
    by_session={}
    for n,e in enumerate(events,1):
        if e['source']=='codex' and e.get('session') and not e.get('retrospective'):
            by_session.setdefault(e['session'],[]).append((n,e))
    records=[]
    for link in items:
        steps=by_session.get(r.fingerprint(link['session']),[])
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
        records.append(dict(round=link['round'],selected_round_steps=selected,
                            other_round_steps=[n for n,e in steps if e['round']!=link['round']],
                            prompt_steps=[n for n,e in steps if e['action']=='prompt'],context_steps=sorted(contexts.values()),
                            changes=len(changes),edit_steps=changes,checks=len(checks),check_steps=checks,
                            changed_after_check=bool(later),edits_after_check=later))
    return records

def plan(r,events,items=None):
    """Compare selected rounds with whole Codex sessions, never inspect a raw trace."""
    rules=cli('folders')
    return dict(format='trailhistory.share-plan/1',permitted=permitted(r.ROOT,rules),
                excluded=any(matches(r.ROOT,x) for x in rules.get('exclude',[])),
                basis='archive_only',scope='whole_session',session_reviewed=False,
                sessions=coverage(r,events,closed_sessions(r) if items is None else items))

def local_review(r,name):
    require(isinstance(name,str) and re.fullmatch('[a-f0-9]{10}-[A-Za-z0-9_-]{6,40}',name),
            '请选择本项目的复核目录')
    link=r.relationship(name[:10])
    folder=r.HOME/'share'/name
    require(link and link.get('agent')=='codex' and link.get('closed') and not link.get('retrospective')
            and folder.is_dir() and folder.resolve()==folder,'无法核对项目与轮次')
    return link,folder

def receipt(r,folder,shown=None):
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

def display_copy(r,folder,blocked):
    # Bind the two displayed documents to the reviewed bytes. No second disk scan.
    docs={}
    for name,mib in [('trace.cleaned.jsonl',10),('trace.review.json',16)]:
        with r.host.open_source(folder/name) as stream:raw=stream.read(mib*1024**2+1)
        require(len(raw)<=mib*1024**2,'复核文件过大')
        docs[name]=raw
    shown=tuple(hashlib.sha256(raw).hexdigest() for raw in docs.values())
    if not blocked:receipt(r,folder,shown)
    return {name:raw.decode('utf-8') for name,raw in docs.items()},shown

def inspect_copy(r,link,folder,*,index=None,terms=(),shown=None,recheck=False):
    """Default to read-only, with no raw access. Only an explicit recheck may rebind edited text."""
    actual,expected=local_review(r,folder.name)
    require(expected==folder and actual['session']==link['session'] and actual['round']==link['round'],'轮次已改变')
    state=receipt(r,folder,shown)
    check_link(r,actual,state.get('generation'))
    scope=state.get('scope')
    require(isinstance(scope,str) and scope and not Path(scope).is_absolute() and '..' not in Path(scope).parts,
            '无法核对原目录')
    rules=cli('folders')
    require(permitted(r.ROOT,rules) and permitted(r.ROOT/scope,rules) and r.accepts_directory(r.ROOT/scope),
            '请检查目录允许及排除列表')
    # Use a path *reference* recorded at prep time, never the path in trace.review.json.
    relative=state.get('source')
    require(isinstance(relative,str) and r.extension('originals').relative_path(relative)
            and r.extension('originals').valid('codex',Path(relative),actual['session'])
            and (not actual.get('rollout') or actual.get('rollout')==relative),'请重新清洗')
    summary={}
    if recheck:
        require(not terms and not os.path.lexists(folder/'draft.attempt'),'该副本已尝试发送，请先核对网站状态')
        require(state.get('structure'),'旧副本缺少结构校验，请重新清洗后再做外部遮盖')
    hashes,_=validate(r,folder,r.SESSIONS/relative,summary=summary,expected=None if recheck else state['hashes'],
                      terms=terms,index=index,offset=state.get('local_masks',0),external=state if recheck else None)
    check_link(r,actual,state['generation'])
    if recheck:
        summary.pop('structure')
        summary['reviewed_sha256']=hashes[1]
    if hashes!=state['hashes']:
        require(receipt(r,folder)==state,'复核记录已改变，请重试')
        if terms:state['local_masks']=state.get('local_masks',0)+len(terms)
        r.write(folder/'checks.json',dict(state,hashes=hashes))
    return summary

def recheck_local(r,link,folder,*,index=None):
    with r.host.locked(r.HOME/'push.lock',timeout=5):
        return inspect_copy(r,link,folder,index=index,recheck=True)

def redact_local(r,link,folder,terms,*,index=None,shown=None):
    require(bool(terms),'请先提供要替换的内容')
    with r.host.locked(r.HOME/'push.lock',timeout=5):
        return inspect_copy(r,link,folder,terms=terms,index=index,shown=shown)

def account():
    state=cli('whoami')
    name=state.get('name')
    require(state.get('logged_in') is True and state.get('site')==SITE and isinstance(name,str)
            and 0<len(name)<=120 and name.strip()==name and name.isprintable(),'请重新核对 CommonTraces 登录账号')
    return name

def draft(r,link,folder,meta,confirm=None,*,shown=None):
    require(confirm is not None or sys.stdin.isatty(),'仅支持交互复核')
    require(folder.parent==r.HOME/'share' and folder.resolve()==folder and folder.name.startswith(link['round']+'-'),'请指定同一轮清洗目录名称')
    require((folder/'checks.json').is_file(),'缺少有效复核记录，请重新检查隐私。')
    reviewed=receipt(r,folder,shown)
    attempt=folder/'draft.attempt'
    def unsent():
        require(not os.path.lexists(attempt),'这份副本已尝试发送。请先在网站核对草稿，避免重复上传。')
    unsent()
    meta=dict(meta)
    require(4<=len(meta['title'].strip()) and len(meta['title'])<=120,'标题请填写 4 到 120 个字符')
    require(meta.get('outcome') in ('worked','partly','failed','unsure'),'请检查结果')
    stamp=reviewed.get('generation')
    check_link(r,link,stamp)
    source=locate(r,link)
    check(source,r)
    quality={}
    hashes,unsure=validate(r,folder,source,summary=quality)
    require(hashes[::2]==reviewed['hashes'][::2],'原始会话或复核报告已变化，请重新清洗')
    require(hashes==reviewed['hashes'],'副本已改变。若仅补充了遮盖，请先使用「复核外部脱敏」或 --recheck。')
    rules=r.extension('trace_review')
    require(all(v.strip() and not v.startswith('-') and not rules.unsafe(r,v) and v.isprintable() for v in meta.values()),
            '请检查标题、备注和结果')
    with tempfile.TemporaryDirectory(dir=r.HOME) as tmp:
        (Path(tmp)/'metadata.txt').write_text(json.dumps(meta,ensure_ascii=False),encoding='utf-8')
        r.scan(Path(tmp))
    owner=account()
    code=os.urandom(6).hex()
    if confirm is None:print(folder,'疑点',unsure,meta)
    warning='本地已清理，原始会话仍可能包含已清理的步骤。' if stamp else ''
    notice=('仅提交本人有权分享的真实会话。请勿把合成记录当成真实会话。\n'
            '草稿会离开本机。公开后 CC0 仅适用于你的权利，第三方内容仍受原许可约束。\n')
    if quality['gap_lines']:
        warning+='有未配对的工具记录或缺少后续回复，请在备注说明缺口。\n'
    notice+='清洗副本 SHA-256  '+hashes[1][:16]+'…\n'
    notice+='按本次任务填写结果。失败也有价值，请写明交付、验证证据和未测范围。\n'
    answer=(confirm or input)('CommonTraces · '+owner+'\n'+warning+notice+
            '已逐行核对会话、疑点和备注并移除隐私。仅发送无图私有草稿请输入 DRAFT '+code+' > ')
    require(answer=='DRAFT '+code,'已取消')
    with r.lock('push.lock'):
        unsent()
        require(account()==owner,'CommonTraces 账号已变化，发送已停止')
        require(locate(r,link)==source and [digest(p) for p in review_files(folder,source)]==hashes,'复核后内容或权限已变化')
        check_link(r,link,stamp)
        # Claim exactly this reviewed copy before dispatch. A timeout can still
        # mean the server accepted it. Keep no account, URL or trace data here.
        with attempt.open('xb'):pass
        result=cli('upload',str(folder/'trace.cleaned.jsonl'),'--no-images','--yes',
                   '--title',meta['title'],'--notes',meta['notes'],'--outcome',meta['outcome'])
    require(result.get('uploaded') is True and result['images']==0 and result.get('anonymous') is False
        and not result.get('published') and not result.get('url') and result.get('review_url','').startswith(SITE+'/'),
        '草稿状态不明，请在网站核对，不要重复上传')
    if confirm is None:print('私有草稿',result['review_url'])
    return result['review_url']

def main(r,argv):
    p=argparse.ArgumentParser(prog='share',allow_abbrev=False)
    p.add_argument('round')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--prep',action='store_true')
    mode.add_argument('--recheck',metavar='REVIEW_DIR_NAME',help='仅核对本轮外部脱敏副本，保留原件和复核报告，不发送')
    mode.add_argument('--draft',metavar='REVIEW_DIR_NAME')
    p.add_argument('--title')
    p.add_argument('--notes')
    p.add_argument('--outcome',choices=['worked','partly','failed','unsure'])
    a=p.parse_args(argv)
    require(re.fullmatch('[a-f0-9]{10}',a.round),'无效轮次')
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
            return draft(r,link,r.HOME/'share'/a.draft,dict(title=a.title,notes=a.notes,outcome=a.outcome))
        path=locate(r,link)
        if a.prep:
            r.extension('storage').guard(r)
            prepare(r,r.HOME/'share',path,a.round)
        else:print('已定位原会话，未清洗或上传。')
    except (ValueError,RuntimeError,KeyError,OSError,subprocess.TimeoutExpired,EOFError) as exc:
        failure='核对失败，若已发起上传请先核对网站状态' if a.draft is not None else '核对失败，未发送会话'
        p.error(str(exc) if type(exc)==ValueError else failure)
