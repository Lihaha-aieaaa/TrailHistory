"""Black-box CLI and worker checks use only temporary projects and local Git."""
import json,os,subprocess,sys,tempfile,time,unittest
from pathlib import Path
import recorder as r

class Projects(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.store=self.root/'store'
        self.store.mkdir()
        self.first=self.root/'garden'
        self.second=self.root/'garden two'
        for folder in [self.first,self.second]:
            (folder/'src').mkdir(parents=True)
            (folder/'src/main.py').write_text('x=1')
        for name in r.RUNTIME:(self.store/name).write_bytes((r.BASE/name).read_bytes())
        cfg=dict(root=str(self.first),python=sys.executable,scope=['src'],scanner=str(r.SCANNER),
                 gh='/usr/bin/false',repo='',repo_id=None,codex=True)
        r.write(self.store/'settings.json',cfg)
        subprocess.run([sys.executable,'-B','-c','import recorder as r; r.snapshot("baseline","local","initial")'],
            cwd=self.store,check=True)
        self.other=self.store/'projects/second'
    def cmd(self,*args,cwd=None,data=None,env=None,fail=False):
        result=subprocess.run([sys.executable,'-IB',self.store/'recorder.py',*args],
            text=True,input=json.dumps(data),capture_output=True,cwd=cwd or self.root,
            env=dict(os.environ,**(env or {})),timeout=20)
        self.assertEqual(result.returncode!=0,fail,result.stderr)
        return result.stdout
    def add(self):
        self.cmd('projects','add','second',self.second,'--scope','src','--codex')
    def event(self,root,kind,sid,**extra):
        env=extra.pop('env',{})
        data=dict(cwd=str(root/'src'),session_id=sid,turn_id='one',prompt='check sample code',
                  hook_event_name='UserPromptSubmit')
        self.cmd(kind,data=data|extra,env=env)
    def test_isolation(self):
        self.add()
        self.assertTrue((self.second/'.codex/hooks.json').exists())
        self.cmd('projects','add','nested',self.second/'src','--scope','main.py',fail=True)
        self.cmd('projects','add','bad',self.root,'--scope','store',fail=True)
        self.cmd('projects','add','../bad',self.second,'--scope','src',fail=True)
        self.event(self.first,'codex','one',prompt='first source')
        self.event(self.second,'codex','one',prompt='second source')
        call='exec-1234567891234'
        self.event(self.first,'codex','one',tool_name='Bash',tool_use_id=call,hook_event_name='PostToolUse')
        self.event(self.second,'deepseek','nested',env=dict(CODEX_TOOL_CALL_ID=call,CODEX_THREAD_ID='one'))
        self.assertNotIn('跨模型调用',self.cmd('tree',cwd=self.second))
        key=r.fingerprint('one|one')
        self.assertIn('first source',self.cmd('trace',key,cwd=self.first))
        self.assertNotIn('first source',self.cmd('trace',key,cwd=self.second/'src'))
        self.assertIn('second source',self.cmd('--project','second','trace',key))
        self.cmd('pause',cwd=self.second)
        self.assertIn('Enabled',self.cmd('status',cwd=self.first))
        self.assertIn('Paused',self.cmd('status',cwd=self.second))
        self.cmd('projects','archive','second')
        self.assertFalse((self.second/'.codex/hooks.json').exists())
        self.event(self.second,'codex','ignored')
        self.assertFalse((self.other/'links'/(r.fingerprint('ignored|one')+'.json')).exists())
        self.cmd('projects','restore','second')
        self.assertIn('second source',self.cmd('trace',key,cwd=self.second))
    def test_hot_add_and_workers(self):
        child=subprocess.Popen([sys.executable,'-IB',self.store/'recorder.py','watch'],cwd=self.root)
        def wait(condition):
            end=time.monotonic()+25
            while time.monotonic()<end:
                self.assertIsNone(child.poll())
                if condition():return
                time.sleep(.2)
            self.fail('watch timeout')
        try:
            wait(lambda:(self.store/'heartbeat.json').exists())
            self.add()
            wait(lambda:(self.other/'heartbeat.json').exists())
            before=[r.read(p/'last.json')['head'] for p in (self.store,self.other)]
            for i,folder in enumerate([self.first,self.second]):(folder/'src/main.py').write_text('x='+str(i+2))
            wait(lambda:all(r.read(p/'last.json')['head']!=head for p,head in zip((self.store,self.other),before)))
            for i,p in enumerate([self.store,self.other]):
                self.assertEqual(r.git('show','main:src/main.py',repo=p/'history.git'),'x='+str(i+2))
                self.assertFalse((p/'sync.json').exists())
        finally:child.terminate();child.wait(timeout=8)
    def test_cross_process_nested(self):
        self.add()
        call='exec-00001111-2222-3333-4444-555566667777'
        self.event(self.second,'codex','main')
        self.event(self.second,'deepseek','middle',env=dict(CODEX_THREAD_ID='main',CODEX_TOOL_CALL_ID=call))
        self.event(self.second,'deepseek','nested',session_origin='subagent',parent_session='middle')
        self.event(self.second,'codex','main',turn_id='two')
        self.event(self.second,'codex','main',hook_event_name='PostToolUse',tool_name='Bash',tool_use_id=call)
        graph=self.cmd('tree',r.fingerprint('main|one'),cwd=self.second)
        self.assertIn('跨模型调用',graph)
        self.assertIn('原生子代理',graph)
        self.assertFalse((self.store/'links').exists())
    def test_claude_project(self):
        self.cmd('projects','add','second',self.second,'--scope','src','--claude')
        hook=self.second/'.claude/settings.local.json'
        self.assertEqual(len(r.read(hook)['hooks']),6)
        self.event(self.first,'claude','same',prompt_id='turn')
        self.event(self.second,'claude','same',prompt_id='turn')
        self.assertFalse((self.store/'claude.seen').exists())
        self.assertTrue((self.other/'claude.seen').exists())
        self.cmd('projects','archive','second')
        self.assertFalse(hook.exists())
        self.cmd('projects','restore','second')
        self.assertTrue(hook.exists())
    def test_parent_edit_without_conversation(self):
        self.add()
        target=self.second/'src/main.py'
        target.write_text('x=7')
        data=dict(cwd=str(self.root),session_id='mixed',turn_id='one',prompt='other project',
                  tool_name='edit',hook_event_name='PostToolUse',tool_input=dict(file_path=str(target)))
        before=r.read(self.other/'last.json')
        self.cmd('codex',data=data|dict(tool_input=dict(path=str(target),file_path=str(self.first/'src/main.py'))))
        self.assertEqual(r.read(self.other/'last.json'),before)
        self.cmd('codex',data=data)
        self.assertEqual(r.read(self.other/'last.json')['tool'],'codex')
        self.assertFalse(list((self.other/'links').glob('*.json')))
        self.assertNotIn('other project',self.cmd('log',cwd=self.second))
        self.assertEqual(json.loads(self.cmd('analyze','--json',cwd=self.second))['summary']['versions'],1)
