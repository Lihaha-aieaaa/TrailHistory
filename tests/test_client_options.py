"""Per-project reader and bridge permissions, using only synthetic client data."""
import contextlib,io,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import recorder as r,test_installer,test_projects

class Options(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        root=self.base/'project'
        (root/'pair-lab').mkdir(parents=True)
        store=self.base/'store'
        store.mkdir()
        info=root.stat()
        cfg=dict(r.CFG,root=str(root),identity=[info.st_dev,info.st_ino],codex=True,deepseek=False)
        cfg_patch=patch.multiple(r,BASE=store,HOME=store,ROOT=root,CFG=cfg,REPO='')
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)
        r.write(store/'settings.json',cfg)
        self.marker=store/'sources.enabled'
        self.adapters=r.extension('adapters')
        self.access=r.extension('client_access')
        self.sources=r.extension('sources')

    def change(self,*args):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            r.command(['clients',*args])
        return output.getvalue()

    def overview(self):
        return r.extension('projects').overview(r,{})[0]

    def test_selected_events_and_hooks(self):
        for label in ('codex','kimi-cli','kimi-app','zcode','deepseek'):
            r.write(r.HOME/(label+'.seen'),dict(time=120))
        self.assertEqual(self.overview()['optionalClients'],[])
        self.assertEqual(self.overview()['clientEvents'],{'codex':120})
        self.change('--enable','kimi','--enable','deepseek')
        row=self.overview()
        self.assertEqual(row['optionalClients'],['kimi','deepseek'])
        self.assertEqual(row['hooks'],['codex'])
        self.assertEqual(row['clientEvents'],{'codex':120,'kimi-cli':120,'kimi-app':120,'deepseek':120})
        status=self.change('--disable','kimi','--enable','zcode','--disable','deepseek')
        self.assertIn('kimi-app 未启用',status)
        self.assertIn('deepseek 未启用',status)
        self.assertEqual(self.overview()['clientEvents'],{'codex':120,'zcode':120})

    def test_legacy_grants_and_invalid_policy(self):
        r.CFG.pop('deepseek')
        r.write(r.HOME/'settings.json',r.CFG)
        self.marker.touch()
        self.assertEqual(self.overview()['optionalClients'],['kimi','zcode','deepseek'])
        self.change('--disable','zcode')
        self.assertEqual(r.read(self.marker),{'kimi':0})
        self.assertTrue(self.adapters.enabled('deepseek',r.CFG))
        with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            self.change('--enable','kimi','--disable','kimi')
        self.marker.write_text('{"zcode":true}')
        self.assertFalse(self.overview()['sources'])
        self.assertEqual(self.overview()['state'],'attention')
        with self.assertRaises(ValueError):self.change('--enable','kimi')

    def test_explicit_main_home_does_not_edit_secondary_registry(self):
        r.CFG.update(home=str(r.BASE))
        r.write(r.BASE/'settings.json',r.CFG)
        registry={'second':{'deepseek':False}}
        r.write(r.BASE/'projects.json',registry)
        self.change('--enable','deepseek')
        self.assertTrue(r.read(r.BASE/'settings.json')['deepseek'])
        self.assertEqual(r.read(r.BASE/'projects.json'),registry)
        with self.access.permission(r,'deepseek') as allowed:self.assertTrue(allowed)

    def test_replaced_root_and_failed_update(self):
        with patch.object(self.access,'select_readers',side_effect=OSError),self.assertRaises(OSError):
            self.change('--enable','deepseek','--enable','kimi')
        self.assertFalse(r.read(r.HOME/'settings.json')['deepseek'])
        r.ROOT.rename(self.base/'previous')
        r.ROOT.mkdir()
        with self.assertRaises(ValueError):self.change('--enable','zcode')
        self.assertFalse(self.marker.exists())

    def test_disabled_clients_do_not_access_indexes_or_originals(self):
        originals=r.extension('originals')
        reader=self.sources.Reader(r,self.base/'clients')
        with patch.object(self.sources,'database_stamp',return_value=()) as db,patch.object(self.sources,'kimi') as kimi:
            reader.poll()
            db.assert_not_called()
            kimi.assert_not_called()
            self.change('--enable','zcode')
            reader.poll()
            db.assert_called_once()
            kimi.assert_not_called()
            self.change('--disable','zcode')
            reader.poll()
            db.assert_called_once()
        with patch.object(originals,'roots',side_effect=AssertionError):
            for agent in ('kimi','zcode','deepseek'):
                link=dict(agent=agent,session='example',original={'kind':'kimi-app'})
                self.assertEqual(originals.verify(r,link,True),{'status':'disabled'})

    def test_hook_already_waiting_for_input_rechecks_grant(self):
        self.change('--enable','deepseek')
        self.assertTrue(r.CFG['deepseek'])
        r.write(r.BASE/'settings.json',dict(r.CFG,deepseek=False))
        target=r.ROOT/'pair-lab/main.py'
        data=dict(session_id='late',hook_event_name='PostToolUse',tool_name='edit',
                  tool_input=dict(file_path=str(target)))
        with patch.object(r,'record') as direct,patch.object(r.extension('associations'),'hook') as outer:
            for cwd in [r.ROOT,r.ROOT.parent]:
                event=json.dumps(data|dict(cwd=str(cwd))).encode()
                with patch.object(sys,'stdin',SimpleNamespace(buffer=io.BytesIO(event))):
                    r.extension('projects').dispatch(r,['deepseek'])
            direct.assert_not_called()
            outer.assert_not_called()
        originals=r.extension('originals')
        with patch.object(originals,'roots',side_effect=AssertionError):
            self.assertEqual(originals.verify(r,dict(agent='deepseek',session='late')),{'status':'disabled'})

    def test_disabled_bridge_is_rechecked_before_a_late_child_is_attributed(self):
        self.change('--enable','deepseek')
        r.write(r.BASE/'settings.json',dict(r.CFG,deepseek=False))
        event=dict(cwd=str(r.ROOT),session_id='child',turn_id='child-turn',hook_event_name='UserPromptSubmit',
                   prompt='independent check')
        with patch.dict('os.environ',DSH_SESSION_ID='old-launcher',DSH_TRAIL_CALL='old-tool-call-id'), \
                patch.object(sys,'stdin',SimpleNamespace(buffer=io.BytesIO(json.dumps(event).encode()))), \
                patch.object(r,'snapshot'),patch.object(r,'prompt_text',return_value=''):
            r.extension('projects').dispatch(r,['codex'])
        child=r.relationship(r.turn_key('codex','child','child-turn'))
        self.assertEqual(child.get('edge'),'root')
        self.assertNotIn('pending_call',child)
        self.assertFalse((r.HOME/'calls.json').exists())

    def test_revocation_is_scoped_to_the_event_and_keeps_the_codex_stop(self):
        self.change('--enable','deepseek')
        config=r.CFG
        r.write(r.BASE/'settings.json',dict(config,deepseek=False))
        event=self.adapters.hook('codex',dict(hook_event_name='Stop',cwd=str(r.ROOT),
            session_id='child',turn_id='one',_upstream='deepseek'),
            dict(DSH_SESSION_ID='old-launcher',DSH_TRAIL_CALL='old-tool-call-id'))
        with self.access.permission(r,'codex',event=event) as allowed:
            self.assertTrue(allowed)
            self.assertIs(r.CFG,config)
            self.assertFalse(event.get('_launcher') or event.get('_call') or event.get('_upstream'))
            calls=r.extension('calls')
            with patch.object(calls,'direct_child',side_effect=AssertionError):
                self.assertIsNone(calls.child_scope(r,{},event))
        self.assertTrue(r.CFG['deepseek'])

    def test_keep_zcode_cursor_and_hint_when_only_kimi_changes(self):
        self.marker.touch()
        reader=self.sources.Reader(r,self.base/'clients')
        hint=('zcode','turn')
        with (patch.object(self.sources,'database_stamp',return_value=('stable',)),
              patch.object(self.sources,'zcode') as query,patch.object(self.sources,'kimi'),
              patch('time.monotonic',return_value=5)):
            reader.poll()
            reader.active={'a.py':(4,hint),'b.py':(4,('kimi','turn'))}
            self.change('--disable','kimi')
            reader.poll()
            self.assertIsNone(reader.trigger(['b.py']))
            self.assertEqual(reader.trigger(['a.py']),hint)
            self.change('--enable','kimi')
            reader.poll()
            query.assert_called_once()

    def test_live_toggle_keeps_cursor_and_skips_disabled_events(self):
        reader=self.sources.Reader(r,self.base/'clients')
        root=reader.paths['kimi-cli']
        folder=root/'sessions'/'example'
        wire=folder/'agents/main/wire.jsonl'
        wire.parent.mkdir(parents=True)
        index=root/'session_index.jsonl'
        index.write_text(json.dumps(dict(sessionId='example',sessionDir=str(folder),workDir=str(r.ROOT)))+'\n')
        def append(stamp):
            entry=dict(time=stamp,type='turn.prompt',turnId=str(stamp),origin={'kind':'user'},input='hello')
            with wire.open('a') as f:f.write(json.dumps(entry)+'\n')
        with patch.object(r,'record') as record,patch.object(self.sources,'database_stamp',return_value=()) as db:
            append(19999)
            with patch('time.time',return_value=20):self.change('--enable','kimi')
            append(20001)
            reader.poll()
            db.assert_not_called()
            with patch.object(r.host,'open_source',wraps=r.host.open_source) as opened:
                self.change('--enable','zcode')
                reader.poll()
                self.change('--disable','zcode')
                reader.poll()
                self.assertNotIn(index,[c.args[0] for c in opened.call_args_list])
                self.assertNotIn(wire,[c.args[0] for c in opened.call_args_list])
            self.assertEqual(r.read(self.marker),{'kimi':20000})
            self.change('--disable','kimi')
            reader.active['pair-lab/change.py']=(0,('kimi','turn'))
            with patch.object(r,'snapshot') as capture:
                reader.capture()
                self.assertIsNone(capture.call_args.kwargs['trigger'])
            append(30001)
            reader.poll()
            with patch('time.time',return_value=40):self.change('--enable','kimi')
            append(40001)
            reader.poll()
            reader.poll()
            self.assertEqual([c.args[1]['event_ms'] for c in record.call_args_list],[20001,40001])

    def test_watcher_picks_up_changes_on_existing_heartbeat(self):
        # An initialized, idle store has an inventory even when its scope is empty.
        # A missing inventory explicitly requests recovery and an early capture.
        r.write(r.HOME/'files.json',{})
        monitor=r.extension('monitor')
        now=0
        calls=[]
        def wait(timeout):
            nonlocal now
            now+=1
            if now==1:r.write(self.marker,{'kimi':1})
            if now==12:self.marker.unlink()
            if now==22:r.write(self.marker,{'zcode':2})
        def kimi(path,r,state,emit,label,*args):calls.append((now,label))
        def database(*args):calls.append((now,'zcode'));return ()
        watch=contextlib.nullcontext((lambda items:False,wait,{}))
        clock=SimpleNamespace(monotonic=lambda:now,time=lambda:0)
        with (patch.object(monitor,'time',clock),patch.object(r,'build_id',return_value='test'),
              patch.object(r,'inventory',return_value={}) as inventory,patch.object(r,'reconcile',return_value=None),
              patch.object(r,'snapshot') as snapshot,
              patch.object(r.extension('watch_backend'),'open_watcher',return_value=watch),
              patch.object(self.sources,'kimi',kimi),patch.object(self.sources,'database_stamp',database)):
            monitor.run(r,lambda:now<35)
        self.assertEqual(sorted(calls),[(10,'kimi-app'),(10,'kimi-cli'),(30,'zcode')])
        self.assertEqual(inventory.call_count,4)
        snapshot.assert_not_called()

class ClientCLI(unittest.TestCase):
    def test_install_flags(self):
        case=test_installer.Installer()
        case.setUp()
        self.addCleanup(case.doCleanups)
        for flags,readers,deepseek in [([],[],False),(['--kimi'],['kimi'],False),
                (['--zcode','--deepseek'],['zcode'],True),(['--sources'],['kimi','zcode'],False)]:
            with self.subTest(flags=flags),patch.object(sys,'argv',case.args+flags),patch.object(case.app,'install') as install:
                case.app.main()
                args=install.call_args.args[0]
                self.assertEqual(args.deepseek,deepseek)
                access=r.extension('client_access')
                with patch.object(access,'select_readers') as select:
                    access.initial_readers(r,args)
                    self.assertEqual(select.call_args.args[2],readers)

    def test_project_selection_and_bridge_gate(self):
        case=test_projects.Projects()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.cmd('projects','add','second',case.second,'--scope','src','--kimi')
        before=r.read(case.store/'settings.json')
        case.cmd('clients','--enable','zcode',fail=True)
        def row():return json.loads(case.cmd('projects','list','--json'))[1]
        self.assertEqual(row()['optionalClients'],['kimi'])
        target=case.second/'src/main.py'
        data=dict(cwd=str(case.root),session_id='example',turn_id='a',tool_name='edit',
                  hook_event_name='PostToolUse',tool_input=dict(file_path=str(target)))
        def ignored():
            last=r.read(case.other/'last.json')
            case.cmd('deepseek',data=data)
            case.cmd('deepseek',data=data|dict(cwd=str(case.second)))
            self.assertEqual(r.read(case.other/'last.json'),last)
        target.write_text('x=2')
        ignored()
        self.assertFalse((case.other/'deepseek.seen').exists())
        case.cmd('--project','second','clients','--enable','deepseek','--enable','zcode','--disable','kimi')
        self.assertEqual(row()['optionalClients'],['zcode','deepseek'])
        case.cmd('deepseek',data=data|dict(cwd=str(case.second)))
        self.assertIn('deepseek',row()['clientEvents'])
        case.cmd('--project','second','clients','--disable','deepseek')
        target.write_text('x=3')
        ignored()
        self.assertNotIn('deepseek',row()['clientEvents'])
        self.assertEqual(r.read(case.store/'settings.json'),before)
