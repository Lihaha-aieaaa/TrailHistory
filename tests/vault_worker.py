"""Run the installed watcher through an interrupted, project-scoped backup. No real HOME."""
import datetime,json,os,shutil,sqlite3,subprocess,sys,tempfile,time
from pathlib import Path
from contextlib import closing

def run(base,src):
    home=base/'demo user'
    home.mkdir()
    store=home/'.local/share/trail-history'
    project=base/'project'
    project.mkdir()
    other=base/'project two'
    other.mkdir()
    for root in (project,other):(root/'main.py').write_text('n=1')
    runtime=src/('python/python.exe' if os.name=='nt' else 'python/bin/python3.13')
    binary=runtime if runtime.exists() else sys.executable
    scanner=src/'scanner'/('gitleaks.exe' if os.name=='nt' else 'gitleaks')
    env={k:os.environ[k] for k in ('PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','LANG') if k in os.environ}
    env.update(HOME=str(home),USERPROFILE=str(home),TMPDIR=str(base),TEMP=str(base),TMP=str(base),
               APPDATA=str(home/'AppData/Roaming'),XDG_CONFIG_HOME=str(home/'.config'),XDG_DATA_HOME=str(home/'.local/share'))
    def cmd(*args,input='',cwd=project):
        result=subprocess.run([binary,'-IB',*args],env=env,cwd=cwd,capture_output=True,input=input.encode(),timeout=65)
        if result.returncode:raise RuntimeError(result.stderr.decode()[-360:])
        return result.stdout.decode().strip()
    def cli(*args,**kw):return cmd(store/'recorder.py',*args,**kw)
    cmd(src/'setup.py','install',project,'--scanner',str(scanner) if scanner.is_file() else shutil.which('gitleaks'),
        '--scope','main.py','--codex','--no-start')
    cli('projects','add','second',other,'--scope','main.py','--codex')
    def local(text,*args,input=''):
        return cmd('-c','import sys\nsys.path.insert(0,sys.argv[1])\nimport recorder as r\n'+text,store,*args,input=input)
    recovery=local("""import secrets
v=r.extension('vault_store')
key=secrets.token_hex(18)
v.create(r,key,automatic=True,approved=True)
print(key)""")
    logs=home/'.codex/sessions'
    logs.mkdir(parents=True)
    def issue(sid,root):
        def event(kind,**data):
            stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
            return json.dumps(dict(timestamp=stamp,type=kind,payload=data))+'\n'
        path=logs/('rollout-demo-'+sid+'.jsonl')
        path.write_text(event('session_meta',id=sid,cwd=str(root),source='cli'),encoding='utf-8')
        data=dict(cwd=str(root),session_id=sid,turn_id='t1',transcript_path=str(path))
        ask='Check the local parser for '+sid
        cli('codex',cwd=root,input=json.dumps(dict(data,prompt=ask,hook_event_name='UserPromptSubmit')))
        with path.open('a',encoding='utf-8') as out:
            for kind,value in (('UserMessage',ask),('AgentMessage','Reply '+sid)):
                out.write(event('event_msg',type='item_completed',thread_id=sid,turn_id='t1',
                           item=dict(type=kind,content=[dict(type='text',text=value)])))
        cli('codex',cwd=root,input=json.dumps(dict(data,hook_event_name='Stop')))
        return path
    issue('off',other)
    path=issue('active',project)
    db=store/'discussion-backups/store.sqlite'
    def count(table):
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as con:
            return con.execute('SELECT count(*) FROM '+table).fetchone()[0]
    def schedule(at):
        with closing(sqlite3.connect(db.as_uri()+'?mode=rw',uri=True)) as con,con:
            changed=con.execute('UPDATE jobs SET at=?',(at,)).rowcount
            assert changed==1
    assert count('jobs')==1 and count('copies')==0
    # Startup on a busy runner can outlast the normal five-second queue delay.
    schedule(int(time.time())+3600)
    proc=subprocess.Popen([binary,'-IB',store/'recorder.py','watch'],cwd=project,env=env)
    try:
        end=time.monotonic()+18
        while not (store/'heartbeat.json').is_file():
            assert time.monotonic()<end and proc.poll() is None
            time.sleep(.1)
    finally:
        proc.kill()
        proc.wait(timeout=15)
    assert count('jobs')==1 and count('copies')==0
    schedule(0)
    cli('start')
    try:
        end=time.monotonic()+55
        while count('copies')!=1 or count('jobs')!=0:
            if time.monotonic()>end:raise RuntimeError('Backup did not finish')
            time.sleep(.25)
        path.unlink()
        items=json.loads(cli('projects','list','--json'))
        assert items[0]['discussionBackup']['total']==1 and items[1]['discussionBackup']['state']=='off'
        assert not (store/'projects/second/discussion-backups').exists()
        assert not (store/'backup.issue').exists()
        local("""v=r.extension('vault_store')
record=v.restore(r,v.entries(r)[0]['uid'],input())
assert record['rows']==[['user','Check the local parser for active'],['assistant','Reply active']]""",input=recovery+'\n')
    finally:cli('stop')
    cmd(src/'setup.py','upgrade')
    local("""v=r.extension('vault_store')
assert v.restore(r,v.entries(r)[0]['uid'],input())['agent']=='codex'""",input=recovery+'\n')
    cmd(src/'setup.py','uninstall')
    print('Real worker restart, encrypted turn after deletion, second project isolation and upgrade OK')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp).resolve(),Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parents[1])
