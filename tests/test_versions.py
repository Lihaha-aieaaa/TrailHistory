import csv,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import cleanup,recorder as r,replay,report,share,test_recorder,versions
from test_segments import interactive,old_reset

class Analysis(unittest.TestCase):
    def test_partial_capture_cannot_bind_checks_or_ci_to_a_version(self):
        import timeline
        from test_activity import step
        partial=step(1,files=['M\tapp.py'],capture='partial')
        check=step(1,action='test',result='pytest exit=0',capture='complete')
        events=[partial,check,step(1,tree=2,files=['M\tapp.py']),check]
        ci={partial['tree']:[dict(run_ref='b'*16,workflow='c'*16,attempt=1,result='success')]}
        data=versions.analyze(events,{'codex'},ci)
        first,other,restored=data['versions']
        self.assertEqual(first['tests'][0]['result'],'unknown')
        self.assertEqual(first['tests'][0]['exit_code'],0)
        self.assertEqual(restored['tests'][0]['result'],'passed')
        self.assertEqual(data['summary']['changes_without_result'],2)
        self.assertEqual(data['actions'][partial['tree']][0]['versions'],[3])
        _,strip=timeline.version_select(data)
        self.assertIn('class="segment warn" data-select="1"',strip)
        self.assertIn('class="segment ok" data-select="3"',strip)
        with tempfile.TemporaryDirectory() as tmp:
            versions.export(Path(tmp),data)
            with (Path(tmp)/'versions.csv').open() as f:
                rows=list(csv.DictReader(f))
            self.assertEqual((rows[0]['passed'],rows[0]['unknown'],rows[0]['actions']),('0','1','0'))
            self.assertEqual((rows[2]['passed'],rows[2]['actions']),('1','1'))

    def test_version_counts_keep_delayed_and_concurrent_command_exits_separate(self):
        import timeline
        from test_activity import step
        events=[step(1,action='test',result='pytest exit=0',files=['M\tx.py']),
                step(2,'kimi',action='test',result='pytest exit=0')]
        data=versions.analyze(events,{'codex','kimi'})
        self.assertEqual(data['summary']['changes_without_result'],1)
        self.assertIn('class="segment warn"',timeline.version_select(data)[1])
        with tempfile.TemporaryDirectory() as tmp:
            versions.export(Path(tmp),data)
            with (Path(tmp)/'versions.csv').open() as f:row,=csv.DictReader(f)
            self.assertEqual((row['passed'],row['unknown']),('0','2'))
            with (Path(tmp)/'checks.csv').open() as f:commands=list(csv.DictReader(f))
            self.assertEqual([(c['exit_code'],c['evidence']) for c in commands],
                             [('0','concurrent_change'),('0','delayed')])

    def test_adjacent_only(self):
        def event(tree,source,action,**kw):
            return dict(commit='a'*40,tree=tree*40,source=source,action=action,files=[],**kw)
        first=event('a','codex','edit')|dict(files=['M\tx.py'])
        second=event('b','codex','test',result='exit=0')|dict(files=['M\ty.py'])
        events=[first,event('a','deepseek','test',result='exit=0'),second,
                event('b','kimi','test',result='exit=1',verification='sandbox_unavailable'),
                event('b','kimi','test',result='exit=0',unconfirmed=True),event('a','backup','edit')]
        data=versions.analyze(events,{'codex','deepseek','kimi'})
        self.assertEqual([(v['first'],v['last']) for v in data['versions']],[(1,2),(3,5),(6,6)])
        self.assertEqual(data['summary'],dict(steps=6,versions=3,multiple_clients=2,changes_without_result=1,
                                           passed=2,failed=0,unknown=0,sandbox_unavailable=1,tool_error=0))
        self.assertEqual(data['versions'][1]['uncertain_steps'],[5])
        self.assertTrue(data['versions'][2]['reconstructed'])
    def test_old_sessions(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(r,'HOME',Path(tmp).resolve()):
            folder=r.HOME/'links'
            folder.mkdir(parents=True)
            def put(i,**kw):
                r.write(folder/(str(i)*10+'.json'),dict(agent='codex',session='s',closed=True)|kw)
            put(1,retrospective=True)
            put(2,time=10)
            put(3,time=15,closed=False)
            put(4,time=30,session='ok')
            put(5,session='old')
            self.assertEqual([item['session'] for item in share.closed_sessions(r)],['ok'])
            with self.assertRaises(ValueError):share.locate(None,dict(agent='codex',retrospective=True))

class Archive(unittest.TestCase):
    def setUp(self):
        c=test_recorder.Pilot()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.c=c
        c.f.write_text('one')
        self.first=r.snapshot('codex','local','edit')
        r.snapshot('deepseek','local','test','node --test exit=0')
        c.f.write_text('two')
        self.last=r.snapshot('filesystem','local','change')
        local=patch.object(r,'REPO','')
        local.start()
        self.addCleanup(local.stop)
    def test_recorded_tool_errors_are_not_version_passes_or_sandbox_corrections(self):
        view=r.extension('version_view')
        raw=dict(cwd=str(r.ROOT),session_id='sample',turn_id='one',hook_event_name='PostToolUse',
                 tool_name='Bash',tool_input=dict(command='pytest'))
        def send(**response):
            event=r.extension('adapters').hook('codex',dict(raw,tool_response=response),{})
            r.record('codex',event)
            return r.head()
        interrupted=send(exit_code=0,success=False)
        send(is_error=True)
        send(exit_code=2,is_error=True)
        send(exit_code=0)
        sandbox=send(exit_code=0,tool_error=True)
        r.write(r.HOME/'verified-results.json',{sandbox:'sandbox_unavailable'})
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            steps=report.history(r)
            version=versions.analyze(steps,{'codex'})['versions'][-1]
            current=view.archive(r,view.tr('en'))['rows'][0]
        self.assertEqual([t['result'] for t in version['tests']],
                         ['tool_error','tool_error','failed','passed','sandbox_unavailable'])
        self.assertEqual(steps[-5]['commit'],interrupted)
        self.assertIn('Checks ✓1 ×1 ?3',current['state_text'])
        self.assertEqual([s['tone'] for s in current['steps'][-5:]],['warn','warn','bad','ok','warn'])
    def test_selected_tree(self):
        out=report.build(r,None,r.HOME/'reports',standalone=True)
        obj=r.read(out/'versions.json')
        self.assertEqual(obj['summary']['multiple_clients'],1)
        self.assertEqual(obj['versions'][0]['clients'],['codex','deepseek'])
        self.assertEqual(obj['versions'][0]['commit'],self.first)
        with (out/'versions.csv').open() as f:self.assertEqual(len(list(csv.DictReader(f))),2)
        self.assertEqual(r.read(out/'versions.schema.json'),versions.schema())
        for i,expected in enumerate([None,'one','one','two']):
            target=r.HOME/str(i)
            replay.verify(out,target,step=i)
            file=target/'pair-lab/maker.gd'
            self.assertEqual(file.read_text() if file.exists() else None,expected)
        with self.assertRaises(ValueError):replay.verify(out,r.HOME/'bad',step=4)
    def test_clear_and_undo(self):
        self.c.f.write_text('unrecorded')
        for name in ['reports','share','projects','links']:
            (r.HOME/name).mkdir(exist_ok=True)
            (r.HOME/name/'keep').write_text('ok')
        with patch.object(r,'REPO','sample/fixture'):
            with self.assertRaises(ValueError):cleanup.run(r,'clear',self.last)
        with self.assertRaises(ValueError):cleanup.run(r,'clear',self.first)
        self.assertEqual(cleanup.run(r)['steps'],3)
        state=old_reset(r)
        self.assertEqual(state['steps'],0)
        self.assertTrue(state['can_undo'])
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'two')
        self.assertFalse((r.HOME/'links').exists())
        with self.assertRaises(RuntimeError):r.git('cat-file','-e',self.first)
        for name in ['reports','share','projects']:self.assertTrue((r.HOME/name/'keep').exists())
        self.assertEqual(interactive(r,'undo',self.last)['head'],self.last)
        self.assertEqual((r.HOME/'links/keep').read_text(),'ok')
        self.assertEqual(self.c.f.read_text(),'unrecorded')
    def test_purge(self):
        old_reset(r)
        self.c.f.write_text('next')
        r.snapshot('filesystem','local','change')
        with self.assertRaises(ValueError):interactive(r,'undo',self.last)
        with self.assertRaises(ValueError):interactive(r,'purge',self.first)
        self.assertFalse(interactive(r,'purge',self.last)['backup'])
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'next')
        r.git('fsck','--strict')
    def test_new_links_and_symlinks(self):
        old_reset(r)
        (r.HOME/'links').mkdir()
        self.assertFalse(cleanup.run(r)['can_undo'])
        with self.assertRaises(ValueError):interactive(r,'undo',self.last)
        (r.HOME/'undo-clear/current').symlink_to(r.ROOT,target_is_directory=True)
        with self.assertRaises(ValueError):interactive(r,'purge',self.last)
        self.assertTrue(self.c.f.exists())
    def test_failure_rollback(self):
        rename=Path.rename
        def fail(p,to):
            if p.parent.name=='reset-stage' and p.name=='last.json':raise OSError('fault')
            return rename(p,to)
        with patch.object(Path,'rename',fail):
            with self.assertRaises(OSError):interactive(r,'clear',self.last)
        self.assertEqual(cleanup.run(r)['head'],self.last)
        self.assertEqual(r.read(r.HOME/'last.json')['head'],self.last)

class Boundaries(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
    def test_enumeration(self):
        import os
        other=r.ROOT/'outside'
        other.mkdir()
        (other/'test.py').write_text('omit')
        sub=r.ROOT/'pair-lab'
        (sub/'private').mkdir()
        (sub/'linked').symlink_to(other,target_is_directory=True)
        with patch.dict(r.CFG,include_top=False),patch.object(os,'scandir',wraps=os.scandir) as scan:
            files=r.inventory()
            self.assertEqual(list(files),['pair-lab/project.godot'])
            self.assertEqual([Path(x.args[0]) for x in scan.call_args_list],[sub])
        with patch.dict(r.CFG,include_top=False),patch.object(r,'SCOPE',{'../outside'}):
            with self.assertRaises(RuntimeError):r.inventory()
    def test_idle_and_batch(self):
        import contextlib
        m=r.extension('monitor')
        t=[0]
        def wait(timeout):t[0]+=1
        def tick():
            if t[0]==120:
                for i in range(100):(r.ROOT/'pair-lab'/f'{i}.py').write_text('n=1')
            return t[0]<144
        clock=type('Clock',(),dict(monotonic=lambda:t[0],time=lambda:0))
        with patch.object(m,'time',clock),patch.object(r,'REPO',''),patch.object(
                r.extension('watch_backend'),'open_watcher',return_value=contextlib.nullcontext((lambda items:False,wait,{}))),patch.object(
                r,'inventory',wraps=r.inventory) as inv,patch.object(r,'scan',wraps=r.scan) as scans,patch.object(
                r,'write',wraps=r.write) as writes,patch.object(r.host,'open_source',wraps=r.host.open_source) as reads:
            m.run(r,tick)
            self.assertLessEqual(inv.call_count,18)
            self.assertEqual(reads.call_count,100)
            self.assertEqual(scans.call_count,1)
            self.assertLessEqual(writes.call_count,18)
            self.assertEqual(r.git('rev-list','--count','main'),'2')
