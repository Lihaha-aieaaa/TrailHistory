"""Synthetic bound rollouts only. No installed project, real conversations or network."""
import json,os,secrets,time,unittest
from unittest.mock import patch
import recorder as r,test_discussion

class Bound(unittest.TestCase):
    def setUp(self):
        f=self.f=test_discussion.Discussion()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.header(r.ROOT.parent)
        self.api=r.extension('bound_archive')
        self.a=r.extension('associations')
        self.v=r.extension('vault_store')
        self.pw=secrets.token_hex(16)
        self.v.create(r,self.pw,approved=True,automatic=True)
        self.a.bind(r,f.file,history=True)
        self.revision=lambda:self.api.view(r)['revision']
    def grant(self,mode='related',**kw):
        self.api.configure(r,mode,expected=self.revision(),approved=True,**kw)
    def process(self,**kw):
        return self.api.process(r,expected=self.revision(),**kw)
    def begin(self,key):
        self.f.row('event_msg',dict(type='task_started',turn_id=key))
        self.f.row('turn_context',dict(turn_id=key,cwd=str(r.ROOT.parent)))
    def end(self,key):
        self.f.row('event_msg',dict(type='task_complete',turn_id=key))
    def pair(self,key='one',title='Design the game project',reply='Build the game client'):
        self.begin(key)
        self.f.say('user',title,turn=key)
        self.f.say('assistant',reply,turn=key,phase='final_answer')
        self.end(key)
    def items(self):return self.api.view(r)['items']
    def test_scope_change_requires_explicit_future_only_renewal(self):
        self.grant(follow=True)
        cfg=dict(r.CFG,scope_revision='revision')
        r.write(r.HOME/'settings.json',cfg)
        r.write(r.HOME/'last.json',dict(head='a'*40))
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            self.a.refresh(r)
            with patch.dict(r.CFG,cfg):
                self.a.refresh(r)
                self.assertTrue(self.a.status(r)['suspended'])
                self.assertEqual(self.api.view(r)['mode'],'stale')
                with self.assertRaises(ValueError):self.a.models(r,True)
                with self.assertRaises(ValueError):self.grant()
        with patch.dict(r.CFG,cfg):
            self.a.renew(r)
            self.assertFalse(self.a.status(r).get('suspended'))
            renewed=self.a.local(r,self.a.BINDING)
            self.assertEqual(renewed['offset'],self.f.file.stat().st_size)
            self.assertFalse(renewed.get('models'))
            self.assertEqual(self.api.view(r)['mode'],'stale')
    def test_default_and_explicit_full_scope(self):
        self.pair(title='Check a different component',reply='Unrelated answer')
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            self.assertEqual(self.api.view(r)['mode'],'evidence')
            with self.assertRaises(ValueError):self.process()
            with self.assertRaises(ValueError):self.grant('full')
        self.grant()
        self.process()
        self.assertFalse(self.items())
        self.grant('full',confirm_full=True)
        self.process()
        self.assertEqual(self.items()[0]['status'],'saved')
    def test_ambiguous_preview_recheck_and_only_visible_messages(self):
        self.begin('x')
        f=self.f
        f.say('user','Check the game project',turn='x')
        f.row('response_item',dict(type='message',role='user',content='injected context'))
        f.row('response_item',dict(type='reasoning',text='never retained'))
        f.say('assistant','never retained',turn='x',phase='analysis')
        f.say('assistant','Result of the game test',turn='x')
        self.end('x')
        self.grant()
        self.process()
        item,=self.items()
        self.assertEqual(item['status'],'pending')
        self.assertFalse(self.v.entries(r))
        preview=item['digest']
        self.assertEqual(self.process(preview=preview),[('user','Check the game project'),('assistant','Result of the game test')])
        self.process(preview=preview,save=True)
        self.assertEqual(len(self.v.entries(r)),1)
        self.assertNotIn('Check the game',(r.HOME/self.api.FILE).read_text())
        f.file.unlink()
        recovered=self.v.restore(r,self.items()[0]['uid'],self.pw)
        self.assertEqual(len(recovered['rows']),2)
        with self.assertRaises((ValueError,OSError)):self.process()
    def test_veto_at_end_hidden_message_wrong_thread_and_credentials(self):
        self.grant('full',confirm_full=True)
        for key in ('end','hidden','cross','reordered'):
            self.begin(key)
            self.f.say('user','Start',turn=key)
            self.f.say('assistant','A visible reply',turn=key)
            if key=='end':self.f.say('user','Please do not record this',turn=key)
            if key=='hidden':self.f.say('user','<environment_context>',turn=key)
            if key=='cross':self.f.row('event_msg',dict(type='user_message',thread_id='other',turn_id=key,message='Other'))
            if key=='reordered':self.f.row('event_msg',dict(turn_id=key,type='user_message',message='never record'))
            self.end(key)
        self.pair('cred','Please inspect my passphrase example')
        self.pair('personal','My family diary')
        self.process()
        self.assertFalse(self.items())
        self.assertFalse(self.v.entries(r))
    def test_incremental_resume_retry_and_revoke(self):
        self.grant('full',follow=True,confirm_full=True)
        self.pair()
        with self.assertRaises(InterruptedError):self.process(cancel=lambda:True)
        with patch.object(self.v,'seal',side_effect=self.v.Full):
            with self.assertRaises(self.v.Full):self.process()
        self.assertEqual(self.api.state(r)['cursor'],0)
        self.process()
        with patch.object(r,'scan',side_effect=AssertionError):
            self.process()
        self.grant('pause')
        self.pair('paused','Pause gap')
        with self.assertRaises(ValueError):self.process()
        self.grant('full',follow=True,confirm_full=True)
        self.pair('after','New question')
        self.process()
        self.assertEqual(len(self.v.entries(r)),2)
        self.assertNotIn('Pause gap',str([self.v.restore(r,e['uid'],self.pw) for e in self.v.entries(r)]))
        self.grant('evidence')
        self.assertFalse(self.items())
        self.assertEqual(len(self.v.entries(r)),2)
    def test_pending_turn_truncation_and_switch(self):
        self.grant('full',confirm_full=True)
        self.begin('w')
        self.f.say('user','Wait',turn='w')
        self.process()
        self.assertFalse(self.items())
        self.f.say('user','Do not back up',turn='w')
        self.end('w')
        self.process()
        self.assertFalse(self.items())
        self.f.file.write_bytes(self.f.file.read_bytes()[:-100])
        with self.assertRaises(ValueError):self.process()
        self.a.forget(r)
        self.assertFalse((r.HOME/self.api.FILE).exists())
    def test_atomic_exact_copy_coalescing(self):
        cfg=self.v.settings(r)
        rows=[('user','Question'),('assistant','Reply')]
        def save(manual,key='example'):
            return self.v.seal(r,cfg['epoch'],'codex','same',key,rows,manual=manual,approved=True,reuse=True,selection=key)
        self.assertEqual(save(True),save(False))
        self.assertNotEqual(save(False),save(False,'different'))
        self.assertEqual(save(False,'different'),save(True,'different'))
        self.assertEqual(len(self.v.entries(r)),2)
    def test_patch_grounding_and_independent_backup_counts(self):
        f=self.f
        self.begin('abc')
        f.say('user','Fix the test',turn='abc')
        first='const sampleOne = createTestResultWithName(value1);'
        second='const sampleTwo = createTestResultWithName(value2);'
        text='*** Update File: game/model.js\n+'+first+'\n+'+second
        f.start=int(time.time())-1
        f.row('response_item',dict(type='custom_tool_call',call_id='change',name='exec',input=text))
        f.say('assistant','Build the game project again',turn='abc')
        self.end('abc')
        (r.ROOT/'model.js').write_text(first+'\n'+second+'\n')
        sha=r.snapshot('filesystem','local','change')
        self.a.refresh(r)
        self.grant()
        self.process()
        data=self.api.view(r)
        self.assertIn(sha,data['matches'])
        with patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r.extension('vault_crypto'),'decrypt',side_effect=AssertionError):
            events,groups,stats,archive=r.extension('coverage_panel').snapshot(r)
        self.assertEqual(stats['discussions']['matched'],1)
        self.assertEqual(groups['inferred'],[len(events)])
        self.assertNotIn('Fix the test',str(stats))
        self.v.remove(r,self.items()[0]['uid'],self.pw,approved=True)
        _,groups,stats,_=r.extension('coverage_panel').snapshot(r)
        self.assertEqual(stats['discussions']['matched'],0)
        self.assertEqual(stats['buckets']['no_discussion_copy'],groups['inferred'])
        self.assertEqual(groups['inferred'],[len(events)])
    def test_short_name_and_registered_neighbour_never_auto_save(self):
        r.write(r.HOME/'projects.json',{'neighbour':dict(root=str(r.ROOT.parent/'game-promo'))})
        self.pair('mixed','Check the game-promo build','The game client passed')
        self.pair('substring','Change the boardgame design','Fix the boardgame client')
        self.grant()
        self.process()
        self.assertFalse(self.items())
    def test_update_after_partial_tail_and_checkpoints_skip_open_turn(self):
        self.grant('full',confirm_full=True)
        self.begin('open')
        self.f.say('user','First',turn='open')
        self.process()
        self.f.say('assistant','An update',turn='open')
        with patch.object(r.extension('bound_codex'),'turns',side_effect=AssertionError):
            self.process()
        self.end('open')
        raw=self.f.file.read_bytes()
        self.f.file.write_bytes(raw[:-4])
        self.process()
        self.assertFalse(self.items())
        self.f.file.write_bytes(raw)
        self.process()
        self.assertEqual(len(self.items()),1)
    def test_concurrent_revocation_during_scanner_does_not_write(self):
        self.grant('full',confirm_full=True)
        self.pair()
        with patch.object(r,'scan',side_effect=lambda payload:self.grant('pause')):
            with self.assertRaises(ValueError):self.process()
        self.assertEqual(self.v.status(r)['total'],0)
    def test_late_patch_follow_waits_for_association_and_quiet_period(self):
        from concurrent.futures import ThreadPoolExecutor
        self.grant('related',follow=True)
        self.f.start=int(time.time())-1
        self.begin('recent')
        self.f.say('user','Fix the test',turn='recent')
        one='const sampleOne = createTestResultWithName(value1);'
        two='const sampleTwo = createTestResultWithName(value2);'
        self.f.row('response_item',dict(type='custom_tool_call',call_id='recent',name='exec',
                      input='*** Update File: game/model.js\n+'+one+'\n+'+two),stamp=time.time()-1)
        self.f.say('assistant','Build the game project again',turn='recent')
        self.end('recent')
        self.process()
        self.assertFalse(self.items())
        worker=self.api.Worker(r)
        (r.ROOT/'model.js').write_text(one+'\n'+two+'\n')
        sha=r.snapshot('filesystem','local','change')
        with ThreadPoolExecutor(max_workers=1) as pool:
            worker.tick(pool)
            self.assertIsNone(worker.task)
            os.utime(self.f.file,(time.time()-60,)*2)
            worker.tick(pool)
            self.assertIsNone(worker.task)
            self.a.refresh(r)
            worker.tick(pool)
            worker.task.result()
        self.assertIn(sha,self.api.view(r)['matches'])
    def test_bad_file_replacement_and_live_revocation(self):
        self.grant()
        self.pair()
        p=self.f.file
        data=p.read_bytes()
        p.rename(p.with_suffix('.moved'))
        p.write_bytes(data)
        with self.assertRaises(ValueError):self.process()
        r.write(r.HOME/'settings.json',dict(r.CFG,codex=False))
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            with self.assertRaises(ValueError):self.process()
        self.assertEqual(self.v.status(r)['total'],0)
    def test_pause_gap_survives_mode_changes(self):
        self.grant('full',confirm_full=True)
        self.grant('pause')
        self.pair('gap','Check game project while paused')
        self.grant('full',confirm_full=True)
        self.grant('related')
        self.grant('full',confirm_full=True)
        self.process()
        self.assertFalse(self.items())
    def test_repeated_start_and_stop_recording_veto(self):
        self.grant('full',confirm_full=True)
        self.begin('w')
        self.f.say('user','Do not save this',turn='w')
        self.pair('w')
        self.pair('x','请停止记录这段对话')
        self.pair('y','请暂停记录')
        self.pair('z','Stop recording this conversation')
        self.process()
        self.assertFalse(self.items())
    def test_scan_rechecks_late_optout_and_keeps_scanner_batches_bounded(self):
        self.grant('full',confirm_full=True)
        self.pair('w')
        def exclude(body):
            key=r.fingerprint(self.f.sid+'|w')
            r.write(r.HOME/'links'/(key+'.json'),dict(round=key,agent='codex',session=self.f.sid,prompt_reason='opt_out'))
        with patch.object(r,'scan',side_effect=exclude):
            with self.assertRaises(ValueError):self.process()
        self.assertFalse(self.v.entries(r))
    def test_coverage_output_uses_counts_not_configured_names(self):
        import io,contextlib
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            r.extension('coverage_panel').main(r,['--json'])
        data=json.loads(out.getvalue())
        self.assertEqual(data['scope']['selected'],len(r.SCOPE))
        self.assertNotIn('pair-lab',out.getvalue())
        self.assertNotIn(str(r.ROOT),out.getvalue())
    def test_repeated_turns_read_index_once_and_do_not_merge_equal_text(self):
        self.grant('full',confirm_full=True)
        for n in range(80):self.pair('repeat-'+str(n))
        with patch.object(self.api,'state',wraps=self.api.state) as load,patch.object(r,'scan') as check:
            self.process()
            self.assertLessEqual(load.call_count,3)
            self.assertEqual(check.call_count,3)
        self.assertEqual(len(self.v.entries(r)),80)
