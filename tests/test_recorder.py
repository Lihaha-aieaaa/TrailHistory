import json,os,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import recorder as r

class ExitStatus(unittest.TestCase):
    def details(self,result):
        return r.event('codex',dict(tool_name='Bash',tool_input={'command':'node --test'},tool_response=result))[3]

    def test_codex_nested_results(self):
        for code in (0,1,42):
            result=[{'type':'input_text','text':'Script completed\nWall time 0.2 seconds\nOutput:\n'},
                    {'type':'input_text','text':json.dumps({'chunk_id':'abc','exit_code':code,
                        'output':'ℹ tests 1\nℹ pass 1\nexit code: 99'},ensure_ascii=False)}]
            for obj in (result,{'content':result}):
                self.assertEqual(self.details(obj),f'node --test exit={code} tests=1 pass=1')

    def test_project_suite(self):
        def event(cmd):
            return r.event('codex',dict(tool_name='Bash',tool_input={'command':cmd},tool_response={'exit_code':1}))[2:]
        self.assertEqual(event('python3 -IB test_suite.py'),('test','test_suite.py exit=1'))
        self.assertEqual(event('cat test_suite.py'),('shell',''))

    def test_status_sources(self):
        self.assertEqual(self.details({'exit_code':0,'output':'exit code: 9'}),'node --test exit=0')
        self.assertEqual(self.details({'exitCode':7}),'node --test exit=7')
        self.assertEqual(self.details('Process exited with code 2\nOutput:\nexit code: 9'),'node --test exit=?')
        self.assertEqual(self.details('Exit code: 0\nWall time: 1s'),'node --test exit=?')
        for unknown in (None,'{"exit_code":7}',{'exit_code':None,'output':'exit code: 0'},{'session_id':2,'output':'exit code: 0'},
                        {'exit_code':False},[{'text':'{"exit_code":0}'},{'text':'{"exit_code":1}'}]):
            self.assertEqual(self.details(unknown),'node --test exit=?')

class Pilot(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        p=Path(temp.name).resolve()
        self.remote=p/'remote.git'
        cfg=patch.multiple(r,ROOT=p/'game',HOME=p/'store',URL=self.remote.as_uri())
        cfg.start();self.addCleanup(cfg.stop)
        r.HOME.mkdir()
        (r.ROOT/'pair-lab').mkdir(parents=True)
        (r.ROOT/'pair-lab/project.godot').write_text('abc')
        (r.ROOT/'model.js').write_text('let x = 1;')
        (r.ROOT/'note.md').write_text('private')
        (r.ROOT/'.env').write_text('private')
        self.base=r.snapshot('baseline','local','initial')
        self.f=r.ROOT/'pair-lab/maker.gd'
    def test_changes(self):
        self.assertEqual(len(r.git('ls-tree','-r','main').splitlines()),2)
        self.assertIsNone(r.snapshot('filesystem','local','change'))
        self.f.write_text('foo')
        r.record('codex',dict(cwd=str(r.ROOT.parent),tool_name='apply_patch'))
        self.assertEqual(r.head(),self.base)
        r.record('codex',dict(cwd=str(r.ROOT),session_id='s',turn_id=1,tool_name='apply_patch'))
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'foo')
        self.f.write_text('bar')
        r.record('deepseek',dict(cwd=str(r.ROOT/'pair-lab'),session_id='x',tool_name='Bash'))
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'bar')
        self.f.unlink()
        r.snapshot('filesystem','local','change')
        self.assertEqual(r.git('rev-parse','main^{tree}'),r.git('rev-parse',self.base+'^{tree}'))
        self.assertEqual(r.git('rev-list','--count','main'),'4')
    def test_filter(self):
        for path in ['.env','tmp/tmp.js','pair-lab/.godot/secret.js','pair-lab/a.jpg','private.js','personal/a.js','v5/token.py','v5/心理课.js','../model.js','agent_memory/foo.js']:
            self.assertFalse(r.allowed(path))
        self.f.write_text('password = "only_a_dummy"')
        with self.assertRaisesRegex(RuntimeError,'sensitive'):r.snapshot('codex','abc','edit')
        self.f.unlink();self.f.symlink_to(r.ROOT/'note.md')
        with self.assertRaisesRegex(RuntimeError,'unsafe'):r.snapshot('codex','abc','edit')
        self.assertEqual(r.head(),self.base)
    def test_local_reviewed_lines(self):
        import hashlib
        line='fixture = '+repr('password'+' = example-only')
        digest=hashlib.sha256(line.encode()).hexdigest()
        with patch.dict(r.CFG,reviewed_lines={'example.py':[digest]}),patch.object(r,'REPO',''):
            self.assertFalse(r.blocked_source('example.py',line+'\nx=1'))
            self.assertTrue(r.blocked_source('example.py',line+' changed'))
            self.assertTrue(r.blocked_source('example.py',line+'\n'+line+'2'))
            self.assertTrue(r.blocked_source('other.py',line))
            self.assertFalse(r.prompt_text(line))
            with patch.object(r,'REPO','test/remote'):
                self.assertTrue(r.blocked_source('example.py',line))
            with patch.object(r,'BASE',r.HOME):
                self.assertTrue(r.blocked_source('example.py',line))

    def test_explicit_repository_files(self):
        workflow='.github/workflows/portable.yml'
        (r.ROOT/'.github/workflows').mkdir(parents=True)
        (r.ROOT/workflow).write_text('name: test')
        (r.ROOT/'.github/other.py').write_text('x=1')
        self.assertNotIn(workflow,r.inventory())
        with patch.object(r,'EXTRA',{workflow,'.env','.git/config'}),patch.object(r,'SCOPE',{'.github','.env','.git'}):
            self.assertIn(workflow,r.inventory())
            self.assertNotIn('.github/other.py',r.inventory())
            self.assertFalse(r.allowed('.env'))
            self.assertFalse(r.allowed('.git/config'))

    def test_metadata(self):
        r.record('codex',dict(cwd=str(r.ROOT),session_id='do-not-store',turn_id='private-id',hook_event_name='PostToolUse',tool_name='Bash',
            tool_input={'command':'node --test; echo do-not-store'},tool_response={'exit_code':1,'output':'do-not-store # tests 3 # fail 1'}))
        text=r.git('log','--format=%B','main')
        self.assertIn('exit=1 tests=3 fail=1',text)
        self.assertNotIn('do-not-store',text)
        self.assertNotIn('private-id',text)
    def test_transcript(self):
        log=r.HOME/'rollout-example-sid.jsonl'
        item=dict(type='CommandExecution',id='exec-first',exit_code=7)
        rows=[dict(type='item_completed',turn_id='turn',item=item|{'id':key,'exit_code':code})
              for key,code in [('exec-first',7),('exec-second',0)]]
        log.write_text(''.join(json.dumps(dict(payload=d))+'\n' for d in rows))
        data=dict(session_id='sid',turn_id='turn',tool_use_id='exec-first',transcript_path=str(log),
                  tool_name='Bash',tool_input={'command':'node --test'},tool_response='ℹ pass 3')
        with patch.object(r,'SESSIONS',r.HOME):
            self.assertIn('exit=7 pass=3',r.event('codex',data)[3])
            for key in ['session_id','turn_id','tool_use_id','transcript_path']:
                self.assertIn('exit=?',r.event('codex',data|{key:'wrong'})[3])
        self.assertIsNone(r.command_status(data))

    def test_prompts(self):
        data=dict(cwd=str(r.ROOT),session_id='session-private',turn_id=1,hook_event_name='UserPromptSubmit')
        for msg in ['心理'+'课内容','password'+': dontstore','/'+'Users/a/test','<system>context',
                    '不留档','mail me at a'+'@example.com']:
            r.record('codex',data|{'prompt':msg})
            self.assertEqual(r.head(),self.base)
        with patch.object(r,'scan',side_effect=RuntimeError('blocked')):
            r.record('codex',data|{'prompt':'should not appear'})
            self.assertEqual(r.head(),self.base)
        for msg in ['修改地图','只修改地图生成逻辑']:
            r.record('codex',data|{'prompt':msg})
        log=r.git('log','--format=%B','main')
        self.assertIn('修改地图',log)
        self.assertIn('只修改地图生成逻辑',log)
        self.assertNotIn('session-private',log)
        self.assertEqual(r.git('rev-parse','main^{tree}'),r.git('rev-parse',self.base+'^{tree}'))
        self.assertEqual(r.read(r.HOME/'links'/(r.fingerprint('session-private|1')+'.json'))['session'],'session-private')

    def test_group(self):
        from contextlib import redirect_stdout
        import io
        for sid,role in [('one','GPT'),('two','Codex')]:
            r.record('codex',dict(cwd=str(r.ROOT),session_id=sid,turn_id=1,hook_event_name='UserPromptSubmit',
                                 prompt='['+role+'][任务:map-01] 修改地图'))
        with patch.object(r.extension('share'),'rows',return_value=[]),redirect_stdout(io.StringIO()) as output:
            r.list_traces('map-01')
        self.assertIn(r.fingerprint('one|1')+'/gpt/map-01',output.getvalue())
        self.assertIn(r.fingerprint('two|1')+'/codex/map-01',output.getvalue())
        self.assertIn('role=gpt task=map-01',r.git('log','--format=%s','main'))
        self.assertIn('role=codex task=map-01',r.git('log','--format=%s','main'))
        path=r.HOME/'rollout-three.jsonl'
        path.write_text(json.dumps({'payload':{'source':{'subagent':{'thread_spawn':{'parent_thread_id':'root'}}}}}))
        with patch.object(r,'SESSIONS',r.HOME):
            self.assertEqual(r.origin(path),('subagent','root'))
            self.assertEqual(r.origin(path,'other'),('unknown',''))
            before=r.head()
            r.record('codex',dict(cwd=str(r.ROOT),session_id='three',turn_id=1,hook_event_name='UserPromptSubmit',
                                 transcript_path=str(path),prompt='not-user'))
            self.assertNotEqual(before,r.head())
            self.assertNotIn('not-user',r.git('log','-1','--format=%B','main'))
            self.assertIn('subagent',r.git('log','-1','--format=%s','main'))

    def test_cooperation(self):
        def start(agent,sid,text,turn=1,**kwargs):
            r.record(agent,dict(cwd=str(r.ROOT),session_id=sid,turn_id=turn,hook_event_name='UserPromptSubmit',prompt=text,**kwargs))
        start('codex','cc','[任务:ridge] 第一步',transcript_path='')
        start('deepseek','lead','[任务:ridge] 修正坡度')
        start('deepseek','child','private-delegation',session_origin='subagent',parent_session='lead')
        start('deepseek','side','侧聊',session_origin='side',parent_session='lead')
        start('deepseek','lead','[任务:other] 新任务',turn=2)
        self.f.write_text('pass')
        r.record('deepseek',dict(cwd=str(r.ROOT),session_id='child',turn_id=1,session_origin='subagent',parent_session='lead',tool_name='edit'))
        self.f.write_text('pass2')
        r.snapshot('filesystem','local','change')
        log=r.collaboration('ridge')
        self.assertIn('codex',log)
        self.assertIn('deepseek 子代理 '+r.fingerprint('child')+' ← '+r.fingerprint('lead'),log)
        self.assertIn('pair-lab/maker.gd',log)
        self.assertIn('归属待核对',log)
        self.assertNotIn('侧聊',log)
        self.assertNotIn('private-delegation',r.git('log','--format=%B','main'))
        self.assertNotIn('子代理',r.collaboration('other'))
        self.assertIn('task=ridge',r.git('log','-1','--format=%s','main~1'))

    def test_project_timeline_without_labels(self):
        def tool(agent,sid,name):
            r.record(agent,dict(cwd=str(r.ROOT),session_id=sid,turn_id=1,tool_name=name))
        self.f.write_text('first')
        tool('codex','first-window','apply_patch')
        self.f.write_text('second')
        r.snapshot('filesystem','local','change')
        self.f.unlink()
        tool('deepseek','another-window','edit')
        r.record('codex',dict(cwd=str(r.ROOT),session_id='third-window',turn_id=1,
            tool_name='Bash',tool_input=dict(command='node --test'),tool_response=dict(exit_code=0)))
        history=r.collaboration()
        self.assertIn('项目',history)
        self.assertIn('A pair-lab/maker.gd',history)
        self.assertIn('M pair-lab/maker.gd',history)
        self.assertIn('D pair-lab/maker.gd',history)
        self.assertIn('exit=0',history)
        self.assertLess(history.index('codex'),history.index('filesystem'))
        self.assertLess(history.index('filesystem'),history.index('deepseek'))
        self.assertLess(history.index('deepseek'),history.index('exit=0'))
        self.assertNotIn('first-window',history)
        self.assertEqual(r.git('rev-parse','main^{tree}'),r.git('rev-parse',self.base+'^{tree}'))

    def test_private_gate(self):
        info=dict(id=r.REPO_ID,private=True,visibility='private',full_name=r.REPO,permissions={'push':True},archived=False)
        with patch.object(r,'execute',return_value=json.dumps(info)):r.private()
        for changes in [dict(id=-1),dict(private=False,visibility='public'),dict(full_name='elsewhere'),dict(archived=True)]:
            with patch.object(r,'execute',return_value=json.dumps(info|changes)),self.assertRaises(RuntimeError):r.private()
    def test_queue(self):
        r.execute(['/usr/bin/git','init','--bare','-b','main',str(self.remote)])
        with patch.object(r,'private',side_effect=RuntimeError('offline')),self.assertRaises(RuntimeError):r.sync()
        self.assertIsNone(r.synced())
        # Crossing the historical 80-commit retention threshold must never
        # authorize dropping old steps in a background or manually forced sync.
        tree=r.git('rev-parse','main^{tree}')
        commit='commit refs/heads/many\ncommitter Pilot <test@localhost> 1700000000 +0000\ndata 20\n[note local] sample\n'
        stream=commit+f'from {self.base}\nM 040000 {tree} ""\n\n'+(commit+'\n')*80
        r.git('fast-import','--quiet','--done',stdin=(stream+'done\n').encode())
        r.git('update-ref','refs/heads/main',r.git('rev-parse','refs/heads/many'))
        r.git('update-ref','-d','refs/heads/many')
        with patch.object(r,'private'):
            r.sync()
            r.sync(force=True)
            self.assertEqual(r.git('rev-list','--count','main'),'82')
            self.assertFalse((r.HOME/'history.git/shallow').exists())
            self.f.write_text('works')
            r.snapshot('deepseek','local','edit')
            r.sync()
            self.assertEqual(r.git('rev-list','--count','main',repo=self.remote),'83')
            self.assertEqual(r.git('rev-parse','main',repo=self.remote),r.head())
            self.assertEqual(r.git('show','main:pair-lab/maker.gd',repo=self.remote),'works')
if __name__=='__main__':unittest.main()
