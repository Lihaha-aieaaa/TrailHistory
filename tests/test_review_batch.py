"""Pure checks over synthetic, already-cleaned JSONL. No transport or original sessions."""
import json,unittest
from unittest.mock import patch
import review_batch as batch,review_reader

def message(role,text,**fields):
    return dict(message=dict(role=role,content=text,**fields))

def reader(*records):
    body=''.join(json.dumps(record)+'\n' for record in records)
    return review_reader.Reader(body,{},'{}')

def span(line,start,end):return dict(line=line,start=start,end=end)

class Batch(unittest.TestCase):
    def setUp(self):
        self.text='🧭甲乙甲乙 [TH_LOCAL_7]\nHi there'
        self.reader=reader(dict(type='session',path='metadata'),message('user',self.text),
            message('assistant','Hi THERE',reasoningContent='hidden',
                    toolCalls=[dict(id='pair',function=dict(name='read',arguments='unselected'))]),
            message('tool','visible',toolCallId='pair',path='internal'),
            message('system','instructions'),message('user','outside'))
        self.packet=batch.make(self.reader,[2,3,4])

    def plan(self,*spans):
        return dict(format='trailhistory.mask-plan/1',review=self.packet['review'],spans=list(spans))

    def parse(self,*spans):return batch.parse(json.dumps(self.plan(*spans)),self.packet)

    def test_projection_order_and_reconstruction(self):
        review=self.packet['review']
        self.assertRegex(review,r'\A[0-9a-f]{32}\Z')
        with patch.object(self.reader,'role',wraps=self.reader.role) as read:
            packet=batch.make(self.reader,[4,2,3],review=review)
            self.assertEqual([call.args for call in read.call_args_list],[(4,),(2,),(3,)])
        self.assertEqual(packet,dict(format='trailhistory.mask-batch/1',review=review,items=[
            dict(line=4,role='tool',text='visible'),dict(line=2,role='user',text=self.text),
            dict(line=3,role='assistant',text='Hi THERE')]))
        self.assertNotEqual(batch.make(self.reader,[2])['review'],review)
        for wrong in ('','a'*31,'A'*32,'g'*32,'a'*32+'\n',1,[],False):
            self.assertRaises(ValueError,batch.make,self.reader,[2],review=wrong)

    def test_explicit_lines_and_total_codepoints(self):
        for lines in (None,(),(2,),2,'2',[],[2,2],[True],[2.0],['2'],[{}],[0],[-1],[1],[5],[7],[2,5]):
            self.assertRaises(ValueError,batch.make,self.reader,lines)
        q=reader(*(message('user','🧭'*800) for _ in range(21)))
        self.assertEqual(len(batch.make(q,list(range(1,21)))['items']),20)
        self.assertRaises(ValueError,batch.make,q,list(range(1,22)))
        q=reader(message('assistant','字'*16000),message('user','a'))
        self.assertEqual(len(batch.make(q,[1])['items'][0]['text']),16000)
        self.assertRaises(ValueError,batch.make,q,[1,2])

    def test_only_ordinary_visible_text(self):
        for text in (None,False,0,{},[],[dict(type='text',text='hidden')],'',' \n\t',
                     'data:'+'image/png;base64,fixture','iVBORw0KGgo'+'abc',
                     'x\x00','x\x1b','x\x85','x\ud800','x\u061c','x\u200f','x\u202e','x\u2068'):
            self.assertRaises(ValueError,batch.make,reader(message('user',text)),[1])
        q=reader(message('assistant','',reasoningContent='hidden'))
        self.assertRaises(ValueError,batch.make,q,[1])

    def test_selected_codepoints_combined_for_preview_only(self):
        self.assertEqual(self.parse(),([],{}))
        start=self.text.index('Hi')
        codes,catalog=self.parse(span(2,1,3),span(2,3,5),span(2,start,len(self.text)),span(3,0,8),span(2,0,1))
        self.assertEqual(codes,['S1','S2','S3'])
        self.assertEqual(catalog,dict(
            S1=dict(term='甲乙',kind='span',count=2,lines=[2],flags=[]),
            S2=dict(term='Hi there',kind='span',count=2,lines=[2,3],flags=[]),
            S3=dict(term='🧭',kind='span',count=1,lines=[2],flags=[])))
        self.assertEqual(self.packet,batch.make(self.reader,[2,3,4],review=self.packet['review']))

    def test_casefold_expansions_need_distinct_literal_preview_terms(self):
        self.packet=batch.make(reader(message('user','Straße STRASSE')),[1])
        _,catalog=self.parse(span(1,0,6),span(1,7,14))
        self.assertEqual([row['term'] for row in catalog.values()],['Straße','STRASSE'])

    def test_spans_reject_overlap_partial_aliases_controls_and_oversize(self):
        for triple in ((1,0,1),(6,0,1),(2,-1,1),(2,1,1),(2,3,1),(3,0,9),(2,5,6),(2,4,6),
                       (2,5,7),(2,6,18),(2,8,12),(2,17,20),(2,18,20),(2,0.0,1),(2,0,True),(True,0,1)):
            self.assertRaises(ValueError,self.parse,span(*triple))
        for spans in ((span(2,1,4),span(2,1,4)),(span(2,3,5),span(2,1,4)),(span(2,0,5),span(2,2,3))):
            self.assertRaises(ValueError,self.parse,*spans)
        self.packet=batch.make(reader(message('user','字'*241+'\t字符\n换行')),[1])
        self.assertEqual(len(self.parse(span(1,0,240))[1]['S1']['term']),240)
        self.assertEqual(self.parse(*(span(1,n,n+1) for n in range(20)))[1]['S1']['count'],20)
        self.assertRaises(ValueError,self.parse,*(span(1,n,n+1) for n in range(21)))
        for start,end in ((0,241),(240,243),(243,246)):
            self.assertRaises(ValueError,self.parse,span(1,start,end))

    def test_strict_json_bound_to_this_batch(self):
        valid=self.plan(span(2,1,3))
        raw=json.dumps(valid)
        invalid=[None,False,b'{}',valid,'','[]','{}','['*2000,'null',raw+' hidden',
                 raw[:-1]+',"spans":[]}',raw.replace('"start":','"start":0,"start":'),
                 raw.replace('"start": 1','"start": NaN'),raw.replace('"end": 3','"end": 3.0')]
        invalid.extend(json.dumps(dict(valid,**extra)) for extra in [
            dict(review='f'*32),dict(format='trailhistory.mask-plan/2'),dict(path='hidden'),
            dict(spans='hidden'),dict(spans=[None]),dict(spans=[dict(line=2,start=1)]),
            *(dict(spans=[dict(span(2,1,3),**{name:'hidden'})]) for name in ('text','path','replace','command'))])
        for value in invalid:
            with self.assertRaises(ValueError) as caught:batch.parse(value,self.packet)
            self.assertNotIn('hidden',str(caught.exception))
        for packet in (None,{},dict(self.packet,items=[]),dict(self.packet,format='unknown'),
                       dict(self.packet,items=self.packet['items']*2),dict(self.packet,path='hidden')):
            self.assertRaises(ValueError,batch.parse,raw,packet)
