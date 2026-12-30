"""Real OpenCode CLI + local fixed provider. No user profile, login or remote service."""
import importlib.util,json,os,shutil,subprocess,sys,tempfile,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
SRC=Path(__file__).resolve().parents[1]

def clients():
    spec=importlib.util.spec_from_file_location('clients',SRC/'tests/clients.py')
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

CODEX='codex exec --skip-git-repo-check -s read-only "Verify Codex fixture"'

class Local(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        if self.path=='/v1/responses':return clients().Local.do_POST(self)
        if self.path!='/v1/chat/completions':return self.send_error(404)
        request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        names={i['function']['name'] for i in request.get('tools',[])}
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        def emit(delta,finish=None):
            obj=dict(id='sample',created=int(time.time()),object='chat.completion.chunk',model='fixture',
                     choices=[dict(index=0,delta=delta,finish_reason=finish)])
            self.wfile.write(b'data: '+json.dumps(obj).encode()+b'\n\n')
        emit(dict(role='assistant',content=''))
        tool=self.server.action
        if tool in names:
            self.server.action=None
            args=(dict(command=self.server.command,description='Check the JavaScript parser')
                  if tool in ('bash','shell') else dict(prompt='Independently check demo.js.',description='Check parser',subagent_type='general'))
            if tool=='subagent':args['agent']=args.pop('subagent_type')
            fn=dict(name=tool,arguments=json.dumps(args))
            emit(dict(tool_calls=[dict(index=0,id='call_local_'+str(self.server.attempt),type='function',function=fn)]))
            emit({},'tool_calls')
        else:
            emit(dict(content='The parser check has finished.'))
            emit({},'stop')
        self.wfile.write(b'data: [DONE]\n\n')
        self.wfile.flush()

def exercise(exe,base,server,codex=None):
    home=base/'trial user'
    project=base/'sample project'
    project.mkdir()
    config=home/'.config/opencode/opencode.json'
    config.parent.mkdir(parents=True)
    store=home/'.local/share/trail-history'
    env={k:os.environ[k] for k in ('PATH','SYSTEMROOT','WINDIR','PATHEXT','COMSPEC','SHELL') if k in os.environ}
    env.update(HOME=str(home),USERPROFILE=str(home),APPDATA=str(home/'AppData/Roaming'),
               LOCALAPPDATA=str(home/'AppData/Local'),XDG_CONFIG_HOME=str(home/'.config'),
               XDG_CACHE_HOME=str(home/'.cache'),XDG_DATA_HOME=str(home/'.local/share'),
               XDG_STATE_HOME=str(home/'.local/state'),TEMP=str(base),TMP=str(base),TMPDIR=str(base),
               OPENCODE_CONFIG=str(config),OPENCODE_DISABLE_AUTOUPDATE='1',OPENCODE_DISABLE_MODELS_FETCH='1',
               OPENCODE_DISABLE_LSP_DOWNLOAD='1',OPENCODE_DISABLE_EXTERNAL_SKILLS='1',
               OPENCODE_DISABLE_DEFAULT_PLUGINS='1',OPENCODE_DISABLE_CLAUDE_CODE='1',DO_NOT_TRACK='1',
               npm_config_offline='true',npm_config_audit='false',npm_config_update_notifier='false',LANG='en_US.UTF-8')
    def cmd(*args):
        p=subprocess.run(args,cwd=project,env=env,capture_output=True,input=b'',timeout=55)
        if p.returncode:raise RuntimeError((p.stdout+p.stderr)[-1200:].decode(errors='replace'))
        return p.stdout.decode(errors='replace')
    url='http://127.0.0.1:'+str(server.server_port)
    provider=dict(npm='@ai-sdk/openai-compatible',name='Local',options=dict(baseURL=url+'/v1'),
                  models=dict(fixture=dict(name='fixture',limit=dict(context=64000,output=500))))
    allowed={'*':'deny','node --check demo.js':'allow'}
    if codex:
        allowed[CODEX]='allow'
        cfg=home/'.codex'
        cfg.mkdir()
        env.update(CODEX_HOME=str(cfg),PATH=str(Path(codex).parent)+os.pathsep+env['PATH'])
    version=cmd(exe,'--version').strip()
    v2=version.startswith('opencode v2.')
    if v2 and codex:raise ValueError('Cross-client shell correlation needs OpenCode v1 call IDs')
    cfg_data=dict(provider=dict(trial=provider),enabled_providers=['trial'],autoupdate=False,
                  model='trial/fixture',small_model='trial/fixture',share='disabled',snapshot=False)
    if v2:
        cfg_data['permissions']=[dict(action='shell',resource='node --check demo.js',effect='allow'),
                                 dict(action='subagent',resource='*',effect='allow')]
    else:cfg_data['permission']=dict(bash=allowed,task='allow')
    config.write_text(json.dumps(cfg_data))
    print('OpenCode',version,flush=True)
    target=project/'demo.js'
    target.write_text('const = 1;\n')
    setup=[sys.executable,'-IB',SRC/'setup.py']
    cli=[sys.executable,'-IB',store/'recorder.py','--project','default']
    cmd(*setup,'install',project,'--scope','demo.js','--no-start','--opencode',*(['--codex'] if codex else []))
    sys.path.insert(0,str(SRC/'tests'))
    import vault_cli
    phrase=cmd(sys.executable,'-IB','-c',vault_cli.SETUP,store).strip()
    if codex:clients().trust_codex(codex,cfg,project,env,url)
    def status():return json.loads(cmd(*cli,'clients','--check'))['clients']['opencode']
    assert status()['setup']=='configured'
    def links():
        return [json.loads(p.read_bytes()) for p in (store/'links').glob('*.json')]
    def run(n,tool,prompt,sid=None,command='node --check demo.js'):
        server.command=command
        server.attempt=n
        server.action=({'bash':'shell','task':'subagent'}[tool] if v2 else tool)
        args=['-s',sid] if sid else []
        out=cmd(exe,'run',*(['--standalone'] if v2 else []),'-m','trial/fixture',
                '--title','Parser fixture','--format','json',*args,prompt)
        assert server.action is None and 'The parser check has finished.' in out,(server.action,out[-430:])
        end=time.monotonic()+6
        while time.monotonic()<end:
            rows=links()
            if len(rows)>=n and all(link.get('closed') for link in rows):break
            time.sleep(.1)
        assert len(rows)==n and all(link.get('reply_observed') and not link.get('interrupted') for link in rows),rows
        assert not list(store.glob('*.issue')),list(store.glob('*.issue'))
        return rows
    first,=run(1,'bash','Check the parser in demo.js with node --check.')
    assert first['agent']=='opencode' and first['edge']=='root' and first['original']==dict(kind='opencode',cwd='.',schema=2 if v2 else 1)
    sid=first['session']
    target.write_text('const value = 1;\n')
    rows=run(2,'bash','Retry the parser after the fix.',sid)
    second,=[x for x in rows if x['round']!=first['round']]
    assert second['session']==sid and first['trace']==second['trace']
    log=cmd(shutil.which('git'),'--git-dir='+str(store/'history.git'),'log','--format=%B','main')
    assert 'node --check exit=1' in log and 'node --check exit=0' in log and 'Retry the parser' in log,log
    assert 'The parser check has finished' not in log
    # Inspect what the user sees for each source version, not just the log text.
    rows=json.loads(cmd(*cli,'timeline','archive','--lang','en'))['rows']
    assert len(rows)==3 and rows[0]['state_text'].endswith('1 check passed')
    assert rows[1]['state_text'].endswith('1 check failed') and rows[2]['state_text'].endswith('No checks')
    assert any('exit=1' in s['result'] for s in rows[1]['steps'])
    assert any('exit=0' in s['result'] for s in rows[0]['steps'])
    def check_original(n):
        cmd(sys.executable,'-IB','-c',"""
import sys,json
sys.path.insert(0,sys.argv[1])
import recorder as r
sources=r.extension('trace_sources')
link,=r.extension('share').closed_sessions(r)
path=sources.resolve(r,link,r.accepts_directory)
_,sha,body=sources.read(r,link,path,r.accepts_directory)
messages=[json.loads(line)['message'] for line in body.splitlines()[1:]]
questions=[x['content'] for x in messages if x['role']=='user']
assert sum(row['role']=='user' for row in messages)==int(sys.argv[2])
assert sum(row['role']=='tool' for row in messages)==int(sys.argv[2])
assert b'Check the parser in demo.js' in body and b'Retry the parser' in body
assert b'fixture-not-for-export' not in body and b'reasoningContent' not in body
assert not r.extension('redactions').eligible(link)
_,history=r.extension('segments').history(r)
steps=[step for step in history if step.source=='opencode' and step.action=='prompt']
assert len(steps)==int(sys.argv[2])
# OpenCode 1.19 wraps multi-word terminal arguments in quotes. Preserve
# the stored prompt byte-for-byte, including intentional punctuation.
assert 'Check the parser in demo.js' in questions[0] and 'Retry the parser' in questions[1]
for step,prompt in zip(steps[:2],questions[:2]):
    discussion=r.extension('discussion').Discussion(r,step.sha)
    shown=discussion.preview(approved=True)
    assert [(m.role,m.text) for m in shown.rows]==[('user',prompt),('assistant','The parser check has finished.')]
    assert shown.steps[discussion.number]==step.sha
    assert all(sha in {x.sha for x in history if x.turn==step.turn} for sha in shown.steps.values())
    discussion.pin(shown,0,1,approved=True)
    assert discussion.preview(approved=True,saved=True).rows==shown.rows
    discussion.forget()
""",store,str(n))
    check_original(2)
    check="""import sys,time
sys.path.insert(0,sys.argv[1])
import recorder as r
v=r.extension('vault_store')
phrase=input()
for _ in range(2):assert r.extension('vault_jobs').run_one(r,int(time.time())+100)=='saved'
items=v.entries(r)
assert len(items)==2 and v.status(r)['waiting']==1
questions=[v.restore(r,item['uid'],phrase)['rows'][0][1] for item in items]
assert any('Check the parser in demo.js' in q for q in questions) and any('Retry the parser' in q for q in questions)
"""
    subprocess.run([sys.executable,'-IB','-c',check,store],input=phrase+'\n',text=True,env=env,
                   cwd=project,check=True,timeout=45)
    print('Two OpenCode backups for the same session count as one review',flush=True)
    print('OpenCode earlier and retried discussion turns matched their own steps',flush=True)
    rows=run(4,'task','Delegate a final parser check to an independent helper.',sid)
    child,=[x for x in rows if x.get('mode')=='subagent']
    third,=[x for x in rows if x['session']==sid and x['round'] not in (first['round'],second['round'])]
    assert child['edge']=='native' and child['parent_round']==third['round'] and 'original' not in child,child
    assert 'Independently check' not in cmd(shutil.which('git'),'--git-dir='+str(store/'history.git'),'log','--format=%B','main')
    assert status()['action']=='stop'
    if not v2:check_original(3)
    else:
        assert third.get('background_task') is True,third
        cmd(sys.executable,'-IB','-c',"""
import sys
sys.path.insert(0,sys.argv[1])
import recorder as r
skipped={}
assert not r.extension('share').closed_sessions(r,skipped)
assert skipped['opencode']['background']==1,skipped
""",store)
    if codex:
        rows=run(6,'bash','Ask Codex to verify the parser using a separate CLI.',sid,command=CODEX)
        cross,=[x for x in rows if x['agent']=='codex']
        main,=[x for x in rows if x.get('round')==cross.get('parent_round')]
        assert (cross['edge'],cross['mode'],cross['parent_agent'])==('call','terminal-child','opencode')
        assert main['session']==sid and main['round'] not in {first['round'],second['round'],third['round']}
        assert cross['trace']==third['trace']
        print('Direct OpenCode to Codex CLI matched by call, no prompt-based inference',flush=True)
    plugin=project/'.opencode/plugins/trailhistory.js'
    body=plugin.read_bytes()
    cmd(*setup,'uninstall')
    assert not plugin.exists()
    cmd(*setup,'restore')
    assert plugin.read_bytes()==body and status()['setup']=='configured'
    assert sorted(links(),key=lambda x:x['round'])==sorted(rows,key=lambda x:x['round'])
    cmd(*setup,'uninstall')
    print('Real plugin, failure and retry, resumed turn, nested task, scoped source, uninstall and restore OK',flush=True)

if __name__=='__main__':
    executable=shutil.which(sys.argv[1] if len(sys.argv)>1 else 'opencode')
    if not executable or not shutil.which('node'):raise SystemExit('Requires OpenCode and Node.js')
    with tempfile.TemporaryDirectory() as tmp,ThreadingHTTPServer(('127.0.0.1',0),Local) as server:
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:exercise(executable,Path(tmp).resolve(),server,sys.argv[2] if len(sys.argv)>2 else None)
        finally:
            server.shutdown()
            worker.join()
