"""Exercise the real installer and a restarted client with disposable accounts only."""
import json,os,shutil,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
import test_installer,update

class Recovery(unittest.TestCase):
    def setUp(self):
        self.case=test_installer.Installer()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.app=self.case.app
        self.home=self.app.base
        self.cli=self.case.setup_cli
        self.args=[*self.case.args[1:],'--no-start','--no-prompts']
        self.marker=self.home/'maintenance'
        self.project=self.case.root/'game'

    def runpy(self,*args,expected=0):
        p=subprocess.run([sys.executable,'-IB',*args],capture_output=True,cwd=self.project,timeout=45)
        self.assertEqual(p.returncode,expected,p.stdout+p.stderr)
        return p

    def interrupt(self,point,*args,expected=77):
        return self.runpy('-c',"""
import importlib.util,os,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('fixture',sys.argv[1])
app=importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
point=sys.argv[2]
sys.argv=[sys.argv[1],*sys.argv[3:]]
original=app.replace
def replace(tx,path,*args,**kwargs):
    if point=='pre-settings' and path.name=='settings.json':os._exit(77)
    original(tx,path,*args,**kwargs)
    if path.name==point:os._exit(77)
app.replace=replace
if point=='disk-full':
    def fail(*args,**kw):raise OSError('disk full')
    app.install_files=fail
if point=='during-git-init':
    original_finish=app.finish_install
    def crash(r,items):
        command=r.execute
        def execute(argv,*a,**kw):
            if argv[1:3]==['init','--bare']:
                Path(argv[-1]).mkdir(exist_ok=True)
                os._exit(77)
            return command(argv,*a,**kw)
        r.execute=execute
        original_finish(r,items)
    app.finish_install=crash
if point=='after-uninstall-flag':
    atomic=app.atomic
    def stop(path,*a,**kw):
        atomic(path,*a,**kw)
        if path.name=='uninstalled':os._exit(77)
    app.atomic=stop
if point=='after-uninstall-pause':
    app.uninstall=lambda *args:os._exit(77)
if point=='created':
    app.register=lambda *args,**kwargs:os._exit(77)
if point=='registered':
    original_register=app.register
    def register(r,**kwargs):
        r.extension('startup').shortcut=lambda *args,**kw:os._exit(77)
        original_register(r,**kwargs)
    app.register=register
app.main()
""",self.app.src/'setup.py',point,*args,expected=expected)

    def test_install_output_failure_cannot_remove_a_committed_archive(self):
        out=print
        def closed(*args,**kw):
            if args and args[0]=='Installed:':raise BrokenPipeError
            out(*args,**kw)
        with patch('builtins.print',side_effect=closed):
            try:self.cli(*self.args)
            except BrokenPipeError:pass
        self.assertTrue(self.app.owned())
        self.assertTrue((self.home/'history.git').is_dir())
        self.assertTrue(self.app.loader().head())
        self.assertFalse(self.marker.exists())

    def test_first_install_killed_before_baseline_is_retryable(self):
        self.interrupt('settings.json',*self.args)
        self.assertFalse(self.home.exists())
        self.assertEqual(self.case.hook.read_bytes(),self.case.old)
        self.cli(*self.args)
        self.assertTrue((self.home/'prompts.disabled').exists())
        self.assertTrue(self.app.loader().head())

    def check_registration(self,point):
        self.interrupt(point,*self.args,'--opencode','--antigravity')
        self.assertTrue(self.marker.is_file())
        self.assertTrue((self.home/'prompts.disabled').exists())
        initial=self.app.loader().head()
        self.runpy(self.app.src/'setup.py','repair')
        self.assertFalse(self.marker.exists())
        self.assertTrue(self.app.owned())
        self.assertEqual(initial,self.app.loader().head())
        hooks=json.loads(self.case.hook.read_bytes())
        self.assertTrue(hooks['extra'])
        self.assertEqual(len(hooks['hooks']['PostToolUse']),1)
        self.cli('uninstall')
        self.assertEqual(json.loads(self.case.hook.read_bytes()),json.loads(self.case.old))

    def test_registration_before_hooks(self):self.check_registration('created')
    def test_registration_after_hooks(self):self.check_registration('registered')

    def test_interrupted_upgrade_repairs_same_package_without_changing_user_pause(self):
        self.cli(*self.args)
        initial=self.app.loader().head()
        hook=self.case.hook.read_bytes()
        for point,paused in [('model_notes.py',False),('manifest.json',True),('settings.json',False)]:
            with self.subTest(point=point):
                pause=self.home/'paused'
                if paused:pause.touch()
                else:pause.unlink(missing_ok=True)
                self.interrupt(point,'upgrade')
                self.assertTrue(self.marker.exists())
                self.assertEqual(pause.exists(),paused)
                self.runpy(self.app.src/'update.py','--from-package')
                self.assertFalse(self.marker.exists())
                self.assertEqual(pause.exists(),paused)
                self.assertEqual(self.app.loader().head(),initial)
                self.assertEqual(self.case.hook.read_bytes(),hook)
                self.assertTrue((self.home/'prompts.disabled').exists())
        (self.project/'model.js').write_text('let a=7;')
        self.runpy(self.home/'recorder.py','capture')
        self.assertNotEqual(initial,self.app.loader().head())
        with self.assertRaises(ValueError):update.bundled(self.home,self.app.src)

    def test_failed_repair_never_clears_an_existing_maintenance_gate(self):
        self.cli(*self.args)
        self.interrupt('model_notes.py','upgrade')
        before=self.marker.read_bytes()
        with patch.object(self.app,'loader',side_effect=RuntimeError('fault')):
            with self.assertRaisesRegex(RuntimeError,'fault'):self.app.upgrade()
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.marker.read_bytes(),before)
        self.runpy(self.app.src/'update.py','--from-package')

    def test_legacy_missing_pause_intent_is_kept_paused(self):
        self.cli(*self.args)
        self.marker.touch()
        (self.home/'paused').touch()
        self.runpy(self.app.src/'update.py','--from-package')
        self.assertFalse(self.marker.exists())
        self.assertTrue((self.home/'paused').exists())

    def test_corrupt_or_unrelated_maintenance_state_does_not_enable_reinstall(self):
        self.cli(*self.args)
        for body in (b'',b'resume\n',b'paused\n',b'?',b'{}',b'{"op":"upgrade","restart":"yes"}'):
            self.marker.write_bytes(body)
            with self.assertRaises((ValueError,SystemExit)):self.app.upgrade()
            self.assertEqual(self.marker.read_bytes(),body)
        self.marker.unlink()
        other=self.home/'unrelated'
        other.write_bytes(b'unchanged')
        self.marker.symlink_to(other)
        with self.assertRaises((ValueError,SystemExit)):self.app.upgrade()
        self.assertTrue(self.marker.is_symlink())
        self.assertEqual(other.read_bytes(),b'unchanged')

    def test_a_newer_runtime_cannot_be_downgraded_via_direct_setup(self):
        self.cli(*self.args)
        path=self.home/'manifest.json'
        installed=json.loads(path.read_bytes())
        for bad in (installed['build']+1,True,-1,'4'):
            snapshot=dict(installed,build=bad)
            path.write_text(json.dumps(snapshot))
            with self.assertRaises((ValueError,SystemExit)):self.cli('upgrade')
            self.assertEqual(json.loads(path.read_bytes()),snapshot)
            self.assertFalse(self.marker.exists())

    def test_interruption_before_verification_never_activates_new_client(self):
        self.cli(*self.args)
        self.interrupt('LICENSE','upgrade','--enable','claude')
        self.assertFalse(self.app.loader().CFG.get('claude'))
        self.runpy(self.app.src/'update.py','--from-package')
        self.assertFalse(self.app.loader().CFG.get('claude'))
        self.assertFalse((self.project/'.claude/settings.local.json').exists())

    def test_while_upgrading_neither_direct_capture_nor_scope_changes_are_accepted(self):
        self.cli(*self.args)
        self.interrupt('manifest.json','upgrade')
        initial=self.app.loader().head()
        (self.project/'model.js').write_text('let a=9;')
        for args in (('capture',),('prompts','--on'),('resume',)):
            call=subprocess.run([sys.executable,'-IB',self.home/'recorder.py',*args],
                                cwd=self.project,capture_output=True,timeout=15)
            self.assertNotEqual(call.returncode,0,args)
        self.assertEqual(initial,self.app.loader().head())
        self.assertTrue((self.home/'prompts.disabled').exists())

    def test_client_registration_interrupted_before_commit_stays_opt_in(self):
        self.cli(*self.args)
        self.interrupt('pre-settings','upgrade','--enable','claude')
        r=self.app.loader()
        self.assertFalse(r.CFG.get('claude'))
        self.cli('repair')
        self.assertFalse(self.app.loader().CFG.get('claude'))
        self.cli('upgrade','--enable','claude')
        self.assertTrue(self.app.loader().CFG['claude'])
        hooks=json.loads((self.project/'.claude/settings.local.json').read_bytes())
        self.assertEqual(len(hooks['hooks']['Stop']),1)

    def test_interrupt_while_running_and_new_stop_are_distinct(self):
        self.cli(*self.args)
        host=self.app.host
        self.addCleanup(host.stop_watcher,self.home)
        for requested in (False,True):
            self.runpy(self.home/'recorder.py','start')
            self.interrupt('manifest.json','upgrade','--manage-watcher')
            self.assertFalse(host.running(self.home))
            self.assertTrue(json.loads(self.marker.read_bytes())['restart'])
            if requested:self.runpy(self.home/'recorder.py','stop')
            self.runpy(self.app.src/'setup.py','repair')
            self.assertEqual(host.running(self.home),not requested)
            self.assertFalse(self.marker.exists())
            host.stop_watcher(self.home)

    def test_after_interrupted_registration_conflicting_command_is_never_replaced(self):
        self.interrupt('registered',*self.args)
        self.app.binary.unlink(missing_ok=True)
        self.app.binary.write_bytes(b'other application')
        before=self.marker.read_bytes()
        with self.assertRaisesRegex(SystemExit,'Command already exists'):self.cli('repair')
        self.assertEqual(self.app.binary.read_bytes(),b'other application')
        self.assertEqual(self.marker.read_bytes(),before)
        self.assertTrue(self.app.loader().head())

    def test_interrupted_restore_preserves_offline_boundary_and_explicit_pause(self):
        self.cli(*self.args)
        initial=self.app.loader().head()
        for paused in (False,True):
            if paused:(self.home/'paused').touch()
            self.cli('uninstall')
            self.interrupt('registered','restore')
            self.cli('repair')
            self.assertEqual((self.home/'paused').exists(),paused)
            self.assertFalse((self.home/'uninstalled').exists() or self.marker.exists())
            self.assertTrue(self.app.owned())
            self.assertEqual(initial,self.app.loader().head())

    def test_new_version_can_repair_a_prior_interrupted_restore(self):
        self.cli(*self.args)
        self.cli('uninstall')
        path=self.home/'settings.json'
        cfg=json.loads(path.read_bytes())
        cfg['version']='1.0.0-rc.5'
        path.write_text(json.dumps(cfg))
        self.interrupt('registered','restore')
        self.cli('repair')
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.app.loader().CFG,cfg)

    def test_upgrade_cannot_silently_stop_an_autostart_worker_or_restart_a_stopped_one(self):
        self.cli(*self.args)
        path=self.home/'settings.json'
        cfg=json.loads(path.read_bytes())
        cfg['autostart']=True
        path.write_text(json.dumps(cfg))
        self.addCleanup(self.app.host.stop_watcher,self.home)
        self.cli('upgrade')
        self.assertFalse(self.app.host.running(self.home))
        self.runpy(self.home/'recorder.py','start')
        failed=self.interrupt('disk-full','upgrade',expected=1)
        self.assertIn(b'OSError: disk full',failed.stderr)
        self.assertTrue(self.app.host.running(self.home))
        self.assertFalse(self.marker.exists())
        self.assertFalse((self.home/'stop.request').exists())

    def test_a_live_upgrade_cannot_be_crossed_by_manual_start(self):
        self.cli(*self.args)
        with self.app.host.locked(self.home/'setup.lock',timeout=0):
            p=subprocess.run([sys.executable,'-IB',self.home/'recorder.py','start'],
                                cwd=self.project,capture_output=True,timeout=10)
            self.addCleanup(self.app.host.stop_watcher,self.home)
            self.assertNotEqual(p.returncode,0)
            self.assertFalse(self.app.host.running(self.home))

    def test_desktop_reports_installed_when_optional_start_failed(self):
        import launcher
        with patch.object(launcher,'MAC',False),patch.object(launcher,'provision',return_value=('py','scanner')),\
             patch.object(launcher,'check_git'),patch.object(launcher,'call',side_effect=['ok',RuntimeError('failed')]) as call:
            self.assertIs(launcher.install(self.project,['model.js'],[]),False)
            self.assertEqual(call.call_count,2)

    def test_lock_loss_during_initial_setup_cannot_remove_another_live_operation(self):
        app=self.app
        original=app.host.locked
        def lock(path,**kwargs):
            if path==app.base/'setup.lock':
                (app.base/'guard.tmp').write_bytes(b'other installer')
                raise TimeoutError('Busy: setup.lock')
            return original(path,**kwargs)
        with patch.object(app.host,'locked',side_effect=lock):
            with self.assertRaises(TimeoutError):self.cli(*self.args)
        self.assertTrue((app.base/'guard.tmp').is_file())
        self.assertTrue(self.marker.exists())

    def test_repair_checks_for_changed_runtime_ownership_and_consent(self):
        self.interrupt('created',*self.args)
        original=self.app.loader().head()
        (self.home/'prompts.disabled').unlink()
        with self.assertRaises((SystemExit,ValueError)):self.cli('repair')
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.app.loader().head(),original)
        self.assertEqual(self.case.hook.read_bytes(),self.case.old)
        self.assertFalse(self.app.owned())

    def test_incomplete_rollback_requires_explicit_repair_before_recording(self):
        app=self.app
        self.cli(*self.args)
        r=app.loader()
        before=r.head()
        atomic=app.atomic
        failed=[False]
        def flaky(path,data,*args):
            if path.name=='model_notes.py':failed[0]=True
            if failed[0] and path.name in ('model_notes.py','monitor.py'):raise OSError('disk full')
            atomic(path,data,*args)
        with patch.object(app,'atomic',side_effect=flaky):
            with self.assertRaisesRegex(OSError,'disk full'):self.cli('upgrade')
        self.assertTrue(self.marker.exists())
        self.cli('repair')
        self.assertFalse(self.marker.exists())
        self.assertEqual(before,app.loader().head())

    def test_desktop_uses_only_the_verified_package_for_repair(self):
        self.cli(*self.args)
        self.interrupt('manifest.json','upgrade')
        before=self.marker.read_bytes()
        with self.assertRaises((SystemExit,ValueError)):
            with patch.object(self.app,'src',self.home):self.cli('repair')
        self.assertEqual(self.marker.read_bytes(),before)
        path=self.home/'model_notes.py'
        path.write_text('raise RuntimeError("unfinished")')
        self.cli('repair')
        self.assertFalse(self.marker.exists())
        self.assertEqual(path.read_bytes(),(self.app.src/'model_notes.py').read_bytes())

    def test_explicit_stop_during_repair_stays_stopped_after_retry(self):
        self.cli(*self.args)
        self.addCleanup(self.app.host.stop_watcher,self.home)
        self.runpy(self.home/'recorder.py','start')
        self.interrupt('model_notes.py','upgrade','--manage-watcher')
        self.interrupt('manifest.json','repair')
        self.assertTrue(json.loads(self.marker.read_bytes())['restart'])
        self.runpy(self.home/'recorder.py','stop')
        self.interrupt('model_notes.py','repair')
        self.cli('repair')
        self.assertFalse(self.app.host.running(self.home))

    def test_real_upgrade_to_a_fixture_final_preserves_project_and_opt_out(self):
        version=self.app.manifest['version']
        if not version.startswith('1.0.0-rc.'):self.skipTest('Only applicable to release candidates')
        self.cli(*self.args)
        store=self.home
        initial=self.app.loader().head()
        registered=self.case.hook.read_bytes()
        future=self.case.root/'release fixture'
        future.mkdir()
        for name in self.app.manifest['runtime']+['setup.py','LICENSE']:
            shutil.copyfile(self.app.src/name,future/name)
        target=dict(self.app.manifest,version='1.0.0',build=1)
        (future/'manifest.json').write_text(json.dumps(target))
        path=future/'recorder.py'
        data=path.read_bytes()
        version_line=b'VERSION='+repr(version).encode()
        self.assertEqual(data.count(version_line),1)
        path.write_bytes(data.replace(version_line,b"VERSION='1.0.0'"))
        self.runpy(future/'update.py','--from-package')
        installed=self.app.loader()
        self.assertEqual(installed.VERSION,installed.CFG['version'])
        self.assertEqual(installed.VERSION,target['version'])
        self.assertEqual(installed.head(),initial)
        self.assertEqual(self.case.hook.read_bytes(),registered)
        self.assertTrue((store/'prompts.disabled').exists())
        self.assertFalse(self.app.host.running(store))
        (self.project/'model.js').write_text('let a=99;')
        self.runpy(store/'recorder.py','capture')
        self.assertNotEqual(installed.head(),initial)
        self.runpy(self.app.src/'update.py','--from-package',expected=1)
        self.assertEqual(self.app.loader().VERSION,'1.0.0')

    def test_crash_during_git_init_does_not_publish_an_incomplete_repo(self):
        self.interrupt('during-git-init',*self.args)
        self.assertTrue(self.marker.exists())
        self.assertFalse((self.home/'history.git').exists())
        self.cli('repair')
        self.assertTrue(self.app.loader().head())
        self.assertFalse(self.marker.exists())

    def test_install_retry_never_backfills_reader_events_during_an_outage(self):
        self.interrupt('created',*self.args,'--kimi')
        initial=json.loads((self.home/'sources.enabled').read_bytes())
        self.runpy(self.home/'setup.py','repair',expected=1)
        self.assertTrue(self.marker.exists())
        self.cli('repair')
        since=json.loads((self.home/'resumed.json').read_bytes())['since']
        self.assertGreaterEqual(since,initial['kimi'])
        self.assertTrue((self.home/'prompts.disabled').exists())

    def test_restore_retry_refuses_changed_secondary_consent(self):
        self.cli(*self.args)
        extra=self.case.root/'extra'
        extra.mkdir()
        (extra/'example.py').write_bytes(b'x=1')
        self.runpy(self.home/'recorder.py','projects','add','second',extra,'--scope','example.py','--no-prompts','--kimi')
        self.cli('uninstall')
        self.interrupt('registered','restore')
        off=self.home/'projects/second/prompts.disabled'
        off.unlink()
        with self.assertRaises((SystemExit,ValueError)):self.cli('repair')
        self.assertTrue(self.marker.exists())
        off.touch()
        self.cli('repair')
        self.assertFalse(self.marker.exists())
        self.assertTrue(off.exists())

    def test_restore_after_interrupted_uninstall_respects_original_intent(self):
        self.cli(*self.args)
        initial=self.app.loader().head()
        for point in ('after-uninstall-flag','after-uninstall-pause'):
            for paused in (False,True):
                with self.subTest(point=point,paused=paused):
                    pause=self.home/'paused'
                    if paused:pause.touch()
                    else:pause.unlink(missing_ok=True)
                    self.interrupt(point,'uninstall')
                    self.assertTrue((self.home/'uninstalled').exists())
                    self.cli('restore')
                    self.assertEqual(pause.exists(),paused)
                    self.assertTrue(self.app.owned())
                    self.assertFalse((self.home/'uninstalled').exists())
                    self.assertEqual(initial,self.app.loader().head())
                    self.assertEqual(len(json.loads(self.case.hook.read_bytes())['hooks']['PostToolUse']),1)

    def test_uninstalled_archive_rejects_stale_secondary_writes(self):
        self.cli(*self.args)
        extra=self.case.root/'extra'
        extra.mkdir()
        file=extra/'example.py'
        file.write_bytes(b'x=1')
        cli=self.home/'recorder.py'
        self.runpy(cli,'projects','add','second',extra,'--scope','example.py','--no-prompts')
        self.cli('uninstall')
        file.write_bytes(b'x=2')
        root=self.home/'projects/second'
        before=(root/'last.json').read_bytes()
        for args in (('capture',),('prompts','--on'),('resume',)):
            p=subprocess.run([sys.executable,'-IB',cli,'--project','second',*args],cwd=self.project,capture_output=True,timeout=15)
            self.assertNotEqual(p.returncode,0,args)
        self.assertEqual((root/'last.json').read_bytes(),before)
        self.assertTrue((root/'prompts.disabled').exists())
        self.cli('restore')
        self.runpy(cli,'--project','second','capture')
        self.assertNotEqual((root/'last.json').read_bytes(),before)

    def test_legacy_updates_cannot_return_after_migration_or_install(self):
        self.cli(*self.args,'--updates')
        settings=self.home/'settings.json'
        original=json.loads(settings.read_bytes())
        self.assertFalse(original.get('updates'))
        settings.write_text(json.dumps(dict(original,updates=True)))
        self.cli('upgrade')
        self.assertEqual(original,json.loads(settings.read_bytes()))
        self.runpy(self.home/'update.py','--scheduled')
        self.assertFalse((self.home/'update-check.txt').exists())
