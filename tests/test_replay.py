"""A report can be replayed offline without a working tree or the original repository."""
import hashlib,json,os,sys,subprocess,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,replay,report,test_recorder

class Replay(unittest.TestCase):
    def setUp(self):
        c=test_recorder.Pilot()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.lock=r.ROOT/'pair-lab/requirements.txt'
        self.lock.write_bytes(b'package==1.0\r\n')
        c.f.write_bytes(b'original\r\n')
        first=r.snapshot('codex','local','edit')
        name='task'
        turn=r.fingerprint(name)
        (r.HOME/'links').mkdir()
        r.write(r.HOME/'links'/(turn+'.json'),dict(agent='codex',round=turn,session='check-contract',group=name))
        self.lock.write_bytes(b'package==2.0\n')
        c.f.write_bytes(b'new  \n')
        r.snapshot('codex',turn,'edit')
        for _ in range(3):r.snapshot('codex',turn,'test','pytest exit=0',metadata_only=True)
        self.out=report.build(r,name,r.HOME/'reports',standalone=True)
        self.info=r.read(self.out/'timeline.json')
        self.assertEqual(self.info['base'],first)
        self.original=c
    def rehash(self,filename):
        path=self.out/'SHA256.json'
        data=r.read(path)
        data[filename]=replay.digest(self.out/filename)
        r.write(path,data)
    def test_file_inventory_and_independent_cli(self):
        env=r.read(self.out/'environment.json')
        self.assertEqual(env['format'],'trailhistory.environment/1')
        self.assertEqual(env['source']['baseline']['tree'],self.info['base_tree'])
        self.assertEqual(env['source']['final']['tree'],self.info['steps'][-1]['tree'])
        self.assertFalse(env['runtime_verified'])
        for rev,expected in (('baseline',b'package==1.0\r\n'),('final',b'package==2.0\n')):
            entry=env['source'][rev]['files']['pair-lab/requirements.txt']
            self.assertEqual(entry['sha256'],hashlib.sha256(expected).hexdigest())
            self.assertEqual(entry['role'],'dependency')
            self.assertIn('pair-lab/requirements.txt',env[rev+'_locks'])
        self.assertNotIn(str(r.ROOT),json.dumps(env))
        self.assertNotIn('note.md',json.dumps(env))
        (r.HOME/'history.git').rename(r.HOME/'offline')
        r.ROOT.rename(r.ROOT.with_name('unavailable'))
        for step,payload in ((0,b'original\r\n'),(1,b'new  \n'),(4,b'new  \n')):
            target=r.HOME/('materialized-'+str(step))
            proc=subprocess.run([sys.executable,'-IB',self.out/'replay.py','--json','--out',target,'--step',str(step)],
                                cwd=r.HOME,capture_output=True,timeout=30,check=True)
            receipt=json.loads(proc.stdout)
            self.assertEqual(receipt['format'],'trailhistory.replay/1')
            self.assertEqual(receipt['steps'],4)
            self.assertEqual(receipt['selected_step'],step)
            self.assertTrue(receipt['source_verified'])
            self.assertFalse(receipt['environment_verified'] or receipt['project_tests_run'])
            self.assertEqual(receipt['files'],4)
            self.assertEqual((target/'pair-lab/maker.gd').read_bytes(),payload)
            self.assertFalse((target/'.git').exists())
        with patch.object(subprocess,'check_output',wraps=subprocess.check_output) as calls:
            self.assertEqual(replay.verify(self.out),4)
            self.assertLessEqual(sum('write-tree' in c.args[0] for c in calls.call_args_list),2)
    def test_regenerated_manifest_does_not_hide_false_file_hashes(self):
        env=r.read(self.out/'environment.json')
        env['source']['final']['files']['pair-lab/requirements.txt']['sha256']='0'*64
        r.write(self.out/'environment.json',env)
        self.rehash('environment.json')
        with self.assertRaisesRegex(ValueError,'inventory'):replay.verify(self.out)
        with self.assertRaisesRegex(ValueError,'inventory'):
            report.build(r,'task',r.HOME/'reports',standalone=True)
    def test_cached_reports_cannot_gather_unreviewed_material(self):
        out=r.HOME/'reports'
        for full in (False,True):
            dest=report.build(r,'task',out,standalone=full)
            with patch.object(r,'scan',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
                self.assertEqual(report.build(r,'task',out,standalone=full),dest)
                extra=dest/'unrelated.txt'
                extra.write_bytes(b'not exported')
                with self.assertRaises(ValueError):report.build(r,'task',out,standalone=full)
                self.assertEqual(extra.read_bytes(),b'not exported')
                extra.unlink()
                (dest/'index.html').write_bytes(b'changed')
                with self.assertRaises(ValueError):report.build(r,'task',out,standalone=full)
    def test_export_outside_registered_projects_and_unlinked(self):
        second=r.HOME.parent/'other'
        second.mkdir()
        r.write(r.HOME/'projects.json',dict(second=dict(root=str(second))))
        new=r.HOME/'new'
        link=r.HOME/'alias'
        link.symlink_to(new,target_is_directory=True)
        with patch.object(r,'BASE',r.HOME),patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'scan',side_effect=AssertionError):
            for parent in (r.ROOT,second,link):
                with self.assertRaises(ValueError):report.build(r,None,parent/'nested')
                self.assertFalse((parent/'nested').exists())
            self.assertFalse(new.exists())
    def test_refuses_output_link_and_manifest_links(self):
        other=r.HOME/'elsewhere'
        link=r.HOME/'chosen'
        link.symlink_to(other,target_is_directory=True)
        with self.assertRaises(ValueError):replay.verify(self.out,link)
        self.assertFalse(other.exists())
        os.link(self.out/'timeline.json',r.HOME/'copy.json')
        with self.assertRaisesRegex(ValueError,'unsafe'):replay.verify(self.out)
    def test_rejects_ambiguous_or_nonportable_names(self):
        for name in ['a/../b','.Git/config','D:/src','dir\\..\\evil','a/NUL.py','a/CON','folder./test.py',
                     'Nul .js','a/file:cmd','a/COM1.py','short/GIT~1/hooks/x','f/../.git']:
            with self.subTest(name=name),self.assertRaises(ValueError):replay.portable(name,{})
        for pair in [('Map.py','map.py'),('A/one.py','a/two.py'),('a','a/b'),('a/b','a'),('é.py','e\u0301.py')]:
            names={}
            replay.portable(pair[0],names)
            with self.assertRaises(ValueError):replay.portable(pair[1],names)
        replay.portable('src/地图 [1].py',{})
    def test_no_unverified_restoration_or_path_selection(self):
        dest=r.HOME/'restore'
        for key,value in (('format',99),('complete_range',False),('base_tree','--help'),('environment_verified',True)):
            with self.subTest(key=key):
                r.write(self.out/'timeline.json',dict(self.info,**{key:value}))
                self.rehash('timeline.json')
                with self.assertRaises(ValueError):replay.verify(self.out,dest,step=0)
                self.assertFalse(dest.exists())
        self.info['steps'][-1]['tree']='f'*40
        r.write(self.out/'timeline.json',self.info)
        self.rehash('timeline.json')
        with self.assertRaisesRegex(ValueError,'tree'):replay.verify(self.out,dest,step=0)
        self.assertFalse(dest.exists())
    def test_supports_legacy_source_only_packages(self):
        r.write(self.out/'timeline.json',dict(self.info,format=1))
        r.write(self.out/'environment.json',dict(notice='old export'))
        self.rehash('timeline.json')
        self.rehash('environment.json')
        self.assertEqual(replay.verify(self.out),4)
