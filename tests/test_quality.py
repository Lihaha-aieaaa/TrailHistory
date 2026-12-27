"""Separate useful feedback, the state of the record, and privacy requirements."""
import contextlib,io,json,unittest
from unittest.mock import patch
from pathlib import Path
import quality,recorder as r,report,tasks,test_recorder,versions
from test_activity import step,CLIENTS

def assessment(rows):
    analyzed=versions.analyze(rows,CLIENTS)
    groups=tasks.analyze(rows,analyzed['collaboration'])
    return quality.assess(rows,analyzed,groups)

class Signals(unittest.TestCase):
    def test_strong_and_incomplete_are_independent(self):
        rows=[step(1,action='prompt'),step(1,action='test',result='pytest exit=1'),
              step(2,tree=2,files=['M\tmap.py']),step(2,tree=2,action='test',result='pytest exit=0'),
              step(2,tree=3,files=['M\tmap.py'])]
        data=assessment(rows)
        self.assertEqual(data['format'],'trailhistory.quality/1')
        row,=data['tasks']
        self.assertEqual(row['feedback']['rechecks'],[dict(failed=2,changed=3,passed=4)])
        self.assertIn('changed_after_check',row['evidence']['gaps'])
        self.assertIn('reply_unverified',row['evidence']['gaps'])
        self.assertEqual(row['privacy']['status'],'manual_review_required')
        self.assertFalse(row['privacy']['reviewed'])
        self.assertNotIn('score',json.dumps(data))
        self.assertNotIn('map.py',json.dumps(data))

    def test_no_false_repair_for_different_command_or_interleaving(self):
        failed=step(1,action='test',result='pytest exit=1')
        changed=step(1,tree=2,files=['M\tmap.py'])
        accepted=step(1,tree=2,action='test',result='pytest exit=0')
        unrelated=step(3,tree=2,trace='9'*10,session='3'*10)
        for rows in ([failed,accepted],[failed,changed,accepted|dict(result='unittest exit=0')],
                     [failed,changed,accepted|dict(tree='1'*40)],[failed,changed,unrelated,accepted],
                     [failed,changed,accepted|dict(files=['A\tx.py'])],[failed,changed,accepted|dict(verification='tool_error')],
                     [failed,changed,accepted|dict(result='pytest exit=0 scope=compound')]):
            with self.subTest(n=len(rows)):
                row=assessment(rows)['tasks'][0]
                self.assertFalse(row['feedback']['rechecks'])
        info=assessment([failed,changed,unrelated,accepted])['tasks'][0]
        self.assertIn('interleaved',info['evidence']['gaps'])
        self.assertIn('other_tasks',info['privacy']['flags'])

    def test_different_tree_and_observed_failure_keep_their_evidence(self):
        row=assessment([step(1,files=['A\tx.py']),step(1,action='test',result='pytest exit=9')])['tasks'][0]
        self.assertEqual(row['feedback']['nonzero'],[2])
        self.assertEqual(row['evidence']['last_exit'],9)
        self.assertNotIn('changed_after_check',row['evidence']['gaps'])
        self.assertIn('request_missing',row['evidence']['gaps'])

    def test_ambiguous_requests_and_per_round_gaps(self):
        rows=[step(1,action='prompt'),step(1,action='prompt'),step(1,tree=2,files=['M\\ta.py']),
              step(2,tree=2,action='test',result='pytest exit=0')]
        row=assessment(rows)['tasks'][0]
        self.assertIn('ambiguous_request',row['evidence']['gaps'])
        self.assertIn('partial_request',row['evidence']['gaps'])
        self.assertNotIn('request_missing',row['evidence']['gaps'])
        rows=[step(1,action='prompt'),step(2,mode='subagent',parent_round='1'*10,edge='native',confidence='confirmed',session='8'*10)]
        self.assertNotIn('partial_request',assessment(rows)['tasks'][0]['evidence']['gaps'])
    def test_no_merge_of_legacy_or_heuristic_links(self):
        rows=[step(1,'request',action='import',retrospective=True),step(2,confidence='inferred',action='prompt'),
              step(3,'filesystem',round='local',files=['A\tapp.py'])]
        data=assessment(rows)
        a,b=data['tasks']
        self.assertIn('reconstructed',a['evidence']['gaps'])
        self.assertIn('uncertain_link',b['evidence']['gaps'])
        self.assertEqual(data['unassigned_steps'],1)
        self.assertFalse(any(t['privacy']['reviewed'] for t in data['tasks']))

class Local(unittest.TestCase):
    def setUp(self):
        c=test_recorder.Pilot()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.c=c
    def test_quality_is_offline_and_does_not_probe_or_export_raw_files(self):
        sid='sample-user-not-for-export'
        live=dict(cwd=str(r.ROOT),session_id=sid,turn_id=1,hook_event_name='UserPromptSubmit',prompt='avoid revealing this text')
        r.record('codex',live)
        turn=r.event('codex',live)[1]
        link=r.relationship(turn)
        r.write(r.HOME/'links'/(turn+'.json'),dict(link,rollout='inside-hidden/'+sid+'.jsonl'))
        self.c.f.write_bytes(b'x=1')
        r.record('codex',live|dict(hook_event_name='PostToolUse',tool_name='edit'))
        r.record('codex',live|dict(hook_event_name='Stop',last_assistant_message='private final reply'))
        self.assertNotIn('private final reply',json.dumps(r.relationship(turn)))
        before=r.head()
        out=io.StringIO()
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git,\
             patch.object(r.extension('originals'),'verify',side_effect=AssertionError),\
             patch.object(r.extension('share'),'cli',side_effect=AssertionError):
            with contextlib.redirect_stdout(out):r.command(['quality','--json'])
            self.assertEqual(git.call_count,1)
            data=json.loads(out.getvalue())
            self.assertEqual(data['tasks'][0]['evidence']['replies'],[turn])
            self.assertEqual(data['tasks'][0]['evidence']['references'],[turn])
            output=report.build(r,None,r.HOME/'reports')
            self.assertEqual(r.read(output/'quality.json'),data)
            self.assertEqual(r.read(output/'quality.schema.json'),quality.schema())
        for marker in (sid,'avoid revealing this text','inside-hidden','private final reply',str(r.ROOT)):
            for name in ('quality.json','timeline.json','tasks.json','index.html'):
                self.assertNotIn(marker,(output/name).read_text())
        self.assertEqual(before,r.head())
        page=(output/'index.html').read_text()
        self.assertIn('id="quality"',page)
        self.assertIn('隐私复核',page)
        self.assertIn('Feedback',page)

    def test_no_unrequested_commontraces_or_origin_reads(self):
        with patch.object(r.extension('share'),'rows',side_effect=AssertionError),\
             patch.object(r.extension('share'),'executable',side_effect=AssertionError),\
             patch.object(r,'origin',side_effect=AssertionError),contextlib.redirect_stdout(io.StringIO()):
            r.command(['traces'])
