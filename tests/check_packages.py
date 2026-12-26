"""Compare a desktop package to its sources and pinned runtime without extracting."""
import hashlib,json,sys,tarfile,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def check(package,runtime):
    windows=package.suffix=='.zip'
    with zipfile.ZipFile(package) if windows else tarfile.open(package) as built,tarfile.open(runtime) as source:
        expected={m.name:m for m in source}
        names=built.namelist() if windows else built.getnames()
        assert len(names)==len(set(names))
        prefix='TrailHistory/'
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
        manifest=json.loads((ROOT/'manifest.json').read_bytes())
        allowed=set(manifest['runtime'])|{'LICENSE','setup.py','manifest.json','README.md','launcher.py','selftest.py'}
        for name in allowed:assert read(name)==(ROOT/name).read_bytes(),name
        entry='TrailHistory.cmd' if windows else 'TrailHistory.sh' if 'Linux' in package.name else 'TrailHistory.command'
        files={n[len(prefix):] for n in names if n.startswith(prefix) and not n.endswith('/') and
               (windows or not built.getmember(n).isdir())}
        assert files==allowed|got|{entry,'scanner/LICENSE','scanner/gitleaks'+('.exe' if windows else '')}
        if not windows:
            for f in (entry,'scanner/gitleaks','python/bin/python3.13'):
                assert built.getmember(prefix+f).mode&0o100
        print(package.name,'matches',len(got),'runtime entries and',len(allowed),'project files')
if __name__=='__main__':check(*map(Path,sys.argv[1:]))
