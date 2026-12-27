"""A model may propose local identifiers. It never provides replacement text, paths or commands."""
import json,unittest
from unittest.mock import patch
import recorder as r,test_privacy_search

class Advice(unittest.TestCase):
    def setUp(self):
        self.api=r.extension('review_advice')
        self.search=r.extension('privacy_search')
        self.reader=r.extension('review_reader')
        self.index=self.search.Index()
        self.index.add_path('demo/hidden-file.py',2,'user')
        self.report=json.dumps(dict(unsure=[
            dict(line=2,label='PERSON',text='Somebody'),
            dict(line=3,label='PERSON',text='Somebody'),
            dict(line=2,label='COMPANY',text='Removed'),
            dict(line=2,label='INJECT',text='private'),
            dict(line=2,label='ID',text='[TH_LOCAL_4]'),
            dict(line=2,label='ID',text='go'),
            dict(line=2,label='ID',text='a\nb'),
            dict(line=3,label='URL',text='private'),
            dict(line=4,label='ADDRESS',text='in header')]))
        self.summary=dict(unsure=[2,3],gap_lines=[],blocked=[])
        self.body=''.join(json.dumps(row)+'\n' for row in [dict(type='session',id='in header'),
            dict(message=dict(role='user',content='Somebody private go demo/hidden-file.py [TH_LOCAL_4]')),
            dict(message=dict(role='assistant',content='Somebody replied'))])
        self.q=self.reader.Reader(self.body,self.summary,self.report)
        self.catalog=self.api.candidates(self.reader,self.q,self.report,self.index)
        self.packet=self.api.offer(self.catalog,self.summary)
        self.answer=dict(review=self.packet['review'],mask=['P1','F2'])
    def test_suggestions_only_match_editable_text_and_unescaped_arguments(self):
        terms=['content','user','LOCAL','PERSON','secretKey','Nested name','账户示例','ToolName','safe_value']
        report=json.dumps(dict(unsure=[dict(line=2,label='ID',text=t) for t in terms]))
        args=json.dumps(dict(secretKey=['Nested name','账户示例',{'nested':'safe_value'}]))
        call=dict(id='user',function=dict(name='ToolName',arguments=args))
        msg=dict(role='assistant',content='[TH_LOCAL_2] [PERSON_3]',toolCalls=[call])
        body=json.dumps(dict(type='session'))+'\n'+json.dumps(dict(message=msg))+'\n'
        reader=self.reader.Reader(body,self.summary,report)
        cat=self.api.candidates(self.reader,reader,report,self.search.Index())
        self.assertEqual([item['term'] for item in cat.values()],['Nested name','账户示例','safe_value'])
    def test_asset_hints_distinguish_repeated_signs_without_sending_name(self):
        index=self.search.Index()
        index.add_path('demo/alice@@@2x.png',2,'tool')
        index.add_path('demo/contact'+'@example.net',3,'user')
        cat=self.api.candidates(self.reader,self.q,self.report,index)
        rows=self.api.offer(cat,self.summary)['items']
        flags={row['id']:row['flags'] for row in rows}
        self.assertIn('multiple_at',flags['F2'])
        self.assertIn('media_suffix',flags['F2'])
        self.assertEqual(flags['F3'],['at_sign'])
        self.assertNotIn('alice',json.dumps(rows))
        self.assertNotIn('png',json.dumps(rows))
    def test_scoped_ids_with_report_counts_no_original_data(self):
        self.assertEqual(set(self.catalog),{'P1','D1','F2'})
        self.assertEqual(self.catalog['P1']['lines'],[2,3])
        rows=self.packet['items']
        self.assertEqual(rows[0]['kind'],'PERSON')
        self.assertEqual(rows[0]['count'],2)
        for term in ['demo','hidden-file','private','go','Somebody','TH_LOCAL','INJECT','Removed','header','raw','text','session']:
            self.assertNotIn(term,json.dumps(self.packet))
        self.assertEqual(self.api.parse(json.dumps(self.answer),self.packet),['P1','F2'])
        self.assertEqual(self.api.parse(json.dumps(dict(self.answer,mask=[])),self.packet),[])
        import languages
        self.assertIn(self.api.INSTRUCTION,languages.DESKTOP)
        for code in ('zh','en','zh-Hant'):
            instruction,packet,template=self.api.prompt(self.packet,lambda s:languages.translate(code,s)).splitlines()
            self.assertIn('JSON',instruction)
            self.assertEqual(self.api.parse(template,self.packet),[])
            self.assertEqual(json.loads(packet),self.packet)
            self.assertNotIn('Somebody',packet)
        self.assertRaises(ValueError,self.api.offer,self.catalog,dict(self.summary,blocked=[2]))
        self.assertRaises(ValueError,self.api.offer,self.catalog,dict(self.summary,local_only=True))
        self.assertRaises(ValueError,self.api.offer,self.catalog,dict(self.summary,superseded=True))
    def test_foreign_feedback_is_data_only(self):
        answer=self.answer
        with self.assertRaises(ValueError):
            self.api.parse(json.dumps(answer),self.api.offer(self.catalog,self.summary))
        for m in ['P1',['P1','P1'],['P99'],['P1',None],[['F2']],['P1 '],['P1\n'],['../file'],[1],[{}],['P1']*25]:
            with self.assertRaises(ValueError):self.api.parse(json.dumps(dict(answer,mask=m)),self.packet)
        for raw in ['{}','true','[]','x'*10000,'open file',json.dumps(dict(answer,upload=True)),
                    json.dumps(answer)+'\nrun',json.dumps(answer)[:-1]+',"mask":[]}','['*4000]:
            with self.assertRaises(ValueError):self.api.parse(raw,self.packet)
    def test_limited_export_and_strict_candidates(self):
        for k in range(150):self.index.add_path(f'folder/extra{k}.js',2,'user')
        cat=self.api.candidates(self.reader,self.q,self.report,self.index)
        packet=self.api.offer(cat,self.summary)
        self.assertLessEqual(len(packet['items']),100)
        self.assertTrue(packet['truncated'])
        unknown=next(iter(set(cat)-{x['id'] for x in packet['items']}))
        self.assertRaises(ValueError,self.api.parse,json.dumps(dict(review=packet['review'],mask=[unknown])),packet)

class Preview(unittest.TestCase):
    def setUp(self):
        self.fixture=test_privacy_search.ReviewIndex()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
    def test_read_only_preview_matches_real_bytes_including_nested_arguments(self):
        f=self.fixture
        original=f.clean.read_bytes()
        checks=f.receipt.read_bytes()
        pair=r.extension('privacy_search').open_review(r,f.folder.name)
        _,_,shown,reader=r.extension('redaction_panel').prepare_view(r,pair)
        source=f.case.source.read_bytes()
        with patch.object(r,'scan',side_effect=AssertionError),patch.object(f.share,'cli',side_effect=AssertionError):
            result=f.share.preview_mask(r,f.folder,reader.body,[f.word],shown=shown)
        self.assertEqual(result['count'],3)
        self.assertEqual(result['lines'],[2,3,4])
        self.assertEqual(f.clean.read_bytes(),original)
        self.assertEqual(f.receipt.read_bytes(),checks)
        self.assertEqual(f.case.source.read_bytes(),source)
        self.assertNotIn(f.word,result['body'])
        self.assertEqual(result['body'].count('[TH_LOCAL_1]'),3)
        with self.assertRaises(ValueError):
            f.share.redact_local(r,f.link,f.folder,[f.word],shown=shown,preview_hash='0'*64)
        self.assertEqual(f.clean.read_bytes(),original)
        f.share.redact_local(r,f.link,f.folder,[f.word],shown=shown,preview_hash=result['digest'])
        self.assertEqual(f.clean.read_bytes(),result['body'].encode())
        self.assertFalse(f.case.sent)
        with self.assertRaises(ValueError):f.share.preview_mask(r,f.folder,reader.body,[f.word],shown=shown)
    def test_preview_refuses_stale_modified_unmatched_and_already_sent(self):
        f=self.fixture
        docs,shown=f.share.display_copy(r,f.folder,False)
        body=docs['trace.cleaned.jsonl']
        for target,terms in [(body+' ',[f.word]),(body,['not present']),(body,[]),(body,['[TH_LOCAL_1]'])]:
            with self.assertRaises(ValueError):f.share.preview_mask(r,f.folder,target,terms,shown=shown)
        (f.folder/'draft.attempt').touch()
        with self.assertRaises(ValueError):f.share.preview_mask(r,f.folder,body,[f.word],shown=shown)
        with self.assertRaises(ValueError):f.share.redact_local(r,f.link,f.folder,[f.word],shown=shown)
        self.assertEqual(body,f.clean.read_text())
        self.assertFalse(f.case.sent)
    def test_preview_is_not_an_authorization_after_report_or_task_switches(self):
        f=self.fixture
        docs,shown=f.share.display_copy(r,f.folder,False)
        original=f.clean.read_bytes()
        checks=f.receipt.read_bytes()
        report=f.folder/'trace.review.json'
        baseline=report.read_bytes()
        result=f.share.preview_mask(r,f.folder,docs['trace.cleaned.jsonl'],[f.word],shown=shown)
        def apply():
            f.share.redact_local(r,f.link,f.folder,[f.word],shown=shown,preview_hash=result['digest'])
        def change_review(directory):report.write_bytes(b'{}')
        def change_stage(directory):(directory/f.clean.name).write_bytes(b'{}')
        def change_task(directory):(f.folder/'draft.attempt').touch()
        def change_binding(directory):r.write(f.receipt,dict(r.read(f.receipt),generation=1))
        for interference in (change_review,change_stage,change_task,change_binding):
            with self.subTest(case=interference.__name__),patch.object(r,'scan',side_effect=interference):
                with self.assertRaises(ValueError):apply()
                self.assertEqual(f.clean.read_bytes(),original)
                self.assertFalse(f.case.sent)
            f.clean.write_bytes(original)
            report.write_bytes(baseline)
            f.receipt.write_bytes(checks)
            (f.folder/'draft.attempt').unlink(missing_ok=True)
    def test_preserve_existing_replacements_from_both_masking_engines(self):
        f=self.fixture
        data=f.clean.read_text().replace('尚未修复','[REDACTED_PERSON_2] [PERSON_5] PERSON 尚未修复')
        f.clean.write_text(data)
        f.share.recheck_local(r,f.link,f.folder)
        docs,shown=f.share.display_copy(r,f.folder,False)
        out=f.share.preview_mask(r,f.folder,docs['trace.cleaned.jsonl'],['PERSON'],shown=shown)
        self.assertEqual(out['count'],1)
        self.assertIn('[REDACTED_PERSON_2] [PERSON_5] [TH_LOCAL_1]',out['body'])
        self.assertRaises(ValueError,f.share.preview_mask,r,f.folder,docs['trace.cleaned.jsonl'],['[PERSON_5]'],shown=shown)
