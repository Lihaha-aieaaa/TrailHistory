"""The timeline describes evidence, not who wrote a file."""
import csv,json,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,report,versions,test_recorder

CLIENTS={'codex','deepseek','claude'}
def step(key,agent='codex',tree=1,**overrides):
    return dict(commit='a'*40,tree=str(tree)*40,source=agent,round=str(key)*10,action='edit',files=[],
                trace='1'*10,mode='cli',session='7'*10,confidence='independent',edge='root')|overrides

class Activity(unittest.TestCase):
    def test_interleaved_turns_and_ownership(self):
        a,b,c=('1'*10,'2'*10,'3'*10)
        rows=[step(1,files=['M\tmain.js']),step(2,'deepseek',mode='terminal-child',session='8'*10,
                    edge='call',parent_round=a,confidence='confirmed',call_id='b'*16),
              step(3,'deepseek',mode='subagent',session='9'*10,edge='native',parent_round=b,confidence='confirmed'),
              step(2,'deepseek',tree=2,session='8'*10,mode='terminal-child',edge='call',call_id='b'*16,
                   parent_round=a,confidence='confirmed',files=['M\tmain.js','A\tdemo.py']),
              step(1,tree=2,action='test',result='pytest exit=3')]
        data=versions.analyze(rows,CLIENTS)
        self.assertIn('collaboration',data)
        graph=data['collaboration']
        self.assertEqual([v['round'] for v in graph['rounds']],[a,b,c])
        self.assertEqual([v['steps'] for v in graph['rounds']],[[1,5],[2,4],[3]])
        self.assertEqual([(v['edge'],v['parent']) for v in graph['rounds']],[('root',None),('call',a),('native',b)])
        self.assertEqual(graph['overlap'],[dict(file='main.js',clients=['codex','deepseek'],steps=[1,4])])
        self.assertNotIn('author',json.dumps(data))
        self.assertNotIn('b'*16,json.dumps(data))

    def test_candidates_missing_parents_and_unrelated_task(self):
        rows=[step(1),step(2,'deepseek',confidence='inferred',candidate_parent_round='1'*10,edge='shell',
                           parent_round='1'*10),step(3,'deepseek',edge='native',confidence='confirmed',parent_round='4'*10),
              step(4,'deepseek',unconfirmed=True,files=['M\thidden.py'],action='test',result='pytest exit=0'),
              step(5,'claude',edge='declared',parent_round='1'*10,confidence='confirmed'),
              step(6,'codex',edge='call',parent_round='1'*10,confidence='confirmed'),
              step(7,'codex',parent_round='1'*10,edge=None,confidence='confirmed',mode='subagent')]
        data=versions.analyze(rows,CLIENTS)
        self.assertIn('collaboration',data)
        rounds=data['collaboration']['rounds']
        self.assertEqual([o['edge'] for o in rounds],['root','candidate','unresolved','declared','unresolved','unresolved'])
        self.assertEqual([o['parent'] for o in rounds],[None,None,None,'1'*10,None,None])
        self.assertNotIn('hidden.py',json.dumps(data))
        self.assertEqual(data['versions'][0]['uncertain_steps'],[4])

    def test_missing_trace_cannot_confirm_parent(self):
        rows=[step(1,trace=None),step(2,trace=None,mode='subagent',edge='native',
                    parent_round='1'*10,confidence='confirmed')]
        child=versions.analyze(rows,CLIENTS)['collaboration']['rounds'][1]
        self.assertEqual((child['edge'],child['parent']),('unresolved',None))

    def test_multiple_traces_do_not_require_a_cartesian_scan(self):
        class Count(list):
            n=0
            def __iter__(self):
                self.n+=1
                yield from super().__iter__()
        rows=Count(step(1,round=f'{i:010x}',trace=f'{i:010x}') for i in range(1500))
        data=versions.analyze(rows,CLIENTS)
        self.assertIn('collaboration',data)
        self.assertEqual(len(data['collaboration']['rounds']),1500)
        self.assertLessEqual(rows.n,2)

class Page(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.c=case

    def test_offline_page_filters_and_no_payloads(self):
        sid='session-private-not-for-export'
        r.record('codex',dict(cwd=str(r.ROOT),session_id=sid,turn_id=1,hook_event_name='UserPromptSubmit',
                              prompt='must stay out of report'))
        self.c.f.write_text('n=1\n')
        r.record('codex',dict(cwd=str(r.ROOT),session_id=sid,turn_id=1,tool_name='edit'))
        r.record('deepseek',dict(cwd=str(r.ROOT),session_id='local-agent',turn_id=1,tool_name='Bash',
                 tool_input={'command':'pytest -k outside-marker'},tool_response={'exit_code':2,'output':'outside-marker'}))
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r.host,'open_source',side_effect=AssertionError):
            path=report.build(r,None,r.HOME/'reports')
        page=(path/'index.html').read_text()
        self.assertIn('Content-Security-Policy',page)
        self.assertIn('id="activity"',page)
        self.assertIn('id="client"',page)
        self.assertIn('id="version"',page)
        self.assertIn('id="evidence"',page)
        self.assertIn('data-step="3"',page)
        self.assertNotIn('innerHTML',page)
        for pattern in (sid,'must stay out','outside-marker','local-agent',str(r.ROOT)):
            for name in ('index.html','timeline.json','versions.json','versions.csv','checks.csv'):
                self.assertNotIn(pattern,(path/name).read_text())
        with (path/'checks.csv').open() as stream:check,=csv.DictReader(stream)
        self.assertEqual((check['command'],check['exit_code'],check['result']),('pytest','2','failed'))
        self.assertEqual(check['tree'],r.git('rev-parse','main^{tree}'))
        self.assertEqual(r.read(path/'versions.json')['collaboration']['rounds'][0]['steps'],[1,2])

    def test_group_report_redacts_concurrent_steps(self):
        for i in range(3):
            task=str(1+i%2)*10
            (r.HOME/'links').mkdir(exist_ok=True)
            r.write(r.HOME/'links'/(task+'.json'),dict(round=task,group='other' if i==1 else 'chosen',trace=task))
            if i==1:
                (r.ROOT/'pair-lab/elsewhere.py').write_text('n=1')
                r.snapshot('deepseek',task,'test','pytest exit=7')
            else:
                self.c.f.write_text(str(i));r.snapshot('codex',task,'edit')
        path=report.build(r,'chosen',r.HOME/'reports')
        data=r.read(path/'timeline.json')
        self.assertTrue(data['steps'][1]['unconfirmed'])
        for p in path.iterdir():
            self.assertNotIn(b'elsewhere.py',p.read_bytes())
            self.assertNotIn(b'2222222222',p.read_bytes())
            self.assertNotIn(b'pytest exit=7',p.read_bytes())
