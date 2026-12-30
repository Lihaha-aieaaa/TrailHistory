"""Compare a desktop package to its sources and pinned runtime without extracting."""
import hashlib,json,plistlib,sys,tarfile,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def project_files():
    """Use the checkout, never the archive under test, as the expected inventory."""
    manifest=json.loads((ROOT/'manifest.json').read_bytes())
    return set(manifest['runtime'])|{'LICENSE','setup.py','manifest.json','README.md','AGENT_GUIDE.md','selftest.py'}

def check(package,runtime):
    windows=package.suffix=='.zip'
    with zipfile.ZipFile(package) if windows else tarfile.open(package) as built,tarfile.open(runtime) as source:
        expected={m.name:m for m in source}
        names=built.namelist() if windows else built.getnames()
        assert len(names)==len(set(names))
        mac='macOS' in package.name
        contents='TrailHistory.app/Contents/'
        prefix=contents+'Resources/TrailHistory/' if mac else 'TrailHistory/'
        if mac:
            other={n for n in names if not n.startswith(prefix) and not built.getmember(n).isdir()}
            assert other=={contents+n for n in ('Info.plist','MacOS/TrailHistory','Resources/TrailHistory.icns','Resources/Route.png','_CodeSignature/CodeResources')},other
            info=plistlib.loads(built.extractfile(contents+'Info.plist').read())
            assert info['CFBundleExecutable']=='TrailHistory' and info['CFBundlePackageType']=='APPL'
            sys.path.insert(0,str(ROOT))
            import mac_bundle
            manifest=json.loads((ROOT/'manifest.json').read_bytes())
            assert (info['TrailHistoryVersion'],info['TrailHistoryBuild'])==(manifest['version'],manifest['build'])
            assert (info['CFBundleShortVersionString'],info['CFBundleVersion'])==mac_bundle.versions(
                manifest['version'],manifest['build'])
            assert built.getmember(contents+'MacOS/TrailHistory').mode&0o100
            assert built.extractfile(contents+'Resources/TrailHistory.icns').read(4)==b'icns'
        else:assert all(n=='TrailHistory' or n.startswith(prefix) for n in names)
        got={n[len(prefix):] for n in names if n.startswith(prefix+'python/') and not n.endswith('/') and
             (windows or not built.getmember(n).isdir())}
        assert expected.keys()==got,'Missing or additional Python files'
        def read(name):
            if windows:return built.read(prefix+name)
            return built.extractfile(prefix+name).read()
        for name,item in expected.items():
            if not windows:
                other=built.getmember(prefix+name)
                assert other.type==item.type and other.linkname==item.linkname,name
                assert other.mode==(item.mode & (0o777 if item.issym() else 0o755)),name
            if item.isfile():
                assert hashlib.sha256(read(name)).digest()==hashlib.sha256(source.extractfile(item).read()).digest(),name
        allowed=project_files()
        for name in allowed:assert read(name)==(ROOT/name).read_bytes(),name
        sys.path.insert(0,str(ROOT))
        import package_release
        libraries=set()
        for name,digest,_ in package_release.wheels('mac' if mac else 'windows' if windows else 'linux'):
            wheel=runtime.parent/name
            assert hashlib.sha256(wheel.read_bytes()).hexdigest()==digest
            with zipfile.ZipFile(wheel) as bundle:
                for part in bundle.infolist():
                    if part.is_dir():continue
                    relative='vault-libs-1/'+part.filename
                    assert read(relative)==bundle.read(part),relative
                    libraries.add(relative)
        entries=set() if mac else {'TrailHistory.cmd' if windows else 'TrailHistory.sh'}
        files={n[len(prefix):] for n in names if n.startswith(prefix) and not n.endswith('/') and
               (windows or not built.getmember(n).isdir())}
        assert files==allowed|got|entries|libraries|{'scanner/LICENSE','scanner/gitleaks'+('.exe' if windows else '')}
        if not windows:
            for f in (*entries,'scanner/gitleaks','python/bin/python3.13'):
                assert built.getmember(prefix+f).mode&0o100
        print(package.name,'matches',len(got),'runtime entries and',len(allowed),'project files')
if __name__=='__main__':check(*map(Path,sys.argv[1:]))
