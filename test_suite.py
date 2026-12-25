"""Run the repository tests with separate settings, temporary HOME and local bare Git remotes."""
import json,os,shutil,subprocess,sys,tempfile
from pathlib import Path

def main():
    root=Path(__file__).resolve().parent
    scanner=shutil.which('gitleaks')
    if not scanner:raise SystemExit('Install Gitleaks and add it to PATH.')
    with tempfile.TemporaryDirectory() as temp:
        home=Path(temp).resolve()/'sample-account'
        work=home/'suite'
        work.mkdir(parents=True)
        for name in json.loads((root/'manifest.json').read_text())['runtime']+['setup.py','LICENSE','manifest.json']:
            shutil.copyfile(root/name,work/name)
        for test in (root/'tests').glob('test_*.py'):shutil.copyfile(test,work/test.name)
        cfg=dict(root=str(home/'fixture'),python=sys.executable,scanner=str(Path(scanner).resolve()),
                 scope=['pair-lab'],include_top=True,repo='example/fixture',repo_id=101,gh='/usr/bin/false')
        (work/'settings.json').write_text(json.dumps(cfg))
        env=dict(HOME=str(home),PATH=os.environ['PATH'],LC_ALL='en_US.UTF-8')
        return subprocess.run([sys.executable,'-B','-m','unittest','discover','-v'],cwd=work,env=env).returncode

if __name__=='__main__':sys.exit(main())
