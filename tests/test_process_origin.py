"""Synthetic ancestry plus a Windows-only check on this test process itself."""
import ctypes,io,os,subprocess,sys,unittest
from unittest.mock import Mock,patch
import process_origin as origin

APP='/Applications/Antigravity.app/Contents/Resources/bin/language_server'

class ProcessOrigin(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(origin.sys,'platform','darwin'),patch.object(origin.os,'getppid',return_value=90)):
            p.start();self.addCleanup(p.stop)

    def test_mac_only_requests_one_pid_and_no_arguments(self):
        rows=[' 89 /bin/sh\n',' 88 /sample tools/bin/codex\n',' 87 '+APP+'\n']
        with patch.object(subprocess,'check_output',side_effect=rows) as ps:
            self.assertEqual(origin.launcher(),'antigravity')
        self.assertEqual(len(ps.call_args_list),3)
        for call,pid in zip(ps.call_args_list,['90','89','88']):
            self.assertEqual(call.args[0],['/bin/ps','-ww','-p',pid,'-o','ppid=,comm='])
            self.assertEqual(call.kwargs['env'],{})
            self.assertTrue(0<call.kwargs['timeout']<=.2)

    def test_linux_reads_stat_and_exe_only(self):
        rows=[io.BytesIO(b'90 (name ) with spaces) R 89 80 0'),io.BytesIO(b'89 (agy) S 88 80 0')]
        with patch.object(origin.sys,'platform','linux'),patch('builtins.open',side_effect=rows) as files,\
             patch.object(origin.os,'readlink',side_effect=['/bin/codex','/sample/.local/bin/agy']) as links:
            self.assertEqual(origin.launcher(),'antigravity')
        self.assertEqual([c.args for c in files.call_args_list],[('/proc/90/stat','rb'),('/proc/89/stat','rb')])
        self.assertEqual([c.args[0] for c in links.call_args_list],['/proc/90/exe','/proc/89/exe'])
        with patch.object(origin.sys,'platform','linux'),patch.object(origin,'_process',side_effect=[(89,'codex'),(88,APP)]):
            self.assertEqual(origin.launcher(),'')

    def test_ambiguous_or_unrelated_launchers(self):
        for chain in [(APP,),('codex','codex',APP),('codex','sh',APP),('codex','other',APP),
                      ('codex','language_server'),('codex','/bin/agy'),('codex-helper',APP),
                      ('codex',APP.replace('Antigravity.app','Editor.app')),('codex',APP+'.old'),
                      ('sh',)*4+('codex',APP)]:
            with self.subTest(chain=chain),patch.object(origin,'_process',side_effect=[(89-i,v) for i,v in enumerate(chain)]) as read:
                self.assertEqual(origin.launcher(),'')
                self.assertLessEqual(read.call_count,5)

    def test_unavailable_or_malformed_metadata(self):
        for data in [OSError(),subprocess.TimeoutExpired('ps',.2),subprocess.CalledProcessError(1,'ps'),
                     '', 'abc codex','89 codex\n88 '+APP,'90 codex','1 codex']:
            with self.subTest(data=data),patch.object(subprocess,'check_output',side_effect=[data]):
                self.assertEqual(origin.launcher(),'')
        with patch.object(origin.sys,'platform','freebsd'),patch.object(origin,'_process',side_effect=AssertionError):
            self.assertEqual(origin.launcher(),'')

    def test_deadline_is_shared_across_lookups(self):
        with patch.object(origin.time,'monotonic',side_effect=[0,.01,.04,.07,.22]),\
             patch.object(origin,'_process',side_effect=[(89,'codex'),(88,APP)]) as read:
            self.assertEqual(origin.launcher(),'')
            self.assertAlmostEqual(read.call_args.args[1],.13)

    def test_windows_uses_only_self_then_direct_chain(self):
        agy=r'C:\sample\AppData\Local\agy\bin\AGY.EXE'
        codex=r'C:\tools\codex.exe'
        shell=r'C:\Windows\System32\cmd.exe'
        for chain,expected in [((shell,codex,agy),'antigravity'),((codex,agy),'antigravity'),
                               ((codex,codex,agy),''),((codex,shell,agy),''),((codex,'agy.exe'),''),
                               ((codex,r'C:\Editor\language_server.exe'),''),((codex,r'C:\tools\agy.exe'),''),
                               ((codex,agy+'.old'),''),((codex,PermissionError()),'')]:
            answers=[(90,r'C:\tools\python.exe')]+[(89-i,v) if isinstance(v,str) else v for i,v in enumerate(chain)]
            with self.subTest(chain=chain),patch.object(sys,'platform','win32'),patch.object(os,'getpid',return_value=91),\
                 patch.object(os,'getppid',side_effect=AssertionError),patch.object(origin,'_windows',side_effect=answers) as read:
                self.assertEqual(origin.launcher(),expected)
                self.assertEqual([c.args[0] for c in read.call_args_list],list(range(91,91-read.call_count,-1)))

    def test_windows_read_only_handle_is_closed_even_on_failure(self):
        kernel,nt=Mock(),Mock()
        handle=0x100000001
        kernel.OpenProcess.return_value=handle
        def basic(h,kind,info,size,actual):
            self.assertEqual((h,kind),(handle,0))
            self.assertEqual(size,6*ctypes.sizeof(ctypes.c_size_t))
            info._obj.pid=90
            info._obj.parent=89
            actual._obj.value=size
            return 0
        nt.NtQueryInformationProcess.side_effect=basic
        def image(h,flags,buf,length):
            self.assertEqual((h,flags),(handle,0))
            buf.value=r'C:\tools\codex.exe'
            return True
        kernel.QueryFullProcessImageNameW.side_effect=image
        with patch.object(ctypes,'WinDLL',create=True,side_effect=lambda name:dict(kernel32=kernel,ntdll=nt)[name]):
            self.assertEqual(origin._windows(90),(89,r'C:\tools\codex.exe'))
            self.assertIs(kernel.OpenProcess.restype,ctypes.c_void_p)
            kernel.OpenProcess.assert_called_once_with(0x1000,False,90)
            kernel.CloseHandle.assert_called_once_with(handle)
            for api in (kernel.QueryFullProcessImageNameW,nt.NtQueryInformationProcess):
                kernel.CloseHandle.reset_mock()
                api.side_effect=None
                api.return_value=0 if api is kernel.QueryFullProcessImageNameW else -1
                with self.assertRaises(OSError):origin._windows(90)
                kernel.CloseHandle.assert_called_once_with(handle)
            kernel.OpenProcess.return_value=None
            kernel.CloseHandle.reset_mock()
            with self.assertRaises(OSError):origin._windows(90)
            kernel.CloseHandle.assert_not_called()

@unittest.skipUnless(sys.platform=='win32','Requires Windows')
class WindowsProcess(unittest.TestCase):
    def test_self_only(self):
        parent,exe=origin._windows(os.getpid())
        self.assertEqual(parent,os.getppid())
        self.assertTrue(os.path.samefile(exe,sys.executable) or os.path.samefile(exe,sys._base_executable))
