"""Test real STS shapes and synthetic identifiers only. The sender is always replaced."""
import json,unittest,contextlib,io
from pathlib import Path
from unittest.mock import patch
import recorder as r,share,test_safety

class Review(unittest.TestCase):
    def setUp(self):
        self.case=test_safety.Share()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.source=self.case.source
        self.original=self.source.read_bytes()
        self.mac='/'+'Users'+'/DemoOwner'
        self.linux='/'+'home'+'/DemoOwner'
        self.win='C:'+'\\'+'Users'+'\\DemoOwner'
        self.mail='helper'+'@example.invalid'
        self.phone='139'+'00001234'
        self.rows=[dict(type='session',id='0123456789abcdef',harness='codex'),
               self.message('user','Investigate '+self.mac+'/project/main.py and '+self.mail),
               self.message('assistant','Running tests',toolCalls=[dict(id='run1',function=dict(name='shell',arguments=json.dumps(
                        dict(cwd=self.win+'\\project',cmd='pytest tests/demo.py'))))]),
               self.message('tool',self.linux+'/project: failed exit=1\n'+self.phone,toolCallId='run1'),
               self.message('assistant','Fixed '+self.mac+'/project/main.py; no rerun. '+self.mail)]
    def message(self,role,content,**extra):return dict(type='message',message=dict(role=role,content=content,**extra))
    def prep(self,rows=None,unsure=None):
        def fake(cmd,*args):
            result=self.case.fake(cmd,*args)
            if cmd=='prep':
                clean=Path(args[-1])
                clean.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in (rows or self.rows)),encoding='utf-8')
                if unsure:
                    f=clean.parent/'trace.review.json'
                    r.write(f,dict(r.read(f),unsure=unsure))
            return result
        summary={}
        with patch.object(share,'cli',fake),contextlib.redirect_stdout(io.StringIO()):
            self.case.folder=share.prepare(r,r.HOME/'share',self.source,self.case.link['round'],summary=summary)
        self.assertEqual(self.original,self.source.read_bytes())
        self.assertFalse(self.case.sent)
        return summary
    def test_only_phone_like_hex_call_ids_are_pseudonymized_consistently_during_prep(self):
        key='call_'+'abceffff'+self.phone+'d'*13
        self.rows[2]['message']['toolCalls'][0]['id']=key
        self.rows[3]['message']['toolCallId']=key
        summary=self.prep()
        self.assertFalse(summary['blocked'])
        self.assertEqual(summary['pairs'],1)
        result=(self.case.folder/'trace.cleaned.jsonl').read_text()
        self.assertNotIn(self.phone,result)
        rows=[json.loads(x) for x in result.splitlines()]
        changed=rows[2]['message']['toolCalls'][0]['id']
        self.assertEqual(changed,rows[3]['message']['toolCallId'])
        self.assertNotEqual(key,changed)
        self.assertEqual(self.source.read_bytes(),self.original)
        self.assertFalse(share.inspect_copy(r,self.case.link,self.case.folder)['blocked'])
        self.rows[2]['message']['toolCalls'][0]['id']=self.phone
        self.rows[3]['message']['toolCallId']=self.phone
        self.assertTrue(self.prep()['blocked'])
    def test_preserve_useful_feedback_and_call_ids(self):
        summary=self.prep()
        folder=self.case.folder
        data=(folder/'trace.cleaned.jsonl').read_text()
        rows=[json.loads(line) for line in data.splitlines()]
        for hidden in ('DemoOwner',self.phone,self.mail):
            self.assertNotIn(hidden,data)
            self.assertNotIn(hidden,(folder/'checks.json').read_text())
            self.assertNotIn(hidden,json.dumps(summary))
        self.assertIn('/project/main.py',data)
        self.assertIn('failed exit=1',data)
        self.assertEqual(data.count('[TH_EMAIL_1]'),2)
        self.assertEqual(data.count('[TH_HOME_1]'),2)
        self.assertIn('[TH_HOME_2]',data)
        call=rows[2]['message']['toolCalls'][0]
        self.assertEqual(call['id'],rows[3]['message']['toolCallId'])
        self.assertEqual(json.loads(call['function']['arguments'])['cmd'],'pytest tests/demo.py')
        self.assertEqual(summary['pairs'],1)
        self.assertEqual(summary['unmatched'],0)
        self.assertEqual(summary['user'],1)
        self.assertEqual(summary['assistant'],2)
        self.assertTrue(summary['reply_after_tools'])
        self.assertFalse(summary['blocked'])
        self.case.attempt(lambda prompt:'DRAFT '+prompt.split()[-2])
        self.assertEqual(len(self.case.sent),1)
    def test_residual_and_review_details_do_not_leave_device(self):
        example='confidential-example'
        for txt in ('Bearer '+'x'*21,'password'+' = unreviewed-value','https://example.invalid/reset?t=abc123',
                    '学'+'号 00204801','心理'+'课课堂笔记','个人'+'信息','http://localhost/u?session=abc'):
            with self.subTest(k=txt[:2]):
                self.rows[3]['message']['content']=txt
                summary=self.prep(unsure=[{'text':example,'line':3,'label':'name'}])
                self.assertTrue(summary['blocked'])
                self.assertIn(4,summary['blocked'])
                self.assertEqual(summary['unsure'],[3])
                self.assertNotIn(example,json.dumps(summary))
                self.assertNotIn(txt,json.dumps(summary))
                with self.assertRaises(ValueError):self.case.attempt(lambda _:self.fail('must stop before confirmation'))
                self.assertFalse(self.case.sent)
    def test_unknown_model_findings_stay_visible_and_missing_pairs_warn(self):
        rows=self.rows[:3]+[self.message('tool','exit=0',toolCallId='absent')]
        summary=self.prep(rows,unsure=[{'line':2,'text':'subject'},{'line':None,'text':'other'}])
        self.assertFalse(summary['reply_after_tools'])
        self.assertEqual(summary['pairs'],0)
        self.assertEqual(summary['unmatched'],2)
        self.assertEqual(summary['gap_lines'],[3,4])
        self.assertEqual(summary['unsure'],[2])
        self.assertEqual(summary['unsure_count'],2)
        self.assertFalse(summary['blocked'])
    def test_structural_keys_and_original_review_not_rewritten(self):
        self.rows[2]['message']['toolCalls'][0]['id']=self.mail
        summary=self.prep()
        self.assertIn(3,summary['blocked'])
        self.assertIn(self.mail,(self.case.folder/'trace.cleaned.jsonl').read_text())
        self.assertNotIn(self.mail,json.dumps(summary))
    def test_receipt_tampering_attachment_or_file_substitution_rejected(self):
        self.prep()
        clean=self.case.folder/'trace.cleaned.jsonl'
        clean.write_text(clean.read_text().replace('Fixed','Modified'))
        with self.assertRaises(ValueError):self.case.attempt(lambda _:self.fail())
        self.assertFalse(self.case.sent)
        for data in ('strange.png',{'url':'data:image/png;base64,stub'}):
            self.rows[1]['message']['attachments']=[data]
            with self.assertRaises(ValueError):self.prep()
        clean.unlink()
        try:clean.symlink_to(self.source)
        except OSError:self.skipTest('No symlink support')
        with self.assertRaises(ValueError):share.validate(r,clean.parent,self.source)
        self.assertEqual(self.source.read_bytes(),self.original)
    def test_image_code_literals_are_not_image_payloads(self):
        examples=["const prefix='data:image/jpeg;base64,'","src='data:image/svg+xml;base64,'+encode(data)",
                  "if x.startswith('data:image/png;base64,iVBOR') and ok: return",
                  "matcher=/gif|data:image|svg/","draw(\"data:image/png;base64,\"+encoded)"]
        self.rows[3]['message']['content']='\n'.join(examples)
        self.rows[2]['message']['toolCalls'][0]['function']['arguments']=json.dumps(dict(script=examples))
        self.assertFalse(self.prep()['blocked'])
        text=(self.case.folder/'trace.cleaned.jsonl').read_text()
        self.assertEqual(text.count('data:image'),len(examples)*2)
    def test_image_payload_after_code_literal_is_still_rejected(self):
        for suffix in ('data:image/png;base64,stub',"x.startswith('data:image/png;base64,iVBORabc')",
                       'data:image/svg+xml,%3Csvg','DATA:IMAGE/JPEG;base64,xx','iVBORw0KGgo','A'*540):
            with self.subTest(kind=len(suffix)):
                self.rows[3]['message']['content']="src='data:image/png;base64,'+encode(data)\n"+suffix
                with self.assertRaisesRegex(ValueError,'附件或编码'):self.prep()
    def test_legacy_receipt_cannot_approve_unmasked_content(self):
        folder=self.case.folder
        clean=folder/'trace.cleaned.jsonl'
        clean.write_text(''.join(json.dumps(x)+'\n' for x in self.rows))
        hashes=[share.digest(p) for p in [self.source,clean,folder/'trace.review.json']]
        r.write(folder/'checks.json',hashes)
        with self.assertRaises(ValueError):self.case.attempt(lambda _:self.fail())
        self.assertFalse(self.case.sent)
    def test_personal_metadata_and_code_injection_are_not_approved(self):
        self.prep()
        for sample in ('unverified '+self.mail,'private '+self.win,'https://example.invalid/a?key=hidden'):
            self.case.meta['notes']=sample
            with self.assertRaises(ValueError):self.case.attempt(lambda _:self.fail())
            self.assertFalse(self.case.sent)
    def test_exact_aliases_and_limits(self):
        self.rows[1]['message']['content']='Fix "'+self.win+' Smith\\目录\\期末讨论 003.py" and '+self.mac+' then run tests.'
        self.rows[3]['message']['content']='Blocked? /tmp/项目/期末讨论 003.py\nexit=1'
        summary=self.prep()
        data=(self.case.folder/'trace.cleaned.jsonl').read_text()
        for word in ('DemoOwner',' Smith'):self.assertNotIn(word,data)
        self.assertIn('then run tests.',data)
        self.assertIn('期末讨论 003.py',data)
        self.assertEqual(summary['unmatched'],0)
        self.assertTrue(summary['reply_after_request'])
        self.assertNotIn('期末讨论',json.dumps(summary,ensure_ascii=False))
    def test_never_mask_past_consent_or_control_fields(self):
        for value in ('不留档','do not log this','https://e.invalid/?to='+self.mail,'[TH_HOME_1]','@'+Path.home().name+'.txt'):
            self.rows[1]['message']['content']=value
            with self.subTest(s=value[:2]):
                result=self.prep()
                self.assertIn(2,result['blocked'])
                with self.assertRaises(ValueError):self.case.attempt(lambda _:self.fail('must not confirm'))
    def test_no_final_reply_after_followup(self):
        result=self.prep(self.rows+[self.message('user','One last change?')])
        self.assertTrue(result['reply_after_tools'])
        self.assertFalse(result['reply_after_request'])
        self.assertEqual(result['gap_lines'],[6])
    def test_response_order_and_mask_only_message(self):
        for rows in ([self.rows[0],self.rows[-1],self.rows[1]],
                     [self.rows[0],self.rows[1],self.message('assistant','[COMPANY_1]')],
                     [self.rows[0],self.rows[1],self.message('assistant',self.mail)]):
            with self.assertRaisesRegex(ValueError,'用户请求之后'):self.prep(rows)
        self.assertFalse(self.case.sent)
    def test_embedded_auth_is_not_silently_treated_as_an_email(self):
        dummy='demo:'+'synthetic'
        for value in ('curl -u '+dummy+' https://example.invalid',
                      'curl --user="'+dummy+'" https://example.invalid',
                      'curl --proxy-user '+dummy,
                      'https://'+dummy+'@host.invalid/file'):
            rows=[self.rows[0],self.message('user','Run the request'),
                  self.message('assistant','Checking locally'),self.message('tool',value,toolCallId='missing')]
            self.assertIn(4,self.prep(rows)['blocked'])
            with self.assertRaises(ValueError):self.case.attempt(lambda _:self.fail())
        self.assertFalse(self.case.sent)
    def test_failed_task_with_gap_is_reviewable_but_not_sent_twice(self):
        summary=self.prep(self.rows[:4])
        self.assertEqual(summary['gap_lines'],[4])
        self.case.meta['outcome']='failed'
        def confirm(prompt):
            self.assertIn('缺口',prompt)
            self.case.meta['notes']='modified during confirmation'
            return 'DRAFT '+prompt.split()[-2]
        self.case.attempt(confirm)
        self.assertIn('sample only',self.case.sent[0])
        self.assertIn('failed',self.case.sent[0])
        with self.assertRaisesRegex(ValueError,'重复上传'):self.case.attempt(lambda _:self.fail())
        self.assertEqual(len(self.case.sent),1)
    def test_ambiguous_upload_cannot_be_repeated_by_a_second_window(self):
        original=self.case.fake
        def fail(cmd,*args):
            if cmd=='upload':raise TimeoutError()
            return original(cmd,*args)
        with patch.object(share,'cli',fail),self.assertRaises(TimeoutError):
            self.case.attempt(lambda prompt:'DRAFT '+prompt.split()[-2])
        with self.assertRaisesRegex(ValueError,'重复上传'):self.case.attempt(lambda _:self.fail())
        self.assertFalse(self.case.sent)
    def test_no_temp_write_for_an_unchanged_clean_copy(self):
        copy=[self.message('user','fix it'),self.message('assistant','Done')]
        with patch.object(share.tempfile,'TemporaryDirectory',side_effect=AssertionError('no staging needed')):
            result=self.prep(copy)
        self.assertEqual(result['masked'],0)
    def test_account_shown_and_rechecked(self):
        def switch(prompt):
            self.assertIn('fixture-user',prompt)
            self.case.account='changed-owner'
            return 'DRAFT '+prompt.split()[-2]
        with self.assertRaises(ValueError):self.case.attempt(switch)
        self.case.account=''
        with self.assertRaises(ValueError):self.case.attempt(lambda _:self.fail())
        self.assertFalse(self.case.sent)
    def test_nested_sensitive_metadata_and_attachments(self):
        fn=self.rows[2]['message']['toolCalls'][0]['function']
        for key in ['pass'+'word','API_KEY','auth'+'orization','cookie','access_token','token','session_token']:
            for encode in [lambda v:v,json.dumps]:
                fn['arguments']=encode({key:'example value!'})
                summary=self.prep()
                self.assertIn(3,summary['blocked'],(key,encode))
        fn['arguments']=json.dumps(dict(attachments=['photo.png']))
        with self.assertRaises(ValueError):self.prep()
    def test_mask_does_not_reveal_other_ids(self):
        self.rows[1]['message']['content']='Call +86 139-0000-0000 or 137 0000 0000'
        summary=self.prep()
        self.assertFalse(summary['blocked'])
        self.assertNotIn('0000',(self.case.folder/'trace.cleaned.jsonl').read_text())
        self.rows[1]['message']['content']='https://example.invalid/'+self.mac+'/source?pass=xxx'
        self.assertIn(2,self.prep()['blocked'])
    def test_no_inadvertent_storage_of_control_directives(self):
        for txt in ('do not upload','不要上传','请不要分享','请勿记录','不允许上传','禁止分享','不要把这些信息留档'):
            self.rows[1]['message']['content']=txt
            self.assertIn(2,self.prep()['blocked'],txt)
