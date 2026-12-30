"""Build only allowlisted public code and verified portable dependencies."""
import argparse,copy,hashlib,importlib.util,json,posixpath,shutil,tarfile,tempfile,urllib.request,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent
PLATFORMS={
 'windows':('Windows-x64','x86_64-pc-windows-msvc','windows_x64.zip',
    '8eeb270d51cc9cd544cb6c314719f170b251859b61016ec7915494d016ef5932',
    'd29144deff3a68aa93ced33dddf84b7fdc26070add4aa0f4513094c8332afc4e'),
 'linux':('Linux-x64','x86_64-unknown-linux-gnu','linux_x64.tar.gz',
    'ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7',
    '551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb'),
 'mac':('macOS-arm64','aarch64-apple-darwin','darwin_arm64.tar.gz',
    'd48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8',
    'b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5')}
FILES=json.loads((ROOT/'manifest.json').read_bytes())['runtime']+['setup.py','LICENSE','manifest.json']

# These exact wheels also supply their license and native dependency notices.
WHEELS=(
    ('pynacl-1.6.2-cp38-abi3-macosx_10_10_universal2.whl',
     'c949ea47e4206af7c8f604b8278093b674f7c79ed0d4719cc836902bf4517465',
     'be/7b/4845bbf88e94586ec47a432da4e9107e3fc3ce37eb412b1398630a37f7dd'),
    ('pynacl-1.6.2-cp38-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64.whl',
     '22de65bb9010a725b0dac248f353bb072969c94fa8d6b1f34b87d7953cf7bbe4',
     '7f/81/d60984052df5c97b1d24365bc1e30024379b42c4edcd79d2436b1b9806f2'),
    ('pynacl-1.6.2-cp38-abi3-win_amd64.whl',
     '62985f233210dee6548c223301b6c25440852e13d59a8b81490203c3227c5ba0',
     '41/ad/334600e8cacc7d86587fe5f565480fde569dfb487389c8e1be56ac21d8ac'),
    ('cffi-2.1.1-cp313-cp313-macosx_11_0_arm64.whl',
     '19ee6127ee34de7d83ce3d371ebc5ed91addbdcc39f9ab15ce4eb35a4e534971',
     '55/41/4c7042f317b9217502988f0873af87e16ad606dc20f84e546e3e6ce9764c'),
    ('cffi-2.1.1-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.whl',
     'a931079504ecc49efed7744c476a5c343a92fabf66dec2db95edb1b2fdc770e2',
     '95/95/86342356ff5953b3fb06f7ef7c5bee212d45e770abc7218d451b9148313c'),
    ('cffi-2.1.1-cp313-cp313-win_amd64.whl',
     '1aa5645c30469b09530c4ebca77ebf8f17618293c58f8549cb1a543a50236e7d',
     '60/a6/8b149b2c3f2e11aaa1618ef64500b45f50f22c57a977a4dff1aff1f91042'),
    ('pycparser-3.12-py3-none-any.whl',
     'a076f3f489b39b43ed13563a1dafe42447445bec2e294154ec5c57fcdda4c85e',
     'b6/ae/315bbeee126a769cbde43cf4908acb4b40408d8bf8bbf334dd7368d8dadf'),
)

def wheels(platform):
    tag={'mac':'macosx','linux':'manylinux','windows':'win_amd64'}[platform]
    return [(name,digest,'https://files.pythonhosted.org/packages/'+prefix+'/'+name)
            for name,digest,prefix in WHEELS if tag in name or name.endswith('-none-any.whl')]

def asset(path,url,digest):
    if not path.exists():
        with urllib.request.urlopen(url,timeout=90) as response,path.open('xb') as out:
            shutil.copyfileobj(response,out)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('Checksum mismatch '+path.name)
    return path

def package(platform,cache,out):
    if platform=='update':
        with zipfile.ZipFile(out/'TrailHistory-update.zip','w',zipfile.ZIP_DEFLATED) as z:
            for f in FILES:z.write(ROOT/f,f)
        return
    name,arch,scanner,py_sha,scan_sha=PLATFORMS[platform]
    py=asset(cache/(platform+'.tgz'),'https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-'+arch+'-install_only_stripped.tar.gz',py_sha)
    leak=asset(cache/scanner,'https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_'+scanner,scan_sha)
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)/'TrailHistory'
        folder.mkdir()
        for f in FILES+['selftest.py','README.md','AGENT_GUIDE.md']:shutil.copyfile(ROOT/f,folder/f)
        for filename,digest,url in wheels(platform):
            with zipfile.ZipFile(asset(cache/filename,url,digest)) as wheel:
                wheel.extractall(folder/'vault-libs-1')
        # Ship the scanner binary and its license only, never credential examples from docs.
        if platform=='windows':
            with tarfile.open(py) as archive:archive.extractall(folder,filter='data')
            with zipfile.ZipFile(leak) as z:z.extractall(folder/'scanner',members=['LICENSE','gitleaks.exe'])
            (folder/'TrailHistory.cmd').write_bytes(b'@echo off\r\ncd /d "%~dp0"\r\n"python\\python.exe" -IB launcher.py\r\nif errorlevel 1 pause\r\n')
            shutil.make_archive(str(out/('TrailHistory-'+name)),'zip',tmp,'TrailHistory')
        else:
            with tarfile.open(leak) as archive:archive.extractall(folder/'scanner',members=[archive.getmember(n) for n in ('LICENSE','gitleaks')],filter='data')
            (folder/'scanner/gitleaks').chmod(0o755)
            def metadata(info):
                info.uid=info.gid=info.mtime=0
                info.uname=info.gname=''
                info.pax_headers={}
                return info
            if platform=='mac':
                spec=importlib.util.spec_from_file_location('mac_bundle',ROOT/'mac_bundle.py')
                module=importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                bundle=module.build(folder,py,json.loads((ROOT/'manifest.json').read_bytes())['version'])
                def portable(info):
                    info=metadata(info)
                    if info.issym():info.mode=0o775
                    elif info.isdir() or info.mode&0o111:info.mode=0o755
                    else:info.mode=0o644
                    return info
                with tarfile.open(out/('TrailHistory-'+name+'.tar.gz'),'w:gz') as archive:
                    archive.add(bundle,arcname=bundle.name,filter=portable)
                return
            launch=folder/'TrailHistory.sh'
            launch.write_text('#!/bin/sh\nset -eu\ncd "$(dirname "$0")"\nexec ./python/bin/python3.13 -IB launcher.py\n')
            launch.chmod(0o755)
            with tarfile.open(out/('TrailHistory-'+name+'.tar.gz'),'w:gz') as archive:
                archive.add(folder,arcname='TrailHistory',filter=metadata)
                # Keep Linux terminfo names distinct even on case-insensitive hosts.
                # Stream the pinned runtime into the target tarball without staging files.
                with tarfile.open(py) as source:
                    for original in source:
                        item=copy.copy(original)
                        if (not (item.isfile() or item.issym()) or not item.name.startswith('python/')
                                or posixpath.normpath(item.name)!=item.name):
                            raise ValueError('Unexpected Python package entry')
                        if item.issym():
                            target=posixpath.normpath(posixpath.join(posixpath.dirname(item.name),item.linkname))
                            if not target.startswith('python/'):raise ValueError('Unexpected Python symlink')
                        item.name='TrailHistory/'+item.name
                        item.mode&=0o777 if item.issym() else 0o755
                        archive.addfile(metadata(item),source.extractfile(original) if item.isfile() else None)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('platform',choices=[*PLATFORMS,'update'])
    p.add_argument('out',type=Path)
    p.add_argument('--cache',type=Path)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    package(args.platform,args.cache or args.out,args.out)
