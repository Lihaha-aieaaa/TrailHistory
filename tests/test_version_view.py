"""Integration of the read-only timeline with synthetic, isolated project histories."""
import contextlib,io,json,unittest
from unittest.mock import Mock,patch
import recorder as r,test_recorder

class Timeline(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.src=r.ROOT/'model.js'
        self.baseline=case.base

    def call(self,*args):
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            r.command(['timeline',*args])
        return json.loads(out.getvalue())

    def change(self,n):
        self.src.write_text(f'let x = {n};')
        return r.snapshot('filesystem','local','change')

    def test_initial_return_and_reuse_without_reading_sources(self):
        self.change(2)
        self.change(3)
        self.change(2)
        self.change(4)
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git:
            data=self.call('archive')
            self.assertEqual(git.call_count,1)
        rows=data['rows']
        self.assertEqual([v['label'] for v in rows],['V04','V03','V02','V01','V00'])
        self.assertEqual([v['state'] for v in rows],['current','restored','reverted','continued','continued'])
        self.assertIn('V01',rows[1]['detail'])
        self.assertIn('V03',rows[2]['detail'])
        self.assertEqual(rows[2]['lane'],1)
        self.assertIn('model.js',rows[0]['title'])
        self.assertEqual(rows[-1]['id'],self.baseline)
        self.assertFalse(rows[-1]['steps'])
        self.change(1)
        self.assertIn('V00',self.call('archive','--lang','en')['rows'][0]['detail'])

    def test_group_steps_without_prompt_or_full_session(self):
        data=dict(session_id='only-local-id',turn_id='one',cwd=str(r.ROOT))
        r.record('codex',dict(data,hook_event_name='UserPromptSubmit',prompt='a local instruction'))
        self.src.write_text('new')
        r.record('codex',dict(data,tool_name='apply_patch'))
        r.record('codex',dict(data,tool_name='Bash',tool_input={'command':'node --test'},tool_response={'exit_code':1}))
        rows=self.call('archive','--lang','en')['rows']
        self.assertNotIn('only-local-id',str(rows))
        self.assertNotIn('a local instruction',str(rows))
        self.assertEqual(len(rows),3)
        self.assertNotIn('Restore',rows[1]['title'])
        self.assertEqual(rows[0]['group'],rows[1]['group'])
        self.assertEqual(rows[0]['group'],'T01')
        steps=rows[1]['steps']+rows[0]['steps']
        self.assertEqual([s['n'] for s in steps],[1,2,3])
        self.assertEqual(steps[-1]['tone'],'bad')
        self.assertIn('exit=1',steps[-1]['result'])
        self.assertEqual(steps[0]['source'],'Codex')
        self.assertEqual(rows[0]['state_text'],'Current · 1 check failed')
        self.assertIn('Codex',rows[0]['summary'])
        self.assertIn('No checks',rows[1]['state_text'])

    def test_version_checks_preserve_failures_and_do_not_follow_restored_trees(self):
        self.change(2)
        for outcome in ('1','0','?','0'):
            r.snapshot('codex','local','test','pytest exit='+outcome)
        self.change(3)
        r.snapshot('codex','local','test','pytest exit=0')
        self.change(2)
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git:
            restored,removed,first,baseline=self.call('archive','--lang','en')['rows']
            self.assertEqual(git.call_count,1)
        self.assertEqual(restored['label'],'V03')
        self.assertEqual(restored['state_text'],'Current · No checks')
        self.assertEqual(removed['state_text'],'Rolled back · 1 check passed')
        self.assertEqual(first['state_text'],'On path · Checks ✓2 ×1 ?1')
        self.assertIn('Failed then passed',first['detail'])
        self.assertNotIn('Failed then passed',restored['detail'])
        self.assertIn('Passed 2 · Failed 1 · Unverified 1',first['rollup'])
        self.assertIn('No checks',baseline['state_text'])
        self.assertIn('File watcher',first['summary'])

    def test_only_observed_checks_after_an_edit_count_for_its_version(self):
        from test_activity import step
        def check(tree=1,agent='codex',result='pytest exit=0',**kw):
            return step(1,agent,tree=tree,action='test',result=result,**kw)
        rows=[check(files=['M\tx.py']),check(agent='kimi'),check(agent='zcode'),
              check(agent='external'),check(result='pytest exit=0 scope=compound'),
              check(verification='tool_error'),check(verification='sandbox_unavailable'),
              check(result='pytest exit=?'),check(result='pytest exit=0 exit=1'),
              check(unconfirmed=True),check(tree=2,capture='partial'),
              step(1,tree=3,files=['A\ty.py'],capture='partial'),check(tree=3),
              check(tree=4),step(1,tree=4,files=['A\tz.py']),check(tree=4,result='pytest exit=1')]
        for n,e in enumerate(rows,1):
            e.setdefault('capture','complete')
            e.update(commit=f'{n:040x}',parent=f'{n-1:040x}',blobs={},timestamp=n)
        with patch.object(r.extension('version_view'),'retained',return_value=(None,rows)):
            for lang,unclear,mixed,detail in [
                    ('en','unverified','Checks ×1 ?1','Failed 1 · Unverified 1'),
                    ('zh','检查待核','检查 ×1 ?1','失败 1 · 待核 1'),
                    ('zh-Hant','檢查待核','檢查 ×1 ?1','失敗 1 · 待核 1')]:
                with self.subTest(lang=lang):
                    changed,partial_edit,partial_test,other=self.call('archive','--lang',lang)['rows']
                    self.assertTrue(changed['state_text'].endswith(mixed),changed['state_text'])
                    self.assertIn(detail,changed['rollup'])
                    for row,n in ((partial_edit,1),(partial_test,1),(other,9)):
                        label=f'{n} check{"s" if n>1 else ""} {unclear}' if lang=='en' else f'{unclear} {n}'
                        self.assertTrue(row['state_text'].endswith(label),row['state_text'])
                        self.assertFalse(any(s['tone']=='ok' for s in row['steps']))
                        self.assertNotIn('✓',str(row['participants']))

    def test_find_from_between_matches_and_wrap(self):
        import desktop_timeline
        view=desktop_timeline.TimelineView.__new__(desktop_timeline.TimelineView)
        view.matches=[1,4,8]
        view.select=Mock()
        for view.selected,previous,following in [(None,8,1),(3,1,4),(4,1,8),(8,4,1),(1,8,4)]:
            for direction,expected in ((1,following),(-1,previous)):
                self.assertEqual(view.find(direction),'break')
                view.select.assert_called_with(expected)

    def test_narrow_tk_rows_do_not_clip_results_for_multiple_task_tags(self):
        import desktop_timeline
        from test_activity import step
        rows=[step(1,files=['M\t'+('界面组件_RenderScene'*10)+'.js']),
              step(1,action='test',result='pytest exit=1'),
              step(2,action='test',result='pytest exit=0',trace='2'*10,session='8'*10),
              step(3,action='test',result='pytest exit=?',trace='3'*10,session='9'*10)]
        for n,e in enumerate(rows,1):
            e.update(commit=f'{n:040x}',parent=f'{n-1:040x}',blobs={},timestamp=n,capture='complete')
        view=desktop_timeline.TimelineView.__new__(desktop_timeline.TimelineView)
        view.body=view.bold=view.small=Mock()
        view.small.measure.side_effect=lambda text:sum(7 if ord(c)<256 else 13 for c in text)
        view.small.metrics.return_value=16
        view.height=84
        view.mode='archive'
        view.quiet=view.paper=view.ink='ink'
        view.colors=['ink']*5
        with patch.object(r.extension('version_view'),'retained',return_value=(None,rows)):
            for lang in ('zh','zh-Hant','en'):
                view.lang=lang
                view.graph=Mock()
                row,=self.call('archive','--lang',lang)['rows']
                view.base=row
                self.assertIn('T02',row['group'])
                view.row_label(row,72,42,365,'ink')
                labels=[call.kwargs['text'] for call in view.graph.create_text.call_args_list]
                self.assertIn('V01',labels)
                self.assertTrue(any(row['state_text'] in text for text in labels),labels)
                self.assertTrue(any(row['steps'][0]['source'] in text for text in labels),labels)

    def test_trace_panel_reuses_the_archive_with_no_session_or_source_reads(self):
        from test_invocations import Invocations
        case=Invocations()
        case.setUp()
        self.addCleanup(case.doCleanups)
        first=case.emit(1)
        case.invoke(1,case.one,post=True,denied=True)
        case.invoke(1,case.two,post=True,code=0,retry=case.one)
        label=first+'-sample12'
        jobs=r.extension('redactions')
        r.write(r.HOME/jobs.STATE,dict(jobs.empty(),results=[dict(round=first,folder=label,time=2,state='sent')]))
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError),\
             patch.object(r.extension('originals'),'verify',side_effect=AssertionError),\
             patch.object(r.extension('share'),'cli',side_effect=AssertionError),\
             patch.object(r.extension('replay'),'verify',side_effect=AssertionError),\
             patch.object(jobs,'read',wraps=jobs.read) as reads,patch.object(r,'git',wraps=r.git) as git:
            data=self.call('archive','--lang','en')
            self.assertEqual(git.call_count,1)
            self.assertEqual(reads.call_count,1)
        self.assertEqual(data['rows'][0]['quality'],['T01'])
        body=str(data['quality']['T01'])
        for label_text in ('Original session','Original unverified','Call relationships','Failed calls 1',
                           'Explicit retries 1','Retry successes 0','Offline replay','Replay unverified',
                           'Privacy review','Draft send recorded','Manual review unverified'):
            self.assertIn(label_text,body)
        for raw in (case.one,case.two,case.sid,first,label,'do-not-log-output','inspect the local module',str(r.ROOT)):
            self.assertNotIn(raw,body)
        case.child(case.two)
        updated=self.call('archive','--lang','en')['quality']['T01']
        self.assertIn('A01 → A02',str(updated))
        self.assertIn('Retry successes 1',str(updated))

    def test_trace_panel_groups_once_and_localizes_partial_and_interleaved_history(self):
        from test_activity import step
        rows=[step(1,prompt_reason='private',original_indexed=True,capture='partial',files=['M\ta.py']),
              step(2,tree=2,trace='2'*10,session='2'*10,confidence='inferred',prompt_reason='untrusted-value'),
              step(1,tree=3,action='test',result='pytest exit=2',capture='complete')]
        for n,e in enumerate(rows,1):
            e.update(commit=f'{n:040x}',parent=f'{n-1:040x}',blobs={},timestamp=n)
        with patch.object(r.extension('version_view'),'retained',return_value=(None,rows)):
            for language,partial,reason,gap,uncertain in [
                ('en','Partial snapshot','Private content','Interleaved steps','Unconfirmed links'),
                ('zh','部分快照','隐私内容','步骤交错','未确认关联'),
                ('zh-Hant','部分快照','隱私內容','步驟交錯','未確認關聯')]:
                data=self.call('archive','--lang',language)
                self.assertEqual([v['quality'] for v in data['rows']],[['T01'],['T02'],['T01']])
                self.assertEqual(set(data['quality']),{'T01','T02'})
                first=str(data['quality']['T01'])
                self.assertIn(gap,first)
                self.assertIn(partial,first)
                self.assertIn(reason,first)
                self.assertIn(uncertain,str(data['quality']['T02']))
                self.assertIn(reason,data['rows'][-1]['steps'][0]['info'])
                self.assertIn(partial,data['rows'][-1]['steps'][0]['info'])
                self.assertNotIn('untrusted-value',str(data))
                self.assertNotIn('a.py',first)

    def test_trace_panel_unassigned_history_is_explicit_and_not_attached_to_baseline(self):
        self.change(2)
        data=self.call('archive','--lang','en')
        self.assertFalse(data['rows'][-1].get('quality'))
        self.assertEqual(data['rows'][0]['quality'],['unassigned'])
        self.assertIn('Unassigned',str(data['quality']['unassigned']))
        self.assertNotIn('T01',str(data['quality']))

    def test_late_parent_receipt_updates_local_checks_without_changing_version_evidence(self):
        from test_invocations import Invocations
        case=Invocations()
        case.setUp()
        self.addCleanup(case.doCleanups)
        def public_steps():
            events=r.extension('report').history(r)
            self.assertEqual(events[1]['action'],'delegation-pending')
            data=r.extension('versions').analyze(events,case.a.CLIENTS)
            self.assertFalse(any(v['tests'] for v in data['versions']))
            groups=r.extension('tasks').analyze(events,data['collaboration'])
            page=r.extension('timeline').articles(events,data,groups)
            self.assertNotIn('node --check',page)
            return page
        with patch.object(r,'SESSIONS',r.HOME):
            case.emit(1)
            info=case.child_log(commands=[dict(status='failed',exit_code=2)])
            child=case.emit(1,**info)
            case.emit(1,'Stop',**info)
            head=r.head()
            self.assertIn('上游未确认',public_steps())
            self.assertFalse(next(n for n in case.tree() if n['id']==child)['steps'][0]['result'])
            pending=self.call('archive','--lang','en')['rows'][0]['steps'][1]
            self.assertEqual((pending['action'],pending['result']),('Start',''))
            case.invoke(1,case.one,post=True,code=0)
            with patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
                archive=self.call('archive','--lang','en')
                step=archive['rows'][0]['steps'][1]
                self.assertEqual(step['result'],'node --check exit=2')
                self.assertIn('Turn execution receipt',step['info'])
                self.assertIn('No checks',archive['rows'][0]['state_text'])
                people=str(archive['rows'][0]['participants'])
                self.assertIn('Turn execution receipt',people)
                self.assertNotIn('✕ Failed',people)
                self.assertEqual(r.extension('participants').work(dict(child_exit=0),None),'receipt')
                quality=str(archive['quality']['T01'])
                self.assertIn('Turn receipts, version unverified',quality)
                self.assertEqual(quality.count('#2 exit=2'),1)
                self.assertNotIn('No checks recorded',quality)
                self.assertNotIn('上游未确认',public_steps())
            self.assertEqual(r.head(),head)
            case.child(case.one,'conflicting-child')
            self.assertNotIn('node --check',str(self.call('archive','--lang','en')))

    def test_real_skipped_prompt_reason_is_visible_on_the_retained_edit_only(self):
        event=dict(session_id='fixture-veto',turn_id='one',cwd=str(r.ROOT))
        raw='Please do not record this example.'
        r.record('codex',dict(event,hook_event_name='UserPromptSubmit',prompt=raw))
        self.src.write_text('new')
        r.record('codex',dict(event,hook_event_name='PostToolUse',tool_name='apply_patch'))
        view=self.call('archive','--lang','en')
        row,base=view['rows']
        step,=row['steps']
        self.assertFalse(step['context'])
        self.assertIn('Skipped by request',step['info'])
        self.assertIn('Sharing blocked',view['quality']['T01']['title'])
        self.assertNotIn('Skipped by request',str(base))
        self.assertNotIn(raw,str(view))
        self.assertNotIn('prompt_reason',str(r.extension('report').history(r)))
        self.assertEqual(set(r.extension('quality').PROMPTS),r.extension('prompt_policy').REASONS)

    def test_client_modes_and_multiple_matches(self):
        v=r.extension('version_view')
        t=v.tr('en')
        names=r.extension('adapters').names()
        self.assertEqual(v.client('kimi','kimi-cli',None,t,names),'Kimi CLI')
        self.assertEqual(v.client('kimi','kimi-app',None,t,names),'Kimi Desktop')
        self.assertEqual(v.client('kimi','unknown',None,t,names),'Kimi')
        self.assertEqual(v.client('codex','desktop/IDE',None,t,names),'Codex Desktop/IDE')
        self.assertEqual(v.client('zcode','app-cli',None,t,names),'ZCode')
        self.change(2)
        self.change(1)
        tree=r.git('rev-parse','main^{tree}')
        sample=dict(rows=[dict(id=self.baseline,state='head',tree=tree,parents=[],files=[],time=1)])
        with patch.object(r.extension('branch_graph'),'graph',return_value=sample):
            row=v.branches(r,t,'')['rows'][0]
        self.assertIn('V00',row['detail'])
        self.assertIn('V02',row['detail'])

    def test_compare_and_patch_only_exact_allowed_changes(self):
        rev=self.change(2)
        file=r.ROOT/'pair-lab/地 图[1].py'
        file.write_text('first\n')
        end=r.snapshot('filesystem','local','change')
        args=['--id',end,'--source','archive']
        self.assertIn('+first',self.call('patch',*args,'--file','pair-lab/地 图[1].py')['text'])
        self.assertEqual(self.call('compare',*args,'--base',rev)['files'],['A\tpair-lab/地 图[1].py'])
        self.assertEqual(len(self.call('compare',*args,'--base',self.baseline)['files']),2)
        self.assertEqual(self.call('compare',*args,'--base',end)['files'],[])
        diff=self.call('patch',*args,'--base',self.baseline,'--file','model.js')['text']
        self.assertIn('-let x = 1;',diff)
        self.assertIn('+let x = 2;',diff)
        self.assertNotIn('first',diff)
        for name in ['.env','../model.js','*.js','pair-lab','model.js','--cached']:
            self.assertFalse(self.call('patch',*args,'--file='+name)['text'])
        with patch.object(r,'allowed',return_value=False):
            self.assertEqual(self.call('compare',*args,'--base',self.baseline)['files'],[])
            self.assertFalse(self.call('patch',*args,'--file','pair-lab/地 图[1].py')['text'])
            self.assertNotIn('model.js',str(self.call('archive')))

    def test_unreachable_unknown_shas_and_missing_project_git(self):
        self.assertFalse(self.call('git')['available'])
        sha=self.change(2)
        r.git('update-ref','refs/heads/main',self.baseline)
        for key in (sha,'main','HEAD^1','0'*40):
            result=self.call('patch','--source','archive','--id',key,'--file','model.js')
            self.assertFalse(result['text'])
            self.assertTrue(result['notice'])
        result=self.call('patch','--source','git','--id',sha,'--file','model.js')
        self.assertFalse(result['text'])
        self.assertTrue(result['notice'])
