"""Run the repository tests with separate settings, temporary HOME and local bare Git remotes."""
import argparse,json,os,re,shutil,subprocess,sys,tempfile,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path

def environment(home):
    env=dict(HOME=str(home),PATH=os.environ['PATH'],LC_ALL='en_US.UTF-8')
    if os.name=='nt':
        env.update({k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATHEXT','COMSPEC') if k in os.environ})
        env.update(USERPROFILE=str(home),TEMP=str(home),TMP=str(home),PYTHONUTF8='1',
                   APPDATA=str(home/'AppData/Roaming'),LOCALAPPDATA=str(home/'AppData/Local'))
    return env

def run(root,scanner,modules):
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
        command=[sys.executable,'-B','-m','unittest','-v',*modules]
        return subprocess.run(command,cwd=work,env=environment(home),stderr=subprocess.STDOUT,stdout=subprocess.PIPE)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('-j','--jobs',type=int,choices=range(1,5),default=min(3,os.cpu_count() or 1))
    jobs=parser.parse_args().jobs
    root=Path(__file__).resolve().parent
    scanner=shutil.which('gitleaks')
    if not scanner:raise SystemExit('Install Gitleaks and add it to PATH.')
    tests=sorted((root/'tests').glob('test_*.py'),key=lambda p:(-p.stat().st_size,p.name))
    if not tests:raise SystemExit('Missing test files')
    # Keep imported fixtures together. Each process gets its own HOME and bare remotes.
    groups=[sorted(p.stem for p in tests[i::jobs]) for i in range(min(jobs,len(tests)))]
    start=time.monotonic()
    failed=False
    count=0
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        workers=[pool.submit(run,root,scanner,group) for group in groups]
        for worker in as_completed(workers):
            result=worker.result()
            sys.stdout.buffer.write(result.stdout)
            sys.stdout.buffer.flush()
            total=re.search(rb'(?m)^Ran (\d+) tests? in ',result.stdout)
            if total:count+=int(total[1])
            if result.returncode or not total or not int(total[1]):failed=True
    outcome='FAIL' if failed else 'PASS'
    print(f'{outcome} {count} tests across {len(tests)} modules in {time.monotonic()-start:.1f}s ({len(groups)} workers)')
    return int(failed)

if __name__=='__main__':sys.exit(main())
