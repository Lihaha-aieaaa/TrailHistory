"""Exercise real local Git, project hook commands and CommonTraces without real account data."""
import importlib.util,json,os,shutil,subprocess,sys,tempfile,contextlib
from unittest.mock import patch
from pathlib import Path
SRC=Path(__file__).resolve().parents[1]

def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path/(name+'.py'))
    mod=importlib.util.module_from_spec(spec)
    sys.modules[name]=mod
    spec.loader.exec_module(mod)
    return mod

def run(base):
    home=base/'test account'
    project=base/'sample 目录'
    home.mkdir()
    project.mkdir()
    (project/'demo.py').write_text('x=1')
    (project/'.agents').mkdir()
    ag=project/'.agents/hooks.json'
    ag.write_text('{"existing":{"enabled":false}}')
    store=home/'.local/share/trail-history'
    env=dict(HOME=str(home),USERPROFILE=str(home),APPDATA=str(home/'AppData/Roaming'),
             LOCALAPPDATA=str(home/'AppData/Local'),TEMP=str(base),TMP=str(base),TMPDIR=str(base),
             XDG_CONFIG_HOME=str(home/'.config'),XDG_CACHE_HOME=str(home/'.cache'))
    os.environ.update(env)
    for k in list(os.environ):
        if k.startswith(('COMMONTRACES_','GITHUB_','GH_','CODEX_')):del os.environ[k]
    setup=[sys.executable,'-IB',SRC/'setup.py']
    subprocess.run([*setup,'install',project,'--scope','demo.py','--no-start','--antigravity','--gemini'],check=True)
    r=module('recorder',store)
    remote=r.extension('remote')
    # A real Windows path with spaces crosses Git's shell boundary.
    gh=shutil.which('gh')
    if gh:
        result=subprocess.run([r.GIT,'-c','credential.helper=','-c',remote.helper(gh),'credential','fill'],
            input=b'protocol=https\nhost=github.com\n\n',env=dict(os.environ,GH_TOKEN='fixture-value',
            GIT_TERMINAL_PROMPT='0',GH_CONFIG_DIR=str(home/'gh'),GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1'),
            capture_output=True,timeout=20)
        assert b'password=fixture-value' in result.stdout,result.stderr
        print('GitHub CLI credential helper OK')
    repo='example/fixture'
    info=dict(id=23,private=True,visibility='private',full_name=repo,permissions={'push':True},archived=False)
    def api(exe,path,*args):
        if path=='user':return {'login':'example'}
        if path=='user/repos':
            assert 'private=true' in args and 'auto_init=false' in args
            return info
        assert path=='repos/'+repo
        return info
    with patch.object(remote,'api',api),patch.object(remote,'executable',return_value=gh or 'gh'):
        assert remote.create('gh',repo)==23
        remote.configure({},repo,23)
    for bad in [dict(private=False),dict(id=24),dict(visibility='public'),dict(archived=True),dict(permissions={})]:
        try:remote.verify(info|bad,repo,23)
        except RuntimeError:pass
        else:raise AssertionError(bad)
    bare=base/'remote.git'
    r.execute([r.GIT,'init','--bare','-b','main',str(bare)])
    r.REPO=repo;r.REPO_ID=23;r.URL=bare.as_uri()
    real=r.execute
    def mock(cmd,*a,**kw):
        if cmd[1]=='api':return json.dumps(info)
        return real(cmd,*a,**kw)
    r.execute=mock
    remote.empty(r)
    r.sync()
    assert r.git('rev-parse','main',repo=bare)==r.head()
    try:remote.empty(r)
    except ValueError:pass
    else:raise AssertionError('accepted nonempty remote')
    entries=json.loads(ag.read_bytes())['trail-history']
    def fire(event,**kw):
        data=dict(conversationId='main-id',rootConversationId='main-id',cwd=str(project),
                  workspacePaths=[str(project)],hookEventName=event,lastUserInput='Inspect sample',**kw)
        hook=entries[event][0]
        cmd=hook['hooks'][0]['command'] if 'hooks' in hook else hook['command']
        assert subprocess.check_output(cmd,shell=True,cwd=project,input=json.dumps(data).encode()).strip()==b'{}'
    fire('PreInvocation',invocationNum=0)
    fire('PreInvocation',invocationNum=1)
    (project/'demo.py').write_text('x=2')
    fire('PostToolUse',toolCall={'name':'run_command','args':{'CommandLine':'node --test'}},result='Command exited with code 3.\nsecret output')
    fire('Stop')
    log=r.git('log','--format=%B','main')
    assert log.count('Inspect sample')==1 and 'secret output' not in log and 'exit=3' in log,log
    info['private']=False
    try:r.sync()
    except RuntimeError:pass
    else:raise AssertionError('allowed public')
    assert r.git('rev-parse','main',repo=bare)!=r.head()
    info['private']=True
    r.sync()
    assert r.git('rev-parse','main',repo=bare)==r.head()
    print('Private gate, local push and Antigravity native events OK')
    share=r.extension('share')
    share.install(remote.fetch)
    share.cli('include',str(project))
    rules=share.cli('folders')
    assert share.permitted(project/'sub',rules),rules
    assert not share.permitted(project/'private',dict(rules,exclude=[str(project/'private')]))
    assert not share.permitted(base/'other',rules)
    if os.name=='nt':
        assert share.permitted(project,dict(include=[project.as_posix().upper()]))
    sessions=r.SESSIONS/'2026/01/02'
    sessions.mkdir(parents=True)
    sid='02400000-1234-4000-b000-111111111111'
    file=sessions/('rollout-2026-01-02T01-02-03-'+sid+'.jsonl')
    rows=[dict(type='session_meta',payload=dict(cwd=str(project),id=sid,source='cli'))]
    for role in ('user','assistant'):
        rows.append(dict(type='response_item',payload=dict(type='message',role=role,content=[
            dict(type='input_text' if role=='user' else 'output_text',text='Please test this synthetic sample using node test.')])))
    file.write_text(''.join(json.dumps(a,ensure_ascii=False)+'\n' for a in rows),encoding='utf-8')
    link=dict(agent='codex',session=sid,round='0123456789')
    assert share.locate(project,r.SESSIONS,link)==file
    assert share.cli('check',str(file))['allowed']
    print('CommonTraces 0.4.9 include, list and check OK')
    subprocess.run([*setup,'uninstall'],check=True)
    assert json.loads(ag.read_bytes())=={'existing':{'enabled':False}}
    assert not (project/'.gemini/settings.json').exists()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:run(Path(tmp).resolve())
