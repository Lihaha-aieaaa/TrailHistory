"""A local draft can be removed only after a positive send receipt and a fresh owner check."""
import unittest,os
from unittest.mock import patch
import recorder as r,test_safety

class SentReviews(unittest.TestCase):
    def setUp(self):
        self.case=test_safety.Share()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.folder=self.case.folder
        self.raw=self.case.source.read_bytes()
        self.api=r.extension('sent_reviews')
        self.auth=r.extension('owner_check')
        self.window=object()
    def send(self):
        self.case.attempt(lambda prompt:'DRAFT '+prompt.split()[-2])
        self.assertEqual(len(self.case.sent),1)
    def test_damaged_neighboring_receipt_does_not_unlock_deletion_or_hide_sent(self):
        self.send()
        listed=self.api.list_sent(r)
        self.assertEqual(len(listed),1)
        for n,body in enumerate((b'{',b'[',b'{"time":-1}',b'['*1500)):
            other=test_safety.share.prepare(r,r.HOME/'share',self.case.source,self.case.link['round'])
            (other/'draft.attempt').touch()
            (other/'draft.sent').write_bytes(body)
            self.assertEqual(self.api.list_sent(r),listed)
            with self.assertRaises((ValueError,OSError)):self.api.snapshot(r,other.name,verify=True)
            self.assertEqual((other/'draft.sent').read_bytes(),body)

    def test_timeout_does_not_mean_delivered(self):
        self.assertFalse(self.api.list_sent(r))
        def fail(cmd,*args):
            if cmd=='upload':raise TimeoutError()
            return self.case.fake(cmd,*args)
        with patch.object(test_safety.share,'cli',fail),self.assertRaises(TimeoutError):self.send()
        self.assertTrue((self.folder/'draft.attempt').exists())
        self.assertFalse(self.api.list_sent(r))
    def test_owner_decline_and_selected_deletion(self):
        self.send()
        record,=self.api.list_sent(r)
        self.assertEqual(record['folder'],self.folder.name)
        self.assertGreater(record['bytes'],0)
        self.assertNotIn('fixture-user',str(record))
        self.assertNotIn('example',str(record))
        other=test_safety.share.prepare(r,r.HOME/'share',self.case.source,self.case.link['round'])
        files={p:p.read_bytes() for p in other.iterdir()}
        with patch.object(self.auth,'verify',return_value=False) as verify:
            with self.assertRaises(ValueError):self.api.remove(r,[record],None,'zh')
            verify.assert_not_called()
            with self.assertRaises(ValueError):self.api.remove(r,[record],self.window,'zh')
            verify.assert_called_once_with('review-purge',window=self.window,language='zh')
        self.assertEqual(self.api.list_sent(r),[record])
        with patch.object(self.auth,'verify',return_value=True) as verify,patch.object(
                test_safety.share,'cli',side_effect=AssertionError('never contacts the site')):
            self.assertEqual(self.api.remove(r,[record],self.window,'zh'),record['bytes'])
            verify.assert_called_once()
            with self.assertRaises(ValueError):self.api.remove(r,[record],self.window,'zh')
        self.assertFalse(self.folder.exists())
        self.assertFalse(r.extension('publication').read(r)[self.folder.name]['remote_id'])
        self.assertEqual(self.case.source.read_bytes(),self.raw)
        self.assertEqual({p:p.read_bytes() for p in other.iterdir()},files)
    def test_changed_after_owner_verification_or_new_file_preserves_everything(self):
        self.send()
        item,=self.api.list_sent(r)
        data=self.folder/'trace.cleaned.jsonl'
        old=data.read_bytes()
        def replace(*a,**k):
            data.write_bytes(old[::-1])
            return True
        with patch.object(self.auth,'verify',side_effect=replace):
            with self.assertRaises(ValueError):self.api.remove(r,[item],self.window,'zh')
        self.assertTrue(data.exists())
        data.write_bytes(old)
        note=self.folder/'keep.md'
        note.write_text('not part of a draft')
        self.assertFalse(self.api.list_sent(r))
        with patch.object(self.auth,'verify',side_effect=AssertionError):
            with self.assertRaises(ValueError):self.api.remove(r,[item],self.window,'zh')
            note.unlink()
            data.unlink()
            os.link(self.case.source,data)
            self.assertFalse(self.api.list_sent(r))
            with self.assertRaises(ValueError):self.api.remove(r,[item],self.window,'zh')
        self.assertEqual(self.case.source.read_bytes(),self.raw)
    def test_stale_identity_and_malformed_claim_never_approved(self):
        self.send()
        item,=self.api.list_sent(r)
        with patch.object(self.auth,'verify',side_effect=AssertionError):
            for invalid in ([],[item,item],[dict(item,folder='../demo')],[dict(item,bytes=123)], [dict(item,folder='a'*10+'-sample')]):
                with self.assertRaises(ValueError):self.api.remove(r,invalid,self.window,'zh')
        self.assertEqual(len(self.api.list_sent(r)),1)
