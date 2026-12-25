import test_recorder
from pathlib import Path
import subprocess,sys,time,unittest
import recorder as r

class Watch(unittest.TestCase):
    def test_stop_waits_for_report(self):
        import threading
        from unittest.mock import patch
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        started=threading.Event()
        finished=threading.Event()
        def render(*args):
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
