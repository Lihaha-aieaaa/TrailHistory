"""Per-project capture choices, using synthetic projects and temporary archives."""
import contextlib,io,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import dashboard,launcher,languages,projects,recorder as r,scope,test_installer,test_projects

class CaptureOptions(unittest.TestCase):
    def fixture(self,case):
        case.setUp()
        self.addCleanup(case.doCleanups)
        return case

    def isolated_home(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home=patch.object(r,'HOME',Path(temporary.name).resolve())
        home.start()
        self.addCleanup(home.stop)
        return r.HOME

    def test_validated_extensions(self):
        allowed=['.java','.kt','.kts','.rb','.php','.sql','.md','.yaml','.yml']
        self.assertEqual(scope.extra_suffixes({}),frozenset())
        result=scope.extra_suffixes(dict(extensions=allowed+['.java']))
        self.assertIsInstance(result,frozenset)
        self.assertEqual(result,set(allowed))
        for values in [None,'.md',{'x':1},['.java',None],[['.md']],['.env'],['.JSON'],['.*'],['.py'],['../example']]:
            with self.subTest(values=values),self.assertRaises(ValueError) as error:
                scope.extra_suffixes(dict(extensions=values))
            self.assertNotIn('example',str(error.exception))

    def test_install_and_upgrade_preserve_choices(self):
        case=self.fixture(test_installer.Installer())
        root=case.root/'game'
        (root/'Main.java').write_text('class Main {}')
        (root/'guide.md').write_text('one')
        case.setup_cli(*case.args[1:],'--scope','Main.java','--extension','.java','--no-prompts','--no-start')
        app=case.app
        self.assertEqual(set(r.read(app.base/'files.json')),{'model.js','Main.java'})
        self.assertEqual((app.base/'prompts.disabled').read_bytes(),b'')
        installed=app.loader()
        self.assertEqual(installed.CFG['extensions'],['.java'])
        self.assertNotIn('no_prompts',installed.CFG)
        head=installed.head()
        r.write(app.base/'settings.json',dict(installed.CFG,version='1.0.0-rc.5'))
        app.upgrade()
        current=app.loader()
        self.assertEqual(current.head(),head)
        self.assertEqual(current.CFG['extensions'],['.java'])
        self.assertTrue((app.base/'prompts.disabled').is_file())
        self.assertFalse(current.allowed('guide.md'))
        with patch.dict(current.CFG,include_top=True):
            self.assertFalse(current.allowed('unselected.java'))
            self.assertFalse(current.allowed('other/Main.java'))

    def test_upgrade_does_not_opt_legacy_projects_into_new_types(self):
        case=self.fixture(test_installer.Installer())
        folder=case.root/'game/src'
        folder.mkdir()
        (folder/'main.py').write_text('x=1')
        (folder/'Main.java').write_text('class Main {}')
        (folder/'notes.md').write_text('example')
        case.setup_cli(*case.args[1:],'--scope','src','--no-start')
        app=case.app
        before=app.loader()
        r.write(app.base/'settings.json',dict(before.CFG,version='1.0.0-rc.5'))
        head=before.head()
        app.upgrade()
        after=app.loader()
        self.assertEqual(after.head(),head)
        self.assertNotIn('extensions',after.CFG)
        self.assertEqual(set(after.inventory()),{'model.js','src/main.py'})
        self.assertFalse((after.HOME/'prompts.disabled').exists())
        self.assertFalse((after.HOME/'prompts.since').exists())

    def test_later_sync_refuses_a_local_only_prompt_anywhere_in_history(self):
        case=self.fixture(test_installer.Installer())
        case.setup_cli(*case.args[1:],'--no-start')
        app=case.app
        installed=app.loader()
        self.assertFalse(installed.scope.has_local_only_prompts(installed))
        installed.record('codex',dict(cwd=str(installed.ROOT),session_id='example',turn_id='one',
                                      hook_event_name='UserPromptSubmit',prompt='仅检查排序，请勿上传'))
        self.assertIn('scope=local_only',installed.git('log','-1','--format=%s','main'))
        (installed.ROOT/'model.js').write_text('let a=43;')
        installed.snapshot('filesystem','local','change')
        current=installed.head()
        self.assertNotIn('scope=local_only',installed.git('log','-1','--format=%s','main'))
        settings=(app.base/'settings.json').read_bytes()
        with patch.object(app.remote,'configure'),patch.object(app.remote,'empty') as probe:
            with self.assertRaisesRegex(SystemExit,'Archive contains local-only prompts. Cannot enable remote sync.'):
                app.upgrade(github='example/fixture')
            probe.assert_not_called()
        self.assertEqual((app.base/'settings.json').read_bytes(),settings)
        self.assertEqual(installed.head(),current)
        self.assertFalse((app.base/'maintenance').exists() or (app.base/'paused').exists())

    def test_add_extensions_are_explicit_and_scoped(self):
        case=self.fixture(test_projects.Projects())
        for folder in (case.first,case.second):
            for item in ('src/guide.md','src/app.kt','src/Main.java','src/build.kts','src/omit.md',
                         'src/.hidden.md','src/private.md','src/other.yml','root.md'):
                (folder/item).write_text('example')
        case.cmd('projects','add','second',case.second,'--scope','src','--extension','.env',fail=True)
        self.assertFalse(case.other.exists())
        case.cmd('projects','add','second',case.second,'--scope','src','--extension','.md','--extension','.kt',
                 '--extension','.kt','--exclude-file','src/omit.md','--no-prompts')
        self.assertEqual(set(r.read(case.other/'files.json')),{'src/main.py','src/guide.md','src/app.kt'})
        rows=json.loads(case.cmd('projects','list','--json'))
        self.assertEqual([row['extensions'] for row in rows],[[],['.kt','.md']])
        self.assertEqual([row['promptRecording'] for row in rows],[True,False])
        self.assertEqual((case.other/'prompts.disabled').read_bytes(),b'')
        case.cmd('--project','default','capture')
        self.assertEqual(set(r.read(case.store/'files.json')),{'src/main.py'})
        cfg=r.read(case.store/'projects.json')
        cfg['second']['extensions']=['untrusted value']
        r.write(case.store/'projects.json',cfg)
        payload=case.cmd('projects','list','--json')
        self.assertNotIn('untrusted value',payload)
        self.assertEqual(json.loads(payload)[1]['state'],'attention')
        self.assertEqual(json.loads(payload)[1]['extensions'],[])

    def test_prompt_toggle_is_local_persistent_and_keeps_history(self):
        case=self.fixture(test_projects.Projects())
        case.add()
        case.event(case.second,'codex','before',prompt='retained marker')
        before=r.read(case.other/'last.json')
        original=(case.store/'projects.json').read_bytes()
        def change(*args,**kw):return case.cmd('--project','second','prompts',*args,**kw)
        self.assertIn('on',change().split())
        self.assertIn('on',case.cmd('prompts').split())
        change('--on','--off',fail=True)
        case.cmd('prompts','--off',fail=True)
        for _ in range(2):self.assertIn('off',change('--off').split())
        self.assertIn('off',change().split())
        self.assertEqual(before,r.read(case.other/'last.json'))
        self.assertFalse((case.store/'prompts.disabled').exists())
        case.event(case.second,'codex','blocked',prompt='omitted marker')
        case.event(case.first,'codex','parallel',prompt='parallel marker')
        self.assertIn('parallel marker',r.git('log','--format=%B','main',repo=case.store/'history.git'))
        case.cmd('projects','archive','second')
        self.assertIn('off',change().split())
        change('--on',fail=True)
        case.cmd('projects','restore','second')
        self.assertIn('off',change().split())
        self.assertFalse((case.other/'prompts.since').exists())
        self.assertIn('on',change('--on').split())
        cutoff=r.read(case.other/'prompts.since')
        self.assertGreater(cutoff['ms'],0)
        self.assertIn('on',change('--on').split())
        self.assertEqual(r.read(case.other/'prompts.since'),cutoff)
        self.assertFalse((case.other/'prompts.disabled').exists())
        case.event(case.second,'codex','after',prompt='resumed marker')
        log=r.git('log','--format=%B','main',repo=case.other/'history.git')
        self.assertIn('retained marker',log)
        self.assertIn('resumed marker',log)
        self.assertNotIn('omitted marker',log)
        self.assertEqual(original,(case.store/'projects.json').read_bytes())

    def test_prompt_marker_never_follows_links_or_reads_payload(self):
        home=self.isolated_home()
        marker=home/'prompts.disabled'
        other=home/'outside'
        try:marker.symlink_to(other)
        except OSError as exc:
            if isinstance(exc,PermissionError) or getattr(exc,'winerror',None)==1314:
                self.skipTest('No symlink privileges')
            raise
        with patch.object(r,'lock',wraps=r.lock) as lock:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                projects.prompts(r,SimpleNamespace(on=False,off=False))
                projects.prompts(r,SimpleNamespace(on=False,off=True))
            self.assertEqual(output.getvalue().split().count('off'),2)
            self.assertEqual([c.args for c in lock.call_args_list],[('readers.lock',),('capture.lock',)])
            self.assertFalse(other.exists())
            self.assertTrue(marker.is_symlink())

    def test_failed_resume_keeps_prompt_recording_off(self):
        home=self.isolated_home()
        projects.set_prompts(r,False)
        with patch.object(r,'write',side_effect=OSError('read only')),self.assertRaises(OSError):
            projects.set_prompts(r,True)
        self.assertTrue((home/'prompts.disabled').is_file())
        self.assertFalse((home/'prompts.since').exists())

    def test_missing_project_warning_uses_only_local_diagnostic(self):
        home=self.isolated_home()
        with patch.object(r,'inventory',side_effect=AssertionError):
            for reason in ('project directory replaced','project not accessible or wrong root','other failure'):
                r.write(home/'watch.issue',dict(time=1234567890,problem=reason))
                row=projects.overview(r,{})[0]
                self.assertEqual(row['rootUnavailable'],reason!='other failure')
                self.assertNotIn(reason,json.dumps(row))
            (home/'paused').touch()
            self.assertFalse(projects.overview(r,{})[0]['rootUnavailable'])

    def test_overview_exposes_only_valid_isolation_counts(self):
        home=self.isolated_home()
        for value,expected in [(3,3),(True,0),(-1,0),('arbitrary marker',0),(None,0)]:
            r.write(home/'capture.issue',dict(time=1234567890,isolated=value,problem='arbitrary marker'))
            row=projects.overview(r,{})[0]
            self.assertTrue(row['captureBlocked'])
            self.assertEqual(row['isolated'],expected)
            self.assertNotIn('arbitrary marker',json.dumps(row))

    def test_picker_filters_cached_names_without_a_second_walk(self):
        case=self.fixture(test_installer.Installer())
        root=case.root/'game'
        for name in ('README.MD','Main.java','pnpm-lock.yaml','private.md','.hidden.md','unknown.xml'):
            (root/name).write_text('example')
        (root/'src').mkdir()
        (root/'src/other.java').write_text('example')
        optional={}
        original=Path.stat
        probes=[]
        def observe(path,*args,**kwargs):
            if root in path.parents:probes.append(path)
            return original(path,*args,**kwargs)
        with patch.object(Path,'stat',observe):
            base=launcher.choices(root,optional)
        self.assertEqual(probes.count(root/'README.MD'),1)
        self.assertNotIn(root/'src/other.java',probes)
        self.assertEqual(base,[('model.js',False),('pnpm-lock.yaml',False),('src',True)])
        self.assertEqual(optional,{'README.MD':'.md','Main.java':'.java'})
        with patch.object(Path,'iterdir',side_effect=AssertionError):
            self.assertEqual(dashboard.capture_rows(base,optional,[]),base)
            self.assertEqual(dashboard.capture_rows(base,optional,['.java']),[('Main.java',False),*base])
            self.assertEqual(dashboard.capture_rows(base,optional,['.md']),[('README.MD',False),*base])
        self.assertEqual(dashboard.capture_args(True,[]),[])
        self.assertEqual(dashboard.capture_args(False,['.kt','.md']),['--no-prompts','--extension=.kt','--extension=.md'])

    def test_capture_labels_have_local_translations(self):
        for key in ('记录筛查后的提示词','更多文件类型','开启提示词记录…','关闭提示词记录…','部分留档 · 已隔离 {count} 个文件',dashboard.PROMPT_NOTICE):
            with self.subTest(key=key):
                self.assertIn(key,languages.DESKTOP)
                self.assertNotRegex(languages.translate('en',key),r'[一-鿿]')
