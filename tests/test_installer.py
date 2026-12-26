import importlib.util,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import recorder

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
        with patch.dict(os.environ,HOME=str(self.root)):spec.loader.exec_module(self.app)
        project=self.root/'game'
        self.hook=project/'.codex/hooks.json'
        self.hook.parent.mkdir(parents=True)
        self.old=b'{"hooks":{"Stop":[{"hooks":[]}]},"extra":true}'
        self.hook.write_bytes(self.old)
        (project/'model.js').write_text('let a=42;')
        self.args=['setup.py','install',str(project),'--scope','model.js','--codex','--scanner',str(recorder.SCANNER)]
    def test_bad_bootstrap(self):
        a=self.app
        with patch.object(a,'active',return_value=False),patch.object(a,'launch',side_effect=RuntimeError('fault')),patch.object(sys,'argv',self.args):
            with self.assertRaisesRegex(RuntimeError,'fault'):a.main()
        self.assertEqual(self.old,self.hook.read_bytes())
        self.assertFalse(a.binary.is_symlink() or a.plist.exists() or a.base.exists())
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
            cleanup=project.extension('cleanup')
            cleanup.run(project,'clear',key)
            with patch.object(project.host,'remove_tree',side_effect=PermissionError('readonly')):
                with self.assertRaises(PermissionError):cleanup.run(project,'undo',key)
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
