import test_recorder
from pathlib import Path
import subprocess,sys,time,unittest
import recorder as r

class Watch(unittest.TestCase):
    def test_windows_status_sharing_races_are_bounded(self):
        import errno,os,tempfile
        from unittest.mock import patch
        blocked=PermissionError(errno.EACCES,'busy')
        with tempfile.TemporaryDirectory() as tmp,patch.object(r.host,'WINDOWS',True),patch.object(r.host.time,'sleep') as pause:
            path=Path(tmp)/'last.json'
            r.write(path,dict(step=1))
            with patch.object(Path,'read_text',side_effect=[blocked,'{"step":1}']):
                self.assertEqual(r.read(path),dict(step=1))
            self.assertEqual(pause.call_count,1)
            replace=os.replace
            def race(src,dst):
                if attempt.call_count==1:raise blocked
                replace(src,dst)
            with patch.object(os,'replace',side_effect=race) as attempt:r.write(path,dict(step=2))
            self.assertEqual(attempt.call_count,2)
            with patch.object(os,'replace',side_effect=blocked) as attempt:
                with self.assertRaises(PermissionError):r.write(path,dict(step=3))
                self.assertLessEqual(attempt.call_count,5)
            self.assertEqual(list(path.parent.iterdir()),[path])
            self.assertEqual(r.read(path),dict(step=2))
            pause.reset_mock()
            with patch.object(os,'replace',side_effect=blocked):
                with self.assertRaises(PermissionError):r.write(path.with_name('settings.json'),{})
                with patch.object(r.host,'WINDOWS',False):
                    with self.assertRaises(PermissionError):r.write(path,{})
            pause.assert_not_called()

    def test_root_alert_survives_idle_ticks_until_verified(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        original=r.ROOT.with_name('moved')
        r.ROOT.rename(original)
        monitor=r.extension('monitor')
        now=[0]
        def wait(timeout):
            now[0]+=1
            return False
        def tick():
            if now[0] in (1,3,5):self.assertTrue((r.HOME/'watch.issue').exists())
            if now[0]==4:original.rename(r.ROOT)
            return now[0]<7
        clock=type('Clock',(),dict(monotonic=lambda:now[0],time=lambda:0))
        with patch.object(monitor,'time',clock),patch.object(r,'REPO',''),patch.object(
                r.extension('watch_backend'),'open_watcher',return_value=nullcontext((lambda items:True,wait,{}))):
            monitor.run(r,tick)
        self.assertFalse((r.HOME/'watch.issue').exists())
        self.assertEqual(r.head(),case.base)

    def test_privacy_block_waits_for_source_change_and_keeps_warning(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        monitor=r.extension('monitor')
        case.f.write_text('password'+' = "dummy-fixture"')
        now=[0]
        first=[]
        def wait(timeout):
            now[0]+=1
            # An unrelated project root notification must not reopen the rejected source.
            return now[0] in (17,29,38,63)
        def tick():
            if now[0] in (12,25,41,59):
                first.append((r.COUNTS['source_reads'],(r.HOME/'capture.issue').exists()))
            if now[0]==63:case.f.write_text('ok=1')
            return now[0]<85
        clock=type('Clock',(),dict(monotonic=lambda:now[0],time=lambda:0))
        with patch.object(monitor,'time',clock),patch.object(r,'REPO',''),patch.object(
                r.extension('watch_backend'),'open_watcher',return_value=nullcontext((lambda items:True,wait,{}))):
            monitor.run(r,tick)
        self.assertEqual(first,[(1,True)]*4)
        self.assertFalse((r.HOME/'capture.issue').exists())
        self.assertEqual(r.COUNTS['source_reads'],2)
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'ok=1')

    def test_restart_after_reverting_rejected_addition(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        added=case.f.with_name('local.gd')
        added.write_text('password'+' = "temporary fixture"')
        with self.assertRaises(r.SourceBlocked):
            r.snapshot('filesystem','local','change')
        added.unlink()
        self.assertTrue((r.HOME/'capture.issue').is_file())
        monitor=r.extension('monitor')
        now=[0]
        def wait(timeout):now[0]+=timeout
        clock=type('Clock',(),dict(monotonic=lambda:now[0],time=lambda:0))
        with patch.object(monitor,'time',clock),patch.object(r,'REPO',''),patch.object(
                r.extension('watch_backend'),'open_watcher',return_value=nullcontext((lambda items:True,wait,{}))):
            monitor.run(r,lambda:now[0]<12)
        self.assertFalse((r.HOME/'capture.issue').exists())
        # Counters restart with the worker. A verified no-op only needs metadata.
        self.assertEqual(r.COUNTS['source_reads'],0)
        self.assertEqual(r.head(),case.base)

    def test_slow_listing_waits_before_next_poll(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        monitor=r.extension('monitor')
        now=[0]
        started=[]
        def listing():
            started.append(now[0])
            now[0]+=9
            return r.read(r.HOME/'files.json')
        def wait(timeout):now[0]+=timeout
        clock=type('Clock',(),dict(monotonic=lambda:now[0],time=lambda:0))
        with patch.object(monitor,'time',clock),patch.object(r,'REPO',''),patch.object(
                r.extension('watch_backend'),'open_watcher',return_value=nullcontext((lambda items:False,wait,{}))),patch.object(
                r,'inventory',side_effect=listing),patch.object(r,'scan') as scan:
            monitor.run(r,lambda:now[0]<34)
        self.assertEqual(started,[0,12,27])
        scan.assert_not_called()

    def test_slow_start_and_failed_start_shutdown(self):
        from unittest.mock import patch,Mock
        import tempfile
        with tempfile.TemporaryDirectory() as tmp,patch.object(r,'HOME',Path(tmp)),patch.dict(r.CFG,manual=True):
            for healthy in (True,False):
                now=[0]
                proc=Mock(pid=321)
                proc.poll.return_value=None
                def beat(path,default):
                    if now[0]<1:raise ValueError('torn heartbeat')
                    if now[0]<2:return []
                    if now[0]<3:return dict(pid=321,time='yesterday')
                    return dict(pid=321,build='current',time=time.time() if healthy and now[0]>=72 else 0)
                def wait(timeout):
                    self.assertTrue((r.HOME/'stop.request').is_file())
                    return 0
                def sleep(seconds):now[0]+=seconds
                proc.wait.side_effect=wait
                clock=type('Clock',(),dict(monotonic=lambda:now[0],sleep=sleep,time=time.time))
                with patch('subprocess.Popen',return_value=proc),patch.object(r.host,'time',clock),patch.object(
                        r,'read',side_effect=beat),patch.object(r,'build_id',return_value='current'):
                    if healthy:
                        r.host.background(r,'start')
                        proc.wait.assert_not_called()
                    else:
                        with self.assertRaisesRegex(RuntimeError,'startup failed'):r.host.background(r,'start')
                        proc.wait.assert_called_once()
                proc.terminate.assert_not_called()
                self.assertFalse((r.HOME/'stop.request').exists())

    def test_explicit_start_during_drain_does_not_claim_a_live_worker(self):
        from unittest.mock import patch
        import tempfile
        with tempfile.TemporaryDirectory() as tmp,patch.object(r,'HOME',Path(tmp).resolve()),patch.dict(r.CFG,manual=True):
            stop=r.HOME/'stop.request'
            stop.touch()
            with r.host.locked(r.HOME/'watch.lock'),patch('subprocess.Popen') as launch,patch.object(
                    r.host.time,'monotonic',side_effect=range(0,10000,1000)):
                with self.assertRaises(TimeoutError):r.host.background(r,'start')
                launch.assert_not_called()
            self.assertTrue(stop.is_file())

    def test_requested_shutdown_waits_for_active_project_writes(self):
        from unittest.mock import Mock,patch
        import tempfile
        with tempfile.TemporaryDirectory() as tmp,patch.object(r,'HOME',Path(tmp).resolve()):
            (r.HOME/'stop.request').touch()
            workers=r.extension('projects').Workers(r)
            worker=Mock()
            def slow_scan(timeout=None):
                if timeout is not None and timeout<35:raise subprocess.TimeoutExpired('scan',timeout)
                return 0
            worker.wait.side_effect=slow_scan
            workers.children['second']=worker
            workers.close()
            worker.terminate.assert_not_called()
            worker.wait.assert_called_once()

    def test_missing_ready_signal_reaps_only_the_launched_process(self):
        from unittest.mock import patch,Mock
        import tempfile
        proc=Mock(pid=456)
        proc.poll.return_value=None
        proc.wait.side_effect=[subprocess.TimeoutExpired('watch',15),0]
        with tempfile.TemporaryDirectory() as tmp,patch.object(r,'HOME',Path(tmp)),patch.dict(
                r.CFG,manual=True),patch('subprocess.Popen',return_value=proc),patch.object(
                r,'read',side_effect=OSError('invalid heartbeat')):
            with self.assertRaisesRegex(OSError,'invalid heartbeat'):r.host.background(r,'start')
            proc.kill.assert_called_once_with()
            self.assertEqual(proc.wait.call_count,2)
            self.assertFalse((r.HOME/'stop.request').exists())

    def test_windows_lock_only_treats_contention_as_busy(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp,patch.object(r.host,'WINDOWS',True):
            path=Path(tmp)
            with patch.object(r.host,'windows_lock',return_value=False):
                self.assertTrue(r.host.running(path))
            with patch.object(r.host,'windows_lock',side_effect=PermissionError(13,'denied')):
                with self.assertRaises(PermissionError):r.host.running(path)
            with patch.object(r.host,'windows_lock',side_effect=OSError(0,'invalid')):
                with self.assertRaises(OSError):r.host.running(path)

    def test_startup_and_page_use_one_build_identity(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        steps=iter([True,False])
        last=dict(r.read(r.HOME/'last.json'),time=0)
        with patch.object(r,'REPO',''),patch.object(r,'reconcile',return_value=last),patch.object(
                r,'build_id',wraps=r.build_id) as build,patch.object(r.extension('watch_backend'),'open_watcher',
                return_value=nullcontext((lambda files:False,lambda timeout:None,{}))):
            r.extension('monitor').run(r,lambda:next(steps))
            self.assertTrue((r.HOME/'latest.html').is_file())
            self.assertEqual(build.call_count,1)

    def test_report_scan_allows_capture_and_drops_obsolete_pages(self):
        from unittest.mock import patch
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        report=r.extension('report')
        page=r.HOME/'latest.html'
        page.write_text('previous verified page')
        scan=r.scan
        for change in ('source','association'):
            scanned=[]
            def interleave(directory):
                if (directory/'index.html').is_file():
                    scanned.append(1)
                    # Probe the real lock at the scan boundary, without timing assumptions.
                    with r.host.locked(r.HOME/'capture.lock',timeout=0):
                        self.assertEqual(r.reconcile()['head'],r.head())
                    if change=='source':
                        case.f.write_text('changed while checking the report')
                        self.assertTrue(r.snapshot('filesystem','local','change'))
                    else:
                        # No cached hints yet, but forgetting a binding invalidates an in-flight page.
                        r.write(r.HOME/'association.json',dict(checked=0))
                        r.extension('associations').forget(r)
                scan(directory)
            with patch.object(r,'scan',side_effect=interleave):
                self.assertIsNone(report.build(r,None,r.HOME,True))
            self.assertEqual(scanned,[1])
            self.assertEqual(page.read_text(),'previous verified page')
        self.assertEqual(report.build(r,None,r.HOME,True),r.head())
        self.assertIn('maker.gd',page.read_text())

    def test_rejected_report_never_replaces_last_verified_page(self):
        from unittest.mock import patch
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        page=r.HOME/'latest.html'
        page.write_text('previous verified page')
        with patch.object(r,'scan',side_effect=r.SourceBlocked('fixture')) as check:
            with self.assertRaises(r.SourceBlocked):
                r.extension('report').build(r,None,r.HOME,True)
        self.assertEqual(check.call_count,1)
        self.assertEqual(page.read_text(),'previous verified page')

    def test_stop_waits_for_report(self):
        import threading
        from unittest.mock import patch
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        started=threading.Event()
        finished=threading.Event()
        def render(*args,**kwargs):
            started.set()
            time.sleep(.25)
            finished.set()
        def tick():
            if not getattr(tick,'first',False):
                tick.first=True
                return True
            self.assertTrue(started.wait(3))
            return False
        from contextlib import nullcontext
        last=dict(r.read(r.HOME/'last.json'),time=0)
        with patch.object(r,'REPO',''),patch.object(r,'reconcile',return_value=last),patch.object(
            r.extension('report'),'build',side_effect=render),patch.object(r.extension('watch_backend'),'open_watcher',
                return_value=nullcontext((lambda files:False,lambda timeout:None,{}))):
            r.extension('monitor').run(r,tick)
            self.assertTrue(finished.is_set())
    def test_changes_from_disk(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        r.execute(['/usr/bin/git','init','--bare','-b','main',str(case.remote)])
        code='''import recorder as r,sys
r.ROOT=r.Path(sys.argv[1]); r.HOME=r.Path(sys.argv[2])
r.URL=sys.argv[3]
assert r.URL.startswith('file:///')
r.private=lambda:None
r.watch()'''
        child=subprocess.Popen([sys.executable,'-B','-c',code,str(r.ROOT),str(r.HOME),r.URL])
        try:
            def wait_for(check):
                end=time.monotonic()+22
                while time.monotonic()<end:
                    self.assertIsNone(child.poll())
                    if check():return
                    time.sleep(.2)
                self.fail(str([r.read(r.HOME/f) for f in ['heartbeat.json','capture.issue','push.issue']]))
            wait_for(lambda:r.read(r.HOME/'heartbeat.json',{}).get('monitored',0)>=4)
            for i in range(30):
                (r.ROOT/f'file{i}.js').write_text('from disk')
                time.sleep(.10)
            case.f.write_text('from disk')
            wait_for(lambda:r.head()!=case.base)
            wait_for(lambda:r.synced()==r.head())
            self.assertEqual(r.git('rev-list','--count',case.base+'..main'),'1')
            self.assertEqual(r.git('show','main:pair-lab/maker.gd',repo=case.remote),'from disk')
            self.assertIn('[filesystem local]',r.git('log','-1','--format=%s','main'))
        finally:
            child.terminate();child.wait(timeout=5)
if __name__=='__main__':unittest.main()
