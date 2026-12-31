"""A full local archive must still be exportable, without enlarging any store."""
import contextlib,io,json,time,unittest
from unittest.mock import patch
import recorder as r,test_recorder

class Quota(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.f.write_text('archived')
        self.head=r.snapshot('filesystem','local','change')
        case.f.write_text('not captured')
        self.file=case.f
        self.out=r.HOME.parent/'exports'
        self.storage=r.extension('storage')
        self.report=r.extension('report')
        local=patch.multiple(r,BASE=r.HOME,REPO='',build_id=lambda:'fixture')
        local.start()
        self.addCleanup(local.stop)
        # A live primary store includes a policy, which workers recheck before capture.
        r.write(r.BASE/'settings.json',r.CFG)
        self.issue=r.HOME/'storage.issue'
        self.cache=r.HOME/'usage.json'
        r.write(self.cache,dict(time=time.time(),used=256*1048576))
        with self.assertRaisesRegex(RuntimeError,'threshold'):r.snapshot('filesystem','local','change')
        self.assertTrue(self.issue.exists())
        self.assertEqual(r.head(),self.head)

    def test_only_external_output_can_grow_and_only_from_archived_source(self):
        marker=self.issue.read_bytes()
        usage=self.cache.read_bytes()
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'write',side_effect=AssertionError),\
             patch.object(self.storage,'usage',side_effect=AssertionError),patch.object(r,'scan',wraps=r.scan) as scan:
            page=self.report.build(r,None,self.out)
            package=self.report.build(r,None,self.out,standalone=True)
            self.assertEqual(scan.call_count,2)
        self.assertFalse(r.read(page/'timeline.json')['source_replay'])
        restored=self.out/'restored'
        self.assertTrue(r.extension('replay').receipt(package,restored)['source_verified'])
        self.assertEqual((restored/'pair-lab/maker.gd').read_text(),'archived')
        self.assertEqual(self.file.read_text(),'not captured')
        self.assertEqual(self.issue.read_bytes(),marker)
        self.assertEqual(self.cache.read_bytes(),usage)
        self.assertEqual(r.head(),self.head)
        self.assertFalse((r.HOME/'reports').exists())

    def test_external_scan_failure_never_publishes_a_package(self):
        with patch.object(r,'scan',side_effect=RuntimeError('scan refused')),self.assertRaisesRegex(RuntimeError,'scan refused'):
            self.report.build(r,None,self.out,standalone=True)
        self.assertEqual(list(self.out.iterdir()),[])
        self.assertTrue(self.issue.exists())

    def test_managed_auto_and_aliased_paths_stay_blocked(self):
        other=r.HOME.parent/'registered'
        r.write(r.HOME/'projects.json',dict(other=dict(root=str(other))))
        link=r.HOME.parent/'alias'
        link.symlink_to(r.HOME,target_is_directory=True)
        with patch.object(r,'scan',side_effect=AssertionError),patch.object(self.report,'history',side_effect=AssertionError):
            for path,auto in [(r.HOME/'reports',False),(self.out,True)]:
                with self.assertRaises(self.storage.QuotaReached):self.report.build(r,None,path,auto=auto)
            for path in (r.ROOT,other,link,r.HOME/'projects/other',r.HOME/'rollback'):
                with self.subTest(path=path),self.assertRaises(ValueError):self.report.build(r,None,path/'export')
                self.assertFalse((path/'export').exists())
        self.assertFalse((r.HOME/'latest.html').exists())
        self.assertFalse((r.HOME/'reports').exists())

    def test_cached_quota_checks_do_not_repeat_writes_and_recover_after_expiry(self):
        with patch.object(self.storage,'usage',side_effect=AssertionError),patch.object(r,'write',side_effect=AssertionError):
            for _ in range(2):
                with self.assertRaises(self.storage.QuotaReached):self.storage.guard(r)
        r.write(self.cache,dict(time=time.time()-61,used=256*1048576))
        with patch.object(self.storage,'usage',wraps=self.storage.usage) as measure:
            self.storage.guard(r)
            self.storage.guard(r)
            measure.assert_called_once_with(r.HOME)
        self.assertFalse(self.storage.blocked(r))
        self.assertTrue(r.snapshot('filesystem','local','change'))

    def test_expired_usage_is_measured_once_across_concurrent_clients(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        r.write(self.cache,dict(time=time.time()-61,used=256*1048576))
        barrier=threading.Barrier(8,timeout=15)
        local=threading.local()
        read=r.cached
        def simultaneous(path,default=None):
            value=read(path,default)
            if path==self.cache and not getattr(local,'checked',False):
                local.checked=True
                barrier.wait()
            return value
        def check(_):
            with self.assertRaises(self.storage.QuotaReached):self.storage.guard(r)
        with patch.object(r,'cached',side_effect=simultaneous),patch.object(
                self.storage,'usage',return_value={'reports':260*1048576}) as measure:
            with ThreadPoolExecutor(max_workers=barrier.parties) as pool:
                list(pool.map(check,range(barrier.parties)))
            measure.assert_called_once_with(r.HOME)
        self.assertTrue(self.issue.exists())
        self.assertEqual(r.read(self.cache)['used'],260*1048576)

    def test_json_recheck_measures_once_without_inspecting_history_or_reviews(self):
        def check(*args):
            out=io.StringIO()
            with contextlib.redirect_stdout(out),patch.object(self.storage,'stale',side_effect=AssertionError),\
                 patch.object(self.storage,'usage',wraps=self.storage.usage) as measure:
                self.storage.main(r,['--json',*args])
            measure.assert_called_once_with(r.HOME)
            return json.loads(out.getvalue())
        with patch.object(r,'git',side_effect=AssertionError),patch.dict(r.CFG,limit_mib=0):
            info=check()
            self.assertEqual(info,dict(usedBytes=r.read(self.cache)['used'],limitMiB=0,storageBlocked=True))
        recovered=check('--compact')
        self.assertEqual(recovered,dict(usedBytes=r.read(self.cache)['used'],limitMiB=256,storageBlocked=False))
        self.assertFalse(self.issue.exists())
        self.assertEqual(r.head(),self.head)
        self.assertTrue(r.snapshot('filesystem','local','change'))

    def test_unlimited_remote_drops_obsolete_quota_warning_without_usage_scan(self):
        with patch.object(r,'REPO','example/fixture'),patch.object(self.storage,'usage',side_effect=AssertionError):
            self.storage.guard(r)
        self.assertFalse(self.issue.exists())

    def test_idle_quota_wait_ignores_event_storm_and_resumes_without_new_edits(self):
        monitor=r.extension('monitor')
        count=[0]
        def wait(timeout):
            count[0]+=1
            return count[0]<24
        def tick():
            if count[0]==25:
                self.assertEqual(r.COUNTS['inventories'],0)
                self.assertEqual(self.head,r.head())
                self.assertTrue((r.HOME/'heartbeat.json').exists())
                self.assertTrue(self.issue.exists())
                self.assertFalse((r.HOME/'watch.issue').exists())
                self.storage.guard(r,refresh=True)
            return count[0]<43
        (r.HOME/'sources.enabled').touch()
        from unittest.mock import Mock
        source=Mock()
        source.poll.return_value=False
        source.capture.side_effect=lambda **kw:r.snapshot('filesystem','local','change',**kw)
        clock=type('Clock',(),dict(monotonic=lambda:count[0],time=lambda:0))
        with patch.object(monitor,'time',clock),patch.object(self.storage,'usage',wraps=self.storage.usage) as usage,\
            patch.object(r.extension('sources'),'Reader',side_effect=lambda r:source if count[0]>24 else self.fail('early reader')) as reader,\
            patch.object(r.extension('watch_backend'),'open_watcher',return_value=contextlib.nullcontext((lambda items:True,wait,{}))):
            monitor.run(r,tick)
        self.assertEqual(usage.call_count,1)
        self.assertNotEqual(self.head,r.head())
        self.assertEqual(r.COUNTS['snapshots'],1)
        self.assertFalse(self.issue.exists())
        self.assertGreater(reader.call_count,0)

    def test_heartbeat_during_maintenance_does_not_capture_or_queue(self):
        monitor=r.extension('monitor')
        (r.HOME/'maintenance').touch()
        (r.HOME/'redactions.json').touch()
        times=iter((True,True,False))
        with patch.object(r.extension('redactions'),'tick') as queue,patch.object(r,'inventory') as inventory,\
             patch.object(r.extension('watch_backend'),'open_watcher',return_value=contextlib.nullcontext((lambda items:True,lambda t:False,{}))):
            monitor.run(r,lambda:next(times))
        self.assertTrue((r.HOME/'heartbeat.json').exists())
        inventory.assert_not_called()
        queue.assert_not_called()

    def test_a_full_store_never_reports_a_broken_hook_or_processes_a_prompt(self):
        event=dict(cwd=str(r.ROOT),session_id='s',turn_id=1,hook_event_name='UserPromptSubmit',prompt='Improve test coverage')
        with patch.object(r.extension('prompt_policy'),'prepare') as prepare:
            r.record('codex',event)
            prepare.assert_not_called()
        self.assertFalse((r.HOME/'hook.issue').exists())
        self.assertTrue(self.issue.exists())

    def test_damaged_cursor_under_quota_cannot_kill_watch_or_submit_unconfirmed_sync(self):
        monitor=r.extension('monitor')
        counter=iter(range(7))
        r.write(r.HOME/'last.json',dict(head=self.head,time='unreadable'))
        with patch.object(r,'REPO','example/fixture'),patch.dict(r.CFG,limit_mib=256),\
             patch.object(r,'inventory') as inventory,patch.object(r,'sync') as sync,\
             patch.object(r,'reconcile',wraps=r.reconcile) as reconcile,\
             patch.object(r.extension('watch_backend'),'open_watcher',return_value=contextlib.nullcontext((lambda items:True,lambda t:True,{}))):
            monitor.run(r,lambda:next(counter)<6)
        self.assertEqual(reconcile.call_count,1)
        self.assertEqual(r.read(r.HOME/'last.json')['head'],self.head)
        self.assertTrue(r.read(r.HOME/'last.json')['recovered'])
        self.assertTrue(self.issue.exists())
        self.assertTrue((r.HOME/'heartbeat.json').is_file())
        sync.assert_not_called()
        inventory.assert_not_called()
