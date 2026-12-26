import hashlib,io,json,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
import update

class Updates(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.version='0.7.0-beta.5'
        self.release=dict(tag_name='v'+self.version,draft=False,prerelease=False,
            assets=[dict(name=update.ASSET,size=42,digest='sha256:'+'a'*64,
               browser_download_url=f'https://github.com/{update.REPO}/releases/download/v{self.version}/{update.ASSET}')])
    def test_stable_channel_even_when_mislabeled(self):
        self.assertIsNone(update.candidate([self.release],'0.6.1'))
        self.assertIsNone(update.candidate([self.release],'0.7.0'))
        self.assertIsNone(update.candidate([self.release],self.version))
        self.assertEqual(update.candidate([self.release],'0.7.0-beta.4')[1],self.version)
    def test_never_stage_local_state_from_update(self):
        raw=io.BytesIO()
        with zipfile.ZipFile(raw,'w') as z:
            z.writestr('manifest.json',json.dumps(dict(version=self.version,runtime=['settings.json'])))
            for name in ('settings.json','setup.py','LICENSE'):z.writestr(name,'x')
        data=raw.getvalue()
        with self.assertRaises(ValueError):update.unpack(data,'sha256:'+hashlib.sha256(data).hexdigest(),self.version,self.path)
        self.assertFalse((self.path/'settings.json').exists())
    def test_offline_downgrade_and_reinstall(self):
        (self.path/'settings.json').write_text(json.dumps(dict(version=self.version,manual=True)))
        with patch.object(update.subprocess,'run') as run:
            for version in (self.version,'0.7.0-beta.4','invalid'):
                (self.path/'manifest.json').write_text(json.dumps(dict(version=version)))
                with self.assertRaises(ValueError):update.bundled(self.path,self.path)
            run.assert_not_called()
