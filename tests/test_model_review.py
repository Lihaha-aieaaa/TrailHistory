"""Only an explicit handoff may disclose selected messages from the reviewed copy."""
import json,os,unittest
from unittest.mock import patch
import languages,recorder as r,test_privacy_search

class ModelReview(unittest.TestCase):
    def setUp(self):
        f=self.fixture=test_privacy_search.ReviewIndex()
        f.setUp()
        self.addCleanup(f.doCleanups)
        pair=r.extension('privacy_search').open_review(r,f.folder.name)
        self.pair,_,self.shown,self.reader=r.extension('redaction_panel').prepare_view(r,pair)
        self.tool=r.extension('review_batch')
        self.share=f.share

    def offer(self,line='2'):
        return self.tool.selection(self.reader,line,self.pair[2])

    def prepare(self,packet,consent=True):
        f=self.fixture
        return self.share.authorize_batch(r,f.link,f.folder,self.reader,self.shown,packet,consent=consent)

    def approve(self,packet,consent=True):
        return self.prepare(packet,consent)()

    def test_grant_expires_before_copy_on_withdrawal_without_rescanning(self):
        f=self.fixture
        path=r.HOME/'links'/(f.link['round']+'.json')
        current=r.HOME/'current'/r.fingerprint(f.link['agent']+'|'+f.link['session'])
        current.parent.mkdir(exist_ok=True)
        for cursor in (False,True):
            if cursor:r.write(current,dict(round=f.link['round']))
            guard=self.prepare(self.offer())
            with patch.object(self.share,'closed_sessions',side_effect=AssertionError),\
                    patch.object(self.share,'cli',side_effect=AssertionError):
                self.assertIs(guard(),True)
                with self.assertRaises(ValueError):guard()
            for field in ('share_blocked','prompts.disabled','paused','draft.attempt','trace.images'):
                guard=self.prepare(self.offer())
                marker=(f.folder if field in ('draft.attempt','trace.images') else r.HOME)/field
                try:
                    if field=='share_blocked':r.write(path,dict(f.link,share_blocked=True))
                    else:marker.touch()
                    with self.subTest(cursor=cursor,field=field),self.assertRaises(ValueError):
                        guard()
                finally:
                    if field=='share_blocked':r.write(path,f.link)
                    else:marker.unlink()
        self.assertFalse(f.case.sent)

    def test_changed_consent_and_folder_policy_invalidate_an_in_flight_copy(self):
        f=self.fixture
        grant=self.prepare(self.offer())
        for flag in (False,True):r.extension('projects').set_prompts(r,flag)
        with self.assertRaises(ValueError):grant()
        with patch.dict(os.environ,APPDATA=str(r.HOME),XDG_CONFIG_HOME=str(r.HOME)):
            path=r.HOME/'commontraces'/'config.json'
            path.parent.mkdir()
            path.write_text('{}')
            grant=self.prepare(self.offer())
            r.write(path,dict(exclude=[str(r.ROOT)]))
            with patch.object(self.share,'cli',side_effect=AssertionError),self.assertRaises(ValueError):grant()
        cursor=r.HOME/'current'/r.fingerprint(f.link['agent']+'|'+f.link['session'])
        cursor.parent.mkdir(exist_ok=True)
        r.write(cursor,dict(round=f.link['round']))
        grant=self.prepare(self.offer())
        cursor.unlink()
        with patch.object(self.share,'closed_sessions',side_effect=AssertionError),self.assertRaises(ValueError):grant()

    def test_preview_is_local_selected_and_unapproved_by_default(self):
        f=self.fixture
        with patch.object(self.share,'cli',side_effect=AssertionError),patch.object(r,'scan',side_effect=AssertionError):
            data=self.offer('2, 4')
            self.assertEqual([x['line'] for x in data['items']],[2,4])
            self.assertIn(f.word,data['items'][0]['text'])
            self.assertNotIn('pytest',str(data))
            self.assertNotIn('Running tests',str(data))
            self.assertNotIn(f.folder.name,str(data))
            self.assertNotIn(str(r.ROOT),str(data))
            for denied in (False,1,None,'yes'):
                with self.assertRaises(ValueError):self.approve(data,denied)
            for text in ('','1','-1','2,2','2,0','2.0','2#4','2-4','1'*200,'3,999'):
                with self.subTest(text=text),self.assertRaises(ValueError):self.offer(text)
            for key in ('local_only','blocked','superseded'):
                with self.assertRaises(ValueError):
                    self.tool.selection(self.reader,'2',dict(self.pair[2],**{key:True}))
        self.assertFalse(f.case.sent)

    def test_only_approved_selection_roundtrips_through_existing_preview(self):
        f=self.fixture
        before=f.clean.read_bytes()
        data=self.offer()
        with patch.object(self.share,'cli',wraps=f.case.fake) as cli,patch.object(r,'open_rollout',side_effect=AssertionError),\
                patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'scan',side_effect=AssertionError):
            self.assertTrue(self.approve(data))
            self.assertEqual([c.args for c in cli.call_args_list],[('folders',)])
        for code in ('en','zh','zh-Hant'):
            parts=self.tool.prompt(data,lambda s:languages.translate(code,s)).split('\n')
            self.assertIn('mask-tool',parts[0])
            self.assertEqual(json.loads(parts[1]),data)
            self.assertEqual(self.tool.parse(parts[2],data),([],{}))
        request=[dict(line=2,term=f.word)]
        answer=json.dumps(self.tool.locate(data,request))
        self.assertNotIn(f.word,answer)
        codes,items=self.tool.parse(answer,data)
        terms=[items[code]['term'] for code in codes]
        result=f.share.preview_mask(r,f.folder,self.reader.body,terms,shown=self.shown)
        self.assertEqual(result['lines'],[2,3,4])
        self.assertEqual(f.clean.read_bytes(),before)
        with self.assertRaises(ValueError):self.tool.parse(answer,self.offer())
        f.share.redact_local(r,f.link,f.folder,terms,shown=self.shown,preview_hash=result['digest'])
        self.assertEqual(f.clean.read_bytes(),result['body'].encode())
        with self.assertRaises(ValueError):self.approve(data)
        self.assertFalse(f.case.sent)

    def test_hold_after_revocation_or_changed_copy_and_no_external_read(self):
        f=self.fixture
        packet=self.offer()
        def denied():
            with self.assertRaises((OSError,ValueError)):self.approve(packet)
        f.case.allowed=False
        denied()
        f.case.allowed=True
        for key in ('prompts.disabled','paused','maintenance'):
            path=r.HOME/key
            path.touch()
            denied()
            path.unlink()
        for key in ('draft.attempt','draft.sent','blocked.json','local.json','trace.images'):
            path=f.folder/key
            path.touch()
            denied()
            path.unlink()
        for path in (f.clean,f.folder/'trace.review.json'):
            old=path.read_bytes()
            path.write_bytes(old+b' ')
            denied()
            path.write_bytes(old)
        packet['items'][0]['text']='substituted'
        denied()
        self.assertFalse(f.case.sent)

    def test_recheck_cannot_erase_an_old_refusal_before_current_rules_apply(self):
        f=self.fixture
        old=r.read(f.receipt)
        old.pop('refusal_policy',None)
        legacy=f.clean.read_text(encoding='utf-8').replace('请检查','请勿分享这次对话。请检查')
        f.clean.write_bytes(legacy.encode())
        old['hashes'][1]=self.share.digest(f.clean)
        r.write(f.receipt,old)
        with self.assertRaises(ValueError):self.share.recheck_local(r,f.link,f.folder)
        f.clean.write_bytes(legacy.replace('请勿分享这次对话。','[MASK_1]').encode())
        with self.assertRaisesRegex(ValueError,'重新清洗'):self.share.recheck_local(r,f.link,f.folder)
        self.assertEqual(r.read(f.receipt),old)
        self.assertFalse(f.case.sent)

    def test_recheck_respects_refusal_policy_of_the_original_review(self):
        f=self.fixture
        receipt=dict(r.read(f.receipt),refusal_policy='v1')
        r.write(f.receipt,receipt)
        before=f.clean.read_text(encoding='utf-8')
        f.clean.write_bytes(before.replace('请检查','[MASK_1]').encode())
        with self.assertRaisesRegex(ValueError,'重新清洗'):self.share.recheck_local(r,f.link,f.folder)
        self.assertEqual(r.read(f.receipt),receipt)
        self.assertFalse(f.case.sent)

    def test_confirmation_checks_latest_receipt_after_review(self):
        f=self.fixture
        packet=self.offer()
        inspect=self.share.inspect_copy
        def race(change):
            def update(*a,**kw):
                result=inspect(*a,**kw)
                with patch.object(self.share,'inspect_copy',inspect):change()
                return result
            with patch.object(self.share,'inspect_copy',update),self.assertRaises(ValueError):
                self.approve(packet)
        for name in ('local.json','blocked.json','trace.images'):
            with self.subTest(name=name):
                path=f.folder/name
                try:race(path.touch)
                finally:path.unlink(missing_ok=True)
        path=r.HOME/'links'/(f.link['round']+'.json')
        try:race(lambda:r.write(path,dict(f.link,share_blocked=True)))
        finally:r.write(path,f.link)
        race(lambda:self.share.redact_local(r,f.link,f.folder,[f.word],shown=self.shown))
        self.assertNotIn(f.word,f.clean.read_text(encoding='utf-8'))
        self.assertFalse(f.case.sent)
