"""Tasks are a projection over the current project's retained events, not a content search."""
import contextlib,io,json,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,report,tasks,test_recorder,versions
from test_activity import step,CLIENTS

def analyze(rows):
    return tasks.analyze(rows,versions.analyze(rows,CLIENTS)['collaboration'])

class Tasks(unittest.TestCase):
    def test_confirmed_trace_interleaving_and_candidate_separation(self):
        rows=[step(1),step(2,'deepseek',edge='root',confidence='inferred',candidate_parent_round='1'*10),
              step(3,'deepseek',tree=2,edge='call',parent_round='1'*10,confidence='confirmed',call_id='b'*16,
                    files=['M\tapp.py']),
              step(4,'deepseek',tree=2,edge='native',parent_round='3'*10,confidence='confirmed',action='test',result='pytest exit=1'),
              step(5,tree=2),step(6,'filesystem',tree=3,round='local',action='change',files=['M\tapp.py'])]
        data=analyze(rows)
        self.assertEqual(data['format'],'trailhistory.tasks/1')
        self.assertEqual(data['unassigned'],[6])
        one,two=data['tasks']
        self.assertEqual(one['steps'],[1,3,4,5])
        self.assertEqual((one['changes'],one['tests'],one['versions'],one['clients']),(1,1,[1,2],['codex','deepseek']))
        self.assertTrue(one['interleaved'])
        self.assertEqual(two['steps'],[2])
        self.assertEqual(two['uncertain'],[2])
        self.assertNotIn('app.py',json.dumps(data))
        self.assertNotIn('b'*16,json.dumps(data))

    def test_an_identical_trace_string_is_not_proof(self):
        rows=[step(1),step(2,'deepseek'),step(3,session='8'*10),step(4,edge='native',mode='subagent',confidence='confirmed',
                     parent_round='7'*10),step(5,unconfirmed=True),step(6,edge='root',confidence='inferred',task='x')]
        data=analyze(rows)
        self.assertEqual([o['steps'] for o in data['tasks']],[[1],[2],[3],[4],[6]])
        self.assertEqual(data['unassigned'],[])
        self.assertEqual(data['hidden'],[5])
        self.assertEqual([o['uncertain'] for o in data['tasks']],[[],[],[],[4],[6]])

    def test_label_is_explicit_and_does_not_match_an_unrelated_round(self):
        rows=[step(1,task='map-1'),step(2,'claude',task='map-1'),step(3,task='1'*10,trace=None),
              step(4,'request',task='',trace=None),step(5,task='',trace=None,edge=None)]
        data=analyze(rows)
        self.assertEqual([o['kind'] for o in data['tasks']],['label','label','imported','round'])
        self.assertEqual(data['tasks'][0]['id'],'label-map-1')
        self.assertEqual(data['tasks'][0]['steps'],[1,2])
        self.assertNotIn(4,data['unassigned'])
        with self.assertRaisesRegex(ValueError,'ambiguous'):tasks.select(data,'1'*10)
        self.assertEqual(tasks.select(data,None,'label-map-1'),{1,2})
        with self.assertRaises(ValueError):tasks.select(data,None,'../../unsafe')

    def test_missing_round_or_conflicting_source_is_not_an_author(self):
        rows=[step(1),step(1,'deepseek'),step(3,'filesystem',round='local'),step(4,'codex',round='local')]
        data=analyze(rows)
        self.assertFalse(data['tasks'])
        self.assertEqual(data['unassigned'],[1,2,3,4])

    def test_large_run_is_linear_and_no_paths_are_required(self):
        class Count(list):
            n=0
            def __iter__(self):
                self.n+=1
                return super().__iter__()
        rows=Count(step(1,round=f'{i:010x}',trace=f'{i:010x}',session=f'{i:010x}') for i in range(12000))
        data=analyze(rows)
        self.assertLessEqual(rows.n,5)
        self.assertEqual(len(data['tasks']),len(rows))

class ProjectTasks(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.c=case
    @patch.object(r,'REPO','')  # A request forbidding export stays in a local-only archive.
    def test_task_export_masks_unrelated_steps_and_is_read_only(self):
        for sid,topic in [('a','[任务:map]'),('b',''),('c','[任务:map]')]:
            r.record('codex',dict(cwd=str(r.ROOT),session_id=sid,turn_id=1,
                        hook_event_name='UserPromptSubmit',prompt=topic+'do not export raw prompt'))
            f=self.c.f if sid!='b' else r.ROOT/'pair-lab/noise.py'
            f.write_text('x='+repr(sid))
            r.record('codex',dict(cwd=str(r.ROOT),session_id=sid,turn_id=1,tool_name='edit'))
        stream=io.StringIO()
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r.host,'open_source',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git:
            with contextlib.redirect_stdout(stream):r.command(['tasks','--json'])
            self.assertEqual(git.call_count,1)
            full=json.loads(stream.getvalue())
            self.assertEqual(full['tasks'][0]['steps'],[1,2,5,6])
            out=report.build(r,None,r.HOME/'reports',task_id='label-map')
            self.assertEqual(r.read(out/'tasks.json')['hidden'],[3,4])
            for path in out.iterdir():
                for marker in (b'noise.py',b'do not export raw prompt'):self.assertNotIn(marker,path.read_bytes())
            with self.assertRaisesRegex(ValueError,'contiguous'):
                report.build(r,None,r.HOME/'reports',standalone=True,task_id='label-map')
            out=report.build(r,None,r.HOME/'reports')
            self.assertEqual(full,r.read(out/'tasks.json'))
            self.assertIn('id="task"',(out/'index.html').read_text())
    def test_parent_chain_read_once_and_no_cache_between_reports(self):
        links=r.HOME/'links';links.mkdir()
        for i in range(1,9):
            turn=f'{i:010x}'
            link=dict(round=turn,session='sid'+str(i),trace='0000000001',agent='codex',edge='root')
            if i>1:link.update(parent_round=f'{i-1:010x}',parent='sid'+str(i-1),edge='native')
            r.write(links/(turn+'.json'),link)
            self.c.f.write_text(str(i))
            r.snapshot('codex',turn,'edit')
        seen=[]
        original=Path.open
        def track(p,*a,**kw):
            if p.parent==links:seen.append(p)
            return original(p,*a,**kw)
        with patch.object(Path,'open',track):rows=report.history(r)
        self.assertEqual(len(seen),8)
        self.assertEqual(rows[-1]['depth'],7)
        (links/'0000000001.json').unlink()
        self.assertNotEqual(report.history(r)[-1]['trace'],'0000000001')

    def test_interleaved_same_file_does_not_export_other_tasks_patch_context(self):
        for i,topic in enumerate(('one','two','one')):
            turn=str(i+1)*10
            (r.HOME/'links').mkdir(exist_ok=True)
            r.write(r.HOME/'links'/(turn+'.json'),dict(round=turn,group=topic,trace=turn))
            self.c.f.write_text('a=1\\n' if i==0 else 'outside_task=99\\na='+str(i)+'\\n')
            r.snapshot('codex',turn,'edit')
        out=report.build(r,'one',r.HOME/'reports')
        self.assertFalse(any(b'outside_task' in p.read_bytes() for p in out.iterdir()))
        last=r.read(out/'timeline.json')['steps'][-1]
        self.assertEqual(last.get('patch_omitted'),'interleaved_file')

        health=r.read(out/'quality.json')['tasks'][0]
        self.assertIn('patch_omitted',health['evidence']['gaps'])
        self.assertIn('已省略共享文件补丁',(out/'index.html').read_text())

    def test_task_exports_are_diagnosed_before_writing(self):
        for n,group in enumerate(('other','chosen','other','chosen','chosen'),1):
            turn=str(n)*10
            (r.HOME/'links').mkdir(exist_ok=True)
            r.write(r.HOME/'links'/(turn+'.json'),dict(round=turn,group=group,trace=turn))
            self.c.f.write_text(str(n))
            r.snapshot('codex',turn,'edit')
        before=r.head()
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(report,'diff',side_effect=AssertionError),\
             patch.object(r,'scan',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git:
            stream=io.StringIO()
            with contextlib.redirect_stdout(stream):
                r.command(['report','--task','label-chosen','--preview'])
            preview=json.loads(stream.getvalue())
            self.assertEqual(git.call_count,1)
            self.assertFalse((r.HOME/'reports').exists())
            self.assertEqual(preview['steps'],[2,4,5])
            self.assertEqual(preview['hidden'],[3])
            self.assertEqual(preview['omitted'],[4,5])
            self.assertFalse(preview['standalone_possible'])
            self.assertNotIn('maker.gd',str(preview))
            self.assertNotIn('other',str(preview))
            self.assertNotIn('3333333333',str(preview))
            with self.assertRaisesRegex(ValueError,'contiguous'):
                report.build(r,None,r.HOME/'reports',task_id='label-chosen',standalone=True)
        self.assertEqual(before,r.head())
        self.assertFalse((r.HOME/'reports').exists())
        out=report.build(r,None,r.HOME/'reports',task_id='label-chosen')
        info=r.read(out/'timeline.json')
        self.assertEqual(info['first_archive_step'],2)
        self.assertEqual(len(info['steps']),4)
        self.assertEqual([i for i,e in enumerate(info['steps'],2) if e.get('patch_omitted')],[4,5])
        self.assertIn('留档步骤 #2',(out/'index.html').read_text())
