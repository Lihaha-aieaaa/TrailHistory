"""GitHub CLI discovery, login and private-repository checks. No tokens in settings."""
import hashlib,io,json,os,platform,re,shlex,subprocess,sys,tarfile,tempfile,urllib.request,zipfile
from pathlib import Path

TOOLS=Path.home()/'.local/share/trail-history-tools'
NAME='gh.exe' if os.name=='nt' else 'gh'
GH_ASSETS={
    ('win32','amd64'):('windows_amd64.zip','fbf16c540c4c167fd0b55da15e52cd62ee47a36bdb54e3092583699eff301ef7'),
    ('linux','x86_64'):('linux_amd64.tar.gz','09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e'),
    ('darwin','arm64'):('macOS_arm64.zip','1d64e18a3b08c9c22109179b4c7e71efee59851afdcf36a67f0dbedbb77dc509')}

def fetch(url,digest):
    with urllib.request.urlopen(url,timeout=90) as response:
        if not response.geturl().startswith('https://'):raise ValueError('HTTPS required')
        data=response.read(64*1024*1024)
    if hashlib.sha256(data).hexdigest()!=digest:raise ValueError('下载校验失败')
    return io.BytesIO(data)

def executable():
    dirs=[TOOLS/'github',*(Path(d) for d in os.get_exec_path() if Path(d).is_absolute())]
    if os.name=='nt':
        dirs.extend(Path(os.environ[key])/'GitHub CLI' for key in ('ProgramFiles','LOCALAPPDATA') if key in os.environ)
    for folder in dirs:
        path=folder/NAME
        if path.is_file() and os.access(path,os.X_OK):return str(path)
    raise FileNotFoundError('未找到 GitHub CLI')

def install():
    asset=GH_ASSETS.get((sys.platform,platform.machine().lower()))
    if not asset:raise ValueError('请先安装 GitHub CLI')
    suffix,digest=asset
    buf=fetch('https://github.com/cli/cli/releases/download/v2.108.0/gh_2.108.0_'+suffix,digest)
    TOOLS.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TOOLS) as td:
        dest=Path(td)/'github'
        dest.mkdir()
        if suffix.endswith('.zip'):
            with zipfile.ZipFile(buf) as z:
                for n in (NAME,'LICENSE'):
                    key,=[k for k in z.namelist() if Path(k).name==n]
                    (dest/n).write_bytes(z.read(key))
        else:
            with tarfile.open(fileobj=buf) as z:
                for n in (NAME,'LICENSE'):
                    key,=[k for k in z.getnames() if Path(k).name==n]
                    (dest/n).write_bytes(z.extractfile(key).read())
        (dest/NAME).chmod(0o700)
        dest.rename(TOOLS/'github')
    return executable()

def helper(gh):
    # Git runs ! helpers with sh, including on Git for Windows.
    return 'credential.helper=!'+shlex.quote(Path(gh).as_posix())+' auth git-credential'

def environment():
    # Match the noninteractive watcher's default account, not a terminal's token.
    env={k:v for k,v in os.environ.items() if k in ('HOME','USER','USERPROFILE','APPDATA','LOCALAPPDATA',
        'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR','COMSPEC','PATHEXT','LANG','DBUS_SESSION_BUS_ADDRESS',
        'XDG_RUNTIME_DIR','DISPLAY','WAYLAND_DISPLAY')}
    return dict(env,GH_HOST='github.com',GH_PROMPT_DISABLED='1',GH_NO_UPDATE_NOTIFIER='1',NO_COLOR='1')

def api(gh,endpoint,*args):
    p=subprocess.run([gh,'api','--hostname','github.com',endpoint,*args],env=environment(),
                     stdin=subprocess.DEVNULL,capture_output=True,timeout=45)
    if p.returncode:raise RuntimeError('GitHub 请求失败，请检查登录、网络、权限及仓库名是否已占用。')
    return json.loads(p.stdout)

def login(gh,show_code):
    try:return api(gh,'user')['login']
    except RuntimeError:pass
    with subprocess.Popen([gh,'auth','login','--hostname','github.com','--web','--git-protocol','https'],
        env=environment(),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as p:
        for line in p.stdout:
            m=re.search(rb'\b[A-Z0-9]{4}-[A-Z0-9]{4}\b',line)
            if m:show_code(m[0].decode())
        if p.wait():raise RuntimeError('GitHub 登录未完成，请重试。')
    return api(gh,'user')['login']

def verify(info,repo,expected):
    if not (type(expected)==int and info.get('id')==expected and info.get('private') is True and
            info.get('visibility')=='private' and info.get('full_name')==repo and
            info.get('permissions',{}).get('push') is True and info.get('archived') is False):
        raise RuntimeError('remote is not the bound private repository')

def check_name(repo):
    if not re.fullmatch(r'[a-zA-Z0-9-]{1,39}/[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,99}',repo):
        raise ValueError('请使用英文字母、数字、下划线、短横线组成仓库名')

def create(gh,repo):
    check_name(repo)
    owner,name=repo.split('/')
    if api(gh,'user')['login']!=owner:raise ValueError('GitHub 账号已变更，请重新登录')
    item=api(gh,'user/repos','-X','POST','-f','name='+name,'-F','private=true','-F','auto_init=false')
    if item.get('full_name')!=repo or item.get('private') is not True or type(item.get('id'))!=int:
        raise ValueError('无法确认仓库身份，已停止绑定')
    return item['id']

def configure(cfg,repo,expected=None):
    check_name(repo)
    gh=executable()
    info=api(gh,'repos/'+repo)
    verify(info,repo,expected if expected is not None else info['id'])
    cfg.update(repo=repo,gh=gh,repo_id=info['id'])

def empty(r):
    r.private()
    if r.git('ls-remote','--refs',r.URL):raise ValueError('请使用空的私有仓库')
