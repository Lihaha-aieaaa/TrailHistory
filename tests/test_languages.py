"""Language choices are local. They must not translate project data or require a rescan."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import languages

class Languages(unittest.TestCase):
    def test_language_matrix_and_saved_preference(self):
        with tempfile.TemporaryDirectory() as tmp:
            pref=Path(tmp)/'preferences'/'lang'
            self.assertEqual(languages.read(pref),'zh')
            for code,sample in [('zh','打开时间线'),('zh-Hant','開啟時間軸'),('en','Open timeline')]:
                languages.save(pref,code)
                self.assertEqual(languages.read(pref),code)
                self.assertEqual(languages.translate(code,'打开时间线'),sample)
                self.assertEqual(languages.translate(code,'打开时间线.py'),'打开时间线.py')
                self.assertEqual(languages.translate(code,'Codex'),'Codex')
            original=pref.read_bytes()
            with self.assertRaises(ValueError):languages.save(pref,'../other')
            self.assertEqual(pref.read_bytes(),original)
            pref.write_bytes(b'garbage')
            self.assertEqual(languages.read(pref),'zh')

    def test_all_localized_templates_have_the_same_fields(self):
        from string import Formatter
        def fields(s):return sorted(k for _,k,_,_ in Formatter().parse(s) if k is not None)
        for section in (languages.DESKTOP,languages.WEB):
            self.assertGreater(len(section),48)
            for key,(en,tw) in section.items():
                self.assertTrue(en and tw,key)
                self.assertNotRegex(en,r'[一-鿿]')
                self.assertEqual(fields(key),fields(en),key)
                self.assertEqual(fields(key),fields(tw),key)
                self.assertNotIn('<',en+tw)

    def test_timeline_carries_local_controls_and_escapes_paths(self):
        import recorder as r,report,test_recorder
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        target=r.ROOT/'pair-lab'/'验证记录.py'
        target.write_bytes(b'x=1')
        r.snapshot('request','local','补录需求·验证记录')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'scan',wraps=r.scan) as scan:
            report.build(r,None,r.HOME,auto=True)
            self.assertEqual(scan.call_count,1)
        text=(r.HOME/'latest.html').read_text()
        for item in ('id="language"','zh-Hant','Source versions','驗證紀錄','验证记录.py'):
            self.assertIn(item,text)
        self.assertIn('<b data-value>补录需求·验证记录</b>',text)
        self.assertNotIn('innerHTML',text)
        self.assertNotIn('localStorage',text)
        for target in ('tasks','versions','activity','quality','evidence','steps'):
            self.assertIn(f'href="#{target}"',text)
            self.assertEqual(text.count(f'id="{target}"'),1)
        self.assertIn('prefers-color-scheme:dark',text)
        self.assertIn('class="icon"',text)
        self.assertNotIn('src="http',text)
