import contextlib,io,json,os,sys,tempfile,unittest,time
from pathlib import Path
from unittest.mock import patch
import recorder as r,storage,share,test_recorder

class Storage(unittest.TestCase):
    def test_guard_and_gc(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        with patch.object(r,'REPO',''),patch.dict(r.CFG,limit_mib=0):
            case.f.write_text('test')
            with self.assertRaises(RuntimeError):r.snapshot('filesystem','local','change')
            self.assertEqual(case.base,r.head())
            self.assertTrue((r.HOME/'storage.issue').exists())
            with patch.dict(r.CFG,limit_mib=256):
                storage.guard(r,True)
                self.assertFalse((r.HOME/'storage.issue').exists())
                r.snapshot('filesystem','local','change')
                r.record('codex',dict(cwd=str(r.ROOT),session_id='test',turn_id='x',hook_event_name='UserPromptSubmit',prompt='keep me'))
                head=r.head()
                keep=r.HOME/'links'/(r.fingerprint('test|x')+'.json')
                orphan=r.HOME/'links/0000000000.json'
                r.write(orphan,dict(round=orphan.stem,trace=orphan.stem))
                for p in [keep,orphan]:os.utime(p,(1,1))
                with contextlib.redirect_stdout(io.StringIO()):
                    storage.main(r,[])
                    self.assertTrue(orphan.exists())
                    storage.main(r,['--compact','--prune'])
                self.assertTrue(keep.exists())
                self.assertFalse(orphan.exists())
                self.assertEqual(head,r.head())
                self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'test')

class Share(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        base=Path(t.name).resolve()
        cfg=patch.multiple(r,ROOT=base/'game',HOME=base/'store',BASE=base/'store',SESSIONS=base/'sessions',
                           CFG=dict(r.CFG,root=str(base/'game')))
        cfg.start();self.addCleanup(cfg.stop)
        for d in (r.ROOT,r.HOME,r.SESSIONS):d.mkdir()
        r.write(r.BASE/'settings.json',r.CFG)
        self.source=r.SESSIONS/'rollout-abc.jsonl'
        self.source.write_text('sample')
        self.link=dict(agent='codex',session='abc',round='1234567890',time=12345,closed=True)
        (r.HOME/'links').mkdir()
        r.write(r.HOME/'links'/(self.link['round']+'.json'),self.link)
        self.meta=dict(title='test',notes='sample only',outcome='unsure')
        self.allowed=True
        self.sent=[]
        self.adapter=patch.object(share,'cli',self.fake)
        self.adapter.start();self.addCleanup(self.adapter.stop)
        self.folder=share.prepare(r,r.HOME/'share',self.source,self.link['round'])

    def fake(self,cmd,*args):
        if cmd=='whoami':
            name=getattr(self,'account','fixture-user')
            return dict(logged_in=bool(name),name=name,site=share.SITE)
        if cmd=='folders':return dict(include=[str(r.ROOT)],exclude=[] if self.allowed else [str(r.ROOT)])
        if cmd=='list':return [dict(harness='codex',folder=str(r.ROOT),path=str(self.source))]
        if cmd=='check':return dict(allowed=True,path=str(self.source),folder=str(r.ROOT))
        if cmd in ('model','gitleaks'):return dict(installed=True)
        if cmd=='prep':
            self.assertIn('--model',args)
            self.assertIn('--no-images',args)
            clean=Path(args[-1])
            clean.write_text(''.join(json.dumps(dict(message=dict(role=role,content='example')))+'\n' for role in ('user','assistant')))
            data=dict(secret_lines=[],model=dict(ran=True),gitleaks=dict(ran=True))
            r.write(clean.parent/'trace.review.json',dict(session=str(self.source),cleaned=str(clean),pictures=None,unsure=[],**data))
            return dict(source=str(self.source),path=str(clean),harness='codex',images=0,image_dir=None,**data)
        self.assertEqual(cmd,'upload')
        self.sent.append(args)
        return dict(uploaded=True,images=0,anonymous=False,id='example',review_url='https://commontraces.org/draft/example')

    def attempt(self,confirm):
        with patch.object(sys.stdin,'isatty',return_value=True),patch('builtins.input',side_effect=confirm):
            share.draft(r,self.link,self.folder,self.meta)

    def test_project_must_still_be_active_after_confirmation(self):
        def archive(prompt):
            r.write(r.BASE/'projects.json',{'sample':dict(root=str(r.ROOT),archived=True)})
            return 'DRAFT '+prompt.split()[-2]
        parent=r.HOME.parent/'projects'
        parent.mkdir()
        moved=parent/'sample'
        r.HOME.rename(moved)
        with patch.multiple(r,HOME=moved,BASE=parent.parent):
            r.write(r.BASE/'projects.json',{'sample':r.CFG})
            self.folder=share.prepare(r,r.HOME/'share',self.source,self.link['round'])
            with self.assertRaisesRegex(ValueError,'已归档'):
                self.attempt(archive)
            self.assertFalse(self.sent)
    def test_default_project_permission_must_still_match_the_open_view(self):
        for change in (dict(scope=[]),dict(excluded_files=['pair-lab/private.py']),
                       dict(root=str(r.ROOT.parent)),dict(archived=True),dict(demo=True)):
            with self.subTest(change=change):
                r.write(r.BASE/'settings.json',r.CFG)
                prompt,send=share.prepare_draft(r,self.link,self.folder,self.meta)
                r.write(r.BASE/'settings.json',dict(r.CFG,**change))
                with self.assertRaises(ValueError):send('DRAFT '+prompt.split()[-2])
                self.assertFalse(self.sent)
                self.assertFalse((self.folder/'draft.attempt').exists())

    def test_invalid_cleaner_response_cannot_issue_a_review_receipt(self):
        for changed in (dict(images=False),dict(model={'ran':1}),dict(gitleaks={'ran':'yes'}),
                        dict(gitleaks={'ran':True,'left':[2]})):
            def altered(command,*args):
                data=self.fake(command,*args)
                return dict(data,**changed) if command=='prep' else data
            with self.subTest(changed=changed),patch.object(share,'cli',altered),self.assertRaises(ValueError):
                share.prepare(r,r.HOME/'share',self.source,self.link['round'])
        self.assertEqual(list((r.HOME/'share').glob('*/checks.json')),[self.folder/'checks.json'])

    def test_query_failure_is_not_an_upload_warning(self):
        command=self.adapter.temp_original
        with patch.object(share,'executable',return_value=['local']),patch.object(share.subprocess,'run') as run:
            run.return_value.returncode=2
            for op in ('list','folders','check','prep','whoami'):
                with self.assertRaises(ValueError) as ex:command(op)
                self.assertIn('未发送',str(ex.exception))
                self.assertNotIn('上传结果不明',str(ex.exception))
            with self.assertRaisesRegex(ValueError,'上传结果不明'):command('upload')
    def test_no_short_timer_for_local_model_or_private_paths_in_timeout(self):
        command=self.adapter.temp_original
        with patch.object(share,'executable',return_value=['local']),patch.object(share.subprocess,'run') as run:
            run.return_value.returncode=0
            run.return_value.stdout=b'{}'
            for op in ('prep','check'):
                command(op,str(self.source))
                self.assertIsNone(run.call_args.kwargs['timeout'])
                self.assertEqual(run.call_args.kwargs['env']['HF_HUB_OFFLINE'],'1')
            run.side_effect=share.subprocess.TimeoutExpired(['cli',str(self.source)],90)
            for op in ('folders','prep','upload'):
                with self.assertRaises(ValueError) as error:command(op,str(self.source))
                self.assertNotIn(str(self.source),str(error.exception))
                self.assertIn('上传结果不明' if op=='upload' else '未发送',str(error.exception))
            self.assertEqual(run.call_args.kwargs['timeout'],90)


    def test_pinned_cli_and_local_model_share_a_process_only_for_known_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            script=root/'commontraces.py'
            script.write_text('example')
            python=root/'model-env'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
            python.parent.mkdir(parents=True)
            python.write_text('interpreter')
            python.chmod(0o700)
            command=['system','-IB',str(script)]
            with patch.object(share,'LOCAL',script),patch.object(share,'MODEL_CACHE',root):
                self.assertEqual(share.model_command(command),command)
                with patch.object(share,'MODEL_MODULES',{share.digest(script)}):
                    self.assertEqual(share.model_command(command),[str(python),'-IB','-X','utf8',str(script)])
                    self.assertEqual(share.model_command(['another']),['another'])
                    python.unlink()
                    self.assertEqual(share.model_command(command),command)

    def test_approved_external_cli_uses_local_model_without_cleartext_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            windows=os.name=='nt'
            cli=root/'cli'
            entry=cli/('Scripts/commontraces.exe' if windows else 'bin/commontraces')
            module=cli/('Lib/site-packages/commontraces.py' if windows else
                        'lib/python3.13/site-packages/commontraces.py')
            python=root/'model-env'/('Scripts/python.exe' if windows else 'bin/python')
            for f in (entry,python,module):
                f.parent.mkdir(parents=True,exist_ok=True)
                f.write_bytes(b'fixture')
                f.chmod(0o700)
            (cli/'pyvenv.cfg').touch()
            cmd=[str(entry)]
            with patch.object(share,'MODEL_CACHE',root):
                self.assertEqual(share.model_command(cmd),cmd)
                for digest in ('b280f499785027ae35293a5f690c0420a00fbdcaff5e4f52af0cbf2ebcc4d49f',
                               '56877dfd982be31190bfe3ce1719e1db39079628312aa4138615508b439e8195'):
                    with self.subTest(digest=digest),patch.object(share,'digest',return_value=digest):
                        self.assertEqual(share.model_command(cmd),[str(python),'-IB','-X','utf8',str(module)])

    def test_other_cli_and_launchers_remain_unchanged(self):
        for command in (['/nonexistent/commontraces'],['unrelated','--site','test']):
            self.assertEqual(share.model_command(command),command)
    def test_model_progress_accepts_only_numeric_signals_without_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake=Path(tmp)/'mock.py'
            fake.write_text("""import os,sys
assert os.environ.get('COMMONTRACES_PROGRESS')=='lines'
for text in ('private text','@progress 5 0','@progress 10 100','@progress 4 100',
             '@progress 2 50 unsafe','@progress 100 100','@progress 150 100'):
    print(text,file=sys.stderr)
print('{"ok":true}')
""")
            calls=[]
            with patch.object(share,'executable',return_value=[sys.executable,'-IB',str(fake)]):
                value=self.adapter.temp_original('prep',str(self.source),progress=calls.append)
            self.assertEqual(value,dict(ok=True))
            self.assertEqual(calls,[10,100])
    def test_demo_cannot_prepare_or_send_a_draft_even_with_review_files(self):
        with patch.dict(r.CFG,demo=True),patch.object(share,'cli',side_effect=AssertionError):
            self.assertEqual(share.closed_sessions(r),[])
            with self.assertRaisesRegex(ValueError,'演示'):
                share.prepare(r,r.HOME/'share',self.source,self.link['round'])
            with self.assertRaisesRegex(ValueError,'演示'):self.attempt(lambda prompt:self.fail())
        self.assertFalse(self.sent)
    def test_confirmation(self):
        def decline(prompt):
            for word in ('真实会话','CC0','第三方','草稿会离开本机'):
                self.assertIn(word,prompt)
            return 'yes'
        with self.assertRaises(ValueError):self.attempt(decline)
        self.assertFalse(self.sent)
        self.attempt(lambda prompt:'DRAFT '+prompt.split()[-2])
        args,=self.sent
        self.assertEqual(args[0],str(self.folder/'trace.cleaned.jsonl'))
        self.assertIn('--no-images',args)
        self.assertFalse({'--force','--anonymous','--publish'}.intersection(args))
    def test_removal_requires_new_local_review_before_draft(self):
        original=self.source.read_bytes()
        def approve(prompt):return 'DRAFT '+prompt.split()[-2]
        r.write(r.HOME/'trimmed.json',dict(generation=71))
        with self.assertRaises(ValueError):self.attempt(lambda prompt:self.fail('outdated review'))
        self.assertTrue((self.folder/'trace.cleaned.jsonl').is_file())
        key=self.link['round']
        self.folder=share.prepare(r,r.HOME/'share',self.source,key)
        def change(prompt):
            self.assertIn('已清理',prompt)
            r.write(r.HOME/'trimmed.json',dict(generation=72))
            return approve(prompt)
        with self.assertRaises(ValueError):self.attempt(change)
        self.assertFalse(self.sent)
        self.folder=share.prepare(r,r.HOME/'share',self.source,key)
        self.attempt(approve)
        self.assertEqual(1,len(self.sent))
        self.assertEqual(original,self.source.read_bytes())
        (r.HOME/'links'/(key+'.json')).unlink()
        with self.assertRaises(ValueError):self.attempt(approve)
        self.assertEqual(1,len(self.sent))

    def test_delayed_draft_confirmation_is_cancellable_and_rechecked(self):
        prompt,dispatch=share.prepare_draft(r,self.link,self.folder,self.meta)
        self.assertFalse(self.sent)
        self.assertFalse((self.folder/'draft.attempt').exists())
        with self.assertRaisesRegex(ValueError,'取消'):dispatch('')
        self.assertFalse(self.sent)
        prompt,dispatch=share.prepare_draft(r,self.link,self.folder,self.meta)
        self.account='another-user'
        with self.assertRaisesRegex(ValueError,'账号'):dispatch('DRAFT '+prompt.split()[-2])
        self.assertFalse(self.sent)
        self.assertFalse((self.folder/'draft.attempt').exists())
        prompt,dispatch=share.prepare_draft(r,self.link,self.folder,self.meta)
        self.meta['title']='changed after user approval'
        answer='DRAFT '+prompt.split()[-2]
        self.assertTrue(dispatch(answer).endswith('/example'))
        with self.assertRaises(ValueError):dispatch(answer)
        self.assertEqual(len(self.sent),1)
        self.assertNotIn(self.meta['title'],self.sent[0])

    def test_draft_cannot_run_if_review_permission_or_receipt_changes_during_confirmation(self):
        for change in ('local.json','blocked.json','checks.json','generation'):
            with self.subTest(change=change):
                folder=share.prepare(r,r.HOME/'share',self.source,self.link['round'])
                prompt,send=share.prepare_draft(r,self.link,folder,self.meta)
                if change=='generation':
                    r.write(folder/'checks.json',dict(share.receipt(r,folder),generation=1))
                else:(folder/change).write_text('{}')
                with self.assertRaises(ValueError):send('DRAFT '+prompt.split()[-2])
                self.assertFalse((folder/'draft.attempt').exists())
                self.assertFalse(self.sent)

    def test_malformed_folder_rules_never_become_wildcard_consent(self):
        for rules in (dict(include=str(r.ROOT.parent/'other')),
                      dict(include=[str(r.ROOT)],exclude=''),
                      dict(include=[str(r.ROOT)],exclude=[None]),
                      dict(include=[str(r.ROOT),1]),[],None):
            with self.subTest(rules=rules):
                self.assertFalse(share.permitted(r.ROOT,rules))
        self.assertTrue(share.permitted(r.ROOT,dict(include=[str(r.ROOT)])))

    def test_existing_delivery_alone_blocks_another_attempt_and_edits(self):
        self.attempt(lambda prompt:'DRAFT '+prompt.split()[-2])
        (self.folder/'draft.attempt').unlink()
        receipt=(self.folder/'draft.sent').read_bytes()
        with self.assertRaises(ValueError):share.prepare_draft(r,self.link,self.folder,self.meta)
        with self.assertRaises(ValueError):share.redact_local(r,self.link,self.folder,['example'])
        self.assertEqual((self.folder/'draft.sent').read_bytes(),receipt)
        self.assertFalse((self.folder/'draft.attempt').exists())
        self.assertEqual(len(self.sent),1)

    def test_uncertain_response_cannot_enable_cleanup_or_retry(self):
        for change in (dict(images=False),dict(images=None),dict(review_url=share.SITE+'/'),
                       dict(review_url=None),dict(published=True),dict(anonymous=True),dict(id='wrong')):
            with self.subTest(change=change):
                folder=share.prepare(r,r.HOME/'share',self.source,self.link['round'])
                prompt,send=share.prepare_draft(r,self.link,folder,self.meta)
                def reply(cmd,*args):
                    result=self.fake(cmd,*args)
                    return dict(result,**change) if cmd=='upload' else result
                with patch.object(share,'cli',side_effect=reply),self.assertRaisesRegex(ValueError,'状态不明'):
                    send('DRAFT '+prompt.split()[-2])
                self.assertTrue((folder/'draft.attempt').is_file())
                self.assertFalse((folder/'draft.sent').exists())
                with self.assertRaises(ValueError):share.prepare_draft(r,self.link,folder,self.meta)

    def test_revoked(self):
        def revoke(prompt):
            self.allowed=False
            return 'DRAFT '+prompt.split()[-2]
        with self.assertRaises(ValueError):self.attempt(revoke)
        self.assertFalse(self.sent)
    def test_source_or_image(self):
        self.source.write_text('changed')
        with self.assertRaises(ValueError):self.attempt(lambda _:self.fail())
        self.source.write_text('sample')
        with (self.folder/'trace.cleaned.jsonl').open('a') as f:f.write('{"image_url":"ignored"}\n')
        with self.assertRaises(ValueError):share.validate(r,self.folder,self.source)
        self.assertFalse(self.sent)
    def test_unsupported(self):
        for agent in ['kimi','deepseek','zcode']:
            with self.assertRaises(ValueError):share.locate(r,dict(self.link,agent=agent))
        self.assertFalse(self.sent)
    def test_legacy_link_outside_selected_directory(self):
        original=self.fake
        def redirect(op,*args):
            data=original(op,*args)
            if op=='list':data[0]['folder']=str(r.ROOT/'unselected')
            if op=='check':data['folder']=str(r.ROOT/'unselected')
            return data
        with patch.object(share,'cli',redirect):
            with self.assertRaises(ValueError):self.attempt(lambda prompt:'DRAFT '+prompt.split()[-2])
        self.assertFalse(self.sent)

    def test_reopened_session_or_wrong_source_cannot_be_shared(self):
        source=self.source.with_name('rollout-other.jsonl')
        source.write_text('wrong')
        with patch.object(share,'cli',side_effect=AssertionError):
            with self.assertRaises(ValueError):share.prepare(r,r.HOME/'share',source,self.link['round'])
        def reopen(prompt):
            later=dict(self.link,closed=False,round='b'*10)
            r.write(r.HOME/'links'/(later['round']+'.json'),later)
            (r.HOME/'current').mkdir()
            r.write(r.HOME/'current'/r.fingerprint('codex|abc'),dict(round=later['round']))
            return 'DRAFT '+prompt.split()[-2]
        with self.assertRaises(ValueError):self.attempt(reopen)
        self.assertEqual(share.closed_sessions(r),[])
        with patch.object(share,'cli',side_effect=AssertionError):
            with self.assertRaises(ValueError):share.prepare(r,r.HOME/'share',self.source,self.link['round'])
        self.assertFalse(self.sent)

    def test_no_read_if_project_revoked_before_prep(self):
        self.allowed=False
        with patch.object(share,'check',side_effect=AssertionError):
            with self.assertRaises(ValueError):share.prepare(r,r.HOME/'share',self.source,self.link['round'])
