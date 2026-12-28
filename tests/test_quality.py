"""Separate useful feedback, the state of the record, and privacy requirements."""
import contextlib,io,json,unittest
from unittest.mock import Mock,patch
from pathlib import Path
import quality,recorder as r,report,tasks,test_recorder,versions
from test_activity import step,CLIENTS

def assessment(rows):
    analyzed=versions.analyze(rows,CLIENTS)
    groups=tasks.analyze(rows,analyzed['collaboration'])
    return quality.assess(rows,analyzed,groups)

class Signals(unittest.TestCase):
    def test_turn_receipts_do_not_become_version_checks_or_inferred_repairs(self):
        rows=[step(1,action='subagent',child_exit=3),step(1,tree=2,files=['M\tmap.py']),
              step(1,tree=2,action='test',result='pytest exit=0'),
              step(2,round='local',action='test',result='pytest exit=1')]
        data=versions.analyze(rows,CLIENTS)
        groups=tasks.analyze(rows,data['collaboration'])
        with patch.object(quality,'review_index',return_value={}):
            panels=quality.panels(r,rows,data,groups,{},{},{},r.extension('version_view').tr('en'))
        self.assertIn('Turn receipts',str(panels['T01']))
        self.assertIn('#1 exit=3',str(panels['T01']))
        self.assertNotIn('Same-label rechecks',str(panels['T01']))
        self.assertIn('Failed steps #4',str(panels['unassigned']))
        self.assertNotIn('#4',str(panels['T01']))

    def test_partial_capture_breaks_rechecks_but_keeps_observed_exits(self):
        base=[step(1,action='test',result='pytest exit=1'),step(1,tree=2,files=['M\tmap.py']),
              step(1,tree=2,action='test',result='pytest exit=0')]
        for pos in range(3):
            with self.subTest(pos=pos):
                rows=[dict(e,capture='partial' if i==pos else 'complete') for i,e in enumerate(base)]
                info=assessment(rows)['tasks'][0]
                self.assertIn('partial_capture',info['evidence']['gaps'])
                self.assertEqual(info['feedback'],dict(nonzero=[1],zero=[3],unclear=[],rechecks=[]))
        self.assertNotIn('partial_capture',assessment(base)['tasks'][0]['evidence']['gaps'])
        gaps=quality.schema()['properties']['tasks']['items']['properties']['evidence']['properties']['gaps']
        self.assertIn('partial_capture',gaps['items']['enum'])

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
    def test_review_metadata_is_bounded_read_only_and_never_approves_a_session(self):
        jobs=r.extension('redactions')
        state=jobs.empty()
        turn='1'*10
        sent=dict(round=turn,time=25,folder=turn+'-fixture1',state='sent')
        state['results']=[sent,dict(sent,state='ready',time=20),dict(sent,round='2'*10)]
        path=r.HOME/jobs.STATE
        with patch.object(jobs,'status',side_effect=AssertionError),\
             patch.object(r.extension('share'),'receipt',side_effect=AssertionError),\
             patch.object(r.extension('sent_reviews'),'list_sent',side_effect=AssertionError):
            self.assertEqual(quality.review_index(r),{})
            r.write(path,state)
            self.assertIsNone(quality.review_index(r))
            state['results'].pop()
            r.write(path,state)
            before=path.read_bytes()
            self.assertEqual(quality.review_index(r),{turn:'sent'})
            self.assertEqual(path.read_bytes(),before)
            r.write(path,dict(state,generation=1))
            self.assertIsNone(quality.review_index(r))
            path.write_text('{')
            self.assertIsNone(quality.review_index(r))
            self.assertEqual(path.read_text(),'{')

    def test_privacy_panel_respects_no_share_and_does_not_display_untrusted_status(self):
        rows=[step(1,action='prompt',prompt_reason='masked'),step(2,action='edit',prompt_reason='masked')]
        data=versions.analyze(rows,CLIENTS)
        groups=tasks.analyze(rows,data['collaboration'])
        a,b=(row['round'] for row in rows)
        with patch.object(quality,'review_index',return_value={a:'ready',b:'user-controlled-value'}):
            out=quality.panels(r,rows,data,groups,{}, {},{a:{'share_blocked':True}},r.extension('version_view').tr('en'))
        text=str(out['T01'])
        for expected in ('Masked prompt saved','Sharing blocked','Redaction recorded','Manual review unverified','Status unknown'):
            self.assertIn(expected,text)
        self.assertNotIn('user-controlled-value',text)

    def test_veto_on_a_different_task_stays_with_the_same_original_and_client(self):
        rows=[step(1,task='one'),step(2,task='two'),step(3,'deepseek',task='three')]
        data=versions.analyze(rows,CLIENTS)
        groups=tasks.analyze(rows,data['collaboration'])
        links={e['round']:dict(agent=e['source'],session='same-original',share_blocked=i==1)
               for i,e in enumerate(rows)}
        panels=quality.panels(r,rows,data,groups,{},{},links,r.extension('version_view').tr('en'))
        self.assertIn('Sharing blocked',str(panels['T01']))
        self.assertIn('Sharing blocked',str(panels['T02']))
        self.assertNotIn('Sharing blocked',str(panels['T03']))
        self.assertNotIn('same-original',str(panels))

    def test_html_separates_an_index_from_a_replay_package(self):
        r.record('codex',dict(cwd=str(r.ROOT),session_id='fixture-only',turn_id='one',
                              hook_event_name='UserPromptSubmit',prompt='change one line'))
        for standalone,phrase in [(False,'未包含重放包'),(True,'已包含受监控源码与补丁')]:
            page=(report.build(r,None,r.HOME/'reports',standalone=standalone)/'index.html').read_text()
            panel=page.split('id="quality">')[1].split('</section>')[0]
            for label in ('离线重放',phrase,'调用关系','原件索引','未核验原件','人工检查'):
                self.assertIn(label,panel)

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

class Desktop(unittest.TestCase):
    def test_quality_selector_uses_only_the_supplied_sections_and_clears_on_back(self):
        import desktop_timeline
        view=desktop_timeline.TimelineView.__new__(desktop_timeline.TimelineView)
        view.busy=False
        view.mode='archive'
        view.lang='en'
        view.selected=0
        view.rows=[dict(title='Sample')]
        view.preview=None
        view.watch=Mock()
        for name in ('context','quality_choice','changes','info','item_title','heading_label','back'):
            setattr(view,name,Mock())
        view.panels=[dict(title=task,sections=[dict(title='Evidence',text='Task '+task)]) for task in ('T01','T02')]
        view.quality_choice.current.return_value=0
        view.show_quality()
        self.assertIs(view.preview,view.context)
        view.quality_choice.pack.assert_called_once()
        view.context.insert.assert_any_call('end','Evidence\n','section')
        view.context.insert.assert_called_with('end','Task T01\n',())
        view.quality_choice.current.return_value=1
        view.render_quality()
        view.context.insert.assert_called_with('end','Task T02\n',())
        view.context.configure.assert_called_with(state='disabled')
        view.close_preview()
        self.assertIsNone(view.preview)
        view.context.delete.assert_called_with('1.0','end')
        view.quality_choice.pack_forget.assert_called_once()
        view.item_title.set.assert_called_with('Sample')
