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

def local_draft(r,share,link,folder,reviewed,choices):
    """Run the CLI transport against a loopback-only stand-in, never the live service."""
    import threading
    from http.server import BaseHTTPRequestHandler,HTTPServer
    requests=[]
    class Receiver(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,result):
            raw=json.dumps(result).encode()
            self.send_response(200)
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def do_GET(self):
            if self.path!='/api/me':return self.send_error(400)
            self.reply(dict(name='local-fixture',drafts=[],traces=0))
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append((self.path,body))
            if self.path=='/api/upload':
                self.reply(dict(url=site+'/object',headers={},key='fixture'))
            elif self.path=='/api/draft':
                self.reply(dict(id='fixture',review_url='/item/fixture'))
            else:self.send_error(400)
        def do_PUT(self):
            requests.append((self.path,self.rfile.read(int(self.headers['Content-Length']))))
            self.reply({})
    with HTTPServer(('127.0.0.1',0),Receiver) as server:
        site='http://127.0.0.1:'+str(server.server_port)
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        meta=dict(title='Check local copy',notes='Local example',outcome='unsure')
        try:
            with patch.object(share,'SITE',site),patch.dict(os.environ,COMMONTRACES_TOKEN='fixture',
                                                            NO_PROXY='127.0.0.1',no_proxy='127.0.0.1'):
                expected=dict(meta)
                expected['notes']+=' | Models for selected steps | '+choices[0].text
                def approve(prompt):
                    assert expected['notes'] in prompt
                    return 'DRAFT '+prompt.split()[-2]
                url=share.draft(r,link,folder,meta,approve,model_notes=choices)
                assert url==site+'/item/fixture'
                try:share.prepare_draft(r,link,folder,meta)
                except ValueError:pass
                else:raise AssertionError('duplicate draft accepted')
        finally:
            server.shutdown()
            worker.join()
    assert [name for name,_ in requests]==['/api/upload','/object','/api/draft']
    assert requests[0][1]['bytes']==len(reviewed.encode('utf-8'))
    assert requests[1][1]==reviewed.encode('utf-8')
    assert requests[2][1]==dict(expected,kind='trace',key='fixture')
    assert r.extension('sent_reviews').snapshot(r,folder.name,verify=True)
    print('Loopback CLI delivery, exact reviewed content, receipt and duplicate refusal OK')

def review_selection(r,share,link,folder,word):
    """Synthetic selection only. Run the installed stdin tool with no client access."""
    search=r.extension('privacy_search')
    tool=r.extension('review_batch')
    pair=search.open_review(r,folder.name)
    _,_,shown,reader=r.extension('redaction_panel').prepare_view(r,pair)
    line=reader.turns[0]
    packet=tool.selection(reader,str(line),pair[2])
    assert len(packet['items'])==1 and packet['items'][0]['role']=='user'
    try:share.authorize_batch(r,link,folder,reader,shown,packet)
    except ValueError:pass
    else:raise AssertionError('missing user permission accepted')
    guard=share.authorize_batch(r,link,folder,reader,shown,packet,consent=True)
    assert guard() is True
    def run(action,**kwargs):
        data=json.dumps(dict(batch=packet,**kwargs)).encode()
        return json.loads(subprocess.run([sys.executable,'-IB',r.BASE/'recorder.py','mask-tool',action],
            input=data,capture_output=True,timeout=10,check=True).stdout)
    plan=run('locate',matches=[dict(line=line,term=word)])
    assert word not in json.dumps(plan)
    result=run('check',plan=plan)
    assert result['valid'] and not result['applied'] and not result['content_reviewed']
    codes,items=tool.parse(json.dumps(plan),packet)
    terms=[items[code]['term'] for code in codes]
    preview=share.preview_mask(r,folder,reader.body,terms,shown=shown)
    clean=folder/'trace.cleaned.jsonl'
    assert clean.read_bytes()==reader.body.encode() and len(preview['lines'])==2
    review=share.redact_local(r,link,folder,terms,shown=shown,preview_hash=preview['digest'],index=search.Index())
    assert clean.read_bytes()==preview['body'].encode()
    print('Selected text, explicit opt-in, installed mask-tool and exact two-row preview OK')
    return review

def client_drafts(r,share,*,with_model=True):
    """Use the actual local converters on synthetic data in an isolated installation."""
    samples=module('test_trace_samples',SRC/'tests')
    org=r.extension('originals')
    home=Path.home()
    project=r.ROOT
    assert r.HOME.is_relative_to(home) and (home/'test-only').is_file()
    r.write(r.HOME/'sources.enabled',dict(kimi=1,zcode=1))
    ct=module('commontraces',share.LOCAL.parent)
    adapter=r.extension('trace_sources')
    sid='02400000-1234-4000-b000-111111111111'
    paths=org.roots(r)
    files=dict(claude=paths['claude']/'project'/(sid+'.jsonl'),
               gemini=paths['gemini']/'project/chats'/('session-date-'+sid[:8]+'.jsonl'),
               deepseek=paths['deepseek'].parent.parent/org.deepseek_project_key(str(project))/sid/'session.v4.jsonl',
               kimi=paths['kimi-cli']/'sessions/wd_1'/sid/'agents/main/wire.jsonl',
               opencode=paths['opencode'],zcode=paths['zcode'],antigravity=paths['antigravity']/'antigravity-cli/conversations'/(sid+'.db'))
    base_sid=sid
    for n,(agent,path) in enumerate(files.items(),1):
        sid='ses_fixture' if agent=='opencode' else base_sid
        path.parent.mkdir(parents=True,exist_ok=True)
        data=dict(cwd=str(project),session_id=sid,transcript_path=str(path))
        mode='cli'
        key=str(n)*10
        assert not path.exists()
        if agent=='antigravity':
            samples.agy_db(path,project)
            mode='app-cli'
            data['_single_root']=True
        elif agent=='opencode':
            samples.opencode_db(path,sid,project)
            key=r.turn_key(agent,sid,'msg_001')
            mode='app-cli'
            data['_default_db']=True
        elif agent=='zcode':
            samples.zcode_db(path,sid,project)
            key=r.turn_key(agent,sid,'q')
            mode='app-cli'
            st=path.stat()
            data['_original']=dict(kind=agent,cwd='.',since=1,identity=[st.st_dev,st.st_ino])
        elif agent=='kimi':
            key=r.turn_key(agent,sid,'0')
            path.write_bytes(samples.encoded(samples.kimi_wire(project)))
            st=path.stat()
            mode='kimi-cli'
            data['_original']=dict(kind=mode,since=1,identity=[st.st_dev,st.st_ino],cwd='.',
                                   relative=path.relative_to(paths[mode]).as_posix())
        else:
            body=samples.encoded(samples.sample(agent,sid,str(project)))
            if agent=='deepseek' and shutil.which('zstd'):
                line,rest=body.split(b'\n',1)
                body=b''.join(subprocess.check_output(['zstd','-q','-c'],input=b) for b in (line+b'\n',rest))
                path=path.with_suffix('.jsonl.zstd')
            path.write_bytes(body)
        raw=path.read_bytes()
        link=dict(agent=agent,session=sid,round=key,time=100+n,closed=True,mode=mode,edge='root',
                  **org.reference(r,agent,data))
        link.update(confidence='independent',explicit_turn=True)
        if agent=='deepseek':link.update(local_launcher='headless',mode='harness')
        r.write(r.HOME/'links'/(link['round']+'.json'),link)
        # Most fixtures deliberately share a session ID. A different harness must
        # never inherit a prior label, even with matching IDs and project.
        r.snapshot(agent,key,'test','node --check exit=0',metadata_only=True)
        model='示例型号 '+str(n)
        assert r.extension('model_notes').save(r,dict(id=r.head(),value=model,custom=True,previous=''))['status']=='saved'
        choices=r.extension('draft_models').options(r,link)
        client=r.extension('adapters').CLIENTS[agent].title
        entry='environment unknown' if mode=='app-cli' else 'CLI'
        assert len(choices)==1 and choices[0].text==f'{client} / {entry} / main / {model} (user, step)'
        assert share.locate(r,link)==path
        _,_,payload=adapter.read(r,link,path,r.accepts_directory)
        if agent=='antigravity':payload=r.extension('trace_input').antigravity(ct,str(path),payload)
        harness,_,messages=ct.detect_and_convert(payload.decode(),images=False)
        assert harness==adapter.HARNESSES[agent] and {'user','assistant'}<={m['role'] for m in messages}
        assert not any(x in json.dumps(messages) for x in ('omitme','fixture-not-for-export','reasoningContent','attachment'))
        assert path.read_bytes()==raw
        if not with_model:continue
        folder=share.prepare(r,r.HOME/'share',path,link['round'],progress=lambda *a,**kw:None)
        review=share.inspect_copy(r,link,folder)
        assert review['user']==1 and review['assistant'] and not review['blocked']
        if agent in ('deepseek','kimi','antigravity','zcode','opencode'):assert review['pairs']==1 and not review['unmatched']
        text=(folder/'trace.cleaned.jsonl').read_text(encoding='utf-8')
        assert 'parser' in text and not any(x in text for x in
            ('omitme','fixture-not-for-export','reasoningContent','projectHash',str(project),'sessionId',sid,'attachment'))
        assert path.read_bytes()==raw
        print(agent,'original, local model, Gitleaks, no images, visible messages OK',flush=True)
        local_draft(r,share,link,folder,text,choices)
        assert path.read_bytes()==raw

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
    subprocess.run([*setup,'install',project,'--scope','demo.py','--no-start','--codex','--antigravity','--gemini','--claude','--deepseek','--opencode'],check=True)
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
    link=dict(agent='codex',session=sid,round='0123456789',time=12345,closed=True,
              mode='cli',edge='root',confidence='independent',explicit_turn=True)
    (store/'links').mkdir(exist_ok=True)
    r.write(store/'links'/(link['round']+'.json'),link)
    r.snapshot('codex',link['round'],'test','node --check exit=0',metadata_only=True)
    label=dict(id=r.head(),value='Orion-7',custom=True,previous='')
    assert r.extension('model_notes').save(r,label)['status']=='saved'
    choices=r.extension('draft_models').options(r,link)
    assert len(choices)==1 and 'Orion-7' in choices[0].text
    assert share.locate(r,link)==file
    assert share.cli('check',str(file))['allowed']
    print('CommonTraces 0.4.9 include, list and check OK')
    if os.environ.get('TEST_MODEL_ENV'):
        cache=share.MODEL_CACHE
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
        review=review_selection(r,share,link,folder,'synthetic')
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
        local_draft(r,share,link,folder,public,choices)
        assert file.read_bytes()==raw
    (home/'test-only').touch()
    client_drafts(r,share,with_model=bool(os.environ.get('TEST_MODEL_ENV')))
    print('Selected originals converted in memory without attachments OK')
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
            assert args[args.index('--notes')+1]=='验证 Windows 草稿 | Models for selected steps | Codex / CLI / main / Orion-7 (user, step)'
            sent.append(1)
            return dict(uploaded=True,images=0,anonymous=False,id='fixture',review_url='https://commontraces.org/draft/fixture')
        if cmd=='folders':return rules
        if cmd=='list':return [dict(harness='codex',path=str(file),folder=str(project))]
        if cmd=='check':return dict(allowed=True,path=str(file),folder=str(project))
        if cmd in ('model','gitleaks'):return dict(installed=True)
        raise AssertionError(cmd)
    def submit(confirm):
        return share.draft(r,link,folder,meta,confirm,model_notes=choices)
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
