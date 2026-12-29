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
        self.cmd('projects','add','second',self.second,'--scope','src','--codex','--deepseek')
    def test_new_empty_directory_records_only_future_source(self):
        scripts=self.second/'scripts'
        scripts.mkdir()
        self.cmd('projects','add','second',self.second,'--scope','scripts','--codex','--antigravity')
        archive=self.other/'history.git'
        self.assertEqual(r.read(self.other/'files.json'),{})
        self.assertEqual(r.git('ls-tree','main',repo=archive),'')
        r.git('fsck','--full','--no-dangling',repo=archive)
        self.assertTrue((self.second/'.agents/hooks.json').is_file())
        self.assertTrue((self.second/'.codex/hooks.json').is_file())
        (scripts/'intro.py').write_text('duration=25')
        self.cmd('--project','second','capture')
        self.assertEqual(r.git('ls-tree','-r','--name-only','main',repo=archive),'scripts/intro.py')
        self.assertEqual(r.git('rev-list','--count','main',repo=archive),'2')
        output=self.cmd('--project','second','report','--standalone')
        report=Path(output.strip().splitlines()[-1]).parent
        self.assertEqual((report/'base.patch').read_bytes(),b'')
        receipt=r.extension('replay').receipt(report,self.root/'restored')
        self.assertTrue(receipt['source_verified'])
        self.assertEqual((self.root/'restored/scripts/intro.py').read_text(),'duration=25')
    def test_empty_scope_cannot_bypass_exclusions(self):
        for name,contents in [('private',False),('.hidden',False),('junk',True)]:
            scope=self.second/name
            scope.mkdir()
            if contents:(scope/'draft.txt').write_text('unsupported')
            self.cmd('projects','add','second',self.second,'--scope','src','--scope',name,'--codex',fail=True)
            self.assertFalse(self.other.exists() or (self.second/'.codex/hooks.json').exists())
    def test_excluded_file_is_exact(self):
        (self.second/'src/folder').mkdir()
        for name in ['src/folder','src/next/','src/../other','../outside.py','other/notes.py']:
            self.cmd('projects','add','second',self.second,'--scope','src','--exclude-file',name,fail=True)
            self.assertFalse(self.other.exists())
        self.cmd('projects','add','second',self.second,'--scope','src','--exclude-file','src/private-local.py')
        self.assertEqual(json.loads(self.cmd('projects','list','--json'))[1]['exclusions'],['src/private-local.py'])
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
        self.assertNotIn('跨客户端调用',self.cmd('tree',cwd=self.second))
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
    def test_corrupt_secondary_project_display_caches_do_not_hide_default(self):
        self.add()
        for file in ('files.json','heartbeat.json','last.json','codex.seen'):
            (self.other/file).write_bytes(b'{"unfinished')
        items=json.loads(self.cmd('projects','list','--json'))
        self.assertEqual({it['name'] for it in items},{'default','second'})
        self.assertEqual(next(it for it in items if it['name']=='second')['state'],'attention')
        self.assertEqual((self.other/'files.json').read_bytes(),b'{"unfinished')

    def test_gui_snapshot_is_read_only_and_archiving_preserves_pause(self):
        self.add()
        self.cmd('--project','second','pause')
        prev=r.read(self.other/'last.json')
        self.cmd('projects','archive','second')
        stats=json.loads(self.cmd('projects','list','--json'))
        self.assertEqual(stats[1]['state'],'archived')
        self.assertEqual(stats[1]['hooks'],['codex'])
        self.assertEqual(json.loads(self.cmd('--project','second','tasks','--json'))['tasks'],[])
        self.cmd('projects','restore','second')
        self.assertTrue((self.other/'paused').exists())
        self.assertEqual(r.read(self.other/'last.json'),prev)
        self.cmd('--project','second','resume')
        self.assertFalse((self.other/'paused').exists())
        self.assertFalse((self.store/'paused').exists())

    def test_selection_change_after_ui_preview_aborts_before_open(self):
        names=[('src',True)]
        import scope
        stamp=scope.selection_stamp(self.second,names)
        (self.second/'src').rename(self.second/'old-src')
        (self.second/'src').write_text('x')
        self.cmd('projects','add','second',self.second,'--scope','src','--selection-check',stamp,fail=True)
        self.assertFalse(self.other.exists())
        (self.second/'src').unlink()
        (self.second/'old-src').rename(self.second/'src')
        self.cmd('projects','add','second',self.second,'--scope','src','--selection-check',stamp)
        self.assertTrue(self.other.exists())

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
        self.assertIn('跨客户端调用',graph)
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
    def test_no_implicit_default_for_project_commands(self):
        (self.first/'src/main.py').write_text('changed')
        before=r.read(self.store/'last.json')
        for action in ('capture','pause','log','cleanup','report','analyze','storage','traces'):
            with self.subTest(action=action):self.cmd(action,fail=True)
        self.assertEqual(r.read(self.store/'last.json'),before)
        self.assertFalse((self.store/'paused').exists())
        outside=self.first/'other'
        outside.mkdir()
        self.cmd('capture',cwd=outside,fail=True)
        self.cmd('--project','default','capture')
        self.assertNotEqual(r.read(self.store/'last.json'),before)

    def test_excluded_cwd_and_edit(self):
        self.add()
        (self.second/'other').mkdir()
        (self.second/'other/skip.py').write_text('outside')
        (self.second/'src/main.py').write_text('unrelated change')
        before=r.read(self.other/'last.json')
        for kind in ['codex','deepseek']:
            self.event(self.second,kind,'ignore',cwd=str(self.second/'other'))
            self.event(self.second,kind,'ignore',cwd=str(self.second),hook_event_name='PostToolUse',
                       tool_name='edit',tool_input=dict(file_path='other/skip.py'))
        self.assertEqual(before,r.read(self.other/'last.json'))
        self.assertFalse(list((self.other/'links').glob('*')))
        self.event(self.second,'codex','in-scope',cwd=str(self.second))
        self.assertIn('check sample code',self.cmd('log',cwd=self.second)+self.cmd('trace',r.fingerprint('in-scope|one'),cwd=self.second))

    def test_selected_file_cannot_become_directory(self):
        path=self.second/'unit.py'
        path.write_text('x=1')
        self.cmd('projects','add','second',self.second,'--scope',path.name)
        head=r.read(self.other/'last.json')
        path.unlink()
        path.mkdir()
        (path/'foreign.py').write_text('outside')
        self.cmd('capture',cwd=self.second,fail=True)
        self.assertEqual(head,r.read(self.other/'last.json'))
        self.assertNotIn('unit.py/foreign.py',r.read(self.other/'files.json'))
        (path/'foreign.py').unlink()
        path.rmdir()
        self.cmd('capture',cwd=self.second)
        path.write_text('x=2')
        self.cmd('capture',cwd=self.second)
        self.assertEqual(r.git('show','main:unit.py',repo=self.other/'history.git'),'x=2')

    def test_parallel_names_and_identical_turns_use_distinct_project_codes(self):
        solo,=json.loads(self.cmd('projects','list','--json'))
        self.assertEqual(solo['displayTitle'],'garden')
        self.assertIsNone(solo['displayCode'])
        (self.root/'other').mkdir()
        self.second=self.second.rename(self.root/'other'/'garden')
        self.add()
        for root in (self.first,self.second):
            self.event(root,'codex','same')
            self.event(root,'codex','same',hook_event_name='PostToolUse',tool_name='Bash',
                       tool_input=dict(command='pytest'),tool_response=dict(exit_code=0))
        def note(project):
            rows=json.loads(self.cmd('--project',project,'timeline','archive'))['rows']
            return next(step for row in rows for step in row['steps'] if step.get('model_note'))
        left,right=note('default'),note('second')
        self.assertEqual(left['model_note']['key'],right['model_note']['key'])
        for key,step,value in [('second',right,'deepseek-v4-pro'),('default',left,'gpt-5')]:
            data=dict(id=step['id'],previous='',value=value,turn=True)
            self.assertEqual(json.loads(self.cmd('--project',key,'model-note',data=data))['status'],'saved')
        self.assertEqual(note('default')['model_note']['value'],'gpt-5')
        self.assertEqual(note('second')['model_note']['value'],'deepseek-v4-pro')
        projects=r.extension('projects')
        codes=[]
        for row in json.loads(self.cmd('projects','list','--json')):
            key=projects.project_key(row['name'],row['root'])
            self.assertEqual(row['displayCode'],key[:6].upper())
            self.assertEqual(row['displayTitle'],'['+key[:6].upper()+'] garden')
            codes.append(key)
        self.assertNotEqual(codes[0],codes[1])
        # Even deliberately colliding short codes must remain distinguishable.
        self.assertEqual(projects.badges({'a':'abcdef12','b':'abcdef34','c':'09876543'}),
                         {'a':'ABCDEF12','b':'ABCDEF34','c':'098765'})

    def test_cached_overview(self):
        self.add()
        r.write(self.other/'codex.seen',dict(time=1234567890,action='start',extra='not copied'))
        r.write(self.other/'antigravity.seen',dict(time=1234567888))
        self.cmd('pause',cwd=self.second)
        self.second.rename(self.root/'moved')
        rows=json.loads(self.cmd('projects','list','--json'))
        self.assertEqual([row['name'] for row in rows],['default','second'])
        self.assertEqual(rows[1]['state'],'paused')
        self.assertTrue(rows[1]['traceReview'])
        self.assertEqual(rows[1]['scope'],{'src':'directory'})
        self.assertEqual(rows[1]['files'],1)
        self.assertEqual(rows[1]['clientEvents'],{'codex':1234567890})
        self.assertNotIn('not copied',json.dumps(rows))
        self.assertEqual(rows[0]['clientEvents'],{})
        self.assertFalse(rows[1]['sync'])
        self.assertNotIn('history.git',json.dumps(rows))

    def test_storage_warning_is_independent_of_state_and_local_to_one_project(self):
        self.add()
        (self.second/'src/main.py').write_text('x=2')
        self.cmd('--project','second','capture')
        marker=self.other/'storage.issue'
        r.write(marker,dict(time=time.time(),problem='private diagnostic'))
        r.write(self.other/'usage.json',dict(time=time.time(),used=256*1048576))
        before=marker.read_bytes()
        for state in ('attention','paused','archived'):
            if state=='paused':self.cmd('--project','second','pause')
            if state=='archived':self.cmd('projects','archive','second')
            default,second=json.loads(self.cmd('projects','list','--json'))
            self.assertIs(default['storageBlocked'],False)
            self.assertIs(second['storageBlocked'],True)
            self.assertEqual(second['state'],state)
            self.assertNotIn('private diagnostic',json.dumps(second))
            self.assertEqual(marker.read_bytes(),before)
        for path in (self.first,self.second,self.store/'reports',self.store/'projects/third',self.other/'reports'):
            self.cmd('--project','second','report','--out',path,fail=True)
        self.assertFalse((self.store/'reports').exists())
        self.assertFalse((self.store/'projects/third').exists())
        out=self.cmd('--project','second','report','--standalone','--out',self.root/'external')
        self.assertTrue(Path(out.strip()).is_file())
        self.assertEqual(marker.read_bytes(),before)
        self.cmd('projects','restore','second')
        data=json.loads(self.cmd('--project','second','storage','--json'))
        self.assertIs(data['storageBlocked'],False)
        self.assertFalse(marker.exists())
        self.assertTrue((self.other/'paused').exists())

    def test_old_heartbeat_is_not_current(self):
        r.write(self.store/'heartbeat.json',dict(version='0.7.0-beta.3',time=time.time()))
        row=json.loads(self.cmd('projects','list','--json'))[0]
        self.assertEqual(row['state'],'attention')
        r.write(self.store/'manifest.json',dict(version=r.VERSION,build=11))
        for build,expected in ((10,'attention'),(11,'running'),(None,'attention')):
            beat=dict(version=r.VERSION,time=time.time(),build='abc')
            if build is not None:beat['package_build']=build
            r.write(self.store/'heartbeat.json',beat)
            row=json.loads(self.cmd('projects','list','--json'))[0]
            self.assertEqual(row['state'],expected)
        (self.store/'heartbeat.json').unlink()
        r.write(self.store/'reset.json',dict(phase='invalid'))
        self.assertEqual(json.loads(self.cmd('projects','list','--json'))[0]['state'],'attention')

    def cut_registry(self,*args):
        code="""import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import recorder as r
original=r.write
def cut(path,data):
    if path.name=='projects.json':os._exit(77)
    original(path,data)
r.write=cut
r.extension('projects').main(r,sys.argv[3:])
"""
        result=subprocess.run([sys.executable,'-IB','-c',code,self.store,*args],capture_output=True,timeout=40)
        self.assertEqual(result.returncode,77,result.stderr)

    def test_adding_a_project_after_interrupted_registration_is_scoped_and_idempotent(self):
        args=['projects','add','second',str(self.second),'--scope','src','--codex','--no-prompts','--kimi']
        self.cut_registry(*args)
        self.assertTrue((self.other/'prompts.disabled').is_file())
        hook=self.second/'.codex/hooks.json'
        before=hook.read_bytes()
        initial=r.read(self.other/'last.json')
        self.assertNotIn('second',r.read(self.store/'projects.json',{}))
        self.cmd(*args[:-2],fail=True)
        self.cmd(*args[:-1],fail=True)
        self.assertEqual(before,hook.read_bytes())
        self.assertEqual(initial,r.read(self.other/'last.json'))
        self.cmd(*args)
        self.assertEqual(before,hook.read_bytes())
        self.assertEqual(initial,r.read(self.other/'last.json'))
        self.assertTrue((self.other/'prompts.disabled').exists())
        self.assertIn('second',r.read(self.store/'projects.json',{}))
        self.assertGreaterEqual(r.read(self.other/'resumed.json')['since'],r.read(self.other/'sources.enabled')['kimi'])
        self.assertFalse((self.other/'adding').exists())
        self.cmd(*args,fail=True)
        (self.second/'src/main.py').write_bytes(b'x=3')
        self.cmd('--project','second','capture')
        self.assertNotEqual(initial,r.read(self.other/'last.json'))

    def test_archive_and_restore_retry_preserve_manual_pause_and_hooks(self):
        self.add()
        hook=self.second/'.codex/hooks.json'
        before=hook.read_bytes()
        pause=self.other/'paused'
        for manual in (False,True):
            if manual:self.cmd('--project','second','pause')
            self.cut_registry('projects','archive','second')
            self.assertTrue(pause.exists())
            self.cmd('projects','archive','second')
            self.assertFalse(hook.exists())
            self.cut_registry('projects','restore','second')
            self.cmd('projects','restore','second')
            self.assertEqual(before,hook.read_bytes())
            self.assertEqual(pause.exists(),manual)
            self.assertNotIn('archived',r.read(self.store/'projects.json')['second'])
