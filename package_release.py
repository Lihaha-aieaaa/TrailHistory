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
