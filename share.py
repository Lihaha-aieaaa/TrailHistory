"""Optional CommonTraces adapter. Only this explicit command can request a draft."""
import argparse,fnmatch,hashlib,json,os,re,subprocess,sys,tempfile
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
    require(proc.returncode==0,'CommonTraces '+action+' 失败，请检查连接与本地工具，上传结果不明时请勿重试')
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

def closed_sessions(r):
    latest={}
    for path in (r.HOME/'links').glob('*.json'):
        row=r.relationship(path.stem)
        if row.get('agent')!='codex' or row.get('retrospective'):continue
        sid=row.get('session')
        stamp=row.get('time')
        if not isinstance(sid,str) or not sid or type(stamp)!=int or not 0<stamp<32503680000:continue
        previous=latest.get(sid,{})
        if (stamp,not row.get('closed'))>(previous.get('time',0),not previous.get('closed')):
            latest[sid]=row
    return sorted((row for row in latest.values() if row.get('closed')),key=lambda x:-x['time'])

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

def validate(folder,source):
    clean,review=folder/'trace.cleaned.jsonl',folder/'trace.review.json'
    hashes=[digest(p) for p in (source,clean,review)]
    data=json.loads(review.read_bytes())
    require(data['session']==str(source) and data['cleaned']==str(clean) and not data['pictures']
        and data['secret_lines']==[] and data['model']['ran'] and data['gitleaks']['ran']
        and not data['gitleaks'].get('left'),'未通过清洗检查')
    require(not os.path.lexists(folder/'trace.images'),'检测到图片目录')
    roles=set()
    with clean.open(encoding='utf-8') as f:
        for line in f:
            item=json.loads(line)
            require(not re.search(r'(?i)"(?:attachments|images|image_url|image_file|image_data|input_image)"|data:image|iVBORw0KGgo|/9j/4|R0lGOD|UklGR[A-Za-z0-9+/]{6,}|\.images/|[a-z0-9+/]{500}',json.dumps(item)),'检测到附件或编码数据')
            msg=item.get('message',{})
            if msg.get('content'):roles.add(msg['role'])
    require({'assistant','user'}<=roles,'缺少真实用户或模型消息')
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
    if stamp:
        row=r.relationship(link['round'])
        require(row.get('session')==link['session'] and row.get('agent')=='codex'
                and not row.get('retrospective'),'该轮次已不在本地留档中')

def prepare(r,base,source,task):
    stamp=generation(r)
    check(source,r)
    before=digest(source)
    base.mkdir(mode=0o700,exist_ok=True)
    require(base.resolve()==base,'无效输出路径')
    folder=Path(tempfile.mkdtemp(dir=base,prefix=task+'-'))
    clean=folder/'trace.cleaned.jsonl'
    result=cli('prep',str(source),'--model','--no-images','-o',str(clean))
    require(result['source']==str(source) and result['path']==str(clean) and result['harness']=='codex'
        and result['images']==0 and not result['image_dir'] and not result.get('not_a_session')
        and result['secret_lines']==[] and result['model']['ran'] and result['gitleaks']['ran'],'清洗未通过')
    hashes,unsure=validate(folder,source)
    require(before==hashes[0],'原始会话有更新，请待会话结束后重新清洗')
    require(stamp==generation(r),'留档已变化，请重新选择会话')
    # Keep old check lists usable only on never-trimmed archives.
    (folder/'checks.json').write_text(json.dumps(dict(hashes=hashes,generation=stamp)))
    if sys.stdout is not None:print('仅本机，整个会话。需逐行复核 trace.cleaned.jsonl 和 trace.review.json，疑点',unsure,folder)
    return folder

def draft(r,link,folder,meta,confirm=None):
    require(confirm is not None or sys.stdin.isatty(),'仅支持交互复核')
    require(folder.parent==r.HOME/'share' and folder.resolve()==folder and folder.name.startswith(link['round']+'-'),'请指定同一轮清洗目录名称')
    receipt=json.loads((folder/'checks.json').read_bytes())
    if isinstance(receipt,list):receipt=dict(hashes=receipt,generation=0)
    stamp=receipt.get('generation')
    check_link(r,link,stamp)
    source=locate(r,link)
    check(source,r)
    hashes,unsure=validate(folder,source)
    require(hashes==receipt.get('hashes'),'清洗文件或原件已变化，需重新清洗复核')
    require(all(v.strip() and not v.startswith('-') and not r.BLOCK.search(v) and v.isprintable() for v in meta.values())
            and len(meta['title'])<=120,'请检查标题、备注和结果')
    with tempfile.TemporaryDirectory(dir=r.HOME) as tmp:
        (Path(tmp)/'metadata.txt').write_text(json.dumps(meta,ensure_ascii=False),encoding='utf-8')
        r.scan(Path(tmp))
    code=hashlib.sha256(json.dumps([hashes,meta],sort_keys=True).encode()).hexdigest()[:12]
    require(meta.get('outcome') in ('worked','partly','failed','unsure'),'请检查结果')
    if confirm is None:print(folder,'疑点',unsure,meta)
    warning='本地已清理，原始会话仍可能包含已清理的步骤。' if stamp else ''
    answer=(confirm or input)(warning+'确认已逐行复核整份会话、疑点及备注，有权分享且无隐私，发送到 CommonTraces 私有草稿请输入 DRAFT '+code+' > ')
    require(answer=='DRAFT '+code,'已取消')
    require(locate(r,link)==source and validate(folder,source)[0]==hashes,'复核后内容或权限已变化')
    with r.lock('push.lock'):
        check_link(r,link,stamp)
        result=cli('upload',str(folder/'trace.cleaned.jsonl'),'--no-images','--yes',
                   '--title',meta['title'],'--notes',meta['notes'],'--outcome',meta['outcome'])
    require(result.get('uploaded') is True and result['images']==0 and result.get('anonymous') is False
        and not result.get('published') and not result.get('url') and result.get('review_url','').startswith('https://commontraces.org/'),
        '草稿状态不明，请在网站核对，不要重复上传')
    if confirm is None:print('私有草稿',result['review_url'])
    return result['review_url']

def main(r,argv):
    p=argparse.ArgumentParser(prog='share',allow_abbrev=False)
    p.add_argument('round')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--prep',action='store_true')
    mode.add_argument('--draft',metavar='REVIEW_DIR_NAME')
    p.add_argument('--title')
    p.add_argument('--notes')
    p.add_argument('--outcome',choices=['worked','partly','failed','unsure'])
    a=p.parse_args(argv)
    require(re.fullmatch('[a-f0-9]{10}',a.round),'无效轮次')
    link=r.relationship(a.round)
    if not link:p.error('需要有效轮次')
    link.setdefault('round',a.round)
    print(r.collaboration(a.round))
    print('仅关联项目证据，作者未确认。清洗范围为整个原会话，可能含其他轮次，需检查跨项目内容。')
    try:
        if a.draft is not None:
            if not all([a.title,a.notes,a.outcome]):p.error('需要标题、备注和结果')
            return draft(r,link,r.HOME/'share'/a.draft,dict(title=a.title,notes=a.notes,outcome=a.outcome))
        path=locate(r,link)
        if a.prep:
            r.extension('storage').guard(r)
            prepare(r,r.HOME/'share',path,a.round)
        else:print('已定位原会话，未清洗或上传。')
    except (ValueError,RuntimeError,KeyError,OSError,subprocess.TimeoutExpired,EOFError) as exc:
        p.error(str(exc) if type(exc)==ValueError else '核对失败，若已发起上传请先核对网站状态')
