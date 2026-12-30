"""Known client housekeeping is not a request. All inputs and histories here are synthetic."""
import contextlib,hashlib,io,unittest
from unittest.mock import patch
import recorder as r,test_recorder

TEMPLATE='Example next message fixture\nfor a background helper.'
DIGEST=hashlib.sha256(TEMPLATE.encode()).hexdigest()
SID='00000000-0000-7000-8000-000000000001'

class Background(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.adapters=r.extension('adapters')
        self.report=r.extension('report')
        self.view=r.extension('version_view')

    def submit(self,sid=SID,turn='one',prompt=TEMPLATE,**extra):
        data=dict(cwd=str(r.ROOT),session_id=sid,turn_id=turn,hook_event_name='UserPromptSubmit',
                  prompt=prompt,**extra)
        row=self.adapters.hook('codex',data,{})
        r.record('codex',row)
        return r.event('codex',row)[1]

    def template(self):
        # Exercise the real normalization and routing without keeping client templates here.
        return patch.object(self.adapters,'CODEX_SUGGESTION',DIGEST)

    def test_fresh_suggestion_leaves_no_session_or_scan(self):
        self.submit('parent',prompt='Implement the requested change')
        prior={p:p.read_bytes() for p in r.HOME.iterdir() if p.is_file()}
        head=r.head()
        with self.template(),patch.object(r,'scan',side_effect=AssertionError('unneeded scan')):
            key=self.submit(prompt=' '+TEMPLATE.replace('\n','\r\n')+'\n',model='fixture')
            self.submit()
        self.assertFalse(r.relationship(key))
        self.assertFalse((r.HOME/'current'/r.fingerprint('codex|'+SID)).exists())
        self.assertEqual(head,r.head())
        self.assertEqual(prior,{p:p.read_bytes() for p in r.HOME.iterdir() if p.is_file()})
        # Even an anomalous later tool receipt must still capture real work.
        (r.ROOT/'model.js').write_text('x=2')
        r.record('codex',dict(cwd=str(r.ROOT),session_id=SID,turn_id='one',tool_name='apply_patch'))
        self.assertEqual(self.report.history(r)[-1]['files'],['M\tmodel.js'])

    def test_real_prompt_children_and_pending_delegation_win(self):
        with self.template():
            real=self.submit(prompt=TEMPLATE+' Extra request.')
            again=self.submit(turn='two')
            other=SID[:-1]+'2'
            original=self.submit(other,transcript_path=str(r.SESSIONS/('rollout-test-'+other+'.jsonl')))
            child=self.submit(agent_id='native-child',agent_type='worker')
            msg=dict(cwd=str(r.ROOT),session_id=SID[:-1]+'3',turn_id='one',prompt=TEMPLATE,
                     hook_event_name='UserPromptSubmit',_launcher='caller',_upstream='deepseek',_call='call_id_123456')
            pending=r.event('codex',msg)[1]
            r.record('codex',msg)
            rows=self.report.history(r)
            self.assertEqual([(e['round'],e['action']) for e in rows],
                [(real,'prompt'),(again,'prompt'),(original,'prompt'),(child,'delegation-pending'),(pending,'delegation-pending')])
            self.assertEqual(r.relationship(child)['mode'],'subagent')
            self.assertTrue(r.relationship(pending)['pending_call'])
            self.assertEqual(r.git('log','--format=%B','main').count(TEMPLATE),3)

    def test_legacy_reclassified_read_only_across_views_and_offline_replay(self):
        first=self.submit('owner',prompt='[任务:map] Draw the trail')
        key=self.submit()
        middle=r.head()
        self.submit('owner','two','[任务:map] Test the trail')
        head=r.head()
        link=r.HOME/'links'/(key+'.json')
        original=link.read_bytes()
        with self.template():
            with patch.object(r,'git',wraps=r.git) as git,patch.object(r,'inventory',side_effect=AssertionError),\
                    patch.object(r.host,'open_source',side_effect=AssertionError):
                links={}
                events=self.report.history(r,links=links)
                self.assertEqual(git.call_count,1)
                self.assertNotIn('%b',str(git.call_args))
            self.assertEqual([e['action'] for e in events],['prompt','suggestion','prompt'])
            event=events[1]
            self.assertEqual((event['source'],event['commit'],event['round']),('background',middle,'local'))
            self.assertIsNone(event['session'])
            self.assertEqual(links[key]['session'],SID)
            tasks=r.extension('tasks').from_events(r,events)
            task,=tasks['tasks']
            self.assertEqual(task['steps'],[1,3])
            self.assertFalse(task['interleaved'])
            self.assertFalse(tasks['unassigned'] or tasks['hidden'])
            self.assertEqual(task['rounds'][0],first)
            graph=r.extension('versions').analyze(events,self.adapters.names())['collaboration']
            self.assertEqual(len(graph['rounds']),2)
            self.assertNotIn(key,str(graph))
            for lang in ('zh','en','zh-Hant'):
                data=self.view.archive(r,self.view.tr(lang))
                row=next(s for v in data['rows'] for s in v['steps'] if s['n']==2)
                self.assertIn(row['action'],['后台跟进建议','Background suggestion','背景接續建議'])
                self.assertFalse(row['context'])
                self.assertFalse({'execution','discussion','model_note'} & row.keys())
            git=r.extension('replay').command(r.GIT,r.HOME/'history.git')
            self.assertEqual(self.view.selected_request(r,git,None,2),(middle,None))
            self.assertIn('Draw the trail',self.view.selected_request(r,git,None,1)[1][1])
            stream=io.StringIO()
            with contextlib.redirect_stdout(stream):r.list_traces()
            self.assertNotIn(key,stream.getvalue())
            skipped={}
            self.assertEqual(r.extension('share').closed_sessions(r,skipped),[])
            self.assertEqual(skipped,{'codex':{'open':1}})
            out=self.report.build(r,None,r.HOME/'reports',standalone=True,task_id='label-map')
            self.assertEqual(r.extension('replay').verify(out),3)
            self.assertNotIn(TEMPLATE,(out/'index.html').read_text())
            self.assertIn('后台跟进建议',(out/'index.html').read_text())
        self.assertEqual(r.head(),head)
        self.assertEqual(original,link.read_bytes())
        self.assertEqual(r.git('log','-1','--format=%b',middle),TEMPLATE)

    def test_later_evidence_cancels_classification_in_either_order(self):
        key=self.submit()
        path=r.HOME/'links'/(key+'.json')
        row=r.read(path)
        with self.template():
            self.assertEqual(self.report.history(r)[0]['action'],'suggestion')
            for fields in [dict(edge='unresolved'),dict(mode='subagent'),dict(rollout='missing'),
                    dict(candidate_parent_round='1'*10),dict(parent='owner'),dict(pending_call='waiting'),
                    dict(closed=True),dict(reply_observed=True),dict(mode='desktop/IDE'),dict(share_blocked=True),
                    dict(confidence='inferred'),dict(edge='call',call_id='a'*16),dict(accepted_prompt='000')]:
                with self.subTest(fields=fields):
                    r.write(path,dict(row,**fields))
                    self.assertEqual(self.report.history(r)[0]['action'],'prompt')
            r.write(path,row)
            child=self.submit('other',prompt='Follow the instruction')
            child_path=r.HOME/'links'/(child+'.json')
            original=r.read(child_path)
            for fields in [dict(parent=SID,parent_round=key,mode='subagent',edge='native'),
                           dict(candidate_parent_session=r.fingerprint(SID)),dict(candidate_parent_round=key),
                           dict(session=SID)]:
                with self.subTest(fields=fields):
                    r.write(child_path,dict(original,**fields))
                    self.assertEqual(self.report.history(r)[0]['action'],'prompt')
            r.write(child_path,original)
            self.assertEqual(self.report.history(r)[0]['action'],'suggestion')
            (r.ROOT/'model.js').write_text('x=3')
            r.record('codex',dict(cwd=str(r.ROOT),session_id=SID,turn_id='one',tool_name='apply_patch'))
            self.assertEqual([e['action'] for e in self.report.history(r)],['prompt','prompt','edit'])
            self.assert_visible(key)

    def assert_visible(self,key):
        self.assertEqual(self.report.history(r)[0]['action'],'prompt')
        stream=io.StringIO()
        with contextlib.redirect_stdout(stream):r.list_traces()
        self.assertIn(key,stream.getvalue())
        skipped={}
        r.extension('share').closed_sessions(r,skipped)
        self.assertIn('codex',skipped)

    def test_metadata_only_and_dispatch_evidence_prevent_hiding_a_parent(self):
        key=self.submit()
        with self.template():
            # No extra Git commit for a pending spawn, a later stop, or an opt-out.
            r.write(r.HOME/'calls.json',{'spawn:agent-'+'1'*24:dict(parent=key,time=1)})
            self.assert_visible(key)
            r.write(r.HOME/'calls.json',{})
            self.assertEqual(self.report.history(r)[0]['source'],'background')
            data=dict(cwd=str(r.ROOT),session_id=SID,turn_id='two',hook_event_name='Stop')
            r.record('codex',data)
            self.assertEqual(self.report.history(r)[0]['action'],'prompt')

    def test_tool_receipt_without_changes_and_late_original(self):
        key=self.submit()
        sid=SID[:-1]+'2'
        self.submit(sid)
        initial=r.head()
        with self.template():
            self.assertEqual([e['action'] for e in self.report.history(r)],['suggestion','suggestion'])
            r.record('codex',dict(cwd=str(r.ROOT),session_id=SID,turn_id='one',
                       hook_event_name='PostToolUse',tool_name='Bash',tool_input={'command':'pwd'}))
            self.submit(sid,transcript_path=str(r.SESSIONS/('rollout-test-'+sid+'.jsonl')))
            self.assertEqual(r.head(),initial)
            self.assert_visible(key)
            self.assertEqual([e['action'] for e in self.report.history(r)],['prompt','prompt'])

    def test_bad_unicode_cannot_bypass_the_normal_privacy_filter(self):
        key=self.submit(prompt='invalid \ud800')
        self.assertFalse((r.HOME/'hook.issue').exists())
        self.assertEqual(r.relationship(key).get('prompt_reason'),'context')

    def test_cleanup_preview_keeps_git_numbers_and_reads_headers_once(self):
        key=self.submit()
        self.submit('owner',prompt='Real question')
        with self.template(),patch.object(r,'git',wraps=r.git) as git:
            state,_,raw=r.extension('cleanup')._inspect(r,totals={})
            self.assertEqual(sum(c.args[0]=='log' for c in git.call_args_list),1)
            self.assertEqual([(v.turn,v.action) for v in raw[:1]],[(key,'prompt')])
            self.assertEqual([(v['n'],v['source'],v['action']) for v in state['rows']],
                             [(1,'background','suggestion'),(2,'codex','prompt')])
            r.write(r.HOME/'calls.json',{'launch':dict(child=key)})
            self.assertEqual(r.extension('cleanup').preview(r)['rows'][0]['action'],'prompt')

    def test_projection_is_not_subject_to_removal_limit(self):
        self.submit()
        self.submit('main',prompt='Run tests')
        with self.template(),patch.object(r.extension('segments'),'LIMIT',1):
            with self.assertRaises(ValueError):r.extension('cleanup').preview(r)
            skipped={}
            r.extension('share').closed_sessions(r,skipped)
            self.assertEqual(skipped,{'codex':{'open':1}})

    def test_explicit_trace_and_stale_model_form_do_not_revive_suggestion(self):
        key=self.submit()
        request=dict(id=r.head(),previous='',value='unknown')
        with self.template():
            with self.subTest('old form'):
                self.assertEqual(r.extension('model_notes').save(r,request)['status'],'stale')
                self.assertFalse((r.HOME/'model-notes.json').exists())
            with self.subTest('single trace'),contextlib.redirect_stdout(io.StringIO()) as text:
                r.command(['trace',key])
                self.assertNotIn(TEMPLATE,text.getvalue())
                self.assertNotIn(SID,text.getvalue())
                self.assertIn('后台跟进建议',text.getvalue())

    def test_read_only_late_receipt_is_evidence_without_a_tree_scan(self):
        key=self.submit()
        data=dict(cwd=str(r.ROOT),session_id=SID,turn_id='one',hook_event_name='PostToolUse',tool_name='Read')
        with self.template():
            with patch.object(r,'git',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
                r.record('codex',dict(data,session_id='other'))
                self.assertFalse(r.relationship(key).get('prompt_evidence'))
                r.record('codex',data)
                with patch.object(r,'write',side_effect=AssertionError):
                    r.record('codex',data)
            self.assert_visible(key)
            self.assertEqual(r.extension('model_notes').save(r,dict(id=r.head(),previous='',value='unknown'))['status'],'saved')

    def test_zero_turn_number_on_read_does_not_use_the_empty_id(self):
        row=dict(cwd=str(r.ROOT),session_id=SID,turn_id=0,hook_event_name='PostToolUse',tool_name='Read',model='gpt-6')
        key=self.submit(turn=0,prompt='Verify this')
        r.record('codex',self.adapters.hook('codex',row,{}))
        self.assertEqual(r.relationship(key).get('reported_model'),'gpt-6')

    def test_background_does_not_name_a_version_containing_a_request(self):
        self.submit()
        self.submit('main',prompt='Check the trail')
        with self.template():
            rows=self.view.archive(r,self.view.tr('en'))['rows']
            self.assertEqual(rows[0]['title'],'Request')
