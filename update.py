"""Read-only release discovery. Installing a specific release is a separate user action."""
import hashlib,io,json,importlib.util,os,re,subprocess,sys,tempfile,urllib.request,zipfile
from pathlib import Path
from typing import NamedTuple

REPO='Lihaha-aieaaa/TrailHistory'
ASSET='TrailHistory-update.zip'
MAX=4*1024*1024

def version(tag):
    if not isinstance(tag,str) or len(tag)>80:return ()
    m=re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)(?:-(beta|rc)\.(\d+))?',tag)
    if not m:return ()
    return (*map(int,m.groups()[:3]),{'beta':0,'rc':1,None:2}[m[4]],int(m[5] or 0))

def migratable(current,target):
    """Keep the known legacy migrations, then accept earlier RCs in the 1.0 line."""
    installed=version(current)
    if not installed or installed>version(target):return False
    if current in ('0.3.0','0.4.0','0.5.0','0.5.1','0.6.0','0.6.1','0.7.0','0.8.0','0.9.0'):return True
    return bool(re.fullmatch(r'0\.7\.0-beta\.[1-6]|1\.0\.0(?:-rc\.[1-9][0-9]*)?',current))

def revision(info):
    v=version(info['version'])
    build=info.get('build',1)
    if not v or type(build) is not int or build<1:raise ValueError('Invalid installer version or build')
    return v,build

def policy(folder,host):
    """Bind setup recovery to the original scope and reader settings, without copying them."""
    digest=hashlib.sha256()
    def collect(path):
        if not os.path.lexists(path):return
        data=host.read_stable(path,host.regular_file(path),4*1024*1024)
        digest.update(path.relative_to(folder).as_posix().encode()+b'\0')
        digest.update(hashlib.sha256(data).digest())
        return data
    def consent(store):
        for key in ('prompts.disabled','sources.enabled','association.json'):collect(store/key)
    collect(folder/'settings.json')
    consent(folder)
    registry=collect(folder/'projects.json')
    if registry is not None:
        projects=json.loads(registry)
        if not isinstance(projects,dict):raise ValueError('Invalid project registry')
        for name in sorted(projects):
            if not re.fullmatch('[a-z][a-z0-9_-]{0,31}',name) or name=='default':
                raise ValueError('Invalid project name')
            sub=folder/'projects'/name
            if sub.resolve()!=sub or not sub.is_dir():raise ValueError('Invalid project store')
            consent(sub)
            collect(sub/'paused')
    return digest.hexdigest()

def pending(base,host):
    """Read only a bounded, recognized setup marker. Never infer that the user opted in."""
    path=base/'maintenance'
    if not os.path.lexists(path):return None
    raw=host.read_stable(path,host.regular_file(path),512)
    if not raw and (base/'paused').is_file() and not host.linked(base/'paused'):
        # Legacy installers paused the primary project without saving the original intent.
        return dict(op='upgrade',restart=False)
    state=json.loads(raw)
    if (not isinstance(state,dict) or state.get('op') not in ('upgrade','install','restore')
            or type(state.get('restart')) is not bool):
        raise ValueError('Unrecognized installation state')
    keys={'op','version','build','restart'}
    if state['op']!='upgrade':
        keys.add('policy')
        if state.get('policy')!=policy(base,host):raise ValueError('Installation preferences changed')
    if set(state)!=keys:raise ValueError('Invalid installation marker')
    revision(state)
    return state

def check_repair(base,folder,host):
    state=pending(base,host)
    if state and 'version' in state:
        target=json.loads((folder/'manifest.json').read_bytes())
        if revision(target)<revision(state):raise ValueError('Use the same or a newer installer')
    return state

class Offer(NamedTuple):
    current:str
    target:str
    installed_build:int
    build:int | None
    url:str
    digest:str

    @property
    def page(self):
        tag='v'+self.target+(f'.build.{self.build}' if self.build else '')
        return f'https://github.com/{REPO}/releases/tag/{tag}'

def candidate(records,current,build=1):
    installed=version(current)
    if not installed or type(build) is not int or build<1 or not isinstance(records,list):return None
    matches=[]
    for release in records:
        if (not isinstance(release,dict) or release.get('draft') is not False
                or type(release.get('prerelease')) is not bool or not isinstance(release.get('assets'),list)):continue
        tag=release.get('tag_name')
        if not isinstance(tag,str) or not tag.startswith('v') or len(tag)>80:continue
        name,separator,suffix=tag[1:].partition('.build.')
        target=version(name)
        if name.startswith('v') or target<installed:continue
        if separator and (target[3]!=1 or not re.fullmatch('[1-9][0-9]{0,8}',suffix)):continue
        number=int(suffix) if separator else None
        if target==installed and (not number or number<=build):continue
        if (release['prerelease'] or target[3]<2) and installed[3]==2:continue
        url=f'https://github.com/{REPO}/releases/download/{tag}/{ASSET}'
        for asset in release['assets']:
            if not isinstance(asset,dict) or asset.get('name')!=ASSET or asset.get('browser_download_url')!=url:continue
            size,digest=asset.get('size'),asset.get('digest')
            if type(size) is int and 0<size<=MAX and isinstance(digest,str) and re.fullmatch('sha256:[0-9a-f]{64}',digest):
                matches.append(Offer(current,name,build,number,url,digest))
    return max(matches,key=lambda item:(version(item.target),item.build or 0),default=None)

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

def managed(folder):
    path=folder/'manifest.json'
    return path.is_file() and json.loads(path.read_bytes()).get('upgrade_protocol')==2

def install(base,folder,cfg,host):
    if managed(folder):
        # The new installer owns the setup lock, stop intent, rollback and restart.
        subprocess.run([cfg['python'],'-IB',folder/'setup.py','upgrade','--manage-watcher'],cwd=folder,check=True)
        return
    restart=cfg['manual'] and not cfg.get('autostart') and host.stop_watcher(base,for_upgrade=True)
    try:subprocess.run([cfg['python'],'-IB',folder/'setup.py','upgrade'],cwd=folder,check=True)
    finally:
        if restart:subprocess.run([cfg['python'],'-IB',base/'recorder.py','start'],cwd=base,check=True)

def incomplete_libraries(base,folder):
    """Explicitly opened full installer, fixed package paths only. Never read vault data."""
    source=folder/'vault-libs-1'
    target=base/source.name
    if folder==base or not source.is_dir():return False
    if not target.is_dir():return True
    if source.resolve()!=source or target.resolve()!=target:raise ValueError('Linked crypto package')
    for item in source.rglob('*'):
        if item.is_file() and '__pycache__' not in item.parts:
            dest=target/item.relative_to(source)
            if not dest.is_file() or dest.stat().st_size!=item.stat().st_size:return True
    return False

def newer_bundle(base,folder,current):
    """Only an explicitly opened installer can supersede an earlier build of the same RC."""
    incoming=json.loads((folder/'manifest.json').read_bytes())
    installed,target=version(current),version(incoming['version'])
    if not installed or not target:return False
    if installed!=target:return target>installed
    if '-rc.' not in current or not (base/'manifest.json').is_file():return False
    previous=json.loads((base/'manifest.json').read_bytes())
    new,old=incoming.get('build',1),previous.get('build',1)
    return previous['version']==current and type(new) is int and type(old) is int and old>=1 and (new>old or
            (new==old and incomplete_libraries(base,folder)))

def bundled(base,folder):
    # The user opened this installer. It must never fetch a different release.
    host=platform_host()
    with host.locked(base/'update.lock',timeout=0):
        cfg=json.loads((base/'settings.json').read_bytes())
        state=check_repair(base,folder,host)
        if os.path.lexists(base/'uninstalled'):raise ValueError('Installation unavailable')
        if state:
            if state['op']!='upgrade' or folder.resolve()==base.resolve():
                raise ValueError('Repair from a complete installer')
            subprocess.run([cfg['python'],'-IB',folder/'setup.py','repair'],cwd=folder,check=True)
        else:
            if not newer_bundle(base,folder,cfg['version']):
                raise ValueError('A newer installer is required')
            install(base,folder,cfg,host)

def installed(base):
    if any(os.path.lexists(base/key) for key in ('uninstalled','maintenance')):
        raise ValueError('Installation unavailable')
    cfg=json.loads((base/'settings.json').read_bytes())
    current=cfg['version']
    info=base/'manifest.json'
    manifest=json.loads(info.read_bytes()) if info.is_file() else dict(version=current)
    if manifest['version']!=current:raise ValueError('Inconsistent installed version')
    return cfg,revision(manifest)[1]

def check(base,scheduled=False):
    # Existing launchers may still issue the old command. Never contact the
    # release feed on their behalf, even with a legacy opt-in on disk.
    if scheduled:return None
    cfg,build=installed(base)
    records=json.loads(fetch(f'https://api.github.com/repos/{REPO}/releases?per_page=20'))
    if not isinstance(records,list):raise ValueError('Invalid release list')
    return candidate(records,cfg['version'],build)

def install_checked(base,item):
    """The button approves this exact release and digest. Never select a newer one here."""
    if not isinstance(item,Offer) or item.build is not None:
        raise ValueError('Open the full desktop package for a numbered build')
    if (not version(item.target) or item.target.startswith('v') or version(item.target)<=version(item.current)
            or item.url!=f'https://github.com/{REPO}/releases/download/v{item.target}/{ASSET}'
            or not re.fullmatch('sha256:[0-9a-f]{64}',item.digest)):
        raise ValueError('Invalid release selection')
    def verified():
        cfg,build=installed(base)
        if (cfg['version'],build)!=(item.current,item.installed_build):raise ValueError('Installation changed')
        return cfg
    host=platform_host()
    with host.locked(base/'update.lock',timeout=0),tempfile.TemporaryDirectory() as tmp:
        verified()
        folder=Path(tmp)
        unpack(fetch(item.url),item.digest,item.target,folder)
        install(base,folder,verified(),host)

if __name__=='__main__':
    folder=Path(__file__).resolve().parent
    if sys.argv[1:]==['--from-package']:
        bundled(Path.home()/'.local/share/trail-history',folder)
    elif sys.argv[1:]==['--scheduled']:pass
    elif sys.argv[1:] in ([],['--check']):
        item=check(folder)
        print(item.page if item else 'No newer compatible update')
    else:raise SystemExit('Usage: update.py [--check | --from-package]')
