"""Exercise real CLI hooks with synthetic projects, no real credentials or online models."""
import http.server,json,os,shutil,subprocess,sys,tempfile,threading,uuid
from pathlib import Path
SRC=Path(__file__).resolve().parents[1]

class Local(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        def emit(kind,**fields):
            self.wfile.write(('event: '+kind+'\ndata: '+json.dumps(dict(type=kind,**fields))+'\n\n').encode())
        if ':streamGenerateContent' in self.path:
            obj=dict(candidates=[dict(content=dict(role='model',parts=[dict(text='fixture done')]),finishReason='STOP')])
            self.wfile.write(('data: '+json.dumps(obj)+'\n\n').encode())
            return
        if 'count_tokens' in self.path:
            self.wfile.write(b'{"input_tokens":10}')
            return
        if 'responses' in self.path:
            item=dict(type='message',id='msg_1',role='assistant',content=[dict(type='output_text',text='finished')])
            emit('response.created',response=dict(id='resp_1',status='in_progress'))
            emit('response.output_item.added',output_index=0,item=item)
            emit('response.output_item.done',output_index=0,item=item)
            emit('response.completed',response=dict(id='resp_1',status='completed',output=[item]))
            return
        data=json.loads(self.rfile.read(int(self.headers['content-length'])))
        emit('message_start',message=dict(id='msg_'+uuid.uuid4().hex,type='message',role='assistant',
             model=data['model'],content=[],stop_reason=None,stop_sequence=None,usage=dict(input_tokens=20,output_tokens=0)))
        call='Bash' in [t['name'] for t in data.get('tools',[])] and not any(m['role']=='assistant' for m in data['messages'])
        if call:
            emit('content_block_start',index=0,content_block=dict(type='tool_use',id='toolu_abc',name='Bash',input={}))
            emit('content_block_delta',index=0,delta=dict(type='input_json_delta',partial_json=json.dumps(dict(command='node --test src/demo.test.js'))))
        else:
            emit('content_block_start',index=0,content_block=dict(type='text',text=''))
            emit('content_block_delta',index=0,delta=dict(type='text_delta',text='finished'))
        emit('content_block_stop',index=0)
        emit('message_delta',delta=dict(stop_reason='tool_use' if call else 'end_turn',stop_sequence=None),usage=dict(output_tokens=14))
        emit('message_stop')

def trust_codex(codex,cfg,project,env,url):
    # Only trust the installer-created hooks in this disposable simulated account.
    # Codex otherwise refreshes its plugin catalog in a detached Git process,
    # racing teardown even after the last CLI call. Project hooks are independent.
    env['GIT_ALLOW_PROTOCOL']='file'
    file=cfg/'config.toml'
    file.write_text(f'''model="gpt-5"
model_provider="fixture"
[features]
plugins=false
[model_providers.fixture]
name="local fixture"
base_url="{url}/v1"
wire_api="responses"
[projects.{json.dumps(str(project))}]
trust_level="trusted"
''',encoding='utf-8')
    p=subprocess.Popen([codex,'app-server'],env=env,cwd=project,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    def req(i,method,**params):
        p.stdin.write((json.dumps(dict(id=i,method=method,params=params))+'\n').encode())
        p.stdin.flush()
        for line in p.stdout:
            reply=json.loads(line)
            if reply.get('id')==i:return reply['result']
        raise RuntimeError('app-server closed')
    try:
        req(1,'initialize',clientInfo=dict(name='trial',version='1.0'),capabilities=dict(experimentalApi=True))
        hooks=req(2,'hooks/list',cwds=[str(project)])['data'][0]['hooks']
        assert len(hooks)==3, len(hooks)
        with file.open('a',encoding='utf-8') as f:
            for hook in hooks:
                assert Path(hook['sourcePath']).resolve()==project/'.codex/hooks.json'
                assert hook['command'].endswith(' codex')
                f.write('\n[hooks.state.'+json.dumps(hook['key'])+']\ntrusted_hash = '+json.dumps(hook['currentHash'])+'\n')
    finally:
        p.stdin.close()
        p.wait(timeout=20)

def run(root,url):
    home=root/'trial-user'
    cfg=home/'.codex'
    cfg.mkdir(parents=True)
    project=root/'client sample'
    (project/'src').mkdir(parents=True)
    (project/'src/demo.test.js').write_text("require('node:test')('fixture',()=>{})")
    store=home/'.local/share/trail-history'
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','PATH') if k in os.environ}
    env.update(HOME=str(home),USERPROFILE=str(home),APPDATA=str(home/'AppData/Roaming'),LOCALAPPDATA=str(home/'AppData/Local'),
               TMPDIR=str(root),TEMP=str(root),TMP=str(root),CODEX_HOME=str(cfg),ANTHROPIC_BASE_URL=url,
               ANTHROPIC_API_KEY='placeholder',CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1',DISABLE_AUTOUPDATER='1')
    def cmd(*args):
        p=subprocess.run(args,env=env,cwd=project,stdin=subprocess.DEVNULL,capture_output=True,timeout=90)
        if p.returncode:raise RuntimeError((p.stdout+p.stderr)[-1400:].decode(errors='replace'))
        return p.stdout.decode(errors='replace')
    cmd(sys.executable,'-IB',SRC/'setup.py','install',project,'--scope','src','--codex','--claude','--gemini','--no-start')
    sys.path.insert(0,str(SRC/'tests'))
    import vault_cli
    phrase=cmd(sys.executable,'-IB','-c',vault_cli.SETUP,store).strip()
    git=shutil.which('git')
    cmd(git,'init','-q')
    cmd(git,'config','user.name','fixture')
    cmd(git,'config','user.email','fixture@localhost')
    cmd(git,'add','src')
    cmd(git,'commit','-qm','fixture')
    def history():return cmd(git,'--git-dir='+str(store/'history.git'),'log','--format=%B','main')
    def client(name):
        return str(Path(os.environ['CLI_BIN'])/(name+('.cmd' if os.name=='nt' else '')))
    codex=client('codex')
    claude=client('claude')
    print(cmd(codex,'--version'),cmd(claude,'--version'),flush=True)
    trust_codex(codex,cfg,project,env,url)
    cmd(codex,'exec','-s','read-only','Verify Codex fixture')
    assert 'Verify Codex fixture' in history(),history()
    print('Codex prompt recorded',flush=True)
    cmd(claude,'-p','Verify Claude fixture','--model','sonnet','--setting-sources','local','--tools','Bash',
        '--allowedTools','Bash(node --test src/demo.test.js)','--max-turns','4')
    log=history()
    assert 'Verify Claude fixture' in log and 'node --test' in log,log
    print('Claude prompt and Node test recorded')
    (home/'.gemini').mkdir(exist_ok=True)
    (home/'.gemini/settings.json').write_text(json.dumps(dict(security=dict(auth=dict(selectedType='gemini-api-key')),
                                                            general=dict(enableAutoUpdate=False))))
    env.update(GEMINI_API_KEY='placeholder',GOOGLE_GEMINI_BASE_URL=url,GEMINI_CLI_TRUST_WORKSPACE='true',
               GEMINI_CLI_NO_RELAUNCH='true',NO_COLOR='1')
    cmd(client('gemini'),'-p','Verify Gemini fixture','-m','gemini-2.5-flash')
    assert 'Verify Gemini fixture' in history(),history()
    print('Gemini CLI prompt recorded')
    checked=set()
    reported={}
    for file in (store/'links').glob('*.json'):
        link=json.loads(file.read_bytes())
        kind=link['agent']
        if kind not in ('claude','gemini','codex') or link.get('mode')=='subagent':continue
        query=cmd(sys.executable,'-IB',store/'recorder.py','originals',file.stem,'--verify','--json')
        info=json.loads(query)
        assert info==dict(round=file.stem,client=kind,status='matched'),(kind,info.get('status'),list(link))
        if link.get('reported_model'):reported[kind]=link['reported_model']
        if link.get('reply_observed'):checked.add(kind)
    assert checked=={'codex','claude','gemini'},checked
    assert reported.get('codex')=='gpt-5',reported
    assert reported.get('claude','').startswith('claude-sonnet-'),reported
    assert 'gemini' not in reported
    cmd(sys.executable,'-IB','-c',"""
import sys
sys.path.insert(0,sys.argv[1])
import recorder as r
_,rows=r.extension('segments').history(r)
codex=next(row for row in rows if row.source=='codex')
discussion=r.extension('discussion').Discussion(r,codex.sha)
page=discussion.preview(approved=True)
assert [(x.role,x.text) for x in page.rows]==[('user','Verify Codex fixture'),('assistant','finished')]
assert all(discussion.number in row.steps for row in page.rows)
discussion.pin(page,0,1,approved=True)
assert discussion.preview(approved=True,saved=True).rows==page.rows
discussion.forget()
adapter=r.extension('trace_sources')
clients=set()
for link in r.extension('share').closed_sessions(r):
    kind=link['agent']
    if kind=='codex':continue
    step=next(row for row in rows if row.source==kind and row.turn==link['round'])
    viewer=r.extension('discussion').Discussion(r,step.sha)
    shown=viewer.preview(approved=True)
    answer='finished' if kind=='claude' else 'fixture done'
    assert [(row.role,row.text) for row in shown.rows]==[('user','Verify '+kind.title()+' fixture'),('assistant',answer)]
    assert all(viewer.number in row.steps for row in shown.rows) if kind=='claude' else not shown.steps
    viewer.pin(shown,1,1,approved=True)
    assert viewer.preview(approved=True,saved=True).rows==shown.rows[1:]
    viewer.forget()
    path=adapter.resolve(r,link,r.accepts_directory)
    _,_,body=adapter.read(r,link,path,r.accepts_directory)
    assert ('Verify '+kind.title()+' fixture').encode() in body and b'placeholder' not in body
    if kind=='gemini':assert b'<session_context>' not in body
    clients.add(kind)
assert clients=={'claude','gemini'},clients
""",store)
    check="""import sys
sys.path.insert(0,sys.argv[1])
import recorder as r
phrase=input()
expected={'codex':('Verify Codex fixture','finished'),'claude':('Verify Claude fixture','finished'),
          'gemini':('Verify Gemini fixture','fixture done')}
"""+vault_cli.CHECK
    subprocess.run([sys.executable,'-IB','-c',check,store],input=phrase+'\n',text=True,env=env,
                   cwd=project,check=True,timeout=45)
    print('Automatic encrypted backups for three CLIs and independent recovery OK')
    print('Verified Codex, Claude Code and Gemini CLI discussion previews and pointers')
    print('Three clients matched session and project, Claude and Gemini manual conversion OK. Model IDs:',reported)

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp,http.server.ThreadingHTTPServer(('127.0.0.1',0),Local) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:run(Path(tmp).resolve(),f'http://127.0.0.1:{server.server_port}')
        finally:server.shutdown()
