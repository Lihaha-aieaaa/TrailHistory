"""Optional POSIX discussion tests. Explicit CLI paths, disposable accounts and loopback replies."""
import argparse,json,os,shutil,subprocess,sys,tempfile,threading
from pathlib import Path
from http.server import ThreadingHTTPServer

# These loopback providers accept a short, non-secret demo value.
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import clients,harness,opencode,vault_cli

class Local(opencode.Local):
    def do_POST(self):
        if self.path=='/v1/messages':return clients.Local.do_POST(self)
        if self.path=='/v1/chat/completions':return super().do_POST()
        self.send_error(404)

def deepseek(run,exe,home,url):
    run(exe,'headless','--help')
    profile,name=harness.install_plugin(run,exe,home.parent,home)
    (profile/'cordis.patch.yml').write_text(f"""- id: session-telemetry-otel
  disabled: true
- id: session-title-llm
  disabled: true
- id: llm-deepseek
  config:
    baseURL: {url}
- id: llm-deepseek-account
  disabled: true
""")
    cfg=run(exe,'headless','--dump-config')
    assert name in cfg and 'baseURL: '+url in cfg
    run(exe,'headless','--permission-mode','read-only',PROMPT)
    return 'finished'

def kimi(run,exe,home,url):
    folder=home/'.kimi-code'
    folder.mkdir(exist_ok=True)
    (folder/'config.toml').write_text(f"""default_model = "demo"
[providers.local]
type = "openai_legacy"
base_url = "{url}/v1"
api_key = "demo"
[models.demo]
provider = "local"
model = "fixture"
max_context_size = 32768
protocol = "openai"
""")
    run(exe,'-p',PROMPT,'--model','demo')
    return 'The parser check has finished.'

def zcode(run,exe,home,url):
    folder=home/'.zcode'
    folder.mkdir(exist_ok=True)
    provider=dict(providerId='local',providerName='fixture',config=dict(group='standard-personal',
        access=dict(type='api-key',apiKey='demo'),api=dict(type='openai-chat-completions',baseUrl=url+'/v1'),
        personalModelIds=['fixture'],modelOrder=['fixture']))
    config=dict(providerConfigRules=dict(providerRules=[provider]),defaultModelSelection=dict(providerId='local',modelId='fixture'),
                modelConfigRules=dict(providerModelRules=[],manualProviderModelRules=[]))
    (folder/'provider_config.json').write_text(json.dumps(dict(schemaVersion=1,config=config)))
    run('node',exe,'-p',PROMPT,'--mode','guarded','--no-browser','--no-color')
    return 'The parser check has finished.'

PROMPT='Verify the local discussion fixture'

def exercise(agent,exe,root,url):
    home=root/'home'
    project=root/'test project'
    (project/'src').mkdir(parents=True)
    (project/'src/demo.py').write_text('example = True\n')
    home.mkdir()
    proxy='http://127.0.0.1:1'
    env=dict(PATH=os.environ['PATH'],HOME=str(home),USER='trial',LANG='en_US.UTF-8',TMPDIR=str(root),
        XDG_CONFIG_HOME=str(home/'.config'),XDG_DATA_HOME=str(home/'.local/share'),XDG_CACHE_HOME=str(home/'.cache'),
        HTTP_PROXY=proxy,HTTPS_PROXY=proxy,NO_PROXY='127.0.0.1,localhost',DO_NOT_TRACK='1',NO_COLOR='1',
        npm_config_offline='true',npm_config_ignore_scripts='true',npm_config_update_notifier='false',COREPACK_ENABLE_NETWORK='0')
    if agent=='deepseek':
        env.update(DSH_HOME=str(home/'.dsh'),DSH_TELEMETRY_DISABLED='1',DSH_TELEMETRY_MODE='DISABLED',
                   DEEPSEEK_API_KEY='demo',DEEPSEEK_BASE_URL=url)
    elif agent=='kimi':env.update(KIMI_CODE_HOME=str(home/'.kimi-code'),KIMI_CODE_DISABLE_AUTO_UPDATE='1')
    else:
        config=exe.parents[1]/'config/provider/zcode-builtin.json'
        if not config.is_file():raise SystemExit('Missing bundled ZCode provider config')
        env.update(ZCODE_BASE_URL=url,ZCODE_NO_PROXY=env['NO_PROXY'],ZCODE_HTTP_PROXY=proxy,
                   ZCODE_AUTO_UPDATE_ENABLED='0',ZCODE_TELEMETRY_REPORT_ENDPOINT=url+'/telemetry',
                   ZCODE_PERSONAL_PROVIDER_CONFIG_FILE=str(home/'.zcode/provider_config.json'),
                   ZCODE_BUILTIN_PROVIDER_CONFIG_FILE=str(config))
    def run(*args):
        p=subprocess.run(args,cwd=project,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=65)
        if p.returncode:raise RuntimeError(f'{agent} {Path(args[0]).name} failed ({p.returncode})\n'+p.stderr[-650:])
        return p.stdout
    run(sys.executable,'-IB',HERE.parent/'setup.py','install',project,'--scanner',shutil.which('gitleaks'),
        '--scope','src','--'+agent,'--no-start')
    store=home/'.local/share/trail-history'
    phrase=run(sys.executable,'-IB','-c',vault_cli.SETUP,store).strip()
    check_backup=vault_cli.CHECK
    if agent=='deepseek':
        # Start before the grant. The existing watcher must accept the new
        # bridge event without a service restart or a manual queue drain.
        def cli(*args):return run(sys.executable,'-IB',store/'recorder.py',*args)
        cli('clients','--disable',agent)
        cli('start')
        try:
            heartbeat=store/'heartbeat.json'
            pid=json.loads(heartbeat.read_bytes())['pid']
            cli('clients','--enable',agent)
            answer=deepseek(run,exe,home,url)
            run(sys.executable,'-IB','-c',"""import sys,time
sys.path.insert(0,sys.argv[1])
import recorder as r
v=r.extension('vault_store')
end=time.monotonic()+45
while v.status(r)['total']!=1:
    assert time.monotonic()<end,'Existing watcher missed the new grant'
    time.sleep(.25)
assert v.status(r)['queued']==0
""",store)
            assert json.loads(heartbeat.read_bytes())['pid']==pid
            check_backup=vault_cli.VERIFY
            print('DeepSeek CLI backup after live enablement, same watcher OK',flush=True)
        finally:cli('stop')
    else:answer=dict(kimi=kimi,zcode=zcode)[agent](run,exe,home,url)
    run(sys.executable,'-IB','-c',"""import sys
sys.path.insert(0,sys.argv[1])
import recorder as r
agent,prompt,answer=sys.argv[2:]
if agent in ('kimi','zcode'):r.extension('sources').Reader(r).poll()
step=next(s for s in r.extension('segments').history(r)[1] if s.source==agent)
reader=r.extension('discussion').Discussion(r,step.sha)
page=reader.preview(approved=True)
assert [(x.role,x.text) for x in page.rows]==[('user',prompt),('assistant',answer)]
assert page.steps[reader.number]==step.sha
reader.pin(page,0,1,approved=True)
reopened=r.extension('discussion').Discussion(r,step.sha)
assert reopened.preview(approved=True,saved=True)==page
reopened.forget()
assert not (r.HOME/'discussion.json').exists()
assert reopened.preview(approved=True)==page
""",home/'.local/share/trail-history',agent,PROMPT,answer)
    check="""import sys
sys.path.insert(0,sys.argv[1])
import recorder as r
phrase=input()
expected={sys.argv[2]:(sys.argv[3],sys.argv[4])}
"""+check_backup
    subprocess.run([sys.executable,'-IB','-c',check,store,agent,PROMPT,answer],input=phrase+'\n',text=True,
                   env=env,cwd=project,check=True,timeout=45)
    print(agent,'automatic encrypted backup and offline recovery OK',flush=True)
    print(agent,'discussion · real original, local answer, round, pin, reopen, unlink OK',flush=True)

if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--dsh',dest='deepseek',type=Path)
    args.add_argument('--kimi',type=Path)
    args.add_argument('--zcode-cli',dest='zcode',type=Path,help='Path to the bundled zcode.cjs, with Node on PATH')
    paths={k:v.absolute() for k,v in vars(args.parse_args()).items() if v}
    if os.name!='posix' or not paths or not all(f.is_file() for f in paths.values()):
        args.error('Specify at least one existing CLI file on a POSIX host.')
    if not all(shutil.which(k) for k in ('gitleaks','git','node')):args.error('Add Gitleaks, Git and Node to PATH.')
    with ThreadingHTTPServer(('127.0.0.1',0),Local) as server:
        server.action=None
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            for agent,exe in paths.items():
                with tempfile.TemporaryDirectory() as base:
                    exercise(agent,exe,Path(base).resolve(),f'http://127.0.0.1:{server.server_port}')
        finally:server.shutdown()
