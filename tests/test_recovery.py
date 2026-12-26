"""Leave the reset in precisely the same state as a process killed after a rename."""
import os,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
import cleanup,recorder as r,test_recorder
from test_segments import interactive,old_reset

CRASH="""
import os,sys
from pathlib import Path
import cleanup,recorder as r
home,op,key,point=sys.argv[1:]
r.HOME=Path(home)
r.REPO=''
rename=Path.rename
def crash(path,dest):
    result=rename(path,dest)
    if str(path.relative_to(r.HOME)).replace(os.sep,'/')==point:os._exit(77)
    return result
Path.rename=crash
write=r.write
def commit(path,data):
    write(path,data)
    if path.name=='reset.json' and data['phase']==point:os._exit(77)
r.write=commit
from test_segments import interactive
interactive(r,op,key)
"""

class Recovery(unittest.TestCase):
    def setUp(self):
        c=test_recorder.Pilot()
        c.setUp()
        self.addCleanup(c.doCleanups)
        (r.HOME/'links').mkdir()
        r.write(r.HOME/'links/aaaaaaaaaa.json',dict(test='sentinel'))
        c.f.write_text('version two')
        self.key=r.snapshot('filesystem','local','change')
        local=patch.object(r,'REPO','')
        local.start()
        self.addCleanup(local.stop)
        self.file=c.f

    def crash(self,op,point):
        proc=subprocess.run([sys.executable,'-B','-c',CRASH,r.HOME,op,self.key,point],timeout=30)
        self.assertEqual(proc.returncode,77)
        with r.lock('capture.lock'):last=r.reconcile()
        self.assertEqual(last['head'],r.head())
        self.assertFalse((r.HOME/'reset-stage').exists())
        self.assertFalse((r.HOME/'reset.json').exists())
        self.assertEqual(self.file.read_text(),'version two')
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'version two')
        r.git('fsck','--strict')
        return cleanup.run(r)

    def test_clear_crash(self):
        for point in ('preparing','history.git','links','reset-stage/history.git','reset-stage/last.json','committed'):
            with self.subTest(point=point):
                state=self.crash('clear',point)
                if point=='committed':
                    self.assertIsNone(state['backup'])
                    self.assertEqual(state['steps'],0)
                    self.assertFalse((r.HOME/'links').exists())
                    continue
                self.assertEqual(state['head'],self.key)
                self.assertFalse(state['backup'])
                self.assertEqual(r.read(r.HOME/'links/aaaaaaaaaa.json')['test'],'sentinel')

    def test_undo_crash(self):
        baseline=old_reset(r)['head']
        for point in ('history.git','undo-clear/history.git','undo-clear/links','committed'):
            with self.subTest(point=point):
                state=self.crash('undo',point)
                if point!='committed':
                    self.assertEqual(state['head'],baseline)
                    self.assertEqual(state['backup'],self.key)
                    self.assertTrue(state['can_undo'])
                else:self.assertEqual(state['head'],self.key)

    def test_purge_crash(self):
        old_reset(r)
        self.assertEqual(self.crash('purge','undo-clear')['backup'],self.key)
        self.assertIsNone(self.crash('purge','committed')['backup'])

    def test_unknown_journal_stops_writes(self):
        r.write(r.HOME/'reset.json',dict(op='anything',phase='committed'))
        self.file.write_text('later')
        with self.assertRaises(ValueError):r.snapshot('filesystem','local','change')
        self.assertEqual(r.head(),self.key)

    def test_preview_and_removal_skip_unrelated_storage(self):
        unwanted=('rollback','projects','share','reports','unrelated')
        for name in unwanted:
            folder=r.HOME/name
            folder.mkdir()
            (folder/'leave').write_bytes(b'preserved')
        scan=os.scandir
        def scoped(path):
            if not isinstance(path,int):
                self.assertFalse(any(Path(path).is_relative_to(r.HOME/name) for name in unwanted))
            return scan(path)
        with patch.object(os,'scandir',side_effect=scoped):interactive(r,'clear',self.key)
        for name in unwanted:self.assertEqual((r.HOME/name/'leave').read_bytes(),b'preserved')

    def test_usage_only_before_and_after(self):
        storage=r.extension('storage')
        with patch.object(storage,'usage',wraps=storage.usage) as usage:
            interactive(r,'clear',self.key)
            self.assertEqual(usage.call_count,2)

    def test_reader_cursor_after_undo(self):
        (r.HOME/'sources.enabled').touch()
        reader=r.extension('sources').Reader(r,r.HOME/'fixtures')
        before=r.read(reader.path)
        before['kimi-cli']['since']=2
        r.write(reader.path,before)
        reader=r.extension('sources').Reader(r,r.HOME/'fixtures')
        old_reset(r)
        reader.poll()
        self.assertGreater(r.read(reader.path)['kimi-cli']['since'],2)
        interactive(r,'undo',self.key)
        reader.poll()
        self.assertEqual(reader.state['kimi-cli']['since'],2)
        self.assertEqual(r.read(reader.path),before)

    def test_windows_readonly_cleanup_and_hardlink_refusal(self):
        target=r.HOME/'temporary'
        target.mkdir()
        sample=target/'object'
        sample.write_text('fixture')
        sample.chmod(0o444)
        unlink=os.unlink
        def blocked(path,*args,**kwargs):
            if not sample.stat().st_mode & 0o200:raise PermissionError('read-only')
            return unlink(path,*args,**kwargs)
        with patch.object(r.host,'WINDOWS',True),patch('os.unlink',blocked):
            r.host.remove_tree(target)
        self.assertFalse(target.exists())
        target.mkdir()
        keep=r.HOME/'outside'
        keep.write_text('do not touch')
        os.link(keep,sample)
        keep.chmod(0o444)
        with patch.object(r.host,'WINDOWS',True),patch('os.unlink',blocked):
            with self.assertRaises(PermissionError):r.host.remove_tree(target)
        self.assertFalse(keep.stat().st_mode & 0o200)
        self.assertEqual(keep.read_text(),'do not touch')

    def test_readonly_retry_does_not_request_a_following_handle(self):
        target=r.HOME/'scratch'
        target.mkdir()
        obj=target/'loose'
        obj.write_bytes(b'object')
        obj.chmod(0o444)
        chmod,unlink=os.chmod,os.unlink
        def remove(path,*args,**kw):
            if not obj.stat().st_mode & 0o200:raise PermissionError('read-only')
            return unlink(path,*args,**kw)
        def attributes(path,mode,**kw):
            if kw.get('follow_symlinks'):raise PermissionError('cannot open read-only object for writing')
            chmod(path,mode)
        with patch.object(r.host,'WINDOWS',True),patch('os.unlink',remove),patch('os.chmod',attributes):
            r.host.remove_tree(target)
        self.assertFalse(target.exists())
