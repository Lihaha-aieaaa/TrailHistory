"""Only the selected, rejected delta can be inspected. Never persist its contents."""
import io,json,os,unittest,contextlib
from unittest.mock import patch
from pathlib import Path
import recorder as r,test_recorder

class Diagnose(unittest.TestCase):
    def setUp(self):
        pilot=test_recorder.Pilot()
        pilot.setUp()
        self.addCleanup(pilot.doCleanups)
        self.p=pilot
        self.home='/'+'Users'+'/fixture-'+str(os.getpid())
    def block(self):
        with self.assertRaises(r.SourceBlocked):r.snapshot('filesystem','local','change')
        return (r.HOME/'capture.issue').read_bytes()
    def query(self,detail=False):
        stream=io.StringIO()
        with contextlib.redirect_stdout(stream):
            r.command(['privacy','--json']+(['--locate'] if detail else []))
        return json.loads(stream.getvalue())
    def test_status_cannot_be_confused_with_a_session_review(self):
        output=io.StringIO()
        with contextlib.redirect_stdout(output):r.command(['privacy'])
        self.assertIn('--review',output.getvalue())
        self.assertNotIn('clear pending',output.getvalue())
        self.assertFalse(self.query()['session_reviewed'])
        self.assertEqual(self.query()['basis'],'capture_status')
    def test_unchanged_healthy_paused_and_stale(self):
        with patch.object(r,'inventory',side_effect=AssertionError):
            self.assertEqual(self.query(True)['state'],'clear')
        self.p.f.write_text(self.home)
        self.block()
        with patch.object(r,'inventory',side_effect=AssertionError):
            self.assertEqual(self.query()['state'],'blocked')
            (r.HOME/'paused').touch()
            self.assertEqual(self.query(True)['state'],'paused')
            (r.HOME/'paused').unlink()
        self.p.f.write_text('changed')
        with patch.object(r.host,'open_source',wraps=r.host.open_source) as reader:
            self.assertEqual(self.query(True)['state'],'changed')
            self.assertNotIn(self.p.f,[call.args[0] for call in reader.call_args_list])
    def test_short_login_not_matched_inside_normal_words(self):
        for user in ('a','li','dev','test'):
            home=r.HOME.parent/user
            with self.subTest(user=user),patch.object(Path,'home',return_value=home):
                text='Check latest development list for '+str(len(user))
                self.p.f.write_text(text)
                r.snapshot('filesystem','local','change')
                self.assertEqual(r.git('show','main:pair-lab/maker.gd'),text)
                self.assertEqual(r.prompt_text(text),text)
                self.assertEqual(r.prompt_text('By: '+user.upper()),'')
                self.p.f.write_text('latest development list\nowner="'+user.upper()+'"')
                self.block()
                self.assertEqual(self.query(True)['findings'],[dict(file='pair-lab/maker.gd',line=2,kind='account')])
                self.p.f.write_text('selected')
                r.snapshot('filesystem','local','change')
        with patch.object(Path,'home',return_value=r.HOME.parent/'sampleaccount'):
            self.assertFalse(r.prompt_text('prefixsampleaccountsuffix'))

    def test_fixed_archive_labels_are_not_private_login_names(self):
        for user in ('test','local','codex','file'):
            with self.subTest(user=user),patch.object(Path,'home',return_value=r.HOME.parent/user):
                self.assertTrue(r.snapshot('codex','local','test','node --test exit=0'))
                self.assertFalse(r.prompt_text('owner='+user))
                with self.assertRaisesRegex(RuntimeError,'unsafe metadata'):
                    r.snapshot('codex','local','test','node --test exit=0 '+user)

    def test_windows_path_and_handle_metadata_must_each_be_stable(self):
        from types import SimpleNamespace
        path=self.p.f
        path.write_bytes(b'sample')
        meta=path.lstat()
        expected=r.stamp(meta)
        fields={k:getattr(meta,k) for k in ('st_ino','st_dev','st_size','st_mode','st_nlink','st_ctime_ns','st_mtime_ns')}
        handle=SimpleNamespace(**dict(fields,st_ctime_ns=meta.st_ctime_ns+1,st_mode=meta.st_mode^0o111))
        rel=path.relative_to(r.ROOT).as_posix()
        with patch.object(r.host,'WINDOWS',True):
            with patch.object(os,'fstat',return_value=handle):
                self.assertEqual(r.read_selected(rel,expected),b'sample')
            for field in fields:
                changed=SimpleNamespace(**(vars(handle)|{field:getattr(handle,field)+1}))
                with self.subTest(field=field),patch.object(os,'fstat',side_effect=[handle,handle,changed]):
                    with self.assertRaises(ValueError):r.read_selected(rel,expected)
            with self.assertRaises(RuntimeError):r.read_selected(rel,expected[:2]+[expected[2]+1]+expected[3:])
    def test_url_userinfo_is_distinct_from_contacts_and_secrets(self):
        address='person'+'@example.invalid'
        self.p.f.write_text('\n'.join(['https://'+address+'/item/x','SSH://demo:'+address+'/repo',
            'https://example.invalid/?contact='+address,'https://example.invalid/'+address,
            'mailto:'+address,'password'+'='+address]))
        marker=self.block()
        info=self.query(True)
        self.assertEqual(info['state'],'blocked')
        self.assertEqual([(item['line'],item['kind']) for item in info['findings']],
                         list(enumerate(['url_userinfo','url_userinfo','email','email','email','secret'],1)))
        self.assertNotIn(address,json.dumps(info))
        self.assertNotIn(address.encode(),marker)

    def test_selective_no_dump_or_writes(self):
        excluded='pair-lab/ignore.py'
        with patch.dict(r.CFG,excluded_files=[excluded]):
            (r.ROOT/excluded).write_text(self.home)
            self.p.f.write_text('v=1\nx="'+self.home+'/some"\nkey="ok"')
            (r.ROOT/'other.py').write_text('safe')
            (self.p.f.parent/'mail.py').write_text('id="nobody'+'@example.invalid"')
            self.assertTrue(r.snapshot('filesystem','local','change'))
            self.assertEqual(r.git('show','main:other.py'),'safe')
            marker=(r.HOME/'capture.issue').read_bytes()
            start=dict(r.COUNTS)
            before=r.head()
            with patch.object(r,'scan',side_effect=AssertionError),patch.object(r,'write',side_effect=AssertionError),\
                 patch.object(r,'git',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
                info=self.query(True)
            self.assertEqual(info['state'],'blocked')
            self.assertEqual((info['pending'],info['checked'],info['isolated']),(2,2,2))
            self.assertEqual(info['findings'],[dict(file='pair-lab/mail.py',line=1,kind='email'),
                                               dict(file='pair-lab/maker.gd',line=2,kind='home')])
            self.assertEqual(r.COUNTS['inventories']-start['inventories'],1)
            self.assertEqual(r.COUNTS['source_reads']-start['source_reads'],2)
            self.assertEqual(marker,(r.HOME/'capture.issue').read_bytes())
            self.assertEqual(before,r.head())
            for word in [self.home,'nobody','ignore.py',str(r.ROOT),'some','other.py']:
                self.assertNotIn(word,json.dumps(info))
            self.assertNotIn(b'maker.gd',marker)
            self.assertNotIn(b'nobody',marker)
    def test_private_filename_hidden_and_limit(self):
        bad=self.p.f.with_name('139'+'88880000'+'.gd')
        bad.write_text((self.home+'\n')*400)
        self.block()
        info=self.query(True)
        self.assertTrue(info['truncated'])
        self.assertNotIn(bad.name,json.dumps(info))
        self.assertLessEqual(len(info['findings']),100)
    def test_no_leak_from_marker_or_mutated_symlink(self):
        self.p.f.write_text(self.home)
        self.block()
        self.p.f.unlink()
        try:self.p.f.symlink_to(r.ROOT/'model.js')
        except OSError:self.skipTest('No symlink support')
        self.assertEqual(self.query(True)['state'],'unavailable')
        (r.HOME/'capture.issue').unlink()
        (r.HOME/'capture.issue').symlink_to(r.ROOT/'model.js')
        self.assertEqual(self.query(True)['state'],'unavailable')
    def test_scanner_only_issue_does_not_invent_matches(self):
        self.p.f.write_text('ok')
        with patch.object(r,'scan',side_effect=r.SourceBlocked('Source scanner found a sensitive pattern')):
            self.block()
        with patch.object(r,'inventory',side_effect=AssertionError):
            result=self.query(True)
            self.assertEqual(result['state'],'scanner')
            self.assertFalse(result['findings'])
