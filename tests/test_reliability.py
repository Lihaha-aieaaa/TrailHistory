import os,unittest,time,sys,subprocess,threading
from pathlib import Path
from unittest.mock import patch
import test_recorder,recorder as r,report

class Reliability(unittest.TestCase):
    def setUp(self):
        c=test_recorder.Pilot()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.c=c

    def test_limits_and_batch(self):
        for i in range(71):(r.ROOT/f'x{i}.js').write_text('x')
        r.snapshot('filesystem','local','change')
        base=r.head()
        r.execute(['/usr/bin/git','init','--bare','-b','main',str(self.c.remote)])
        with patch.object(r,'private'):r.sync()
        code="""import recorder as r,sys,resource
r.ROOT=r.Path(sys.argv[1]);r.HOME=r.Path(sys.argv[2]);r.URL=sys.argv[3]
assert r.URL.startswith('file:///')
r.private=lambda:None
resource.setrlimit(resource.RLIMIT_NOFILE,(40,40))
r.watch()"""
        child=subprocess.Popen([sys.executable,'-B','-c',code,str(r.ROOT),str(r.HOME),r.URL])
        try:
            def wait(check,timeout):
                end=time.monotonic()+timeout
                while time.monotonic()<end:
                    self.assertIsNone(child.poll())
                    if check():return
                    time.sleep(.25)
                self.fail('timeout')
            wait(lambda:r.read(r.HOME/'heartbeat.json',{}).get('mode')=='poll',7)
            for i in range(71):
                (r.ROOT/f'x{i}.js').write_text('y')
                time.sleep(.038)
            wait(lambda:r.synced()!=base,32)
            self.assertEqual(r.git('rev-list','--count',base+'..main'),'1')
            self.assertEqual(r.git('show','main:x70.js',repo=self.c.remote),'y')
            self.assertEqual(r.synced(),r.head())
            self.assertEqual(r.read(r.HOME/'heartbeat.json')['pushes'],1)
        finally:
            child.terminate();child.wait(timeout=5)

    def test_repair(self):
        orig=r.write
        for failure in ('files.json','last.json'):
            def failing(path,data):
                if path.name==failure:raise OSError('injected crash')
                orig(path,data)
            self.c.f.write_text(failure)
            with patch.object(r,'write',side_effect=failing),self.assertRaises(OSError):
                r.snapshot('filesystem','local','change')
            after=r.head()
            r.snapshot('filesystem','local','change')
            self.assertEqual(r.head(),after)
            self.assertEqual(r.read(r.HOME/'last.json')['head'],after)
            self.assertEqual(r.inventory(),r.read(r.HOME/'files.json'))
        (r.HOME/'last.json').unlink()
        self.assertEqual(r.reconcile()['head'],r.head())

    def test_race_and_test(self):
        barrier=threading.Barrier(2)
        def edit(agent,path):
            path.write_text(agent)
            barrier.wait(4)
            r.record(agent,dict(cwd=str(r.ROOT),session_id=agent,turn_id=1,tool_name='edit'))
        threads=[threading.Thread(target=edit,args=args) for args in [('codex',self.c.f),('deepseek',r.ROOT/'model.js')]]
        for t in threads:t.start()
        for t in threads:t.join()
        self.c.f.write_text('after')
        r.record('codex',dict(cwd=str(r.ROOT),session_id='codex',turn_id=1,tool_name='Bash',tool_input={'command':'node --test'},tool_response={'exit_code':7}))
        obj=r.read(report.build(r,None,r.HOME/'reports')/'timeline.json')
        first,second=obj['steps']
        self.assertEqual(len(first['files']),2)
        self.assertEqual(first['attribution'],'unknown')
        self.assertEqual(first['trigger'],first['source'])
        self.assertIn('exit=7',second['result'])
        self.assertIn('exit=7',r.collaboration())
        self.assertIn('作者未确认',r.collaboration())

    def test_noop(self):
        with patch.object(r,'git',wraps=r.git) as git,patch.object(r,'inventory',wraps=r.inventory) as inv:
            r.record('codex',dict(cwd=str(r.ROOT),tool_name='Read'))
            inv.assert_not_called()
            r.snapshot('filesystem','local','change')
            git.assert_not_called()

    def test_independent_export(self):
        import replay
        self.c.f.write_text('one\n')
        self.c.f.chmod(0o755)
        r.snapshot('filesystem','local','change')
        self.c.f.write_text('two  \n')
        r.snapshot('filesystem','local','change')
        out=report.build(r,None,r.HOME/'reports',standalone=True)
        self.assertEqual(r.read(out/'timeline.json')['trailhistory_version'],r.VERSION)
        self.assertIn('TrailHistory v'+r.VERSION,(out/'index.html').read_text())
        (r.HOME/'history.git').rename(r.HOME/'disconnected')
        target=r.HOME/'restored'
        self.assertEqual(replay.verify(out,target),2)
        self.assertEqual((target/'pair-lab/maker.gd').read_text(),'two  \n')
        self.assertTrue(os.access(target/'pair-lab/maker.gd',os.X_OK))
        self.assertFalse((target/'.env').exists())
        (out/'base.patch').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'checksum'):replay.verify(out)

    def test_missing_steps(self):
        for n,task in enumerate(['a','b','a']):
            self.c.f.write_text(str(n))
            ident=r.fingerprint(task)
            (r.HOME/'links').mkdir(exist_ok=True)
            r.write(r.HOME/'links'/(ident+'.json'),{'group':task})
            r.snapshot('codex',ident,'edit')
        with self.assertRaisesRegex(ValueError,'contiguous'):
            report.build(r,'a',r.HOME/'reports',standalone=True)

    def test_fold_without_squash(self):
        for value in ('a','b','c'):
            self.c.f.write_text(value)
            r.record('codex',dict(cwd=str(r.ROOT),session_id='same',turn_id=1,tool_name='edit'))
        out=report.build(r,None,r.HOME/'reports')
        page=(out/'index.html').read_text()
        self.assertEqual(page.count('<details>'),1)
        self.assertIn('3 步连续改动',page)
        self.assertEqual(len(list(out.glob('*.patch'))),3)
        self.assertEqual(len(r.read(out/'timeline.json')['steps']),3)
