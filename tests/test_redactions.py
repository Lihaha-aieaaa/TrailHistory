"""Only synthetic project links. Never log into a provider or upload a trace."""
import datetime,json,os,unittest
from unittest.mock import patch
from pathlib import Path
import recorder as r,test_safety

class LocalJobs(unittest.TestCase):
    def setUp(self):
        self.case=test_safety.Share()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.api=r.extension('redactions')
        self.share=r.extension('share')
        self.turn=self.case.link['round']
        self.clock=10000
        self.started=[]
        def fixture(cmd,*args,**options):
            if cmd in ('check','prep'):self.case.source=Path(args[0])
            return self.case.fake(cmd,*args)
        for p in (patch.object(self.share,'cli',fixture),
                  patch.object(self.api,'spawn',side_effect=lambda _,key:self.started.append(key)),
                  patch.object(self.api,'now',side_effect=lambda:self.clock)):
            p.start()
            self.addCleanup(p.stop)
    def tearDown(self):
        if hasattr(self,'case'):self.assertFalse(self.case.sent)
    def link(self,num=1,sid=None,*,born=None,cwd=None,**changes):
        key=f'{num:010x}'
        sid=sid or f'fixture-{num}'
        src=r.SESSIONS/('rollout-'+sid+'.jsonl')
        stamp=datetime.datetime.fromtimestamp(born or self.clock,datetime.timezone.utc).isoformat()
        src.write_text(json.dumps(dict(type='session_meta',timestamp=stamp,payload=dict(
            id=sid,cwd=str(cwd or r.ROOT),source='cli',timestamp=stamp)))+'\n')
        os.utime(src,(self.clock,self.clock))
        link=dict(self.case.link,round=key,session=sid,rollout=src.name,time=self.clock,mode='cli',
                  edge='root',confidence='independent')|changes
        r.write(r.HOME/'links'/(key+'.json'),link)
        (r.HOME/'current').mkdir(exist_ok=True)
        r.write(r.HOME/'current'/r.fingerprint('codex|'+sid),dict(round=key))
        self.api.closed(r,link)
        return link
    def test_manual_exact_rollout_never_discovers_siblings(self):
        link=self.link()
        with patch.object(self.share,'rows',side_effect=AssertionError):
            self.assertEqual(self.share.locate(r,link),r.SESSIONS/link['rollout'])
            self.case.allowed=False
            with self.assertRaises(ValueError):self.share.locate(r,link)
            self.case.allowed=True
            r.write(r.SESSIONS/link['rollout'],dict(type='session_meta',payload=dict(id='other',cwd=str(r.ROOT))))
            with self.assertRaises(ValueError):self.share.locate(r,link)
    def manual(self):
        self.api.start(r,self.turn)
        self.assertEqual(len(self.started),1)
        return self.started[0]
    def test_duplicate_worker_and_reopen_dont_restart_or_read_original(self):
        token=self.manual()
        self.assertEqual(self.api.status(r)['job']['round'],self.turn)
        with self.assertRaises(ValueError):self.api.start(r,self.turn)
        saved=self.case.source.read_bytes()
        with patch.object(self.share,'prepare',wraps=self.share.prepare) as prep:
            self.api.run(r,token)
            self.api.run(r,token)
            self.assertEqual(prep.call_count,1)
        data=self.api.status(r)
        self.assertFalse(data.get('job'))
        result,=data['results']
        self.assertEqual(result['state'],'ready')
        self.assertNotIn(str(r.SESSIONS),json.dumps(data))
        self.assertNotIn('example',json.dumps(data))
        with patch.object(self.share,'digest',side_effect=AssertionError):
            info=r.extension('privacy_search').open_review(r,result['folder'])
            self.assertEqual(info[2]['user'],1)
        self.assertEqual(self.case.source.read_bytes(),saved)
        self.assertEqual(len(self.started),1)
    def test_blocked_local_result_reopens_without_granting_a_draft(self):
        token=self.manual()
        def fixture(cmd,*args,**options):
            result=self.case.fake(cmd,*args)
            if cmd=='prep':
                clean=Path(args[-1])
                clean.write_text(clean.read_text().replace('example','do not share'))
            return result
        with patch.object(self.share,'cli',fixture):
            self.api.run(r,token)
        result,=self.api.status(r)['results']
        self.assertEqual(result['agent'],'codex')
        self.assertEqual(result['state'],'blocked')
        folder=r.HOME/'share'/result['folder']
        self.assertFalse((folder/'checks.json').exists())
        with patch.object(self.share,'digest',side_effect=AssertionError):
            with self.assertRaises(ValueError):r.extension('privacy_search').open_review(r,folder.name)
            opened=r.extension('privacy_search').open_review(r,folder.name,allow_blocked=True)
            self.assertTrue(opened[2]['blocked'])
            reader=r.extension('redaction_panel').prepare_view(r,opened)[3]
            self.assertTrue(reader.blocked)
        with self.assertRaises(ValueError):
            self.share.draft(r,self.case.link,folder,self.case.meta,lambda _:self.fail('blocked'))
        (folder/'trace.cleaned.jsonl').write_bytes(b'changed')
        with self.assertRaises(ValueError):self.share.display_copy(r,folder,True)
        self.case.allowed=False
        with self.assertRaises(ValueError):r.extension('privacy_search').open_review(r,folder.name,allow_blocked=True)
    def test_resumed_session_keeps_local_read_only_preview_not_send_permission(self):
        token=self.manual()
        self.api.run(r,token)
        entry=self.api.status(r)['results'][0]
        folder=r.HOME/'share'/entry['folder']
        later=dict(self.case.link,closed=False,round='b'*10)
        r.write(r.HOME/'links'/(later['round']+'.json'),later)
        (r.HOME/'current').mkdir()
        r.write(r.HOME/'current'/r.fingerprint('codex|abc'),dict(round=later['round']))
        view=r.extension('privacy_search')
        with patch.object(self.share,'digest',side_effect=AssertionError('no raw read')):
            info=view.open_review(r,folder.name,allow_blocked=True)
        self.assertTrue(info[2]['superseded'])
        self.assertFalse(info[4])
        with self.assertRaises(ValueError):view.open_review(r,folder.name)
        with self.assertRaises(ValueError):view.open_review(r,folder.name,recheck=True)
        with self.assertRaises(ValueError):self.share.prepare_draft(r,self.case.link,folder,self.case.meta)
        self.case.allowed=False
        with self.assertRaises(ValueError):view.open_review(r,folder.name,allow_blocked=True)
        self.case.allowed=True
        r.write(r.HOME/'trimmed.json',dict(generation=17))
        with self.assertRaises(ValueError):view.open_review(r,folder.name,allow_blocked=True)
    def test_failure_never_exposes_arguments_retries_or_stalls(self):
        token=self.manual()
        with patch.object(self.share,'prepare',side_effect=OSError('do not show '+str(self.case.source))):
            self.api.run(r,token)
        state=self.api.status(r)
        self.assertFalse(state.get('job'))
        self.assertEqual(state['results'][0]['state'],'failed')
        self.assertNotIn(str(self.case.source),json.dumps(state))
        self.api.start(r,self.turn)
        self.clock+=120
        self.assertEqual(self.api.status(r)['results'][0]['state'],'interrupted')
        self.assertFalse(self.api.status(r).get('job'))
        self.api.run(r,self.started[-1])
        self.assertEqual(len(self.started),2)
    def test_default_off_and_opt_in_only_counts_fresh_unique_sessions(self):
        with patch.object(self.share,'closed_sessions',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
            self.link(1)
            self.api.tick(r)
            self.assertFalse((r.HOME/self.api.STATE).exists())
            self.api.configure(r,'count',2)
            self.clock+=1
            self.link(2,'first')
            self.link(3,'first')
            self.link(4,interrupted=True)
            self.link(5,mode='subagent')
            self.link(6,retrospective=True)
            self.link(7,agent='deepseek')
            self.link(8,end_only=True)
            self.clock+=86401
            self.api.tick(r)
            self.assertFalse(self.started)
            self.link(9)
            self.api.tick(r)
            self.assertFalse(self.started)
            self.clock+=601
            self.api.tick(r)
            self.api.tick(r)
            self.assertEqual(len(self.started),1)
            self.assertEqual(self.api.status(r)['job']['round'],f'{3:010x}')
            self.api.run(r,self.started[0])
            self.api.tick(r)
            self.assertEqual(len(self.started),2)
            self.api.run(r,self.started[-1])
            self.api.tick(r)
            self.assertEqual(len(self.started),2)
            self.assertEqual([i['state'] for i in self.api.status(r)['results']],['ready','ready'])
    def test_maintenance_prevents_manual_model_launch(self):
        (r.BASE/'maintenance').touch()
        self.addCleanup((r.BASE/'maintenance').unlink,missing_ok=True)
        with self.assertRaises(ValueError):self.api.start(r,self.turn)
        self.assertFalse(self.started)
    def test_daily_disable_pause_trim_and_no_automatic_retry(self):
        self.api.configure(r,'daily',3)
        self.clock+=10
        self.link()
        self.clock+=600
        self.api.tick(r)
        self.assertFalse(self.started)
        self.clock+=86400
        (r.HOME/'paused').touch()
        self.api.tick(r)
        self.assertFalse(self.started)
        (r.HOME/'paused').unlink()
        self.api.tick(r)
        self.api.configure(r,'off',3)
        with patch.object(self.share,'cli',side_effect=AssertionError):self.api.run(r,self.started[0])
        self.assertFalse(self.api.status(r).get('job'))
        self.api.configure(r,'either',2)
        self.clock+=10
        self.link(2)
        self.clock+=86400
        self.api.tick(r)
        self.case.allowed=False
        with patch.object(self.share,'prepare',side_effect=AssertionError):
            self.api.run(r,self.started[-1])
        self.clock+=86400
        self.api.tick(r)
        self.assertEqual(len(self.started),2)
        self.case.allowed=True
        self.link(3)
        self.clock+=86400
        r.write(r.HOME/'trimmed.json',dict(generation=5))
        self.api.tick(r)
        self.assertEqual(len(self.started),2)
    def test_auto_never_opens_an_unrelated_session_or_expands_the_project(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        link=self.link()
        (r.SESSIONS/link['rollout']).write_text(json.dumps(dict(type='session_meta',payload=dict(
            id=link['session'],cwd=str(r.ROOT.parent))))+'\n')
        self.clock+=1000
        self.api.tick(r)
        with patch.object(self.share,'prepare',side_effect=AssertionError),patch.object(self.share,'locate',side_effect=AssertionError):
            self.api.run(r,self.started[0])
        self.assertEqual(self.api.status(r)['results'][0]['state'],'skipped')
        with self.assertRaises(ValueError):self.api.configure(r,'count',0)
        with self.assertRaises(ValueError):self.api.configure(r,'unknown',2)

    def test_auto_cleaning_cannot_backfill_a_session_after_scope_expands(self):
        self.api.configure(r,'count',1)
        self.clock+=8
        cfg=dict(r.CFG,scope_since=(self.clock-2)*1000)
        r.write(r.HOME/'settings.json',cfg)
        with patch.dict(r.CFG,cfg):
            self.link(1,time=self.clock-3,born=self.clock-5)
            self.assertFalse(self.api.status(r)['pending'])
            self.link(2,born=self.clock-5)
            self.clock+=601
            self.api.tick(r)
            with patch.object(self.share,'prepare',side_effect=AssertionError):self.api.run(r,self.started[0])
            self.assertEqual(self.api.status(r)['results'][0]['state'],'skipped')
            self.link(3)
            self.clock+=601
            self.api.tick(r)
            self.api.run(r,self.started[-1])
            self.assertTrue(any(row['state']=='ready' for row in self.api.status(r)['results']))

    def test_new_turn_in_an_old_chat_and_uncertain_parents_are_not_eligible(self):
        self.api.configure(r,'count',1)
        self.clock+=2
        for i,field in enumerate((dict(confidence='inferred'),dict(edge='call'),dict(candidate_parent_round='a'*10),
                                  dict(pending_call='abc'),dict(edge='unresolved')),1):
            self.link(i,**field)
        self.assertEqual(self.api.status(r)['pending'],{})
        self.link(8,born=self.clock-90000)
        self.clock+=601
        self.api.tick(r)
        with patch.object(self.share,'prepare',side_effect=AssertionError):self.api.run(r,self.started[0])
        self.assertEqual(self.api.status(r)['results'][0]['state'],'skipped')

    def test_only_explicit_local_root_may_be_cleaned_when_project_excluded(self):
        self.case.allowed=False
        self.api.configure(r,'either',1,local_only=True)
        self.clock+=2
        self.link(1)
        self.clock+=610
        self.api.tick(r)
        original=self.share.cli
        def local(op,*args,**kw):
            result=original(op,*args,**kw)
            if op=='check':result['allowed']=False
            return result
        with patch.object(self.share,'cli',local):
            self.api.run(r,self.started[0])
        entry=self.api.status(r)['results'][0]
        self.assertEqual(entry['state'],'local')
        name=entry['folder']
        folder=r.HOME/'share'/name
        self.assertFalse((folder/'checks.json').exists())
        self.assertTrue((folder/'local.json').is_file())
        opened=r.extension('privacy_search').open_review(r,name,allow_blocked=True)
        self.assertTrue(opened[2]['local_only'])
        self.assertTrue(r.extension('redaction_panel').prepare_view(r,opened)[3].turns)
        with self.assertRaises(ValueError):r.extension('privacy_search').open_review(r,name)
        self.case.allowed=True
        with self.assertRaises(ValueError):self.share.draft(r,opened[0],folder,self.case.meta,lambda _:self.fail())
        self.link(2,cwd=r.ROOT/'src')
        self.clock+=601
        self.api.tick(r)
        with patch.object(self.share,'prepare',side_effect=AssertionError):self.api.run(r,self.started[-1])
        self.assertEqual(self.api.status(r)['results'][0]['state'],'skipped')

    def test_late_rollout_flush_waits_without_dropping_the_rest_of_the_batch(self):
        self.api.configure(r,'count',2)
        self.clock+=1
        first=self.link(1)
        second=self.link(2)
        # Stop was delivered before the client flushed its final records.
        source=r.SESSIONS/first['rollout']
        written=self.clock+120.5
        os.utime(source,(written,written))
        self.clock+=601
        self.api.tick(r)
        with patch.object(self.share,'prepare',side_effect=AssertionError) as prep:
            self.api.run(r,self.started[-1])
            prep.assert_not_called()
        state=self.api.read(r)
        self.assertIsNone(state['job'])
        self.assertEqual(len(state['pending']),2)
        self.assertFalse(state['results'])
        self.api.tick(r)
        self.assertEqual(self.api.read(r)['job']['round'],second['round'])
        self.api.run(r,self.started[-1])
        self.clock+=119
        self.api.tick(r)
        self.assertEqual(len(self.started),2)
        self.clock+=1
        self.api.tick(r)
        self.assertEqual(self.api.read(r)['job']['round'],first['round'])
        self.api.run(r,self.started[-1])
        self.api.tick(r)
        state=self.api.read(r)
        self.assertFalse(state['pending'])
        self.assertEqual([(x['round'],x['state']) for x in state['results']],
                         [(first['round'],'ready'),(second['round'],'ready')])
        self.assertEqual(len(self.started),3)

    def test_automatic_jobs_wait_between_projects_without_skipping_a_turn(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        self.link()
        self.clock+=601
        self.api.tick(r)
        with r.host.locked(r.BASE/'redaction-slot.lock',timeout=0):
            self.api.run(r,self.started[-1])
        status=self.api.status(r)
        self.assertEqual(len(status['pending']),1)
        self.assertIsNone(status['job'])
        self.assertFalse(status['results'])
        self.api.tick(r)
        self.api.run(r,self.started[-1])
        state=self.api.status(r)
        self.assertEqual(state['results'][0]['state'],'ready')
        self.assertFalse(state['pending'])
    def test_changing_root_permission_before_prep_cancels_old_scope(self):
        self.api.configure(r,'count',1,local_only=True)
        self.clock+=1
        self.link()
        self.clock+=601
        self.api.tick(r)
        original=self.api.auto_source
        def revoke(*args):
            value=original(*args)
            self.api.configure(r,'count',1,local_only=False)
            return value
        with patch.object(self.api,'auto_source',side_effect=revoke),patch.object(self.share,'prepare',side_effect=AssertionError) as called:
            self.api.run(r,self.started[-1])
            called.assert_not_called()
        self.assertEqual(self.api.status(r)['results'][0]['state'],'skipped')

    def test_disable_during_model_does_not_throw_away_current_result(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        self.link()
        self.clock+=601
        self.api.tick(r)
        def stop(op,*args,**kw):
            if op in ('prep','check'):self.case.source=Path(args[0])
            if op=='prep':
                self.api.configure(r,'off',1)
                kw['progress'](45)
            return self.case.fake(op,*args)
        with patch.object(self.share,'cli',stop):self.api.run(r,self.started[0])
        self.assertEqual(self.api.status(r)['results'][0]['state'],'ready')
        self.assertEqual(self.api.status(r)['mode'],'off')

    def lost_worker(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        link=self.link()
        self.clock+=601
        self.api.tick(r)
        self.assertTrue(self.started)
        with self.api.edit(r) as data:
            data['job']['phase']='cleaning'
        return link

    def test_restart_without_ui_retries_only_one_time_then_stops(self):
        first=self.lost_worker()
        self.api.tick(r)
        data=self.api.read(r)
        self.assertIsNone(data['job'])
        self.assertEqual(data['results'][0]['state'],'retry')
        self.assertEqual(len(data['pending']),1)
        self.assertEqual(len(self.started),1)
        self.clock+=150
        self.api.tick(r)
        self.assertEqual(len(self.started),2)
        with self.api.edit(r) as data:
            self.assertEqual(data['job']['round'],first['round'])
            data['job']['phase']='checking'
        self.api.tick(r)
        self.clock+=100000
        self.api.tick(r)
        self.assertEqual(len(self.started),2)
        data=self.api.read(r)
        self.assertEqual(data['results'][0]['state'],'interrupted')
        self.assertFalse(data['pending'])

    def test_manual_loss_reconciles_with_no_schedule_and_no_open_window(self):
        key=self.manual()
        self.clock+=70
        self.api.tick(r)
        self.assertIsNone(self.api.read(r)['job'])
        self.api.run(r,key)
        self.assertEqual(len(self.started),1)
        self.assertFalse(self.api.read(r)['pending'])
        self.api.start(r,self.turn)
        self.api.run(r,self.started[-1])
        self.assertEqual(self.api.read(r)['results'][0]['state'],'ready')

    def test_reboot_with_disabled_schedule_never_restarts(self):
        self.lost_worker()
        self.api.configure(r,'off',5)
        self.api.tick(r)
        self.assertIsNone(self.api.read(r)['job'])
        self.clock+=86401
        self.api.tick(r)
        self.assertEqual(len(self.started),1)

    def test_sleep_with_live_worker_has_priority_over_elapsed_time(self):
        self.lost_worker()
        with self.api.worker_lock(r):
            self.clock+=2*86400
            self.api.tick(r)
            self.assertFalse(self.api.status(r)['results'])
            self.assertEqual(self.api.read(r)['job']['phase'],'cleaning')
        self.assertEqual(len(self.started),1)

    def test_new_turn_replaces_broken_attempt_on_wake(self):
        first=self.lost_worker()
        self.clock+=3
        latest=self.link(3,sid=first['session'])
        self.api.tick(r)
        self.assertFalse(self.api.read(r)['job'])
        self.assertEqual([p['round'] for p in self.api.read(r)['pending'].values()],[latest['round']])
        self.clock+=604
        self.api.tick(r)
        self.api.run(r,self.started[-1])
        self.assertEqual(self.api.read(r)['results'][0]['round'],latest['round'])

    def test_worker_death_after_receipt_adopts_result_without_rerunning_model(self):
        first=self.lost_worker()
        folder=self.share.prepare(r,r.HOME/'share',r.SESSIONS/first['rollout'],first['round'])
        with self.api.edit(r) as data:
            data['job'].update(phase='validating',folder=folder.name)
        with patch.object(self.share,'cli',side_effect=AssertionError):
            self.api.tick(r)
        data=self.api.read(r)
        self.assertEqual(data['results'][0]['state'],'ready')
        self.assertEqual(data['results'][0]['folder'],folder.name)
        self.assertFalse(data['pending'])
        self.assertEqual(len(self.started),1)

    def test_worker_death_with_partial_output_never_exposes_or_sends_it(self):
        first=self.lost_worker()
        folder=r.HOME/'share'/(first['round']+'-partial')
        folder.mkdir()
        (folder/'trace.cleaned.jsonl').write_bytes(b'{"message":')
        with self.api.edit(r) as data:
            data['job']['folder']=folder.name
        self.api.tick(r)
        self.assertNotIn('folder',self.api.read(r)['results'][0])
        with self.assertRaises((ValueError,OSError)):self.share.receipt(r,folder)
        self.clock+=130
        self.api.tick(r)
        self.api.run(r,self.started[-1])
        ready=self.api.read(r)['results'][0]
        self.assertEqual(ready['state'],'ready')
        self.assertNotEqual(ready['folder'],folder.name)

    def test_interruption_before_scope_revoked_never_reopens_model(self):
        self.lost_worker()
        self.api.tick(r)
        self.case.allowed=False
        self.clock+=601
        self.api.tick(r)
        with patch.object(self.share,'prepare',side_effect=AssertionError) as prep:
            self.api.run(r,self.started[-1])
            prep.assert_not_called()
        self.assertEqual(self.api.read(r)['results'][0]['state'],'skipped')

    def test_space_guard_and_late_retry_when_full(self):
        self.lost_worker()
        self.api.tick(r)
        self.clock+=130
        self.api.tick(r)
        with patch.object(self.api.shutil,'disk_usage') as usage,patch.object(self.share,'prepare') as prep:
            usage.return_value.free=1
            self.api.run(r,self.started[-1])
            prep.assert_not_called()
        self.assertEqual(self.api.read(r)['results'][0]['state'],'space')
        self.assertFalse(self.api.read(r)['pending'])

    def test_revoked_and_trimmed_task_cannot_reappear_after_reboot(self):
        self.lost_worker()
        r.write(r.HOME/'trimmed.json',dict(generation=3))
        self.api.tick(r)
        self.assertEqual(self.api.read(r)['generation'],3)
        self.assertFalse(self.api.read(r)['pending'])
        self.assertFalse(self.api.read(r)['job'])

    def test_bad_queue_item_and_result_do_not_disable_other_session(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        item=self.link()
        path=r.HOME/self.api.STATE
        state=self.api.read(r)
        state['results']=[{},None,{'state':'ready','folder':'../wrong'}]
        state['pending']['a'*10]=None
        state['pending']['b'*10]=dict(round='wrong',time=0)
        r.write(path,state)
        self.clock+=602
        self.api.tick(r)
        self.api.run(r,self.started[-1])
        data=self.api.status(r)
        self.assertEqual(data['results'][0]['round'],item['round'])
        self.assertEqual(data['results'][0]['state'],'ready')
        self.assertFalse(data['pending'])
        self.assertTrue(data['damaged'])

    def test_wrong_project_key_cannot_trigger_another_session(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        item=self.link()
        with self.api.edit(r) as data:
            row=data['pending'].pop(r.fingerprint(item['session']))
            data['pending']['b'*10]=row
        self.clock+=601
        self.api.tick(r)
        with patch.object(self.share,'prepare',side_effect=AssertionError) as prep:
            self.api.run(r,self.started[-1])
            prep.assert_not_called()

    def test_corrupt_permissions_cannot_enable_cleaning_or_change_consent(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        self.link()
        state=self.api.read(r)
        for field,wrong in [('mode','x'),('threshold',False),('enabled',None),('enabled',-1),('enabled',0),
                            ('last',-1),('local_only',1),('root_id',None),('generation','0')]:
            r.write(r.HOME/self.api.STATE,dict(state,**{field:wrong}))
            with self.subTest(field=field),self.assertRaises(ValueError):self.api.status(r)
        self.assertFalse(self.started)

    def test_storage_prune_retains_old_review_links_pending_and_current_turns(self):
        self.api.configure(r,'count',2)
        self.clock+=1
        waiting=self.link(11)
        old=self.link(12)
        # Existing on-disk reviews may have rolled off the recent-results list.
        review=r.HOME/'share'/(old['round']+'-fixture')
        review.mkdir()
        (review/'local.json').write_text('{}')
        with self.api.edit(r) as data:data['pending'].pop(r.fingerprint(old['session']))
        newer=self.link(13,sid=old['session'],interrupted=True)
        orphan=self.link(14,interrupted=True)
        for root in ('current','links'):
            for p in (r.HOME/root).iterdir():os.utime(p,(1,1))
        with patch.object(r,'git',return_value=''),patch.object(r,'open_rollout',side_effect=AssertionError):
            targets=set(r.extension('storage').stale(r))
        for link in (waiting,old,newer):
            self.assertNotIn(r.HOME/'links'/(link['round']+'.json'),targets)
            self.assertNotIn(r.HOME/'current'/r.fingerprint('codex|'+link['session']),targets)
        self.assertIn(r.HOME/'links'/(orphan['round']+'.json'),targets)

    def test_pending_older_than_enablement_does_not_clean_after_permission_damage(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        self.link(1,born=self.clock-2000)
        state=self.api.read(r)
        state['enabled']=-1
        r.write(r.HOME/self.api.STATE,state)
        self.clock+=601
        with self.assertRaises(ValueError):self.api.tick(r)
        self.assertFalse(self.started)

    def test_resumed_file_after_interruption_does_not_automatically_replay(self):
        orig=self.lost_worker()
        source=r.SESSIONS/orig['rollout']
        st=source.stat()
        with self.api.edit(r) as data:data['job']['source_stat']=[st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns]
        self.api.tick(r)
        with source.open('a') as f:f.write('\n')
        os.utime(source,(self.clock,self.clock))
        self.clock+=605
        self.api.tick(r)
        with patch.object(self.share,'prepare',side_effect=AssertionError) as prep:
            self.api.run(r,self.started[-1])
            prep.assert_not_called()
        self.assertEqual(self.api.read(r)['results'][0]['state'],'changed')

    def test_damaged_review_hash_does_not_qualify_as_completed_after_restart(self):
        item=self.lost_worker()
        folder=self.share.prepare(r,r.HOME/'share',r.SESSIONS/item['rollout'],item['round'])
        with self.api.edit(r) as state:state['job'].update(phase='validating',folder=folder.name)
        (folder/'trace.cleaned.jsonl').write_bytes(b'{"partial":')
        self.api.tick(r)
        self.assertEqual(self.api.read(r)['results'][0]['state'],'retry')
        with self.assertRaises(ValueError):self.share.display_copy(r,folder,False)

    def test_invalid_current_marker_does_not_bypass_closure_or_hide_other_chats(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        broken=self.link()
        self.link(2,sid=broken['session'])
        other=self.link(3)
        (r.HOME/'current'/r.fingerprint('codex|'+broken['session'])).write_bytes(b'{"x')
        rows=self.share.closed_sessions(r)
        self.assertIn(other['round'],[row['round'] for row in rows])
        self.assertNotIn(broken['session'],[row['session'] for row in rows])
        with self.assertRaises(ValueError):self.share.require_closed(r,broken)

    def test_duplicate_stop_keeps_original_quiet_period(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        first=self.link(1)
        self.clock+=501
        self.api.closed(r,first)
        self.clock+=100
        self.api.tick(r)
        self.assertEqual(len(self.started),1)
        self.api.run(r,self.started[0])
        self.assertEqual(self.api.read(r)['results'][0]['state'],'ready')

    def test_late_stop_from_old_turn_cannot_replace_pending_current_turn(self):
        self.api.configure(r,'count',1)
        self.clock+=1
        first=self.link(1)
        self.clock+=1
        second=self.link(2,sid=first['session'])
        self.api.closed(r,first)
        self.clock+=601
        self.api.tick(r)
        self.assertEqual(self.api.read(r)['job']['round'],second['round'])
        self.api.run(r,self.started[-1])
        self.assertEqual(self.api.read(r)['results'][0]['state'],'ready')

    def test_interrupt_on_first_item_keeps_batch_and_cleans_second_first(self):
        self.api.configure(r,'count',2)
        self.clock+=1
        first=self.link(1)
        self.clock+=1
        later=self.link(2)
        self.clock+=601
        self.api.tick(r)
        with self.api.edit(r) as data:
            self.assertEqual(data['job']['round'],first['round'])
            data['job']['phase']='cleaning'
        self.api.tick(r)
        self.assertEqual(self.api.status(r)['job']['round'],later['round'])
        self.api.run(r,self.started[-1])
        self.assertEqual(self.api.read(r)['results'][0]['state'],'ready')
        self.assertEqual(len(self.api.status(r)['pending']),1)
        self.clock+=122
        self.api.tick(r)
        self.api.run(r,self.started[-1])
        state=self.api.read(r)
        self.assertEqual([x['state'] for x in state['results']],['ready','ready','retry'])
        self.assertFalse(state['pending'])

    def test_crash_after_upload_claim_never_enqueues_another_copy(self):
        first=self.lost_worker()
        folder=self.share.prepare(r,r.HOME/'share',r.SESSIONS/first['rollout'],first['round'])
        with self.api.edit(r) as state:state['job'].update(phase='validating',folder=folder.name)
        (folder/'draft.attempt').touch()
        self.api.tick(r)
        self.clock+=90000
        self.api.tick(r)
        state=self.api.status(r)
        self.assertFalse(state['pending'])
        self.assertIsNone(state['job'])
        self.assertEqual(len(self.started),1)
        self.assertTrue((folder/'draft.attempt').exists())

    def test_cancel_reenable_during_old_session_cannot_dequeue_new_turn(self):
        old=self.lost_worker()
        self.api.configure(r,'off',1)
        self.clock+=3
        self.api.configure(r,'count',1)
        self.clock+=2
        new=self.link(9)
        self.api.tick(r)
        self.assertEqual([x['round'] for x in self.api.read(r)['pending'].values()],[new['round']])
        self.assertNotEqual(old['round'],new['round'])
