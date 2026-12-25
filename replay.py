"""Offline source tree verification. Never run the project's scripts or tests."""
import argparse,shutil,sys,hashlib,json,os,re,subprocess,tempfile
from pathlib import Path

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def require(ok,reason):
    if not ok:raise ValueError(reason)

def verify(folder,output=None,*,executable=None,step=None):
    folder=Path(folder).resolve()
    def file(name):
        require(isinstance(name,str) and re.fullmatch(r'[a-zA-Z0-9_.-]+',name) and name not in ('.','..'),'invalid file name')
        f=folder/name
        require(f.is_file() and not f.is_symlink(),'missing or unsafe file: '+name)
        return f
    manifest=json.loads(file('SHA256.json').read_text(encoding='utf-8'))
    for name,checksum in manifest.items():
        require(digest(file(name))==checksum,'checksum mismatch: '+name)
    require({'base.patch','timeline.json','environment.json','replay.py'}<=manifest.keys(),'incomplete manifest')
    obj=json.loads(file('timeline.json').read_text(encoding='utf-8'))
    require(obj['source_replay'] and obj['steps'] and obj['base'],'missing baseline')
    if executable is None:
        executable='/usr/bin/git' if sys.platform=='darwin' else next(
            (str(Path(d)/('git.exe' if os.name=='nt' else 'git')) for d in os.get_exec_path()
             if Path(d).is_absolute() and (Path(d)/('git.exe' if os.name=='nt' else 'git')).is_file()),None)
    require(executable and Path(executable).is_absolute(),'Git missing from PATH')
    env={k:os.environ[k] for k in ('PATH','SYSTEMROOT','WINDIR','TEMP','TMP') if k in os.environ}
    with tempfile.TemporaryDirectory() as td:
        cwd=Path(td).resolve()
        def git(*args,stdin=None):
            return subprocess.check_output([executable,'-c','core.hooksPath='+os.devnull,
                '-c','core.precomposeunicode=false','-c','core.autocrlf=false',*args],input=stdin,cwd=cwd,
                env=env|{'HOME':td,'GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1','GIT_ATTR_NOSYSTEM':'1'},
                timeout=120).decode().strip()
        git('init','--quiet','--template=')
        git('read-tree','--empty')
        def apply(name,tree):
            if name:
                require(name in manifest and name.endswith('.patch'),'unlisted patch')
                data=file(name).read_bytes()
                if data:git('apply','--cached','--whitespace=nowarn','-',stdin=data)
            require(git('write-tree')==tree,'tree mismatch: '+str(name))
        apply('base.patch',obj['base_tree'])
        previous=obj['base']
        require(step is None or 0<=step<=len(obj['steps']),'step outside range')
        selected=obj['base_tree'] if step==0 else obj['steps'][(step or len(obj['steps']))-1]['tree']
        for item in obj['steps']:
            require(item['parent']==previous and not item.get('unconfirmed'),'discontinuous history')
            apply(item.get('patch'),item['tree'])
            previous=item['commit']
        require(previous==obj['head'],'head mismatch')
        if output:
            git('read-tree',selected)
            output=Path(output).resolve()
            require(not output.exists(),'choose a new output directory')
            require(all(line.startswith(('100644 ','100755 ')) for line in git('ls-files','-s').splitlines()),'non-regular file')
            output.mkdir(mode=0o700)
            git('checkout-index','--all','--prefix='+output.as_posix()+'/')
    return len(obj['steps'])

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Verify archived source snapshots offline')
    parser.add_argument('--from-dir',type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument('--out',type=Path,help='also materialize final sources in a new directory')
    parser.add_argument('--step',type=int,help='restore after this step, 0 for baseline')
    args=parser.parse_args()
    if args.step is not None and not args.out:parser.error('--step requires --out')
    print('Verified baseline and',verify(args.from_dir,args.out,step=args.step),'source trees. Project tests were not run.')
