"""Checks for development and packaging tools, without building an app."""
import hashlib,io,json,subprocess,sys,tarfile,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import mac_bundle

class CryptoPackages(unittest.TestCase):
    def test_only_pinned_platform_wheels_in_installers(self):
        import package_release as pack
        for target in pack.PLATFORMS:
            pins=pack.wheels(target)
            self.assertEqual({n.split('-')[0] for n,_,_ in pins},{'pynacl','cffi','pycparser'})
            self.assertEqual(len(pins),3)
            for name,digest,url in pins:
                self.assertRegex(digest,'^[0-9a-f]{64}$')
                self.assertTrue(url.startswith('https://files.pythonhosted.org/packages/'))
                self.assertTrue(url.endswith('/'+name))
        with self.assertRaises(KeyError):pack.wheels('other')

class Scanner(unittest.TestCase):
    def test_stage_only_the_verified_executable_on_each_runner(self):
        with patch.object(sys,'path',[str(ROOT/'.github'),*sys.path]):
            import install_gitleaks as helper
        for platform,name in [('windows','gitleaks.exe'),('mac','gitleaks'),('linux','gitleaks')]:
            with self.subTest(platform=platform),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                _,_,suffix,_,digest=helper.PLATFORMS[platform]
                archive=root/suffix
                if platform=='windows':
                    with zipfile.ZipFile(archive,'w') as z:
                        z.writestr(name,b'fixture')
                        z.writestr('sample.txt',b'ignore')
                else:
                    with tarfile.open(archive,'w:gz') as z:
                        item=tarfile.TarInfo(name)
                        item.size=7
                        z.addfile(item,io.BytesIO(b'fixture'))
                        z.addfile(tarfile.TarInfo('sample.txt'))
                with patch.object(helper,'asset',return_value=archive) as download:
                    folder=helper.install(root,platform)
                path,url,sha=download.call_args.args
                self.assertEqual((path,sha),(archive,digest))
                self.assertTrue(url.endswith(suffix))
                self.assertEqual(list(folder.iterdir()),[folder/name])
                self.assertEqual((folder/name).read_bytes(),b'fixture')

class QuickChecks(unittest.TestCase):
    def test_upgrade_trials_use_the_cli_unless_desktop_is_requested(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('upgrade_trials',ROOT/'tests/upgrades.py')
        trials=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(trials)
        with patch.object(trials,'upgrade_ui') as ui,patch.object(trials.subprocess,'run') as run:
            for interrupted in (False,True):
                trials.apply_package(ROOT,'1.0.0-rc.6',repair=interrupted)
                self.assertEqual(run.call_args.args[0],[sys.executable,'-IB',ROOT/'update.py','--from-package'])
                self.assertTrue(run.call_args.kwargs['check'])
            ui.assert_not_called()
            self.assertEqual(run.call_count,2)
            trials.apply_package(ROOT,'1.0.0-rc.6',desktop=True,repair=True)
            ui.assert_called_once_with(ROOT,'1.0.0-rc.6',repair=True)
            self.assertEqual(run.call_count,2)

    def test_public_collaboration_templates_do_not_veto_the_task(self):
        import prompt_policy
        readme=(ROOT/'README.md').read_text(encoding='utf-8')
        linked=next(block.split('```',1)[0] for block in readme.split('```text\n')[1:]
                    if 'AGENT_GUIDE.md' in block.split('```',1)[0])
        offline=next(line for line in readme.splitlines() if line.startswith('> ') and 'timeline guide' in line)
        guide=(ROOT/'AGENT_GUIDE.md').read_text(encoding='utf-8')
        for name,text in (('linked',linked),('offline',offline),('guide',guide)):
            with self.subTest(name=name):
                self.assertEqual(prompt_policy.refusal(text),'')
                self.assertEqual(prompt_policy.refusal(text+'\n请勿记录本轮'),'record')
                self.assertEqual(prompt_policy.refusal(text+'\n不要上传'),'share')

    def test_final_summary_cannot_hide_a_previous_worker_failure(self):
        import test_suite
        from types import SimpleNamespace
        good=SimpleNamespace(returncode=0,stdout=b'Ran 2 tests in 1s\nOK\n')
        bad=SimpleNamespace(returncode=1,stdout=b'Ran 3 tests in 1s\nFAILED\n')
        for worker,code,word in [(good,0,'PASS'),(bad,1,'FAIL')]:
            out=io.TextIOWrapper(io.BytesIO(),encoding='utf-8')
            # -j 2 produces two worker results, even when the first one fails.
            with patch.object(sys,'argv',['test_suite.py','-j','2']),patch.object(sys,'stdout',out),\
                    patch.object(test_suite.shutil,'which',return_value='scanner'),\
                    patch.object(test_suite,'run',side_effect=[worker,good]):
                self.assertEqual(test_suite.main(),code)
            out.flush()
            self.assertTrue(out.buffer.getvalue().decode().splitlines()[-1].startswith(word+' '))
            out.close()

    def test_windows_subprocesses_use_only_the_synthetic_profile(self):
        import test_suite
        with tempfile.TemporaryDirectory() as tmp,patch.object(test_suite,'os') as platform:
            home=Path(tmp).resolve()
            platform.name='nt'
            platform.environ=dict(PATH='tools',USERPROFILE='outside',APPDATA='outside',EXAMPLE_MARKER='outside',
                                  SYSTEMROOT='system',WINDIR='windows',PATHEXT='.EXE',COMSPEC='cmd.exe')
            env=test_suite.environment(home)
            for key in ('HOME','USERPROFILE','APPDATA','LOCALAPPDATA','TEMP','TMP'):
                self.assertTrue(Path(env[key]).is_relative_to(home),key)
            self.assertNotIn('EXAMPLE_MARKER',env)
            for key in ('PATH','SYSTEMROOT','WINDIR','PATHEXT','COMSPEC'):
                self.assertEqual(env[key],platform.environ[key])

    def test_update_package_round_trips_through_the_installed_unpacker(self):
        import package_release,update
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            package_release.package('update',None,out)
            data=(out/update.ASSET).read_bytes()
            staged=out/'staged'
            staged.mkdir()
            version=json.loads((ROOT/'manifest.json').read_bytes())['version']
            update.unpack(data,'sha256:'+hashlib.sha256(data).hexdigest(),version,staged)
            for name in package_release.FILES:
                self.assertEqual((ROOT/name).read_bytes(),(staged/name).read_bytes(),name)

    def test_missing_scanner_stops_before_loading_the_runtime(self):
        import dev
        with patch.object(dev.host,'find_tool',side_effect=['git',RuntimeError('Missing gitleaks')]),\
             patch.object(dev.test_suite,'run') as run,self.assertRaisesRegex(SystemExit,'gitleaks'):
            dev.main(['test_quality'])
        run.assert_not_called()

    def test_focused_failure_reaches_the_caller(self):
        import dev
        case='test_quality.Signals'
        failed=subprocess.CompletedProcess([],1,b'')
        with patch.object(dev.host,'find_tool',side_effect=['git','scanner']),\
             patch.object(dev.test_suite,'run',return_value=failed) as run:
            self.assertEqual(dev.main([case]),1)
        run.assert_called_once_with(ROOT,'scanner',[case])

class CheckSelection(unittest.TestCase):
    def test_release_regression_never_depends_on_changed_files(self):
        import ci_checks as ci,dev
        failed=subprocess.CompletedProcess([],1,b'')
        with patch.object(dev.host,'find_tool',side_effect=['git','scanner']),\
             patch.object(ci,'changed',side_effect=AssertionError),\
             patch.object(dev.test_suite,'run',return_value=failed) as run:
            self.assertEqual(dev.main(['--portable']),1)
            run.assert_called_once_with(ROOT,'scanner',ci.PORTABLE)
        for case in ('test_bound_archive','test_vault_jobs','test_publication','test_install_recovery',
                     'test_quota','test_sources','test_partial_capture','test_scope_update'):
            self.assertIn(case,ci.PORTABLE)

    def test_small_changes_keep_privacy_and_recovery(self):
        import ci_checks as ci,dev
        for paths in ({'README.md'},{'languages.py'},{'dashboard.py','README.md'},{'privacy.py'},set()):
            with self.subTest(paths=paths):
                level,cases=ci.daily(paths,dev.QUICK)
                for required in [*dev.QUICK,'test_privacy','test_sent_reviews','test_recovery','test_vault',
                                 'test_scope_update','test_vault_jobs.Auto.test_revocation_during_read_prevents_commit']:
                    self.assertTrue(any(required==c or required.startswith(c+'.') for c in cases),required)
                self.assertEqual(len(cases),len(set(cases)))
                self.assertFalse(any(c.startswith(other+'.') for c in cases for other in cases))
                if paths=={'README.md'}:
                    self.assertEqual(level,'docs')
                    self.assertNotIn('test_table_theme',cases)
                else:
                    self.assertIn('test_table_theme',cases)
                    self.assertIn('test_languages',cases)
                if 'dashboard.py' in paths:
                    self.assertEqual(level,'ui')
                    self.assertIn('test_client_options',cases)
                    self.assertIn('test_associations',cases)

    def test_mixed_or_unknown_changes_get_portable_regression(self):
        import ci_checks as ci,dev
        for path in ('vault_store.py','share.py','setup.py','cleanup.py','redaction_panel.py',
                     'client_access.py','tests/test_privacy.py','.github/workflows/quick.yml',
                     'sub/README.md','new.py','README.md\nprivacy.py'):
            level,cases=ci.daily({'languages.py',path},dev.QUICK)
            self.assertEqual(level,'extended',path)
            self.assertTrue(set(ci.PORTABLE)<=set(cases))
        for paths in (set(),None):
            self.assertEqual(ci.daily(paths,dev.QUICK)[0],'extended')

    def test_git_diff_includes_old_names_and_fails_closed(self):
        import ci_checks as ci
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def git(*args):
                return subprocess.check_output(['git','-c','user.name=Fixture','-c','user.email=fixture',
                    '-c','commit.gpgsign=false',*args],cwd=root).decode().strip()
            git('init','-q')
            (root/'privacy.py').write_text('test')
            git('add','.');git('commit','-qm','base')
            base=git('rev-parse','HEAD')
            git('mv','privacy.py','README.md');git('commit','-qm','rename')
            self.assertEqual(ci.changed(root,base),{'privacy.py','README.md'})
            for bad in ('','0'*40,'a'*40,'--help'):
                self.assertIsNone(ci.changed(root,bad))

class MacVersions(unittest.TestCase):
    def test_previous_bundle_number_is_preserved_and_the_next_is_newer(self):
        self.assertEqual(mac_bundle.versions('1.0.0-rc.5',12),('1.0.0','1.0.0fc62'))
        self.assertEqual(mac_bundle.versions('1.0.0-rc.6',1),('1.0.0','1.0.0fc63'))
        self.assertEqual(mac_bundle.versions('1.0.0-rc.6',16)[1],'1.0.0fc78')
        self.assertEqual(mac_bundle.versions('1.0.0-rc.7',1)[1],'1.0.0fc79')
        self.assertEqual(mac_bundle.versions('1.0.0-beta.3',1)[1],'1.0.0b31')
        self.assertEqual(mac_bundle.versions('1.0.0',1),('1.0.0','1.0.0'))

    def test_no_wrapping_or_collisions(self):
        self.assertEqual(mac_bundle.versions('1.0.0-rc.18',1)[1],'1.0.0fc255')
        for version,build in [('1.0.0-rc.18',2),('1.0.0-rc.6',17),('1.0.0-rc.5',13),
                              ('1.0.0-rc.6',True),('1.0.0-rc.6',0),('1.0.0-rc',1)]:
            with self.subTest(version=version,build=build),self.assertRaises(ValueError):
                mac_bundle.versions(version,build)

    def test_current_manifest_has_a_valid_bundle_number(self):
        manifest=json.loads((ROOT/'manifest.json').read_bytes())
        mac_bundle.versions(manifest['version'],manifest['build'])

if __name__=='__main__':unittest.main()
