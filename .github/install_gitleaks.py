"""Stage the pinned release scanner on an ephemeral GitHub runner."""
import os,sys,tarfile,zipfile
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from package_release import PLATFORMS,asset

def install(root,platform):
    _,_,suffix,_,sha=PLATFORMS[platform]
    url='https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_'+suffix
    source=asset(root/suffix,url,sha)
    dest=root/'scanner'
    dest.mkdir()
    win=platform=='windows'
    tool=dest/('gitleaks.exe' if win else 'gitleaks')
    with zipfile.ZipFile(source) if win else tarfile.open(source) as archive:
        tool.write_bytes(archive.read(tool.name) if win else archive.extractfile(tool.name).read())
    tool.chmod(0o755)
    return dest

if __name__=='__main__':
    platform={'win32':'windows','darwin':'mac','linux':'linux'}[sys.platform]
    folder=install(Path(os.environ['RUNNER_TEMP']),platform)
    with open(os.environ['GITHUB_PATH'],'a',encoding='utf-8') as out:print(folder,file=out)
