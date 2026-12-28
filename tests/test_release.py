"""Check the staged runtime in the temporary test account."""
import json,os,sys,tempfile,unittest
from pathlib import Path
import recorder,update

class Release(unittest.TestCase):
    def test_manifest_agrees_with_the_runtime(self):
        manifest=json.loads((recorder.BASE/'manifest.json').read_bytes())
        self.assertTrue(update.version(manifest['version']))
        self.assertIs(type(manifest['build']),int)
        self.assertGreater(manifest['build'],0)
        self.assertEqual(manifest['build'],recorder.package_build())
        self.assertEqual(manifest['version'],recorder.VERSION)
        self.assertEqual(manifest['runtime'],list(recorder.RUNTIME))
        self.assertEqual(len(set(recorder.RUNTIME)),len(recorder.RUNTIME))

    def test_bundle_upgrades_rc5_build_12(self):
        with tempfile.TemporaryDirectory() as tmp:
            old=Path(tmp)
            previous=dict(version='1.0.0-rc.5',build=12)
            (old/'manifest.json').write_text(json.dumps(previous))
            self.assertTrue(update.newer_bundle(old,recorder.BASE,previous['version']))
            self.assertFalse(update.newer_bundle(recorder.BASE,old,recorder.VERSION))

    def test_fixture_does_not_use_the_developers_account(self):
        home=Path.home()
        self.assertEqual(home,recorder.BASE.parent)
        self.assertEqual(recorder.ROOT,home/'fixture')
        if sys.platform=='win32':
            for name in ('USERPROFILE','APPDATA','LOCALAPPDATA','TEMP','TMP'):
                self.assertTrue(Path(os.environ[name]).is_relative_to(home),name)
