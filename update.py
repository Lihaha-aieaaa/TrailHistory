"""Use a single upgrade path for an explicitly opened package or a verified release asset."""
import hashlib,io,json,importlib.util,os,re,subprocess,sys,tempfile,time,urllib.request,zipfile
from pathlib import Path

REPO='Lihaha-aieaaa/TrailHistory'
ASSET='TrailHistory-update.zip'
MAX=4*1024*1024

def version(tag):
    if not isinstance(tag,str) or len(tag)>80:return ()
    m=re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)(?:-(beta|rc)\.(\d+))?',tag)
    if not m:return ()
    return (*map(int,m.groups()[:3]),{'beta':0,'rc':1,None:2}[m[4]],int(m[5] or 0))

def candidate(records,current):
    installed=version(current)
    if not installed or not isinstance(records,list):return None
    matches=[]
    for release in records:
        if (not isinstance(release,dict) or release.get('draft') is not False
                or type(release.get('prerelease')) is not bool or not isinstance(release.get('assets'),list)):continue
        tag=release.get('tag_name')
        target=version(tag)
        if target<=installed or not tag.startswith('v'):continue
        if (release['prerelease'] or target[3]<2) and installed[3]==2:continue
        url=f'https://github.com/{REPO}/releases/download/{tag}/{ASSET}'
        for asset in release['assets']:
            if not isinstance(asset,dict) or asset.get('name')!=ASSET or asset.get('browser_download_url')!=url:continue
            size,digest=asset.get('size'),asset.get('digest')
            if type(size) is int and 0<size<=MAX and isinstance(digest,str) and re.fullmatch('sha256:[0-9a-f]{64}',digest):
                matches.append((target,tag[1:],url,digest))
    return max(matches,default=None)

def fetch(url):
    with urllib.request.urlopen(url,timeout=12) as response:
        if not response.geturl().startswith('https://'):raise ValueError('HTTPS required')
        data=response.read(MAX+1)
    if len(data)>MAX:raise ValueError('Update too large')
    return data

def unpack(data,expected,target,folder):
    if 'sha256:'+hashlib.sha256(data).hexdigest()!=expected:raise ValueError('Release digest mismatch')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files=z.infolist()
        if sum(item.file_size for item in files)>MAX:raise ValueError('Update too large')
        for item in files:
            if item.filename not in ('LICENSE','manifest.json','bridge.mjs','gitleaks.toml') and not re.fullmatch(
                    r'[a-zA-Z][a-zA-Z0-9_]*\.py',item.filename):
                raise ValueError('Unexpected update path')
            with (folder/item.filename).open('xb') as out:out.write(z.read(item))
    manifest=json.loads((folder/'manifest.json').read_bytes())
    if manifest['version']!=target:raise ValueError('Unexpected release version')
    expected_files=set(manifest['runtime'])|{'manifest.json','setup.py','LICENSE'}
    if expected_files!={p.name for p in folder.iterdir()}:raise ValueError('Unexpected update contents')

def platform_host():
    spec=importlib.util.spec_from_file_location('host',Path(__file__).with_name('host.py'))
    host=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    return host

def install(base,folder,cfg,host):
    restart=cfg['manual'] and not cfg.get('autostart') and host.stop_watcher(base,for_upgrade=True)
    try:subprocess.run([cfg['python'],'-IB',folder/'setup.py','upgrade'],cwd=folder,check=True)
    finally:
        if restart:subprocess.run([cfg['python'],'-IB',base/'recorder.py','start'],cwd=base,check=True)

def newer_bundle(base,folder,current):
    """Only an explicitly opened installer can supersede an earlier build of the same RC."""
    incoming=json.loads((folder/'manifest.json').read_bytes())
    installed,target=version(current),version(incoming['version'])
    if not installed or not target:return False
    if installed!=target:return target>installed
    if '-rc.' not in current or not (base/'manifest.json').is_file():return False
    previous=json.loads((base/'manifest.json').read_bytes())
    new,old=incoming.get('build',1),previous.get('build',1)
    return previous['version']==current and type(new) is int and type(old) is int and new>old>=1

def bundled(base,folder):
    # The user opened this installer. It must never fetch a different release.
    host=platform_host()
    with host.locked(base/'update.lock',timeout=0):
        cfg=json.loads((base/'settings.json').read_bytes())
        if not newer_bundle(base,folder,cfg['version']):
            raise ValueError('A newer installer is required')
        if (base/'uninstalled').exists() or (base/'maintenance').exists():raise ValueError('Installation unavailable')
        install(base,folder,cfg,host)

def check(base,scheduled=False):
    host=platform_host()
    with host.locked(base/'update.lock',timeout=0):
        apply_newer(base,scheduled,host)

def apply_newer(base,scheduled,host):
    cfg=json.loads((base/'settings.json').read_bytes())
    stamp=base/'update-check.txt'
    if (base/'uninstalled').exists() or (base/'maintenance').exists():return
    if scheduled and cfg.get('updates') is not True:return
    if os.path.lexists(stamp):
        info=host.regular_file(stamp)
        if scheduled and 0<=time.time()-info.st_mtime<86400:return
    # A failed network attempt counts towards the daily background budget.
    # An explicit manual retry always bypasses the interval.
    stamp.touch()
    records=json.loads(fetch(f'https://api.github.com/repos/{REPO}/releases?per_page=20'))
    item=candidate(records,cfg['version'])
    if item:
        _,target,url,expected=item
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            unpack(fetch(url),expected,target,folder)
            install(base,folder,cfg,host)
        print('Updated to',target)
    else:print('No newer compatible update')

if __name__=='__main__':
    folder=Path(__file__).resolve().parent
    if sys.argv[1:]==['--from-package']:
        bundled(Path.home()/'.local/share/trail-history',folder)
    else:check(folder,'--scheduled' in sys.argv)
