"""Evidence of project delivery is distinct from permission and installed files."""
import contextlib,json,time,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_client_options,test_projects

class Checks(unittest.TestCase):
    def setUp(self):
        self.case=test_client_options.Options()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.home=self.case.base/'client-fixture'

    def check(self):
        with patch.object(Path,'home',return_value=self.home),patch.object(r,'inventory',side_effect=AssertionError), \
                patch.object(r,'git',side_effect=AssertionError),patch.object(r,'build_id',side_effect=AssertionError):
            return json.loads(self.case.change('--check'))

    def test_missing_modified_and_matching_project_hooks(self):
        self.assertEqual(self.check()['clients']['codex']['setup'],'missing')
        hooks=r.extension('hooks')
        with contextlib.ExitStack() as tx:
            hooks.update(r.CFG,r.BASE/'recorder.py',tx)
            self.assertEqual(self.check()['clients']['codex']['setup'],'configured')
            path=r.ROOT/'.codex/hooks.json'
            cfg=json.loads(path.read_bytes())
            cfg['hooks'].pop('Stop')
            r.write(path,cfg)
            self.assertEqual(self.check()['clients']['codex']['setup'],'changed')
            path.write_text('{')
            self.assertEqual(self.check()['clients']['codex']['setup'],'invalid')

    @unittest.skipIf(r.host.WINDOWS,'POSIX interpreter aliases')
    def test_owned_alias_for_same_interpreter_only(self):
        alias=r.BASE/'python-alias'
        alias.symlink_to(r.CFG['python'])
        hooks=r.extension('hooks')
        with contextlib.ExitStack() as tx:
            hooks.update(dict(r.CFG,python=str(alias)),r.BASE/'recorder.py',tx)
            path=r.ROOT/'.codex/hooks.json'
            self.assertEqual(self.check()['clients']['codex']['setup'],'changed')
            r.write(r.HOME/'hooks.json',json.loads(path.read_bytes()))
            self.assertEqual(self.check()['clients']['codex']['setup'],'configured')
            cfg=json.loads(path.read_bytes())
            for entries in cfg['hooks'].values():
                entries[0]['hooks'][0]['command']=f'{alias} -IB "{r.BASE}/recorder.py" codex'
            if ' ' not in str(alias):
                r.write(path,cfg)
                r.write(r.HOME/'hooks.json',cfg)
                self.assertEqual(self.check()['clients']['codex']['setup'],'configured')
            alias.unlink()
            alias.write_text('unrelated')
            self.assertEqual(self.check()['clients']['codex']['setup'],'changed')

    def test_disabled_clients_and_reader_evidence(self):
        with patch.object(self.case.sources,'locations',side_effect=AssertionError):
            self.assertEqual(set(self.check()['clients']),{'codex'})
        self.case.change('--enable','kimi','--enable','deepseek')
        idx=self.case.sources.locations(self.home)['kimi-cli']/'session_index.jsonl'
        idx.parent.mkdir(parents=True)
        idx.write_text('unrelated data')
        old=time.time()-120
        r.write(r.HOME/'kimi-cli.seen',dict(time=old,action='test',prompt='not for display'))
        r.write(r.HOME/'deepseek.seen',dict(time=old,mode='invented',action='not safe'))
        (r.HOME/'kimi-app.issue').touch()
        with patch.object(r.host,'open_source',wraps=r.host.open_source) as opened:
            raw=self.check()
            self.assertNotIn(idx,[a.args[0] for a in opened.call_args_list])
        self.assertNotIn(str(self.home),str(raw))
        self.assertNotIn('not for display',str(raw))
        self.assertNotIn('invented',str(raw))
        self.assertNotIn('not safe',str(raw))
        rows=raw['clients']
        self.assertEqual(rows['kimi-cli']['setup'],'index')
        self.assertEqual(rows['kimi-cli']['received'],old)
        self.assertIsNone(rows['kimi-cli']['occurred'])
        self.assertEqual(rows['kimi-app']['setup'],'no-index')
        self.assertTrue(rows['kimi-app']['issue'])
        self.assertEqual(rows['deepseek']['setup'],'bridge')
        self.assertNotIn('zcode',rows)
        self.assertGreater(raw['at'],old)
        self.assertEqual(raw['state'],'offline')
        (r.HOME/'paused').touch()
        self.assertEqual(self.check()['state'],'paused')

    def test_delayed_client_log_is_not_a_live_event(self):
        self.case.change('--enable','kimi')
        first=self.check()
        reader=self.case.sources.Reader(r,self.home)
        def emit(path,rec,state,send,mode,*_):
            if mode=='kimi-cli':send('kimi','session','t','test',mode,'',event_ms=(first['at']-65)*1000)
        with patch.object(self.case.sources,'kimi',emit),patch.object(r,'record'):
            reader.poll()
        data=self.check()['clients']['kimi-cli']
        self.assertLess(data['occurred'],first['at'])
        self.assertGreater(data['received'],first['at'])
        self.assertFalse((r.HOME/'kimi.seen').exists())

    def test_one_receipt_per_batch_and_late_turn_cannot_mask_a_test(self):
        self.case.change('--enable','kimi')
        reader=self.case.sources.Reader(r,self.home)
        t=time.time()-2
        events=[('start',t-2),('test',t)]
        def emit(path,rec,state,send,mode,*_):
            if mode=='kimi-cli':
                for action,ts in events:send('kimi','session','t',action,mode,'',event_ms=ts*1000)
        with patch.object(self.case.sources,'kimi',emit),patch.object(r,'record'),patch.object(r,'write',wraps=r.write) as writes:
            reader.poll()
            events[:]=[('start',t-80)]
            reader.poll()
            self.assertEqual(sum(a.args[0].name=='kimi-cli.seen' for a in writes.call_args_list),1)
        data=self.check()['clients']['kimi-cli']
        self.assertEqual(data['action'],'test')
        self.assertAlmostEqual(data['occurred'],t,places=4)

class ProjectChecks(unittest.TestCase):
    def test_other_projects_and_unselected_files_cannot_verify(self):
        case=test_projects.Projects()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.add()
        def check():return json.loads(case.cmd('--project','second','clients','--check'))
        first=check()
        before=r.read(case.other/'last.json')
        self.assertEqual(first['clients']['codex']['setup'],'configured')
        self.assertIsNone(first['clients']['codex']['received'])
        case.event(case.first,'codex','elsewhere')
        case.cmd('codex',data=dict(cwd=str(case.second),hook_event_name='PostToolUse',session_id='outside',
                 tool_name='Edit',tool_input={'file_path':'unselected/test.js'}))
        self.assertIsNone(check()['clients']['codex']['received'])
        self.assertEqual(before,r.read(case.other/'last.json'))
        case.event(case.second,'codex','linked')
        current=check()['clients']['codex']
        self.assertGreater(current['occurred'],first['at'])
        self.assertEqual(current['action'],'start')
        self.assertEqual(current['received'],current['occurred'])
