"""Exercise a clean installation using only synthetic events and a temporary HOME."""
import json,os,shutil,subprocess,sys,tempfile
from pathlib import Path

def check(ok,reason):
    if not ok:raise SystemExit('自检失败，'+reason)

def run(root,scanner):
    home=root/'sample-account'
    project=root/'示例 project'
    home.mkdir()
    (project/'src').mkdir(parents=True)
    source=project/'src/demo.py'
    source.write_text('n = 1\n')
    env=dict(HOME=str(home),PATH=os.environ['PATH'],TMPDIR=str(root),LC_ALL='en_US.UTF-8')
    tool=home/'.local/bin/trail-history'
    store=home/'.local/share/trail-history'
    setup=[sys.executable,'-IB',str(Path(__file__).with_name('setup.py'))]
    def cmd(*args,event=None,extra=None):
        return subprocess.run(args,cwd=project,env=env|(extra or {}),timeout=60,check=True,
            stdout=subprocess.PIPE,text=True,input=json.dumps(event) if event else '').stdout
    cmd(*setup,'install',project,'--scope','src','--scanner',scanner,'--codex','--claude','--no-start')
    cmd(*setup,'check')
    print('临时安装、Git 基线和敏感信息扫描通过')
    prompt=dict(cwd=str(project),session_id='sample-upstream',turn_id='1',
                hook_event_name='UserPromptSubmit',prompt='Run the sample tests')
    cmd(tool,'codex',event=prompt)
    call='sample-invocation-001'
    cmd(tool,'deepseek',event=prompt|dict(session_id='sample-child',prompt='不要留档 sample hidden'),
        extra=dict(CODEX_THREAD_ID=prompt['session_id'],CODEX_TOOL_CALL_ID=call))
    source.write_text('n = 2\n')
    cmd(tool,'codex',event=prompt|dict(hook_event_name='PostToolUse',tool_name='Bash',
        tool_use_id=call,tool_input=dict(command='node --test'),tool_response=dict(exit_code=1)))
    sample=dict(cwd=str(project),session_id='claude-demo',prompt_id='first')
    cmd(tool,'claude',event=sample|dict(hook_event_name='UserPromptSubmit',prompt='Check example'))
    cmd(tool,'claude',event=sample|dict(hook_event_name='SubagentStart',agent_id='child'))
    cmd(tool,'claude',event=sample|dict(hook_event_name='PostToolUseFailure',tool_name='Bash',
        tool_input=dict(command='node --test'),error='Exit code 7'))
    cmd(tool,'capture')
    states=cmd(tool,'clients')
    check('codex 最后收到' in states and 'deepseek 最后收到' in states and 'kimi-cli 未启用' in states,'客户端状态不符')
    links=[json.loads(p.read_text()) for p in (store/'links').glob('*.json')]
    check(len(links)==4 and any(x.get('edge')=='native' and x['agent']=='claude' for x in links) and any(x.get('edge')=='call' and x['agent']=='deepseek' for x in links),'模拟调用关系不符')
    log=cmd('/usr/bin/git','--git-dir='+str(store/'history.git'),'log','--format=%B','main')
    check('exit=7' in log and 'exit=1' in log and 'sample hidden' not in log and 'Run the sample tests' in log,'模拟事件或隐私过滤不符')
    print('模拟跨客户端事件、失败退出码及提示词过滤通过')
    cmd(tool,'report','--standalone')
    report=next((store/'reports').glob('*-source'))
    cmd(sys.executable,'-IB',report/'replay.py','--out',root/'replayed')
    check((root/'replayed/src/demo.py').read_bytes()==source.read_bytes(),'源码重放不一致')
    cmd(*setup,'uninstall')
    check(not tool.is_symlink() and not (project/'.codex/hooks.json').exists() and not (project/'.claude/settings.local.json').exists(),'临时入口清理失败')
    print('离线重放和卸载通过。未调用真实模型，未验证客户端授权或后台服务。')

if __name__=='__main__':
    check(sys.platform=='darwin' and sys.version_info>=(3,10),'需要 macOS 和 Python 3.10+')
    scanner=shutil.which('gitleaks')
    check(scanner,'请安装 Gitleaks 并将其加入 PATH')
    with tempfile.TemporaryDirectory(prefix='trail-test-') as tmp:
        run(Path(tmp).resolve(),str(Path(scanner).resolve()))
