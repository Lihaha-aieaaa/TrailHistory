"""Scope updates use disposable installs, local bare archives and synthetic hooks."""
import contextlib,importlib.util,io,json,os,subprocess,sys,time,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_projects

class ScopeUpdate(unittest.TestCase):
    def setUp(self):
        case=test_projects.Projects()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.case=case
        self.cmd=case.cmd
        self.store=case.store
        self.path=self.store/'settings.json'
        self.root=case.first
        self.archive=self.store/'history.git'
        self.scripts=self.root/'scripts'
        self.scripts.mkdir()
        (self.scripts/'new.py').write_text('value=2')
        self.add=['--add-scope','scripts']

    def preview(self,*args,name='default'):
        return json.loads(self.cmd('projects','update',name,*args,'--dry-run','--json'))

    def apply(self,*args,name='default',token=None,fail=False):
        if token is None:token=self.preview(*args,name=name)['selection_check']
        result=self.cmd('projects','update',name,*args,'--apply','--selection-check',token,'--json',fail=fail)
        if not fail:return json.loads(result)

    def git(self,*args):
        return r.git(*args,repo=self.archive)

    def load(self):
        spec=importlib.util.spec_from_file_location('temporary_recorder',self.store/'recorder.py')
        project=importlib.util.module_from_spec(spec)
        sys.modules[spec.name]=project
        self.addCleanup(sys.modules.pop,spec.name,None)
        spec.loader.exec_module(project)
        return project

    def test_preview_is_read_only_and_checks_only_explicit_metadata(self):
        other=self.root/'untouched'
        other.mkdir()
        project=self.load()
        before=set(self.store.iterdir())
        original=Path.lstat
        def check(path):
            if path.is_relative_to(self.root):self.assertIn(path,(self.root,self.root/'src',self.scripts))
            return original(path)
        with (patch.object(os,'scandir',side_effect=AssertionError),patch.object(project,'inventory',side_effect=AssertionError),
              patch.object(project,'write',side_effect=AssertionError),patch.object(project,'git',side_effect=AssertionError),
              patch.object(Path,'lstat',check),contextlib.redirect_stdout(io.StringIO()) as result):
            project.extension('projects').main(project,['update','default',*self.add,'--dry-run','--json'])
        self.assertEqual(before,set(self.store.iterdir()))
        summary=json.loads(result.getvalue())
        self.assertFalse(summary['applied'])
        self.assertEqual(summary['added'],['scripts'])
        self.assertEqual(summary['retained'],['src'])
        self.assertNotIn(str(self.root),result.getvalue())
        self.assertNotIn('new.py',result.getvalue())
        self.assertNotIn('untouched',result.getvalue())

    def test_exact_replacement_preserves_history_and_real_deletions(self):
        head=self.git('rev-parse','main')
        args=['--scope','scripts']
        self.assertEqual(self.apply(*args)['removed'],['src'])
        self.assertEqual(json.loads(self.cmd('projects','list','--json'))[0]['files'],0)
        self.assertEqual(self.git('rev-parse','main'),head)
        (self.root/'src/main.py').write_text('not selected')
        self.cmd('--project','default','capture')
        self.assertEqual(self.git('show','main:src/main.py'),'x=1')
        self.assertEqual(self.git('diff','--name-only',head,'main'),'scripts/new.py')
        (self.store/'files.json').write_bytes(b'{')
        (self.scripts/'new.py').unlink()
        self.cmd('--project','default','capture')
        self.assertEqual(self.git('ls-tree','-r','--name-only','main'),'src/main.py')
        self.assertEqual(self.git('rev-list','--count','main'),'3')

    def test_reselected_missing_path_reconciles_once_without_rescanning_peers(self):
        self.apply('--scope','scripts')
        self.cmd('--project','default','capture')
        prior=self.git('rev-parse','main')
        (self.root/'src/main.py').unlink()
        self.cmd('--project','default','capture')
        self.assertEqual(self.git('rev-parse','main'),prior)
        self.assertEqual(self.git('show','main:src/main.py'),'x=1')
        self.apply('--add-scope','src')
        project=self.load()
        with patch.object(project,'git',wraps=project.git) as git,patch.object(project,'read_selected',side_effect=AssertionError):
            project.snapshot('filesystem','local','change')
            self.assertIsNone(project.snapshot('filesystem','local','change'))
            self.assertEqual(sum(c.args[0]=='ls-tree' for c in git.call_args_list),1)
        self.assertEqual(self.git('diff','--name-status',prior,'main'),'D\tsrc/main.py')
        self.assertEqual(self.git('ls-tree','-r','--name-only','main'),'scripts/new.py')
        self.cmd('--project','default','capture')
        self.assertEqual(self.git('rev-list','--count','main'),'3')

    def test_extension_and_exclusions_survive_removal_and_readdition(self):
        (self.root/'src/guide.md').write_text('synthetic')
        self.apply(*self.add,'--extension','.md','--exclude-file','src/main.py')
        self.cmd('--project','default','capture')
        self.assertEqual(self.git('show','main:src/guide.md'),'synthetic')
        self.apply('--remove-scope','src')
        self.apply('--add-scope','src','--remove-extension','.md','--exclude-file','src/other.py')
        self.assertEqual(r.read(self.path)['excluded_files'],['src/main.py','src/other.py'])
        head=self.git('rev-parse','main')
        (self.root/'src/guide.md').write_text('excluded')
        (self.root/'src/main.py').write_text('excluded')
        self.cmd('--project','default','capture')
        self.assertEqual(self.git('rev-parse','main'),head)
        self.assertEqual(self.git('show','main:src/guide.md'),'synthetic')

    def test_top_level_file_type_and_idempotent_update(self):
        path=self.root/'notes.md'
        path.write_text('new notes')
        args=['--add-scope',path.name,'--extension','.md']
        token=self.preview(*args)['selection_check']
        path.rename(self.root/'earlier.md')
        path.mkdir()
        self.apply(*args,token=token,fail=True)
        path.rmdir()
        (self.root/'earlier.md').rename(path)
        self.apply(*args)
        before=self.path.read_bytes()
        self.assertFalse(self.apply(*args)['changed'])
        self.assertEqual(before,self.path.read_bytes())
        self.cmd('--project','default','capture')
        self.assertEqual(self.git('show','main:notes.md'),'new notes')

    def test_selection_requires_matching_options_identity_and_settings(self):
        before=self.path.read_bytes()
        token=self.preview(*self.add)['selection_check']
        for args in (['--scope','scripts'],[*self.add,'--extension','.md'],[*self.add,'--exclude-file','src/main.py']):
            self.apply(*args,token=token,fail=True)
        self.scripts.rename(self.root/'original')
        self.scripts.mkdir()
        self.apply(*self.add,token=token,fail=True)
        self.assertEqual(self.path.read_bytes(),before)
        token=self.preview(*self.add)['selection_check']
        r.write(self.path,dict(r.read(self.path),deepseek=True))
        self.apply(*self.add,token=token,fail=True)
        self.assertTrue(r.read(self.path)['deepseek'])
        token=self.preview(*self.add)['selection_check']
        self.root.rename(self.case.root/'old')
        self.scripts.mkdir(parents=True)
        (self.root/'src').mkdir()
        self.apply(*self.add,token=token,fail=True)

    def test_invalid_paths_empty_selection_and_missing_tokens(self):
        before=self.path.read_bytes()
        (self.root/'private').mkdir()
        (self.root/'unsupported.txt').touch()
        for args in (['--scope','../garden two'],['--scope','private'],['--scope','unsupported.txt'],
                     ['--scope','src/main.py'],['--remove-scope','src'],['--scope','src',*self.add],
                     ['--exclude-file','../outside.py'],['--exclude-file','scripts/new.py'],
                     ['--add-scope','scripts','--remove-scope','scripts'],['--remove-extension','.java']):
            self.cmd('projects','update','default',*args,'--dry-run',fail=True)
        self.cmd('projects','update','default',*self.add,'--apply',fail=True)
        self.cmd('projects','update','default',*self.add,fail=True)
        self.assertEqual(self.path.read_bytes(),before)

    @unittest.skipIf(os.name=='nt','Unprivileged symlink creation is unavailable on some Windows hosts')
    def test_link_substitution_and_exclusion_escape(self):
        token=self.preview(*self.add)['selection_check']
        self.scripts.rename(self.root/'old')
        self.scripts.symlink_to(self.root/'old',target_is_directory=True)
        self.apply(*self.add,token=token,fail=True)
        (self.root/'src/link').symlink_to(self.case.second,target_is_directory=True)
        self.cmd('projects','update','default','--exclude-file','src/link/src/main.py','--dry-run',fail=True)
        self.assertEqual(r.read(self.path)['scope'],['src'])

    def test_secondary_isolation_paused_archived_and_hook_preservation(self):
        self.case.add()
        name='second'
        first=self.path.read_bytes()
        base=self.case.other
        root=self.case.second
        (root/'scripts').mkdir()
        hooks=root/'.codex/hooks.json'
        (base/'prompts.disabled').touch()
        r.write(base/'sources.enabled',{'kimi':123})
        self.cmd('--project',name,'pause')
        saved={p:p.read_bytes() for p in (base/'prompts.disabled',base/'sources.enabled',base/'paused',hooks,base/'last.json')}
        result=self.apply(*self.add,name=name)
        self.assertTrue(result['paused'])
        for p,data in saved.items():self.assertEqual(p.read_bytes(),data)
        self.cmd('projects','archive',name)
        result=self.apply('--remove-scope','src',name=name)
        self.assertTrue(result['paused'] and result['archived'])
        self.assertEqual(self.path.read_bytes(),first)
        self.assertFalse(hooks.exists())
        cfg=r.read(self.store/'projects.json')[name]
        self.assertTrue(cfg['deepseek'] and cfg['codex'] and cfg['paused_before_archive'])
        self.assertEqual(cfg['scope'],['scripts'])

    def test_stale_hook_snapshot_and_reader_do_not_resume_after_round_trip(self):
        old=self.load()
        reader=old.extension('sources').Reader(old,self.case.root/'fake-client')
        access=old.extension('client_access')
        old_digest=access.scope_digest(old.CFG)
        self.apply('--scope','scripts')
        self.apply('--scope','src')
        self.assertNotEqual(old_digest,access.scope_digest(r.read(self.path)))
        event=dict(cwd=str(self.root/'src'),hook_event_name='UserPromptSubmit',prompt='stale',
                   session_id='one',turn_id='two')
        with patch.object(old,'record',side_effect=AssertionError),patch.object(old,'inventory',side_effect=AssertionError):
            old.extension('projects').deliver(old,old.extension('adapters'),'codex',event)
            with self.assertRaises(ValueError):old.snapshot('filesystem','local','change')
            with self.assertRaises(ValueError):reader.poll()
            with self.assertRaises(ValueError):reader.capture()
        self.assertFalse((self.store/'links').exists())

    def test_protection_cannot_be_silently_disabled_by_removal_or_exclusion(self):
        project=self.load()
        protected=self.root/'src/example.dat'
        protected.write_bytes(b'guard fixture')
        manager=project.extension('file_guard').Manager(project,'en')
        with patch.object(project.extension('owner_check'),'verify',return_value=True):
            manager.protect(protected,object())
        previous=(self.store/'file-guard/items.json').read_bytes()
        self.apply('--scope','src','--scope','scripts')
        for args in (['--remove-scope','src'],['--exclude-file','src/EXAMPLE.dat']):
            self.cmd('projects','update','default',*args,'--dry-run',fail=True)
        self.assertEqual(previous,(self.store/'file-guard/items.json').read_bytes())
        self.assertEqual(r.read(self.path)['scope'],['scripts','src'])

    def test_unicode_aliases_and_lost_source_fail_before_apply(self):
        names=['café','cafe\u0301']
        for name in names:(self.root/name).mkdir(exist_ok=True)
        self.cmd('projects','update','default','--add-scope',names[0],'--add-scope',names[1],'--dry-run',fail=True)
        token=self.preview(*self.add)['selection_check']
        self.scripts.rename(self.root/'moved')
        self.apply(*self.add,token=token,fail=True)
        self.assertEqual(r.read(self.path)['scope'],['src'])

    def test_concurrent_settings_change_is_not_overwritten(self):
        token=self.preview(*self.add)['selection_check']
        project=self.load()
        update=project.extension('scope_update')
        inspect=update.inspect
        def changed(*args):
            result=inspect(*args)
            r.write(self.path,dict(r.read(self.path),deepseek=True))
            return result
        with patch.object(update,'inspect',changed),self.assertRaises(ValueError):
            project.extension('projects').main(project,['update','default',*self.add,'--apply','--selection-check',token])
        self.assertTrue(r.read(self.path)['deepseek'])
        self.assertEqual(r.read(self.path)['scope'],['src'])

    def test_active_cleaner_blocks_scope_change_until_safe_retry(self):
        before=self.path.read_bytes()
        token=self.preview(*self.add)['selection_check']
        project=self.load()
        with project.extension('redactions').worker_lock(project):
            self.apply(*self.add,token=token,fail=True)
            self.assertEqual(before,self.path.read_bytes())
        self.assertTrue(self.apply(*self.add,token=token)['applied'])

    def test_atomic_write_failure_keeps_previous_policy_and_history(self):
        before=self.path.read_bytes()
        head=self.git('rev-parse','main')
        token=self.preview(*self.add)['selection_check']
        project=self.load()
        with patch.object(project.host,'status_io',side_effect=OSError('write failed')),self.assertRaises(ValueError):
            project.extension('projects').main(project,['update','default',*self.add,'--apply','--selection-check',token])
        self.assertEqual(before,self.path.read_bytes())
        self.assertEqual(head,self.git('rev-parse','main'))
        self.assertFalse(list(self.store.glob('*.new')))

    def test_live_watch_adopts_shrink_and_growth_without_restarting(self):
        self.case.add()
        extra=self.case.second/'scripts'
        extra.mkdir()
        (extra/'second.py').write_text('value=3')
        worker=subprocess.Popen([sys.executable,'-IB',self.store/'recorder.py','watch'],cwd=self.case.root)
        def wait(check):
            end=time.monotonic()+18
            while time.monotonic()<end:
                self.assertIsNone(worker.poll())
                if check():return
                time.sleep(.15)
            self.fail('Watcher did not observe the selected changes')
        try:
            wait(lambda:r.read(self.store/'heartbeat.json',{}).get('pid')==worker.pid)
            wait(lambda:r.read(self.case.other/'heartbeat.json',{}).get('pid'))
            child=r.read(self.case.other/'heartbeat.json')['pid']
            self.apply('--scope','scripts')
            self.apply(*self.add,name='second')
            (self.root/'src/main.py').write_text('out of scope')
            wait(lambda:'scripts/new.py' in r.read(self.store/'files.json',{}))
            wait(lambda:'scripts/second.py' in r.read(self.case.other/'files.json',{}))
            self.assertEqual(child,r.read(self.case.other/'heartbeat.json')['pid'])
            self.assertEqual(self.git('show','main:src/main.py'),'x=1')
            self.assertEqual(self.git('show','main:scripts/new.py'),'value=2')
            head=self.git('rev-parse','main')
            (self.root/'src/main.py').unlink()
            self.apply('--add-scope','src')
            # No file stamp differs from files.json. The scope change itself must wake capture.
            wait(lambda:r.read(self.store/'last.json',{}).get('head')!=head)
            self.assertEqual(self.git('diff','--name-status',head,'main'),'D\tsrc/main.py')
            self.assertIsNone(worker.poll())
        finally:
            (self.store/'stop.request').touch()
            try:worker.wait(timeout=8)
            except subprocess.TimeoutExpired:
                worker.terminate()
                worker.wait(timeout=5)
