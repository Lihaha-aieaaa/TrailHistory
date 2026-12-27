"""No GUI, network, session store, source index or original transcript needed."""
import json,unittest
import recorder as r

def message(role,content='',**fields):
    return {'type':'message','message':dict(role=role,content=content,**fields)}
def call(cid,arg):
    return dict(id=cid,function=dict(name='read',arguments=arg))
def lines(rows):
    return ''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows)

class Reader(unittest.TestCase):
    def setUp(self):
        self.api=r.extension('review_reader')
        self.body=lines([{'type':'session','model':'fixture'},message('user','Make it work 🧭'),
            message('assistant','Investigating',reasoningContent='not in preview',
                    toolCalls=[call('a',json.dumps({'cmd':'first\nsecond'})),call('b','[MASK_1]')]),
            message('tool','2nd result',toolCallId='b'),message('tool','1st result',toolCallId='a'),
            message('assistant','Done'),message('user','[REDACTED_12]'),message('tool','no id')])
        self.report=json.dumps(dict(unsure=[dict(line=2,label='PERSON',text='private-value'),
            dict(line=2,label='USER',text='private-value'),dict(line=100,label='invalid'),
            dict(line=2,label='BAD/record\nnew')],path='not in preview'))
        self.reader=self.api.Reader(self.body,dict(unsure=[2],gap_lines=[8],blocked=[3]),self.report)
    def test_conversation_details_roles_and_rounds(self):
        q=self.reader
        self.assertEqual(q.lines,8)
        self.assertEqual(q.turns,[2,7])
        self.assertEqual(q.turn(1),0)
        self.assertEqual(q.turn(3),1)
        self.assertEqual(q.turn(7),2)
        self.assertEqual(q.find('dialog'),[2,3,6,7])
        self.assertEqual(q.find('tools'),[3,4,5,8])
        self.assertEqual(q.find('issues'),[2,3])
        self.assertEqual(q.find('gap'),[8])
        self.assertEqual(q.find('masked'),[3,7])
        self.assertIn('Make it work 🧭',q.detail(2,str))
        self.assertIn('Investigating',q.detail(3,str))
        self.assertIn('second',q.detail(3,str))
        self.assertIn('1st result',q.detail(5,str))
        self.assertIn('Done',q.preview(6))
        self.assertEqual(q.raw(1),self.body.split('\n')[0])
        self.assertEqual(q.raw(8),self.body.split('\n')[7])
        for n in [0,-1,9]:
            with self.assertRaises(ValueError):q.raw(n)
    def test_private_report_and_reasoning_are_not_summaries(self):
        q=self.reader
        self.assertIn('PERSON',q.detail(2,str))
        self.assertIn('USER',q.detail(2,str))
        for v in ('private-value','not in preview','BAD/record'):
            self.assertEqual(q.find('all',v),[])
            for n in range(1,9):
                self.assertNotIn(v,q.detail(n,str)+q.preview(n))
        self.assertIn('not in preview',q.raw(3))
        self.assertEqual(q.find('all','FIRST'),[3])
        self.assertEqual(q.find('dialog','result'),[])
        self.assertEqual(q.find('all','🧭'),[2])
        self.assertEqual(q.find('all','['),[3,7])
        self.assertEqual(q.find('all','.*'),[])
    def test_unambiguous_pairing_and_no_time_inference(self):
        q=self.reader
        self.assertEqual(q.peers(3),[5,4])
        self.assertEqual(q.peers(5),[3])
        self.assertEqual(q.peers(8),[])
        other=self.api.Reader(lines([message('assistant',toolCalls=[call('r','same')]),
            message('tool','result',toolCallId='r'),message('tool','also',toolCallId='r'),
            message('assistant',toolCalls=[call('x','x'),call('x','y')]),
            message('tool','third',toolCallId='x'),message('tool','orphan',toolCallId='late'),
            message('assistant',toolCalls=[call('late','late')])]),{},'{}')
        for n in range(1,8):self.assertEqual(other.peers(n),[])
    def test_report_is_opt_in_line_specific_and_uses_literal_text(self):
        data=json.loads(self.report)
        data['unsure'].extend([dict(line=2,label='PERSON',text='second\nentry'),
                                dict(line=3,label='URL',text='another row')])
        report=json.dumps(data)
        reader=self.api.Reader(self.body,dict(unsure=[2,3]),report)
        self.assertEqual(reader.categories[2]['PERSON'],2)
        self.assertIn('PERSON ×2',reader.detail(2,str))
        self.assertNotIn('private-value',repr(vars(reader)))
        details=self.api.report_line(report,2)
        self.assertIn('private-value',details)
        self.assertIn('second\\nentry',details)
        self.assertNotIn('another row',details)
        self.assertNotIn('BAD/record',details)
        self.assertNotIn('not in preview',details)
        self.assertEqual(self.api.report_line(report,6),'')
        self.assertNotIn('private-value',reader.detail(2,str))
    def test_untrusted_display_fields_and_ambiguous_ids(self):
        q=self.api.Reader(lines([message('user',['one','two']),message('assistant',reasoningContent='[TH_LOCAL_4]',
            toolCalls=[call({},'{"key": 1}')]),message('tool','a\x00b',toolCallId=None)]),{},'{}')
        self.assertIn('two',q.preview(1))
        self.assertIn('key',q.detail(2,str))
        self.assertIn('已遮盖',q.detail(2,str))
        self.assertNotIn('\x00',q.detail(3,str))
        self.assertEqual(q.find('gap'),[2,3])
        for bad in ('oops',[None],[{}],[{'function':'invalid'}]):
            with self.assertRaises(ValueError):
                self.api.Reader(lines([message('assistant',toolCalls=bad)]),{},'{}')
    def test_translated_filter_and_role_names(self):
        import languages
        for value in (*self.api.ROLES.values(),*self.api.FILTERS.values()):
            self.assertIn(value,languages.DESKTOP)
    def test_giant_row_unicode_and_fail_closed(self):
        giant='字🧭'*160000+'\nlast part'
        q=self.api.Reader(lines([message('user',giant)]),{},'{}')
        self.assertLessEqual(len(q.preview(1)),90)
        self.assertIn(giant,q.detail(1,str))
        self.assertEqual(q.find('all','last part'),[1])
        self.assertIn(giant.split('\n')[0],q.raw(1))
        for broken in ['', 'malformed', '{"message":{"role":"new-role"}}', '[]', '{"message":{},"message":{}}']:
            with self.subTest(broken=broken),self.assertRaises(ValueError):self.api.Reader(broken,{},'{}')
    def test_scale_and_navigation(self):
        body=lines([message('user','test')]+[message('tool','row '+str(i)) for i in range(4501)])
        q=self.api.Reader(body,{'gap_lines':[1,4502]},'{}')
        self.assertEqual(q.find('all'),list(range(1,4503)))
        self.assertEqual(q.find('tools','row 4500'),[4502])
        # Every synthetic tool reply lacks its required id, including lines omitted by the summary.
        self.assertEqual(q.find('gap'),list(range(1,4503)))
        self.assertEqual(q.find('issues'),[])
