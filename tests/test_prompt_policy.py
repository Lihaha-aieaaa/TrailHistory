"""Exercise the installed hook path with disposable project history and synthetic inputs."""
import hashlib,io,json,unittest
from unittest.mock import patch
import recorder as r,report,test_recorder,test_safety

REFUSALS=('请不要保留这次对话','請勿保留這段對話','Please do not keep this conversation','请勿记录','不要记录','别把这条留档','请不要把这段话存档','这条不记录',
          '严禁记录','不允许保存这次对话','請勿記錄','請別把此訊息存檔','不\u200b要\n记录',
          'do not record','do not log',"don't record this",'Don’t save this','never archive this',
          'do not store this request','please DO NOT\nlog this','请勿留痕','这次别存','别记我的话',
          'Do not include this in the logs','never write this down','avoid storing this prompt',
          '請不要把這條訊息寫入日誌','别存我的对话','这段不要记下来',
          '这条不要记住','別將這句話加入記憶','请别存下这次对话','这段别写进日志','禁止记忆此条消息',
          '请不要把这段话写到历史里','这轮无需留档','请关掉这次记录','请把这轮排除在记录之外',
          'please do not remember this','Do not add this to your history','Keep this off the record',
          'no logging please','Please refrain from saving this conversation')
NO_SHARE=('请不要转发这条消息','Do not forward my input','不要上传','不能分享','请勿对外公开','請別上傳',"don't share this",'Do not publish','never upload this',
          '这次对话请保密','今天别传这段','仅限本地处理','只允许本机使用','請勿用於訓練','keep this private','keep this conversation local',
          '只在本机处理','仅限本地，不发出去','這段僅限本機。','No upload please','For local use only')
def sha(text):return hashlib.sha256(text.encode()).hexdigest()

class Prompts(unittest.TestCase):
    def setUp(self):
        self.case=test_recorder.Pilot()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.n=0

    def send(self,text,client='codex',**fields):
        self.n+=1
        event=dict(cwd=str(r.ROOT),session_id='fixture',turn_id=str(self.n),
                   hook_event_name='UserPromptSubmit',prompt=text)|fields
        r.record(client,event)
        return r.relationship(r.turn_key(client,event['session_id'],event['turn_id']))

    def test_local_refusal_precedes_roles_masking_and_scanner(self):
        with patch.object(r,'scan',side_effect=AssertionError):
            for i,phrase in enumerate(REFUSALS):
                raw='[GPT][任务:unsafe-group] '+phrase+' https://example.invalid/?q=sample'
                link=self.send(raw,session_id='refusal-'+str(i))
                self.assertEqual(link.get('prompt_reason'),'opt_out',phrase)
                self.assertFalse(link.get('role') or link.get('group'))
                state=json.dumps(link,ensure_ascii=False)
                self.assertNotIn(sha(raw),state)
                self.assertNotIn('unsafe-group',state)
                self.assertTrue(link['share_blocked'])
                self.assertEqual(r.read(r.HOME/'prompt.json')['reason'],'opt_out')
        self.assertEqual(self.case.base,r.head())
        self.assertNotIn('unsafe-group',r.git('log','--format=%B','main'))

    def test_normal_development_vocabulary_and_non_prompt_context(self):
        good=('修复 token 计数','修复token计数','Update the token counter','Count tokens in tests',
              '更新 AGENTS.md','调整 token 用量显示','Parse token counts in the lexer',
              '修复本地记录按钮','There is no logging handler in the demo','Update the local settings')
        for text in good:self.assertEqual(r.prompt_text(text),text)
        for text in ('# AGENTS.md instructions\nExample','<environment_context>abc','[Image #1]',
                     '请修改心理'+'课笔记','read '+('/'+'home/'+'demo/project'), 'mail me at nobody'+'@example.invalid',
                     'token'+'=demo','令牌是 abc','修复 token 计数；token'+'=abc','token abc',
                     'curl -u demo:example','http://user:example'+'@example.invalid/?p=2','--token xxx',
                     'http://example.invalid/?id=123','check 隐私选项','x'*8001):
            self.assertFalse(r.prompt_text(text),text[:20])

    def test_metric_exception_stops_at_credential_assignments(self):
        policy=r.extension('prompt_policy')
        for label in ('count token','Counting tokens','passcode'):
            for suffix in ('=demo',': demo',' ： demo'):
                with self.subTest(label=label,suffix=suffix):
                    self.assertEqual(policy.candidate(r,label+suffix),('','credential'))

    def test_capture_disabled_then_reenabled_during_scan(self):
        projects=r.extension('projects')
        def toggle(*args,**kwargs):
            projects.set_prompts(r,False)
            projects.set_prompts(r,True)
        with patch.object(r,'scan',side_effect=toggle) as scanner:
            r.extension('launches').note_launch(r,'a'*10,'kimi -p "queued fixture test"')
            link=self.send('queued fixture request')
        self.assertEqual(scanner.call_count,2)
        self.assertFalse((r.HOME/'launches.json').exists())
        self.assertEqual(link.get('prompt_reason'),'disabled')
        self.assertNotIn('accepted_prompt',link)
        self.assertTrue(link.get('share_blocked'))
        self.assertEqual(self.case.base,r.head())

    def test_context_omitted_by_adapter_still_blocks_child_sharing(self):
        data=dict(cwd=str(r.ROOT),session_id='worker',prompt_id='one',hook_event_name='UserPromptSubmit',
                  prompt='do not share<system-reminder>context</system-reminder>')
        env=dict(CODEX_THREAD_ID='owner',CODEX_TOOL_CALL_ID='exec-'+str(8756876))
        row=r.extension('adapters').hook('claude',data,env)
        self.assertTrue(row.get('_prompt_omitted') and row.get('_call'))
        r.record('claude',row)
        link=r.relationship(r.event('claude',row)[1])
        self.assertEqual(link.get('prompt_reason'),'context')
        self.assertTrue(link.get('share_blocked'))
        self.assertNotIn('accepted_prompt',link)

    def test_partial_capture_marks_each_kind_of_round_title(self):
        (r.HOME/'capture.issue').touch()
        events=[('deepseek','prompt',{}),('deepseek','subagent',dict(session_origin='subagent',parent_session='owner')),
                ('codex','delegation-pending',dict(_launcher='owner',_call='exec-'+str(8756876)))]
        for client,action,fields in events:
            with self.subTest(action=action):
                data=dict(session_id='owner' if action=='prompt' else action,turn_id='first',prompt='check this')|fields
                task=r.turn_key(client,data['session_id'],'first')
                r.round_link(client,task,data,True)
                title=r.git('log','-1','--format=%s','main')
                self.assertIn('] '+action+' ',title)
                self.assertTrue(r.extension('capture').partial(title))

    def test_safe_output_is_scanned_once_and_used_for_deduplication(self):
        raw='修复 https://example.invalid/search?q=fiction 的分页，检查 ID123456'+'789012 的格式'
        safe='修复 [URL] 的分页，检查 ID[NUMBER] 的格式'
        with patch.object(r,'scan',wraps=r.scan) as check,patch.object(r,'inventory',wraps=r.inventory) as scans:
            link=self.send(raw,turn_id='repeat')
            self.assertEqual(link.get('prompt_reason'),'masked')
            self.assertEqual(link.get('accepted_prompt'),sha(safe))
            for _ in range(4):self.send(raw,turn_id='repeat')
            self.assertEqual(check.call_count,1)
            self.assertEqual(scans.call_count,1)
        self.assertIn(safe,r.git('log','--format=%B','main'))
        self.assertNotIn('fiction',r.git('log','--format=%B','main'))
        self.assertNotIn(sha(raw),json.dumps(link))
        self.assertEqual(report.history(r,local=True)[0]['prompt_reason'],'masked')
        self.assertNotIn('prompt_reason',report.history(r)[0])

    def test_failure_or_disabled_while_checking_cannot_save(self):
        for problem,reason in [(RuntimeError('unavailable'),'scanner_unavailable'),(r.SourceBlocked('blocked'),'credential')]:
            with patch.object(r,'scan',side_effect=problem):
                link=self.send('Check pagination')
            self.assertEqual(link.get('prompt_reason'),reason)
            self.assertNotIn('accepted_prompt',link)
        with patch.object(r,'scan',side_effect=lambda *a,**k:(r.HOME/'prompts.disabled').touch()):
            self.assertEqual(self.send('[GPT][任务:hidden] update demo').get('prompt_reason'),'disabled')
        self.assertEqual(self.case.base,r.head())
        with patch.object(r,'scan',side_effect=AssertionError):
            self.assertEqual(self.send('Check again')['prompt_reason'],'disabled')
        self.case.f.write_text('changed')
        r.snapshot('filesystem','local','change')
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'changed')

    def test_late_reader_and_optional_match_do_not_save_rejected_derived_data(self):
        r.write(r.HOME/'prompts.since',dict(ms=1200))
        launches=r.extension('launches')
        with patch.object(launches,'launch_parent',side_effect=AssertionError),patch.object(r,'scan',side_effect=AssertionError):
            for msg,when in [('a delayed request',1199),('不要保存这条消息',1300)]:
                link=self.send(msg,'kimi',event_ms=when,session_origin='kimi-cli')
                self.assertIn(link.get('prompt_reason'),('disabled','opt_out'))
            launches.note_launch(r,'a'*10,'kimi -p "不要记录 this input"')
            (r.HOME/'prompts.disabled').touch()
            launches.note_launch(r,'a'*10,'kimi -p "later hidden message"')
        self.assertFalse((r.HOME/'launches.json').exists())
        self.assertEqual(self.case.base,r.head())

    def test_no_share_is_sticky_per_session_not_project_wide(self):
        policy=r.extension('prompt_policy')
        for phrase in NO_SHARE:self.assertEqual(policy.refusal(phrase),'share',phrase)
        denied=self.send('不要分享这个需求')
        self.assertTrue(denied.get('share_blocked'))
        self.assertNotIn('不要分享',r.git('log','--format=%B','main'))
        independent=self.send('fix an unrelated unit test')
        self.assertTrue(independent.get('share_blocked'))
        self.assertEqual(independent['confidence'],'independent')
        self.send('不要分享','deepseek',session_id='candidate')
        candidate=self.send('continue','deepseek',session_id='candidate',_launcher='fixture')
        self.assertTrue(candidate.get('share_blocked') and candidate.get('candidate_parent_session'))
        self.assertEqual(candidate['confidence'],'inferred')
        self.assertFalse(self.send('continue','claude',session_id='other').get('share_blocked'))
        self.assertIn('fix an unrelated unit test',r.git('log','--format=%B','main'))
        with patch.object(r,'REPO',''):
            local=self.send('仅检查排序，请勿上传',session_id='local-only')
            self.assertTrue(local.get('share_blocked'))
            self.assertIn('仅检查排序',r.git('log','--format=%B','main'))

    def test_mixed_unicode_inputs_do_not_evade_masking(self):
        for v in ('edit "~/src/path"','read "C:'+chr(92)*2+'Users'+chr(92)*2+'someone"',
                  '检查 https://example.invalid/doc？q=hidden 和编号'+'3'*12):
            self.assertFalse(r.prompt_text(v))
        self.assertEqual(r.prompt_text('修复用户不能保存文件的问题'),'修复用户不能保存文件的问题')

    def test_late_parent_does_not_capture_child_prompt_or_lose_veto(self):
        with patch.object(r,'REPO',''):
            parent=self.send('请勿分享这一段',session_id='owner',turn_id='t')
            call='exec-'+str(8756876)
            child=self.send('[GPT][任务:hidden] forwarded details','deepseek',session_id='worker',
                            _launcher='owner',_call=call,turn_id='child')
            self.assertNotIn('forwarded details',r.git('log','--format=%B','main'))
            self.assertNotIn('accepted_prompt',child)
            self.assertFalse(child.get('group') or child.get('role'))
            r.record('codex',dict(cwd=str(r.ROOT),session_id='owner',turn_id='t',hook_event_name='PostToolUse',
                                  tool_name='Bash',tool_use_id=call))
            child=r.relationship(child['round'])
            self.assertEqual(child['parent_round'],parent['round'])
            self.assertTrue(child.get('share_blocked'))
            followup=self.send('another task','deepseek',session_id='worker',_launcher='owner',_call=call)
            self.assertTrue(followup.get('share_blocked'))
            self.assertEqual(followup.get('accepted_prompt'),sha('another task'))
            self.assertEqual(followup['confidence'],'independent')
            self.assertFalse(followup.get('pending_call') or followup.get('parent_round'))
            self.assertNotIn('forwarded details',r.git('log','--format=%B','main'))
            def conflict(*args):
                self.send('new forwarded input','deepseek',session_id='stranger',_launcher='owner',_call=call)
            with patch.object(r,'scan',side_effect=conflict):
                raced=self.send('ambiguous input','deepseek',session_id='worker',_launcher='owner',_call=call)
            self.assertNotIn('accepted_prompt',raced)
            self.assertNotIn('new forwarded input',r.git('log','--format=%B','main'))

    def test_incomplete_receipt_is_not_a_confirmed_followup(self):
        calls=r.extension('calls')
        cid=calls.identifier('codex','owner','exec-'+str(8756876))
        first='a'*10
        r.write(r.HOME/'calls.json',{cid:dict(child=first,done=True,time=r.time.time())})
        (r.HOME/'links').mkdir(exist_ok=True)
        r.write(r.HOME/'links'/(first+'.json'),dict(round=first,agent='deepseek',session='worker',
                                                  edge='call',call_id=cid[:16]))
        self.assertFalse(calls.inherited(r,cid,'deepseek','worker','b'*10))

    def test_late_no_share_on_existing_child_is_not_ignored(self):
        owner=self.send('check the list',session_id='owner')
        child=self.send('normal','deepseek',session_id='worker',turn_id='child')
        data=dict(child,edge='call',parent_round=owner['round'],parent_agent='codex',parent='owner')
        r.write(r.HOME/'links'/(child['round']+'.json'),data)
        late=self.send('不要留档','deepseek',session_id='worker',turn_id='child')
        self.assertTrue(late.get('share_blocked'))
        self.assertEqual(late['parent_round'],owner['round'])
        self.assertTrue(self.send('follow-up','deepseek',session_id='worker').get('share_blocked'))

    def test_trim_preserves_local_only_permission(self):
        with patch.object(r,'REPO',''):
            self.case.f.write_text('example')
            r.snapshot('filesystem','local','change')
            self.send('只检查排序，请勿上传')
            self.assertTrue(r.scope.has_local_only_prompts(r))
            stage=r.HOME/'new'
            stage.mkdir()
            segments=r.extension('segments')
            base,rows=segments.history(r)
            segments.rebuild(r,stage,base,rows,1,1,synced=False)
            with patch.object(r,'HOME',stage):
                self.assertIn('只检查排序',r.git('log','--format=%B','main'))
                self.assertTrue(r.scope.has_local_only_prompts(r))
                self.assertTrue(r.read(stage/'current'/r.fingerprint('codex|fixture')).get('share_blocked'))

    def test_trimmed_refusal_still_withholds_previous_and_future_turns(self):
        segments=r.extension('segments')
        share=r.extension('share')
        with patch.object(r,'REPO',''):
            for turn,prompt in enumerate(('check the map','仅检查排序，请勿上传'),1):
                self.send(prompt)
                r.record('codex',dict(cwd=str(r.ROOT),session_id='fixture',turn_id=str(turn),hook_event_name='Stop'))
            self.assertFalse(share.closed_sessions(r))
            base,rows=segments.history(r)
            self.assertEqual(len(rows),2)
            for lo in (2,1):
                with self.subTest(lo=lo):
                    stage=r.HOME/('stage'+str(lo))
                    stage.mkdir()
                    segments.rebuild(r,stage,base,rows,lo,2,synced=False)
                    with patch.object(r,'HOME',stage):
                        self.assertFalse(share.closed_sessions(r))
                        if lo==2:self.assertTrue(r.relationship(rows[0].turn).get('share_blocked'))
                        self.assertEqual(r.read(stage/'current'/r.fingerprint('codex|fixture')),dict(share_blocked=True))
                        self.assertFalse(r.relationship(rows[1].turn))
                        followup=self.send('ordinary follow up')
                        self.assertTrue(followup.get('share_blocked'))
                        self.assertEqual(followup['confidence'],'independent')

    def test_trimmed_parent_preserves_a_late_refusal_in_the_child(self):
        call='exec-'+str(8756876)
        self.send('initial check','deepseek',session_id='owner',turn_id='one')
        r.record('deepseek',dict(cwd=str(r.ROOT),session_id='owner',turn_id='one',hook_event_name='PostToolUse',
                                 tool_name='Bash',tool_use_id=call))
        child=self.send('forwarded',session_id='worker',turn_id='two',_launcher='owner',_call=call)
        r.record('codex',dict(cwd=str(r.ROOT),session_id='worker',turn_id='two',hook_event_name='Stop'))
        self.assertEqual(child['edge'],'call')
        self.assertFalse(child.get('share_blocked'))
        self.send('do not share','deepseek',session_id='owner',turn_id='one')
        self.assertTrue(r.relationship(child['round']).get('share_blocked'))
        segments=r.extension('segments')
        stage=r.HOME/'new'
        stage.mkdir()
        base,rows=segments.history(r)
        segments.rebuild(r,stage,base,rows,1,1,synced=False)
        with patch.object(r,'HOME',stage):
            self.assertFalse(r.extension('share').closed_sessions(r))
            self.assertTrue(r.relationship(child['round']).get('share_blocked'))
            self.assertFalse(r.relationship(child['round']).get('parent_round'))

    def test_launch_scanner_rejection_and_unavailable_do_not_store_digest(self):
        for error in (r.SourceBlocked('sensitive'),RuntimeError('unavailable')):
            with patch.object(r,'scan',side_effect=error):
                r.extension('launches').note_launch(r,'a'*10,'kimi -p "possibly sensitive input"')
            self.assertFalse((r.HOME/'launches.json').exists())

    def test_notes_require_exact_approved_text(self):
        self.case.f.write_text('revision')
        r.snapshot('filesystem','local','change')
        note=r.extension('milestones')
        data=dict(file='pair-lab/maker.gd',client='codex',role='main',model='unknown',why='Check demo input')
        with patch.object(r,'prompt_text',return_value='[MASKED]'),self.assertRaises(ValueError):
            note.submit(r,io.BytesIO(json.dumps(data).encode()),r.ROOT)
        self.assertFalse(note.index(r))

class Sharing(unittest.TestCase):
    def test_explicit_refusals_apply_before_custom_masks(self):
        rules=r.extension('trace_review')
        for phrase in REFUSALS+NO_SHARE:
            self.assertTrue(rules.unsafe(r,phrase),phrase)
            review=rules.Review(r,True,[phrase if phrase.isprintable() else 'this'])
            review.text(phrase)
            self.assertTrue(review.findings,phrase)

    def test_changing_permission_after_confirmation_does_not_send(self):
        case=test_safety.Share()
        case.setUp()
        self.addCleanup(case.doCleanups)
        def deny(prompt):
            r.write(r.HOME/'links'/(case.link['round']+'.json'),dict(case.link,share_blocked=True))
            return 'DRAFT '+prompt.split()[-2]
        with self.assertRaises(ValueError):case.attempt(deny)
        self.assertFalse(case.sent)
        skipped={}
        with patch.object(case,'fake',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
            self.assertFalse(r.extension('share').closed_sessions(r,skipped))
        self.assertEqual(skipped,{'codex':{'withheld':1}})
        link=dict(case.link,share_blocked=True,mode='cli',edge='root',confidence='independent',rollout='rollout-abc.jsonl')
        self.assertFalse(r.extension('redactions').eligible(link))
