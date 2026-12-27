"""Exercise real local Git, project hook commands and CommonTraces without real account data."""
import importlib.util,json,os,shutil,subprocess,sys,tempfile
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
    if os.environ.get('CI'):assert gh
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
                  workspacePaths=[str(project)],hookEventName=event,lastUserInput='Inspect sample')|kw
        hook=entries[event][0]
        cmd=hook['hooks'][0]['command'] if 'hooks' in hook else hook['command']
        assert subprocess.check_output(cmd,shell=True,cwd=project,input=json.dumps(data).encode()).strip()==b'{}'
    fire('PreInvocation',invocationNum=0)
    fire('PreInvocation',invocationNum=1)
    (project/'demo.py').write_text('x=2')
    fire('PostToolUse',toolCall={'name':'run_command','args':{'CommandLine':'node --test'}},result='Command exited with code 3.\nsecret output')
    fire('PreInvocation',invocationNum=0,conversationId='child-id',lastUserInput='omit subagent prompt')
    fire('Stop',conversationId='child-id')
    fire('Stop')
    links=[json.loads(p.read_bytes()) for p in (store/'links').glob('*.json')]
    assert len(links)==2 and any(x['edge']=='unresolved' and x['mode']=='subagent' and not x['parent_round'] for x in links),links
    assert all(x.get('closed') for x in links)
    log=r.git('log','--format=%B','main')
    assert log.count('Inspect sample')==1 and 'omit subagent prompt' not in log and 'secret output' not in log and 'exit=3' in log,log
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
    link=dict(agent='codex',session=sid,round='0123456789',time=12345,closed=True)
    (store/'links').mkdir(exist_ok=True)
    r.write(store/'links'/(link['round']+'.json'),link)
    assert share.locate(r,link)==file
    assert share.cli('check',str(file))['allowed']
    print('CommonTraces 0.4.9 include, list and check OK')
    if os.environ.get('TEST_MODEL_ENV'):
        cache=home/'.cache/commontraces'
        cache.mkdir(parents=True,exist_ok=True)
        (cache/'model-env').symlink_to(os.environ['TEST_MODEL_ENV'])
        os.environ['COMMONTRACES_GITLEAKS']=str(r.SCANNER)
        folder=share.prepare(r,store/'share',file,link['round'])
        assert share.validate(r,folder,file)[0][0]==share.digest(file)
        print('Real local model, no images and Gitleaks OK')
        # Re-enter the pinned CLI on a local STS file. Stop at its transport
        # boundary and check the exact text that would reach a draft.
        cleaned=folder/'trace.cleaned.jsonl'
        raw=file.read_bytes()
        before=cleaned.read_text(encoding='utf-8')
        assert before.count('synthetic')==2
        index=r.extension('privacy_search').Index()
        review=share.redact_local(r,link,folder,['synthetic'],index=index)
        assert review['masked']==2 and file.read_bytes()==raw
        rechecked=share.inspect_copy(r,link,folder)
        assert rechecked['masked']==0 and rechecked['aliases']==2
        public=cleaned.read_text(encoding='utf-8')
        assert public==before.replace('synthetic','[TH_LOCAL_1]')
        ct=module('commontraces',share.LOCAL.parent)
        ct.KEEP_IMAGES=False
        def reject(*args,**kwargs):
            raise AssertionError('unexpected network request')
        class Verified(Exception):pass
        def stop(site,token,content,title,notes,outcome,**options):
            assert content==public and 'synthetic' not in content
            assert title=='Check local copy' and notes=='Local example' and outcome=='unsure'
            assert not options.get('anonymous') and not options.get('auto')
            raise Verified
        with (patch.object(ct.urllib.request,'urlopen',reject),patch.object(ct,'call',reject),
             patch.object(ct,'publish_draft',reject),patch.object(ct,'upload_draft',stop)):
            try:
                ct.upload_one('https://example.invalid','',str(cleaned),interactive=False,yes=True,
                              title='Check local copy',notes='Local example',outcome='unsure',out=lambda _:None)
            except Verified:pass
            else:raise AssertionError('CLI did not accept the reviewed copy')
        assert file.read_bytes()==raw and cleaned.read_text(encoding='utf-8')==public
        print('Local masks preserved exactly up to the CLI draft transport boundary OK')
    # Exercise the same manual draft gate with no server or real session.
    folder=store/'share/0123456789-sample'
    folder.mkdir(parents=True)
    clean=folder/'trace.cleaned.jsonl'
    clean.write_text(''.join(json.dumps({'message':{'role':role,'content':'示例'}},ensure_ascii=False)+'\n'
                             for role in ('user','assistant')),encoding='utf-8')
    r.write(folder/'trace.review.json',dict(session=str(file),cleaned=str(clean),pictures=None,
        unsure=[],secret_lines=[],model=dict(ran=True),gitleaks=dict(ran=True)))
    r.write(folder/'checks.json',share.validate(r,folder,file)[0])
    meta=dict(title='测试 sample',notes='验证 Windows 草稿',outcome='unsure')
    sent=[]
    def local(cmd,*args):
        if cmd=='whoami':return dict(logged_in=True,name='fixture-user',site=share.SITE)
        if cmd=='upload':
            assert '--no-images' in args and not set(args)&{'--anonymous','--publish','--force'}
            sent.append(1)
            return dict(uploaded=True,images=0,anonymous=False,review_url='https://commontraces.org/draft/fixture')
        if cmd=='folders':return rules
        if cmd=='list':return [dict(harness='codex',path=str(file),folder=str(project))]
        if cmd=='check':return dict(allowed=True,path=str(file),folder=str(project))
        if cmd in ('model','gitleaks'):return dict(installed=True)
        raise AssertionError(cmd)
    def submit(confirm):
        return share.draft(r,link,folder,meta,confirm)
    def yes(prompt):return 'DRAFT '+prompt.split()[-2]
    with patch.object(share,'cli',local):
        def revoke(prompt):
            rules['exclude']=[str(project)]
            return yes(prompt)
        for answer in [lambda text:'',revoke]:
            try:submit(answer)
            except ValueError:pass
            else:raise AssertionError('confirmation bypassed')
        assert not sent
        rules['exclude']=[]
        assert submit(yes).endswith('/fixture') and sent==[1]
        clean.write_bytes(clean.read_bytes()+b' ')
        try:submit(yes)
        except ValueError:pass
        else:raise AssertionError('modified draft accepted')
        assert sent==[1]
    print('Draft confirmation, revocation, no images and tamper checks OK')
    subprocess.run([*setup,'uninstall'],check=True)
    assert json.loads(ag.read_bytes())=={'existing':{'enabled':False}}
    assert not (project/'.gemini/settings.json').exists()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:run(Path(tmp).resolve())
