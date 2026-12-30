import importlib.util,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import recorder
from test_segments import interactive,old_reset

class Installer(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()
        src=Path(__file__).resolve().parent/'dist/TrailHistory/setup.py'
        if not src.is_file():src=Path(__file__).resolve().parent/'setup.py'
        spec=importlib.util.spec_from_file_location('installer',src)
        self.app=importlib.util.module_from_spec(spec)
        mask=os.umask(0o077)
        self.addCleanup(os.umask,mask)
        profile=dict(HOME=str(self.root),USERPROFILE=str(self.root))
        if os.name=='nt':
            profile.update(APPDATA=str(self.root/'AppData/Roaming'),LOCALAPPDATA=str(self.root/'AppData/Local'))
        account=patch.dict(os.environ,profile)
        account.start()
        self.addCleanup(account.stop)
        spec.loader.exec_module(self.app)
        project=self.root/'game'
        self.hook=project/'.codex/hooks.json'
        self.hook.parent.mkdir(parents=True)
        self.old=b'{"hooks":{"Stop":[{"hooks":[]}]},"extra":true}'
        self.hook.write_bytes(self.old)
        (project/'model.js').write_text('let a=42;')
        self.args=['setup.py','install',str(project),'--scope','model.js','--codex','--scanner',str(recorder.SCANNER)]

    def test_installer_profile_is_private_to_each_fixture(self):
        self.assertEqual(self.app.home,self.root)
        self.assertEqual(Path.home(),self.root)
        self.assertEqual(Path(os.environ.get('USERPROFILE','')),self.root)

    def test_upgrade_preserves_utf8_settings_on_a_non_utf8_system(self):
        project=(self.root/'game').rename(self.root/'项目')
        self.setup_cli('install',str(project),*self.args[3:],'--no-start')
        settings=self.app.base/'settings.json'
        cfg=json.loads(settings.read_bytes())
        settings.write_text(json.dumps(cfg,ensure_ascii=False),encoding='utf-8')
        read_text=Path.read_text
        def legacy_default(path,*args,**kwargs):
            if path==settings and not args and not kwargs.get('encoding'):kwargs['encoding']='cp1252'
            return read_text(path,*args,**kwargs)
        with patch.object(Path,'read_text',legacy_default):self.app.upgrade()
        self.assertEqual(self.app.loader().ROOT,project)

    def test_health_waits_for_new_worker_without_rehashing_at_every_poll(self):
        app=self.app
        app.base.mkdir(parents=True)
        row=dict(time=12,version=recorder.VERSION,pid=os.getpid(),build='stale')
        beats=[row]*4+[dict(row,build='current')]
        with patch.object(recorder,'build_id',return_value='current') as build,patch.object(
                recorder,'read',side_effect=beats),patch.object(app.time,'sleep'):
            app.health(recorder,10)
            build.assert_called_once()

    def test_initial_empty_scope(self):
        app=self.app
        base=self.root/'game'
        (base/'src').mkdir()
        args=self.args[:4]+['src','--no-start','--scanner',str(recorder.SCANNER)]
        with patch.object(sys,'argv',args):app.main()
        r=app.loader()
        self.assertEqual(r.read(r.HOME/'files.json'),{})
        self.assertEqual(r.git('rev-list','--count','main'),'1')
        self.assertTrue((r.HOME/'latest.html').is_file())
        self.assertIsNone(r.snapshot('filesystem','local','change'))
    def test_bad_bootstrap(self):
        a=self.app
        with patch.object(a,'active',return_value=False),patch.object(a,'launch',side_effect=RuntimeError('fault')),patch.object(sys,'argv',self.args):
            with self.assertRaisesRegex(RuntimeError,'fault'):a.main()
        self.assertEqual(self.old,self.hook.read_bytes())
        self.assertFalse(a.binary.is_symlink() or a.plist.exists() or a.base.exists())
    def test_linux_menu_rollback_and_foreign_entry(self):
        from contextlib import ExitStack
        from types import SimpleNamespace
        startup=recorder.extension('startup')
        base=self.root/'.local/share/trail-history'
        base.mkdir(parents=True)
        python=base.with_name('trail-history-tools')/'python/bin/python3'
        r=SimpleNamespace(BASE=base,CFG={'python':str(python)},host=recorder.host,read=recorder.read,extension=recorder.extension)
        with patch.object(sys,'platform','linux'),patch.dict(os.environ,XDG_DATA_HOME=str(self.root/'xdg')):
            entry,_=startup.entry(self.root,python,base,desktop=True)
            with ExitStack() as tx:
                startup.shortcut(r,self.root,tx)
                self.assertIn('launcher.py',entry.read_text())
                self.assertTrue((base/'TrailHistory.png').exists())
            self.assertFalse(entry.exists() or (base/'TrailHistory.png').exists() or (base/'desktop-entry.json').exists())
            entry.write_text('unrelated')
            with ExitStack() as tx:
                for remove in (False,True):startup.shortcut(r,self.root,tx,remove=remove)
            self.assertEqual(entry.read_text(),'unrelated')
    def test_upgrade_defers_while_redaction_worker_owns_a_project(self):
        a=self.app
        with patch.object(sys,'argv',self.args+['--no-start']):a.main()
        r=a.loader()
        original=a.runtime.read_bytes()
        with r.host.locked(a.base/'redacting.lock',timeout=0),self.assertRaisesRegex(SystemExit,'清洗'):
            a.upgrade()
        self.assertFalse((a.base/'maintenance').exists())
        self.assertFalse((a.base/'paused').exists())
        self.assertEqual(original,a.runtime.read_bytes())
        a.upgrade()
    def test_upgrade_failure_and_space(self):
        a=self.app
        exe=self.root/'path with space'
        exe.symlink_to(sys.executable)
        with patch.object(sys,'executable',str(exe)),patch.object(sys,'argv',self.args+['--no-start']):a.main()
        subprocess.run([a.binary,'status'],check=True,capture_output=True)
        old=a.runtime.read_bytes()+b'\n# old\n'
        a.runtime.write_bytes(old)
        hooks=self.hook.read_bytes()
        with patch.object(a,'loader',side_effect=[a.loader(),RuntimeError('fault')]):
            with self.assertRaisesRegex(RuntimeError,'fault'):a.upgrade()
        self.assertEqual(a.runtime.read_bytes(),old)
        self.assertEqual(self.hook.read_bytes(),hooks)
        self.assertFalse((a.base/'paused').exists())
        a.upgrade()
        self.assertNotEqual(a.runtime.read_bytes(),old)
        a.uninstall(a.loader().CFG)
        self.assertEqual(json.loads(self.hook.read_bytes()),json.loads(self.old))
    def test_enable_claude_upgrade(self):
        a=self.app
        with patch.object(sys,'argv',self.args+['--no-start']):a.main()
        path=self.hook.parents[1]/'.claude/settings.local.json'
        codex=self.hook.read_bytes()
        path.parent.mkdir()
        path.write_text('{bad')
        with self.assertRaises(ValueError):a.upgrade(True)
        self.assertFalse(a.loader().CFG.get('claude'))
        path.write_text('{"permissions":{"allow":["Read"]}}')
        a.upgrade(True)
        a.upgrade(True)
        self.assertEqual(self.hook.read_bytes(),codex)
        self.assertEqual(len(json.loads(path.read_text())['hooks']['Stop']),1)
        a.uninstall(a.loader().CFG)
        self.assertEqual(json.loads(path.read_text()),{'permissions':{'allow':['Read']}})

    def test_bind_late_with_rollback(self):
        a=self.app
        with patch.object(sys,'argv',self.args+['--no-start']):a.main()
        before=(a.base/'settings.json').read_bytes()
        original=a.loader().head()
        repo='example/fixture'
        info=dict(id=72,private=True,visibility='private',full_name=repo,permissions={'push':True},archived=False)
        with patch.object(a.remote,'api',return_value=info),patch.object(a.remote,'executable',return_value='/tmp/Program Files/gh'):
            with self.assertRaises(RuntimeError):a.upgrade(github=repo,expected=73)
            with patch.object(a.remote,'empty',side_effect=ValueError('nonempty')),self.assertRaises(ValueError):
                a.upgrade(github=repo,expected=72)
            self.assertEqual(before,(a.base/'settings.json').read_bytes())
            with patch.object(a.remote,'empty'):a.upgrade(github=repo,expected=72)
        self.assertEqual(a.loader().CFG['repo_id'],72)
        self.assertEqual(a.loader().head(),original)
    def test_legacy_upgrade_uses_archived_types(self):
        a=self.app
        with patch.object(sys,'argv',self.args+['--no-start']):a.main()
        path=a.base/'settings.json'
        cfg=json.loads(path.read_bytes())
        cfg.pop('scope_types',None)
        cfg.update(version='0.7.0-beta.3')
        path.write_text(json.dumps(cfg))
        source=self.root/'game/model.js'
        source.unlink()
        source.mkdir()
        (source/'unrelated.py').write_text('foreign')
        before=path.read_bytes()
        with self.assertRaisesRegex(RuntimeError,'type'):a.upgrade()
        self.assertEqual(path.read_bytes(),before)
        (source/'unrelated.py').unlink()
        source.rmdir()
        source.write_text('x=2')
        a.upgrade()
        self.assertEqual(a.loader().CFG['scope_types'],{'model.js':'file'})

    def test_upgrade_finishes_committed_undo_with_new_platform_helpers(self):
        a=self.app
        with patch.object(sys,'argv',self.args+['--no-start']):a.main()
        primary=a.loader()
        other=self.root/'extra'
        other.mkdir()
        (other/'model.js').write_text('let a=1;')
        registry=primary.extension('projects')
        registry.main(primary,['add','second',str(other),'--scope','model.js'])
        secondary=registry.bind(primary,'second')
        saved=[]
        for project in (primary,secondary):
            (project.ROOT/'model.js').write_text('let a=2;')
            key=project.snapshot('filesystem','local','change')
            old_reset(project)
            with patch.object(project.host,'remove_tree',side_effect=PermissionError('readonly')):
                with self.assertRaises(PermissionError):interactive(project,'undo',key)
            self.assertEqual(project.read(project.HOME/'reset.json')['phase'],'committed')
            saved.append((project,key))
        # An interrupted undo should not require the broken installed helper to work first.
        with (a.base/'host.py').open('a') as f:
            f.write("\ndef remove_tree(path):raise PermissionError('old helper')\n")
        a.upgrade()
        for project,key in saved:
            self.assertEqual(project.head(),key)
            self.assertFalse((project.HOME/'reset.json').exists())
            self.assertFalse((project.HOME/'reset-stage').exists())
            self.assertEqual((project.ROOT/'model.js').read_text(),'let a=2;')

    def test_migration_uses_first_tree_even_if_legacy_inventory_widened(self):
        a=self.app
        with patch.object(sys,'argv',self.args+['--no-start']):a.main()
        path=a.base/'settings.json'
        cfg=json.loads(path.read_bytes())
        cfg.pop('scope_types')
        cfg['version']='0.7.0-beta.4'
        path.write_text(json.dumps(cfg))
        source=self.root/'game/model.js'
        source.unlink()
        source.mkdir()
        (source/'other.js').write_text('old data')
        old=a.loader()
        old.snapshot('filesystem','local','change')
        self.assertIn('model.js/other.js',old.read(old.HOME/'files.json'))
        with self.assertRaisesRegex((RuntimeError,ValueError),'type'):a.upgrade()
        self.assertEqual(json.loads(path.read_bytes()),cfg)
        self.assertFalse((a.base/'maintenance').exists())

    def setup_cli(self,*args):
        with patch.object(sys,'argv',['setup.py',*args]):self.app.main()

    def test_restore_allows_heartbeat_before_reenabling_capture(self):
        a=self.app
        with patch.object(a,'active',return_value=False),patch.object(a,'launch'),patch.object(a,'health'):
            self.setup_cli(*self.args[1:])
        with patch.object(a,'active',return_value=False):
            self.setup_cli('uninstall')
        prior=a.loader().head()
        hook=self.hook.read_bytes()
        def check_start(*args):
            self.assertFalse((a.base/'uninstalled').exists(),'watch rejects an uninstalled store')
            self.assertTrue((a.base/'paused').is_file())
            self.assertTrue((a.base/'maintenance').is_file())
            raise RuntimeError('no heartbeat')
        with patch.object(a,'active',return_value=False),patch.object(a,'launch'),patch.object(a,'health',side_effect=check_start):
            with self.assertRaisesRegex(RuntimeError,'no heartbeat'):self.setup_cli('restore')
        self.assertEqual(self.hook.read_bytes(),hook)
        self.assertTrue((a.base/'uninstalled').is_file())
        self.assertTrue((a.base/'paused').is_file())
        self.assertFalse((a.base/'maintenance').exists() or a.binary.is_symlink() or a.plist.exists())
        with patch.object(a,'active',return_value=False),patch.object(a,'launch'),patch.object(a,'health'):
            self.setup_cli('restore')
        self.assertFalse(any((a.base/f).exists() for f in ('maintenance','paused','uninstalled')))
        self.assertEqual(a.loader().head(),prior)
        self.assertTrue(a.plist.exists() and a.owned())

    def test_restore_respects_explicit_pause_and_skips_offline_reader_events(self):
        a=self.app
        self.setup_cli(*self.args[1:],'--no-start')
        r=a.loader()
        extra=self.root/'extra'
        extra.mkdir()
        (extra/'example.py').write_bytes(b'x = 1\n')
        r.extension('projects').main(r,['add','second',str(extra),'--scope','example.py','--sources'])
        child=r.extension('projects').bind(r,'second')
        (a.base/'paused').touch()
        self.setup_cli('uninstall')
        self.setup_cli('uninstall')
        import time
        cutoff=int(time.time()*1000)
        self.setup_cli('restore')
        self.assertTrue((a.base/'paused').is_file())
        self.assertFalse((child.HOME/'paused').exists())
        self.assertGreaterEqual(r.read(child.HOME/'resumed.json',{}).get('since',0),cutoff)
        self.assertFalse((a.base/'uninstalled').exists())
        self.assertEqual(r.git('rev-list','--count','main'),'1')
        self.assertEqual(child.git('rev-list','--count','main'),'1')

    def test_failed_autostart_restore_keeps_uninstalled_state_and_is_retryable(self):
        a=self.app
        self.setup_cli(*self.args[1:],'--no-start')
        self.setup_cli('uninstall')
        settings=a.base/'settings.json'
        cfg=json.loads(settings.read_bytes())
        cfg['autostart']=True
        settings.write_text(json.dumps(cfg))
        before=self.hook.read_bytes()
        with patch.dict(os.environ,XDG_CONFIG_HOME=str(self.root/'xdg')),patch.object(
                a.host,'background',side_effect=RuntimeError('failed startup')):
            with self.assertRaisesRegex(RuntimeError,'failed startup'):self.setup_cli('restore')
            self.assertTrue((a.base/'uninstalled').exists() and (a.base/'paused').exists())
            self.assertFalse((a.base/'maintenance').exists() or a.owned())
            self.assertFalse((self.root/'xdg/autostart/trail-history.desktop').exists())
            self.assertEqual(self.hook.read_bytes(),before)
        with patch.dict(os.environ,XDG_CONFIG_HOME=str(self.root/'xdg')),patch.object(a.host,'background') as start:
            self.setup_cli('restore')
            start.assert_called_once()
        self.assertTrue(a.owned())

    def test_legacy_uninstall_without_pause_intent_stays_paused(self):
        a=self.app
        self.setup_cli(*self.args[1:],'--no-start')
        self.setup_cli('uninstall')
        (a.base/'uninstalled').write_bytes(b'')
        self.setup_cli('restore')
        self.assertTrue(a.owned())
        self.assertTrue((a.base/'paused').is_file())
        self.assertFalse((a.base/'uninstalled').exists())

    def test_restore_skips_events_from_while_the_installation_was_off(self):
        import time
        a=self.app
        self.setup_cli(*self.args[1:],'--no-start')
        r=a.loader()
        extra=self.root/'other'
        extra.mkdir()
        (extra/'demo.py').write_bytes(b'x=1\n')
        projects=r.extension('projects')
        projects.main(r,['add','second',str(extra),'--scope','demo.py','--sources'])
        child=projects.bind(r,'second')
        reader=child.extension('sources').Reader
        fake=self.root/'client'
        where=reader(child,fake).paths['kimi-cli']
        self.setup_cli('uninstall')
        folder=where/'sessions'/'trial'
        wire=folder/'agents/main/wire.jsonl'
        wire.parent.mkdir(parents=True)
        index=where/'session_index.jsonl'
        index.write_text(json.dumps(dict(sessionId='trial',workDir=str(extra),sessionDir=str(folder)))+'\n')
        def append(turn,message):
            with wire.open('a') as f:
                print(json.dumps(dict(time=int(time.time()*1000),type='turn.prompt',origin={'kind':'user'},
                                      turnId=turn,input=message)),file=f)
        append('first','offline fixture')
        self.setup_cli('restore')
        append('second','active fixture')
        reader(child,fake).poll()
        log=child.git('log','--format=%B','main')
        self.assertIn('active fixture',log)
        self.assertNotIn('offline fixture',log)

    def test_full_bundle_repairs_individual_vault_components_with_rollback(self):
        import shutil
        a=self.app
        with patch.object(sys,'argv',self.args+['--no-start']):a.main()
        source=self.root/'complete'
        source.mkdir()
        for name in [*a.manifest['runtime'],'manifest.json','setup.py','LICENSE']:
            shutil.copyfile(a.src/name,source/name)
        incoming=source/'vault-libs-1'/'nacl'
        incoming.mkdir(parents=True)
        (incoming/'public.py').write_bytes(b'# correct module')
        (incoming/'utils.py').write_bytes(b'# utility')
        target=a.base/'vault-libs-1'/'nacl'
        target.mkdir(parents=True)
        (target/'utils.py').write_bytes(b'# broken')
        settings=(a.base/'settings.json').read_bytes()
        def offered():return a.updater.newer_bundle(a.base,source,a.manifest['version'])
        self.assertTrue(offered())
        with patch.object(a,'src',source):
            with patch.object(a,'loader',side_effect=[a.loader(),RuntimeError('fault')]):
                with self.assertRaisesRegex(RuntimeError,'fault'):a.upgrade()
            self.assertFalse((target/'public.py').exists())
            self.assertEqual((target/'utils.py').read_bytes(),b'# broken')
            a.upgrade()
        self.assertEqual((target/'public.py').read_bytes(),b'# correct module')
        self.assertEqual((target/'utils.py').read_bytes(),b'# utility')
        self.assertEqual((a.base/'settings.json').read_bytes(),settings)
        self.assertFalse(offered())
