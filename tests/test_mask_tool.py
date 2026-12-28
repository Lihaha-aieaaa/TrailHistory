"""The model-side helper receives one explicit UTF-8 document. No review store."""
import contextlib,io,json,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import review_batch as tool

def encoded(data):return json.dumps(data,ensure_ascii=False).encode()

def run(command,data):
    stream=io.BytesIO(data)
    out=io.StringIO()
    with patch.object(sys,'stdin',io.TextIOWrapper(stream)),contextlib.redirect_stdout(out):
        tool.main([command])
        size=stream.tell()
    return json.loads(out.getvalue()),size

class MaskTool(unittest.TestCase):
    def setUp(self):
        self.packet=dict(format=tool.BATCH,review='1a'*16,items=[
            dict(line=8,role='user',text='🧭甲乙甲乙 [PERSON_1]'),
            dict(line=12,role='tool',text='FixtureWord aaab')])
        self.locate=dict(batch=self.packet,matches=[dict(line=8,term='甲乙'),dict(line=12,term='FixtureWord')])

    def reject(self,cmd,raw):
        out=io.StringIO()
        with patch.object(sys,'stdin',io.TextIOWrapper(io.BytesIO(raw))),contextlib.redirect_stdout(out):
            with self.assertRaises(ValueError) as error:tool.main([cmd])
        self.assertEqual(out.getvalue(),'')
        for item in ('FixtureWord','甲乙','hidden',self.packet['review']):self.assertNotIn(item,str(error.exception))

    def test_examples_need_no_settings_or_project(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        empty=Path(folder.name).resolve()
        names=['recorder.py','review_batch.py']
        for name in names:shutil.copyfile(Path(tool.__file__).with_name(name),empty/name)
        def cli(cmd,data=None):
            result=subprocess.run([sys.executable,'-IB',str(empty/'recorder.py'),'mask-tool',cmd],
                                  cwd=empty,input=encoded(data),capture_output=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stderr,b'')
            self.assertEqual(sorted(p.name for p in empty.iterdir()),names)
            return json.loads(result.stdout)
        doc=cli('schema')
        self.assertEqual(doc['format'],'trailhistory.mask-tool/1')
        self.assertEqual(doc['max_bytes'],tool.MAX_INPUT)
        self.assertEqual(doc['offset_unit'],'unicode_codepoint')
        example=doc['examples']
        self.assertEqual(cli('locate',example['locate']),example['check']['plan'])
        self.assertTrue(cli('check',example['check'])['valid'])

    def test_windows_bom_and_crlf_preserve_codepoint_positions(self):
        self.packet['items'][0]['text']='🧭甲乙\r\n甲乙'
        plan,_=run('locate',b'\xef\xbb\xbf'+encoded(self.locate))
        self.assertEqual(plan['spans'][:2],[dict(line=8,start=1,end=3),dict(line=8,start=5,end=7)])
        self.packet['items'][0]['text']='🧭甲乙\r甲乙'
        self.reject('locate',encoded(self.locate))

    def test_all_exact_occurrences_and_check_outputs_only_counts(self):
        plan,_=run('locate',encoded(self.locate))
        self.assertEqual(plan,dict(format=tool.PLAN,review=self.packet['review'],spans=[
            dict(line=8,start=1,end=3),dict(line=8,start=3,end=5),dict(line=12,start=0,end=11)]))
        info,_=run('check',encoded(dict(batch=self.packet,plan=plan)))
        self.assertEqual(info,dict(format='trailhistory.mask-check/1',valid=True,spans=3,terms=2,
                                   content_reviewed=False,applied=False))
        plan['spans']=[]
        self.assertEqual(run('check',encoded(dict(batch=self.packet,plan=plan)))[0]['terms'],0)
        plan['review']='a'*32
        self.reject('check',encoded(dict(batch=self.packet,plan=plan)))

    def test_no_guessing_overlap_alias_or_hidden_probe(self):
        for literal in ('PERSON','aa'):
            with self.assertRaises(ValueError):
                tool.locate(self.packet,[dict(line=8 if literal=='PERSON' else 12,term=literal)])
        for matches in ([],None,'x'):
            self.reject('locate',encoded(dict(self.locate,matches=matches)))
        for term in ('',' ','aa','ABC','fixtureword','FixtureWord ',None,False,{},['a']):
            self.reject('locate',encoded(dict(self.locate,matches=[dict(line=12,term=term)])))
        for match in (dict(line=8,term='PERSON'),dict(line=8,term='[PERSON_1]'),
                      dict(line=12,term='FixtureWord'),dict(line=12,term='Word'),
                      dict(line=9,term='hidden'),dict(line=True,term='a'),dict(line=8,term='甲',path='hidden')):
            self.reject('locate',encoded(dict(self.locate,matches=self.locate['matches']+[match])))
        for count in (20,21):
            self.packet['items'][0]['text']='字'*count
            raw=encoded(dict(self.locate,matches=[dict(line=8,term='字')]))
            if count==20:self.assertEqual(len(run('locate',raw)[0]['spans']),20)
            else:self.reject('locate',raw)

    def test_bounded_strict_utf8_and_no_extra_channels(self):
        raw=encoded(self.locate)
        for data in (b'',b'\xff',b'[]',b'null',b'['*2000,raw+b' hidden',raw[:-1]+b',"batch":{}}',
                     raw.replace(b'"term":',b'"term":"hidden","term":'),
                     raw.replace(b'"line": 8',b'"line": NaN'),raw.ljust(tool.MAX_INPUT+1),
                     encoded(dict(self.locate,path='hidden')),encoded(dict(self.locate,grant='hidden'))):
            self.reject('locate',data)
        self.reject('check',raw)
        self.assertEqual(run('locate',raw.ljust(tool.MAX_INPUT))[1],tool.MAX_INPUT)
        with patch.object(sys,'stdin',None):
            for argv in ([],['apply'],['check','hidden'],['locate','--file','hidden'],['schema','hidden']):
                with self.assertRaises(ValueError) as error:tool.main(argv)
                self.assertNotIn('hidden',str(error.exception))
