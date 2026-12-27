"""Private search discloses only categories, counts and positions to an agent."""
import contextlib,io,json,os,unittest
from unittest.mock import patch
from pathlib import Path
import recorder as r,test_recorder,test_trace_review

def query(*args):
    out=io.StringIO()
    with contextlib.redirect_stdout(out):
        r.command(['privacy','--json',*args])
    return json.loads(out.getvalue())

class ArchiveIndex(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.name='林某-2024 项目.py'
        (case.f.parent/self.name).write_text('raise Exception()')
        (case.f.parent/'main.py').write_text('pass')
        r.snapshot('filesystem','local','edit')
    def test_explicit_step_metadata_only(self):
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'scan',side_effect=AssertionError),\
             patch.object(r,'read_selected',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            report=query('--step','1')
        self.assertEqual(report['basis'],'archive')
        self.assertEqual(report['steps'],[1])
        self.assertNotIn('main.py',json.dumps(report))
        self.assertNotIn('林某',json.dumps(report,ensure_ascii=False))
        f,=[f for f in report['items'] if 'non_ascii' in f['flags']]
        self.assertEqual(f['kind'],'filename')
        self.assertIn('digits',f['flags'])
        self.assertEqual(f['positions'],[1])
        self.assertEqual(query('--step','1','--pick',f['id'])['items'],[f])
        self.assertEqual(query('--step','1','--kind','directory')['items'][0]['kind'],'directory')
        for a in [('--step','1','--pick','FNotHere'),('--step','3'),('--step','0'),('--task','missing')]:
            with self.assertRaises(ValueError):query(*a)
    def test_hide_out_of_scope_names_and_no_hidden_drop(self):
        with patch.dict(r.CFG,excluded_files=['pair-lab/'+self.name]):
            info=query('--step','1')
        self.assertEqual(info['unavailable'],1)
        self.assertEqual(len([x for x in info['items'] if x['kind']=='filename']),1)
    def test_filename_with_spaces_quoted_or_standalone_argument(self):
        index=r.extension('privacy_search').Index()
        for i,s in enumerate(['修复 “maps/测试 81.py” 文件','maps/测试 81.py',r'maps\测试 81.py','"maps/测试 81.py"']):
            index.add(s,i+1,'assistant')
        self.assertEqual(index.items['filename','测试 81.py']['count'],4)
        self.assertNotIn('测试',json.dumps(index.public(),ensure_ascii=False))
    def test_limits_and_dedup(self):
        index=r.extension('privacy_search').Index()
        for i in range(1000):index.add_path('src/file'+str(i)+'.py',i+1,'archive')
        self.assertTrue(index.truncated)
        self.assertLessEqual(len(index.items),500)
        self.assertNotIn('file117',str(index.public()))

class ReviewIndex(unittest.TestCase):
    def setUp(self):
        self.demo=test_trace_review.Review()
        self.demo.setUp()
        self.addCleanup(self.demo.doCleanups)
        self.case=self.demo.case
        self.share=r.extension('share')
        self.patch=patch.object(self.share,'cli',self.case.fake)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.word='周青2026-备忘录.py'
        self.demo.rows[1]['message']['content']='请检查 "src/'+self.word+'"'
        self.demo.rows[2]['message']['toolCalls'][0]['function']['arguments']=json.dumps({'path':'src/'+self.word})
        self.demo.rows[3]['message']['content']='src/'+self.word+'  exit=1'
        self.demo.rows[4]['message']['content']='测试已复现，尚未修复。'
        self.demo.prep(unsure=[dict(line=3,text='周青')])
        self.folder=self.case.folder
        self.clean=self.folder/'trace.cleaned.jsonl'
        self.receipt=self.folder/'checks.json'
        self.link=dict(self.case.link,closed=True,time=12345)
        (r.HOME/'links').mkdir(exist_ok=True)
        r.write(r.HOME/'links'/(self.link['round']+'.json'),self.link)
    def search(self,*args):
        return query('--review',self.folder.name,*args)
    def test_find_grouped_choices_without_reading_source_or_sending(self):
        def cli(cmd,*args):
            self.assertEqual(cmd,'folders')
            return self.case.fake(cmd,*args)
        before=self.clean.read_bytes(),self.receipt.read_bytes()
        with patch.object(self.share,'cli',cli),patch.object(r,'inventory',side_effect=AssertionError),\
            patch.object(self.share,'digest',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            data=self.search('--kind','filename')
            f,=[row for row in data['items'] if 'non_ascii' in row['flags']]
            self.assertEqual(f['count'],3)
            self.assertEqual(f['positions'],[2,3,4])
            self.assertSetEqual(set(f['roles']),{'user','assistant','tool'})
            self.assertEqual(data['trace']['unsure'],[3])
            self.assertEqual(self.search('--pick',f['id'])['items'],[f])
            for value in (self.word,'周青','src/','测试','exit=1',str(self.case.source),'helper','2026'):
                self.assertNotIn(value,json.dumps(data,ensure_ascii=False))
        self.assertEqual(before,(self.clean.read_bytes(),self.receipt.read_bytes()))
        self.assertFalse(self.case.sent)
    def test_local_only_edit_needs_new_confirmation(self):
        before=self.receipt.read_bytes()
        source=self.case.source.read_bytes()
        info=self.share.redact_local(r,self.link,self.folder,[self.word])
        self.assertEqual(info['masked'],3)
        self.assertFalse(self.case.sent)
        self.assertEqual(self.case.source.read_bytes(),source)
        self.assertNotEqual(before,self.receipt.read_bytes())
        text=self.clean.read_text()
        self.assertNotIn('周青',text)
        self.assertEqual(text.count('[TH_LOCAL_1]'),3)
        self.assertIn('exit=1',text)
        self.assertIn('run1',text)
        self.assertIn('尚未修复',text)
        self.share.redact_local(r,self.link,self.folder,['测试'])
        self.assertIn('[TH_LOCAL_2]',self.clean.read_text())
        self.assertIn('[TH_LOCAL_1]',self.clean.read_text())
        with self.assertRaises(ValueError):self.case.attempt(lambda prompt:'cancel')
        self.assertFalse(self.case.sent)
        self.case.attempt(lambda prompt:'DRAFT '+prompt.split()[-2])
        self.assertEqual(len(self.case.sent),1)
    def test_external_mask_rebinds_only_reviewed_text(self):
        old=r.read(self.receipt)
        before=self.case.source.read_bytes()
        text=self.clean.read_text().replace('src/','[COMPANY_1]/')
        self.clean.write_text(text)
        with self.assertRaises(ValueError):self.search()
        with self.assertRaisesRegex(ValueError,'recheck'):self.case.attempt(lambda _:self.fail())
        with patch.object(r,'scan',wraps=r.scan) as scan,patch.object(r,'inventory',side_effect=AssertionError),\
                patch.object(self.share,'cli',side_effect=lambda cmd: self.case.fake(cmd) if cmd=='folders' else self.fail()):
            summary=r.extension('privacy_search').open_review(r,self.folder.name,recheck=True)[2]
            self.assertEqual(summary['pairs'],1)
            self.assertEqual(summary['reviewed_sha256'],self.share.digest(self.clean))
            self.assertEqual(self.clean.read_text(),text)
            self.assertEqual(r.read(self.receipt)['hashes'][::2],old['hashes'][::2])
            self.assertEqual(self.case.source.read_bytes(),before)
            self.assertFalse(self.case.sent)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.share.main(r,[self.link['round'],'--recheck',self.folder.name])
            self.assertIn(summary['reviewed_sha256'],out.getvalue())
            self.assertNotIn(self.word,out.getvalue())
            scan.assert_called_once()
        with self.assertRaises(ValueError):self.share.receipt(r,self.folder,tuple(old['hashes'][1:]))
        with self.assertRaises(ValueError):self.case.attempt(lambda prompt:'no')
        self.assertFalse(self.case.sent)
        def approve(prompt):
            self.assertIn(summary['reviewed_sha256'][:16],prompt)
            return 'DRAFT '+prompt.split()[-2]
        self.case.attempt(approve)
        self.assertEqual(len(self.case.sent),1)
        self.clean.write_text(text.replace('exit=1','exit=0'))
        with self.assertRaises(ValueError):self.share.recheck_local(r,self.link,self.folder)
        self.assertTrue((self.folder/'draft.attempt').is_file())

    def test_recheck_rejects_changed_inputs_and_scan_failure(self):
        original=self.receipt.read_bytes()
        self.clean.write_text(self.clean.read_text().replace('src/','[LAB_1]/'))
        def recheck():self.share.recheck_local(r,self.link,self.folder)
        for path in [self.case.source,self.folder/'trace.review.json']:
            data=path.read_bytes()
            path.write_bytes(data+b' ')
            with self.assertRaises(ValueError):recheck()
            path.write_bytes(data)
        self.case.allowed=False
        with self.assertRaises(ValueError):recheck()
        self.case.allowed=True
        with patch.object(r,'scan',side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):recheck()
        with patch.object(r,'scan',side_effect=lambda d:self.clean.write_bytes(b'changed')):
            with self.assertRaises(ValueError):recheck()
        self.assertEqual(self.receipt.read_bytes(),original)
        legacy=json.loads(original)
        del legacy['structure']
        r.write(self.receipt,legacy)
        with self.assertRaisesRegex(ValueError,'旧副本'):recheck()
        self.assertFalse(self.case.sent)

    def test_external_redaction_pins_role_order_tool_shape_and_blocks_media(self):
        data=self.clean.read_text()
        receipt=self.receipt.read_bytes()
        rows=data.splitlines(keepends=True)
        for text in [data.replace('run1','run2'),data.replace('"shell"','"changed"'),
                     data.replace('"tool"','"system"'),data.replace('path','file'),
                     data.replace('exit=1',self.demo.mail),data.replace('exit=1','data:image/png'),
                     data.replace('exit=1','x","images":[],"more":"y'),
                     ''.join(rows[:2]+rows[3:]),''.join(rows[:2]+rows[3:4]+rows[2:3]+rows[4:]),
                     data+rows[-1],data.replace('0123456789abcdef','changed')]:
            self.assertNotEqual(text,data)
            self.clean.write_text(text)
            with self.assertRaises(ValueError):self.share.recheck_local(r,self.link,self.folder)
            self.assertEqual(receipt,self.receipt.read_bytes())
        self.assertFalse(self.case.sent)

    def test_no_path_or_revocation_bypass(self):
        for name in ['../'+self.folder.name,str(self.folder),'1234567890-../bogus','..','']:
            with self.assertRaises(ValueError):query('--review',name)
        self.case.allowed=False
        with self.assertRaises(ValueError):self.search()
        with self.assertRaises(ValueError):self.share.redact_local(r,self.link,self.folder,[self.word])
        self.case.allowed=True
        self.clean.write_bytes(self.clean.read_bytes()+b' ')
        with self.assertRaises(ValueError):self.search()
        with self.assertRaises(ValueError):self.share.redact_local(r,self.link,self.folder,[self.word])
        self.assertFalse(self.case.sent)
    def test_stale_or_broken_edits_leave_original(self):
        data=self.clean.read_bytes()
        for terms in [[],[''],['not here'],['run1'],['[TH_LOCAL_4]'],[self.word,'badword']]:
            with self.assertRaises(ValueError):self.share.redact_local(r,self.link,self.folder,terms)
            self.assertEqual(data,self.clean.read_bytes())
        with patch.object(r,'scan',side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):self.share.redact_local(r,self.link,self.folder,[self.word])
        self.assertEqual(data,self.clean.read_bytes())
        r.write(r.HOME/'trimmed.json',dict(generation=7))
        with self.assertRaises(ValueError):self.search()
    def test_plan_never_access_sessions(self):
        with patch.object(self.share,'cli',side_effect=lambda cmd: self.case.fake(cmd) if cmd=='folders' else self.fail()),\
             patch.object(r,'open_rollout',side_effect=AssertionError):
            records=[dict(source='codex',session=r.fingerprint('abc'),round=self.link['round'],files=[],action='prompt'),
                     dict(source='codex',session=r.fingerprint('abc'),round='ababababab',files=[],action='test'),
                     dict(source='codex',session=r.fingerprint('abc'),round=self.link['round'],files=['A\tdemo.py'],action='edit')]
            info=self.share.plan(r,records)
            self.assertTrue(info['permitted'])
            row,=info['sessions']
            self.assertEqual(row['selected_round_steps'],[1,3])
            self.assertEqual(row['other_round_steps'],[2])
            self.assertEqual(row['changes'],1)
            self.assertTrue(row['changed_after_check'])
            self.assertNotIn('demo.py',str(row))
            self.case.allowed=False
            self.assertFalse(self.share.plan(r,records)['permitted'])
    def test_hidden_folders_policy_is_rechecked_within_root(self):
        receipt=r.read(self.receipt)
        receipt['scope']='pair-lab'
        r.write(self.receipt,receipt)
        def rules(cmd,*args):
            self.assertEqual(cmd,'folders')
            return {'include':[str(r.ROOT)],'exclude':[str(r.ROOT/'pair-lab')]}
        with patch.object(self.share,'cli',rules):
            with self.assertRaises(ValueError):self.search()
    def test_same_word_different_case_and_nonliteral_identity(self):
        self.demo.rows[3]['message']['content']='MacName.PY macname.py MACNAME.PY'
        self.demo.prep()
        copy=self.case.folder/'trace.cleaned.jsonl'
        info=self.share.redact_local(r,self.link,self.case.folder,['MacName.PY'])
        self.assertEqual(info['masked'],3)
        self.assertEqual(copy.read_text().count('[TH_LOCAL_1]'),3)
        self.assertNotIn('macname.py',copy.read_text().lower())

    def test_one_page_retains_only_this_session_and_metadata(self):
        (r.HOME/'history.git').mkdir()
        turn=self.link['round']
        def row(action,code='',files=(),key='a'*10,sid='abc'):
            return dict(source='codex',round=key,session=r.fingerprint(sid),files=files,result=code,action=action)
        records=[row('prompt'),row('test','pytest privatefile.py exit=1'),
                 row('edit',files=['M\tpair-lab/'+self.word]),row('test','exit=0'),
                 row('prompt',key=turn),row('edit',files=['A\tpair-lab/extras/'+self.word],key=turn),
                 row('test','exit=0',sid='unrelated'),row('edit',files=['M\tpair-lab/'+self.word],sid='elsewhere')]
        with patch.object(r.extension('report'),'history',return_value=records) as read,\
                patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
            data=self.search('--kind','filename')
            read.assert_called_once_with(r)
            self.assertEqual(data['items'][0]['candidate_steps'],[3,6])
            self.assertEqual(data['coverage']['context_steps'],[3,6])
            self.assertEqual(data['coverage']['edits_after_check'],[6])
            self.assertFalse(data['session_reviewed'])
            out=io.StringIO()
            with contextlib.redirect_stdout(out):r.command(['privacy','--review',self.folder.name])
            result=out.getvalue()
            for value in ('#2 exit=1','未见复测。  #6','同名候选步骤 #3 #6','副本行 #3',
                          '沿用刚才的启动入口','从 --project 开始',
                          '--project default timeline context --step 3','--project default timeline context --step 6'):
                self.assertIn(value,result)
            for value in ('#7','#8','privatefile',self.word,'extras/',str(self.case.source)):
                self.assertNotIn(value,result+json.dumps(data,ensure_ascii=False))
    def test_command_paths_and_aliases(self):
        index=r.extension('privacy_search').Index()
        index.add('pytest src/example.py',2,'assistant')
        self.assertIn(('directory','src'),index.items)
        self.assertNotIn(('directory','pytest src'),index.items)
        self.share.redact_local(r,self.link,self.folder,[self.word])
        report=self.search()
        self.assertEqual(report['trace']['aliases'],3)
        self.assertEqual(report['trace']['masked'],0)
        self.assertNotIn(self.word,json.dumps(report,ensure_ascii=False))
    def test_unknown_or_compound_exit_is_not_claimed_as_pass(self):
        def test(detail):
            checks=self.share.coverage(r,[dict(source='codex',round=self.link['round'],action='test',
                     result=detail,session=r.fingerprint('abc'),files=[])],[self.link])
            return checks[0]['check_steps'][0]
        self.assertEqual(test('exit=?')['result'],'unknown')
        self.assertEqual(test('exit=0 scope=compound')['result'],'unknown')
        self.assertIsNone(test('exit=1 exit=0')['exit_code'])

    def test_viewer_reuses_verified_bytes_but_edit_send_and_cli_still_check_everything(self):
        scope=r.extension('privacy_search')
        checker=r.extension('trace_review')
        reference=scope.open_review(r,self.folder.name)
        with patch.object(checker,'unsafe',side_effect=AssertionError('read-only duplicate scan')):
            viewed=scope.open_review(r,self.folder.name,allow_blocked=True)
            self.assertEqual(viewed[2],reference[2])
            self.assertEqual(viewed[3].items,reference[3].items)
            _,_,shown,reader=r.extension('redaction_panel').prepare_view(r,viewed)
        # A rule updated since cleaning must still block preview, write, recheck, CLI and send.
        with patch.object(checker,'unsafe',return_value=True):
            for op in (lambda:self.share.preview_mask(r,self.folder,reader.body,[self.word],shown=shown),
                       lambda:self.share.redact_local(r,self.link,self.folder,[self.word],shown=shown),
                       lambda:self.share.recheck_local(r,self.link,self.folder),lambda:self.search(),
                       lambda:self.share.prepare_draft(r,self.link,self.folder,self.case.meta,shown=shown)):
                with self.assertRaises(ValueError):op()
        self.assertFalse(self.case.sent)
    def test_viewer_refuses_changed_data_images_and_inconsistent_structure(self):
        scope=r.extension('privacy_search')
        def view():return scope.open_review(r,self.folder.name,allow_blocked=True)
        for path in [self.clean,self.folder/'trace.review.json']:
            saved=path.read_bytes()
            path.write_bytes(saved+b' ')
            with self.assertRaises(ValueError):view()
            path.write_bytes(saved)
        images=self.folder/'trace.images'
        images.mkdir()
        with self.assertRaises(ValueError):view()
        images.rmdir()
        state=r.read(self.receipt)
        r.write(self.receipt,dict(state,structure='0'*64))
        with self.assertRaises(ValueError):view()
        state.pop('structure')
        r.write(self.receipt,state)
        with patch.object(r.extension('trace_review'),'unsafe',return_value=True):
            with self.assertRaises(ValueError):view()
        self.assertFalse(self.case.sent)
    def test_reader_never_combines_old_summary_with_replaced_copy(self):
        search=r.extension('privacy_search')
        panel=r.extension('redaction_panel')
        pair=search.open_review(r,self.folder.name)
        _,docs,original,reader=panel.prepare_view(r,pair)
        self.assertEqual(reader.body,docs['trace.cleaned.jsonl'])
        self.assertIn(self.word,reader.body)
        self.assertEqual(reader.lines,len(reader.body.splitlines()))
        self.share.redact_local(r,self.link,self.folder,[self.word],shown=original)
        with self.assertRaisesRegex(ValueError,'复核文件已改变'):
            panel.prepare_view(r,pair)
        new,_,verified,reader=panel.prepare_view(r,search.open_review(r,self.folder.name))
        self.assertEqual(verified,(new[2]['reviewed_sha256'],new[2]['report_sha256']))
        self.assertNotEqual(verified[0],original[0])
        self.assertNotIn(self.word,reader.body)
        self.assertIn('[TH_LOCAL_1]',reader.body)
        self.assertFalse(self.case.sent)

    def test_stale_review_window_cannot_edit_or_submit_new_copy(self):
        docs,original=self.share.display_copy(r,self.folder,False)
        self.assertEqual(docs['trace.cleaned.jsonl'],self.clean.read_text(encoding='utf-8'))
        self.share.redact_local(r,self.link,self.folder,[self.word],shown=original)
        text,updated=self.share.display_copy(r,self.folder,False)
        self.assertNotEqual(updated,original)
        self.assertIn('[TH_LOCAL_1]',text['trace.cleaned.jsonl'])
        with patch.object(self.share,'cli',side_effect=AssertionError('stale window')):
            with self.assertRaisesRegex(ValueError,'重新打开'):
                self.share.redact_local(r,self.link,self.folder,['检查'],shown=original)
            with self.assertRaisesRegex(ValueError,'重新打开'):
                self.share.draft(r,self.link,self.folder,self.case.meta,lambda _:self.fail(),shown=original)
        self.assertEqual(self.share.display_copy(r,self.folder,False)[1],updated)
        self.assertFalse(self.case.sent)
        self.clean.write_bytes(self.clean.read_bytes()+b' ')
        with self.assertRaises(ValueError):self.share.display_copy(r,self.folder,False)
    def test_short_title_rejected_before_account_or_session_access(self):
        with patch.object(self.share,'cli',side_effect=AssertionError):
            for title in ('ok','短','    abc  ','a'*121):
                with self.assertRaisesRegex(ValueError,'标题'):
                    self.share.draft(r,self.link,self.folder,dict(self.case.meta,title=title),lambda _:self.fail())
        self.assertFalse(self.case.sent)
