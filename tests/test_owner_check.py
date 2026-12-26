"""Authentication contract tests. Never request a real fingerprint, PIN, or password."""
import os,plistlib,stat,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import owner_check as auth

class WindowsVerification(unittest.TestCase):
    def test_hello_requires_completed_operation_and_verified_result(self):
        # Substitute native methods at the ABI boundary, including the message pump.
        import ctypes as c
        user,rt,ole,kernel=Mock(),Mock(),Mock(),Mock()
        kernel.CreateEventW.return_value=99
        ole.CoWaitForMultipleHandles.return_value=0x80010115-2**32  # RPC_S_CALLPENDING
        owner=os.getpid()
        def thread(window,out):
            out._obj.value=owner
            return 19
        user.GetAncestor.return_value=123
        user.GetWindowThreadProcessId.side_effect=thread
        rt.RoInitialize.return_value=1
        def write(out,value):
            out._obj.value=value
            return 0
        rt.WindowsCreateString.side_effect=lambda text,n,out:write(out,123)
        rt.RoGetActivationFactory.side_effect=lambda name,iid,out:write(out,1)
        table={}
        def dispatch(obj,slot,*args):
            if slot==2:return lambda this:released.append(obj.value)
            return table[(obj.value,slot)]
        table[(1,6)]=lambda factory,root,text,iid,out:write(out,2)
        table[(2,0)]=lambda op,iid,out:write(out,3)
        table[(3,7)]=lambda info,out:write(out,status)
        table[(2,8)]=lambda op,out:write(out,result)
        table[(3,9)]=cancel=Mock()
        libraries={'combase':rt,'user32':user,'kernel32':kernel,'ole32':ole}
        with patch.object(c,'WinDLL',create=True,side_effect=lambda dll,**kw:libraries[dll]),\
             patch.object(auth,'_com_method',side_effect=dispatch):
            for status,result,success in [(1,0,True),(1,6,False),(1,1,False),(2,0,False),(3,0,False)]:
                released=[]
                self.assertIs(auth._windows(40,'test'),success)
                self.assertEqual(released,[3,2,1])
            cancel.assert_not_called()
            with patch.object(auth.time,'monotonic',side_effect=[0,1,41]):
                status=0
                self.assertFalse(auth._windows(40,'test'))
            cancel.assert_called_once()
            wait=ole.CoWaitForMultipleHandles
            self.assertEqual(wait.call_args.args[:3],(0,50,1))
            self.assertEqual(wait.call_args.args[3]._obj.value,99)
            user.PeekMessageW.assert_not_called()
            states=iter([0,1])
            table[(3,7)]=lambda info,out:write(out,next(states))
            self.assertTrue(auth._windows(40,'test'))
            states=iter([0,1])
            wait.return_value=-1
            self.assertFalse(auth._windows(40,'test'))
            self.assertEqual(cancel.call_count,2)
            self.assertEqual(kernel.CloseHandle.call_count,kernel.CreateEventW.call_count)
            kernel.CreateEventW.return_value=None
            with self.assertRaises(OSError):auth._windows(40,'test')
            self.assertEqual(rt.RoGetActivationFactory.call_count,8)
            self.assertEqual(rt.RoUninitialize.call_count,9)
            owner+=1
            self.assertFalse(auth._windows(40,'test'))
            self.assertEqual(rt.RoInitialize.call_count,9)

class Owner(unittest.TestCase):
    def setUp(self):
        self.window=Mock()
        self.window.winfo_viewable.return_value=1
        self.window.winfo_id.return_value=40
        output=patch.object(auth.subprocess,'run',side_effect=AssertionError('unexpected helper'))
        self.run=output.start()
        self.addCleanup(output.stop)

    def check(self,reason='trim',lang='zh'):
        return auth.verify(reason,window=self.window,language=lang)

    def test_reject_noninteractive_and_untrusted_requests(self):
        with patch.dict(os.environ,TRAIL_OWNER_APPROVED='1'),patch.object(auth,'_provider',side_effect=AssertionError) as probe:
            self.assertFalse(auth.verify('trim'))
            self.assertFalse(self.check('trim\npurge'))
            self.assertFalse(self.check('purge','unknown'))
            self.window.winfo_viewable.return_value=0
            self.assertFalse(self.check())
            probe.assert_not_called()
        with patch.object(sys,'platform','unknown'):
            self.assertFalse(auth.availability())
            self.assertFalse(self.check())
        self.run.assert_not_called()

    def test_no_path_search_for_mac_helper(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp).resolve()
            app=base/'Archive.app/Contents'
            helper=app/'MacOS/TrailHistory'
            helper.parent.mkdir(parents=True)
            helper.write_bytes(b'not executable')
            helper.chmod(0o700)
            src=app/'Resources/TrailHistory'
            python=src/'python/bin/python3.13'
            python.parent.mkdir(parents=True)
            python.touch()
            module=src/'owner_check.py'
            module.touch()
            user=base/'owner_check.py'
            user.touch()
            with patch.object(auth,'__file__',str(user)),patch.object(sys,'executable',str(python)),\
                 patch.dict(os.environ,PATH=str(helper.parent),HOME=str(base)):
                self.assertIsNone(auth._mac_helper())
                plist=app/'Info.plist'
                plist.write_bytes(b'<?xml version="1.0"?><plist>')
                self.assertIsNone(auth._mac_helper())
                meta=dict(CFBundleIdentifier='org.trailhistory.desktop',CFBundleExecutable='TrailHistory',CFBundlePackageType='APPL')
                for key in meta:
                    plist.write_bytes(plistlib.dumps({**meta,key:'other'}))
                    self.assertIsNone(auth._mac_helper())
                plist.write_bytes(plistlib.dumps(meta))
                self.assertEqual(auth._mac_helper(),helper)
                folder=base/'TrailHistory.app'
                app.parent.rename(folder)
                helper=folder/'Contents/MacOS/TrailHistory'
                src=folder/'Contents/Resources/TrailHistory'
                with patch.object(sys,'executable',str(src/'python/bin/python3.13')):
                    self.assertEqual(auth._mac_helper(),helper)
                with patch.object(auth,'__file__',str(src/'owner_check.py')):
                    self.assertEqual(auth._mac_helper(),helper)
                    if sys.platform!='win32':
                        helper.unlink()
                        helper.symlink_to(user)
                        self.assertIsNone(auth._mac_helper())
        self.run.assert_not_called()

    def test_mac_no_reuse_no_environment_no_unverified_program(self):
        replies=[]
        def respond(argv,**kw):
            if argv[0]=='/usr/bin/codesign':return subprocess.CompletedProcess(argv,0,b'')
            replies.append(kw['input'])
            return subprocess.CompletedProcess(argv,0,b'confirmed '+replies[0])
        self.run.side_effect=respond
        with patch.object(auth,'_provider',return_value=('LocalAuthentication',Path('/example/TrailHistory'))):
            self.assertTrue(self.check('trim','en'))
            self.assertFalse(self.check('purge','en'))
            self.assertNotEqual(*replies)
            self.assertEqual(self.run.call_args.args[0][1:],['--verify-owner','purge','en'])
            self.assertEqual(self.run.call_args.kwargs['env'],{})
            requirement=self.run.call_args_list[0].args[0][-2]
            self.assertIn('info[CFBundleIdentifier] = "org.trailhistory.desktop"',requirement)
            self.assertIn('info[CFBundleExecutable] = "TrailHistory"',requirement)
            self.run.reset_mock()
            self.run.side_effect=None
            self.run.return_value=subprocess.CompletedProcess([],1,b'')
            self.assertFalse(self.check())
            self.run.assert_called_once()
            self.run.side_effect=subprocess.CalledProcessError(1,'codesign')
            self.assertFalse(self.check())
            self.run.side_effect=subprocess.TimeoutExpired('helper',45)
            self.assertFalse(self.check())

    def test_linux_exact_terminal_match_with_system_environment(self):
        match=b'Verify result: verify-match (done)\n'
        retries=b''.join(b'Verify result: verify-'+code+b' (not done)\n'
                         for code in [b'retry-scan',b'swipe-too-short',b'finger-not-centered',b'remove-and-retry',b'too-fast'])
        with patch.object(auth,'_provider',return_value=('fprintd','/usr/bin/fprintd-verify')),patch.dict(os.environ,DBUS_SYSTEM_BUS_ADDRESS='fake'):
            for code,out,allowed in [(0,match,True),(0,b'Verifying: finger\n'+match,True),
                    (0,retries+match,True),(0,retries,False),(1,retries+match,False),
                    (0,b'Verify result: verify-unknown (not done)\n'+match,False),
                    (0,b'Verify result: verify-retry-scan (done)\n'+match,False),
                    (0,b'not '+match+match,False),
                    (0,b'',False),(1,match,False),(0,b'not '+match,False),(0,match+match,False),
                    (0,b'Verify result: verify-no-match (done)\n'+match,False),(0,match+b'failed',False)]:
                with self.subTest(code=code,out=out):
                    self.run.side_effect=None
                    self.run.return_value=subprocess.CompletedProcess([],code,out)
                    self.assertIs(self.check(),allowed)
            self.assertEqual(self.run.call_args.args[0],['/usr/bin/fprintd-verify'])
            self.assertEqual(self.run.call_args.kwargs['env'],{'LC_ALL':'C'})
            self.assertIs(self.run.call_args.kwargs['stdin'],subprocess.DEVNULL)
            self.run.side_effect=OSError('offline')
            self.assertFalse(self.check())

    def test_windows_only_explicit_success_and_fresh_window(self):
        with patch.object(auth,'_provider',return_value=('Windows Hello',None)),\
             patch.object(auth,'_windows',side_effect=[True,False,OSError('unavailable'),True]) as checked:
            self.assertTrue(self.check('clear','zh-Hant'))
            self.assertFalse(self.check('undo','en'))
            self.assertFalse(self.check('trim'))
            self.window.winfo_viewable.side_effect=[1,0]
            self.assertFalse(self.check('purge'))
            self.assertEqual(checked.call_count,4)
        self.run.assert_not_called()

    @unittest.skipIf(sys.platform=='win32','POSIX package layout')
    def test_linux_authority_is_a_fixed_system_file_or_immutable_fprintd_package(self):
        system=Path('/usr/bin/fprintd-verify')
        store=Path('/nix/store')
        pkg=store/('0'*32+'-fprintd-1.94.5')
        binary=pkg/'bin/fprintd-verify'
        def metadata(path):
            if path==system:raise FileNotFoundError()
            if path==store:return Mock(st_uid=0,st_mode=stat.S_IFDIR|0o1775)
            if path==binary:return Mock(st_uid=0,st_mode=stat.S_IFREG|0o555)
            return Mock(st_uid=0,st_mode=stat.S_IFDIR|0o555)
        with patch.object(Path,'lstat',autospec=True,side_effect=metadata) as lstat,\
             patch.object(os,'access',return_value=True),patch.object(Path,'resolve',return_value=binary) as resolve:
            self.assertEqual(auth._linux_helper(),str(binary))
            for fake in [Path('/tmp/fprintd-verify'),store/('0'*32+'-other-1.0/bin/fprintd-verify'),pkg/'etc/fprintd-verify']:
                resolve.return_value=fake
                self.assertIsNone(auth._linux_helper())
            resolve.return_value=binary
            for owner,mode in [(1000,0o555),(0,0o777),(0,0o755),(0,0o4755)]:
                lstat.side_effect=lambda path:Mock(st_uid=owner,st_mode=stat.S_IFREG|mode) if path==binary else metadata(path)
                self.assertIsNone(auth._linux_helper())
            for owner,mode in [(1000,0o755),(0,0o777),(0,0o4755)]:
                lstat.side_effect=lambda path:Mock(st_uid=owner,st_mode=stat.S_IFREG|mode) if path==system else metadata(path)
                self.assertIsNone(auth._linux_helper())
        self.run.assert_not_called()
