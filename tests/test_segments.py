"""Only synthetic projects. No actual biometrics, accounts or remote servers."""
import contextlib,io,json,time,unittest
from unittest.mock import patch
import cleanup,recorder as r,report,replay,share,test_recorder


def old_reset(r):
    # Build the pre-build-4 layout on a disposable installation only. No legacy
    # write path or verification shortcut is shipped in the installed runtime.
    previous=r.head()
    backup=r.HOME/'undo-clear'
    backup.mkdir()
    cleanup.move(r.HOME,backup)
    head=previous
    stage=r.HOME
    # Copy only the current tree and reachable blobs. Never read the working directory.
    tree=r.git('rev-parse',head+'^{tree}',repo=backup/'history.git')
    repo=stage/'history.git'
    r.execute([r.GIT,'init','--bare','--template=','-b','main',str(repo)])
    r.git('pack-objects','--revs',str(repo/'objects/pack/pack'),stdin=(tree+'\n').encode(),timeout=120,repo=backup/'history.git')
    new=r.git('commit-tree',tree,stdin=b'[baseline local] reset\n',repo=repo)
    r.git('update-ref','refs/heads/main',new,repo=repo)
    r.git('fsck','--strict',repo=repo)
    r.write(stage/'last.json',dict(head=new,time=int(time.time()),step='reset',tool='baseline',count=0))
    r.write(backup/cleanup.MARK,dict(previous=head,baseline=new))
    r.write(stage/'resumed.json',dict(since=int(time.time()*1000)))
    return cleanup.preview(r)

def interactive(r,op,expected=None):
    state=cleanup.preview(r)
    if expected:state['head' if op=='clear' else 'backup']=expected
    bounds=(1,state['steps']) if op=='clear' else (0,0)
    with patch.object(cleanup,'_binding',return_value='fixture'),patch.object(r.extension('owner_check'),'verify',return_value=True):
        return cleanup.apply(r,state,op,*bounds,object(),'zh')

class Segments(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.case=case
        s=r.ROOT.stat()
        fixture=patch.multiple(r,BASE=r.HOME,build_id=lambda:'fixture',CFG=dict(r.CFG,root=str(r.ROOT),identity=[s.st_dev,s.st_ino],repo=''),REPO='')
        fixture.start();self.addCleanup(fixture.stop)
        r.write(r.HOME/'settings.json',r.CFG)
        for body in ('one','disposable revision','three','four'):
            case.f.write_text(body)
            r.snapshot('filesystem','local','change')
        self.head=r.head()
        self.window=object()
        self.auth=patch.object(r.extension('owner_check'),'verify',return_value=True)
        self.verify=self.auth.start()
        self.addCleanup(self.auth.stop)

    def apply(self,lo,hi,op='trim',state=None):
        return cleanup.apply(r,state or cleanup.preview(r),op,lo,hi,self.window,'zh')

    def test_discussion_pointers_follow_kept_steps_and_expire_on_clear(self):
        discussion=r.extension('discussion')
        _,rows=r.extension('segments').history(r)
        links={row.sha:dict(kind='parent',start=i) for i,row in enumerate(rows)}
        r.write(r.HOME/discussion.FILE,links)
        stale=cleanup.preview(r)
        r.write(r.HOME/discussion.FILE,links)
        with self.assertRaises(ValueError):self.apply(1,1,state=stale)
        self.apply(2,2)
        _,kept=r.extension('segments').history(r)
        self.assertEqual(r.read(r.HOME/discussion.FILE),{row.sha:dict(kind='parent',start=i)
                        for row,i in zip([v for v in kept if v.action!='boundary'],[0,2,3],strict=True)})
        self.apply(1,len(kept),op='clear')
        self.assertFalse((r.HOME/discussion.FILE).exists())

    def test_manual_model_notes_survive_only_for_retained_steps(self):
        labels=r.extension('model_notes')
        row=dict(cwd=str(r.ROOT),session_id='trial',turn_id=1,hook_event_name='PostToolUse',tool_name='Bash',
                 tool_input=dict(command='pytest'),tool_response=dict(exit_code=0))
        for n,model in enumerate(('gpt-5','gpt-6'),1):
            r.record('codex',r.extension('adapters').hook('codex',dict(row,turn_id=n),{}))
            labels.save(r,dict(id=r.head(),previous='',value=model))
        self.apply(5,5)
        self.assertEqual(labels.read(r),{r.head():'gpt-6'})
        self.assertNotIn('gpt-6',str(report.history(r)))
        self.assertNotIn('gpt-6',r.git('log','--format=%B'))

    def test_trim_downgrades_session_preference_to_step_without_resurrecting_it(self):
        labels=r.extension('model_notes')
        for n in (1,2,3):
            row=dict(cwd=str(r.ROOT),session_id='trial',turn_id=str(n),hook_event_name='UserPromptSubmit',prompt='Fix fixture')
            if n==2:row['model']='claude-sonnet-4'
            r.record('claude',r.extension('adapters').hook('claude',row,{}))
            if n==1:
                self.assertEqual(labels.save(r,dict(id=r.head(),previous='',value='claude-opus-5',session=True))['status'],'saved')
        self.apply(6,6)
        self.assertEqual(list(labels.read(r).values()),['claude-opus-5'])

    def test_kept_model_steps_follow_rewritten_shas_only(self):
        row=dict(cwd=str(r.ROOT),session_id='mixed',turn_id=1,hook_event_name='PostToolUse',tool_name='Bash',
                 tool_input=dict(command='pytest'),tool_response=dict(exit_code=0))
        for model in ('gpt-5','deepseek-flash','gpt-5.4'):
            r.record('codex',r.extension('adapters').hook('codex',dict(row,model=model),{}))
        key=r.turn_key('codex','mixed',1)
        previous=r.relationship(key)['model_steps']
        self.assertEqual(len(previous),3)
        self.apply(6,6)
        kept=r.relationship(key)['model_steps']
        self.assertEqual(len(kept),2)
        self.assertFalse(previous.keys() & kept.keys())
        self.assertEqual([e.get('step_model') for e in report.history(r,local=True,timeline=True)[-2:]],['gpt-5','gpt-5.4'])
        self.assertNotIn('deepseek-flash',str(r.relationship(key)))
        self.assertNotIn('gpt-5',str(report.history(r)))

    def test_removed_receipt_is_not_still_the_model_of_an_unlabelled_step(self):
        row=dict(cwd=str(r.ROOT),session_id='mixed',turn_id=1,hook_event_name='PostToolUse',tool_name='Bash',
                 tool_input=dict(command='pytest'),tool_response=dict(exit_code=0))
        for fields in (dict(model='gpt-5'),{},dict(model='custom-name')):
            r.record('codex',r.extension('adapters').hook('codex',dict(row,**fields),{}))
        key=r.turn_key('codex','mixed',1)
        self.apply(7,7)
        self.assertFalse(r.relationship(key).get('model_filtered'))
        self.assertEqual(r.relationship(key)['reported_model'],'gpt-5')
        self.apply(5,5)
        self.assertFalse(r.relationship(key).get('reported_model'))
        self.assertFalse(r.relationship(key).get('model_steps'))
        self.assertNotIn('gpt-5',str(report.history(r,local=True,timeline=True)))

    def test_do_not_trim_during_a_live_local_review_worker(self):
        state=cleanup.preview(r)
        with r.extension('redactions').worker_lock(r):
            with self.assertRaisesRegex(ValueError,'busy'):self.apply(1,1,state=state)
        self.assertEqual(self.head,r.head())

    def test_cli_cannot_mutate_even_with_current_id(self):
        for args in (['clear','--confirm',self.head],['trim','1','2'],['purge'],['undo']):
            with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                r.command(['cleanup',*args])
        with self.assertRaises(ValueError):cleanup.run(r,'clear',self.head)
        self.assertEqual(r.head(),self.head)
        self.verify.assert_not_called()
        with contextlib.redirect_stdout(io.StringIO()) as out:r.command(['cleanup'])
        obj=json.loads(out.getvalue())
        self.assertEqual([v['n'] for v in obj['rows']],[1,2,3,4])
        self.assertNotIn('disposable',out.getvalue())

    def test_cancel_stale_project_and_source_never_mutate(self):
        before=cleanup.preview(r)
        self.verify.return_value=False
        with self.assertRaisesRegex(ValueError,'cancelled'):self.apply(1,2,state=before)
        self.verify.assert_called_once()
        self.assertEqual(self.head,r.head())
        self.assertFalse((r.HOME/'reset.json').exists())
        self.verify.return_value=True
        for bad in (dict(head='a'*40),dict(project='other'),dict(steps=55)):
            with self.assertRaisesRegex(ValueError,'stale'):self.apply(1,2,state=before|bad)
        for lo,hi in [(0,1),(-1,2),(1,6),(2,1),(True,1),(1.0,2)]:
            with self.assertRaises(ValueError):self.apply(lo,hi)
        self.assertEqual(self.head,r.head())
        self.verify.side_effect=lambda *a,**kw:bool(r.snapshot('codex','local','test','pytest exit=0'))
        with self.assertRaisesRegex(ValueError,'stale'):self.apply(1,2,state=before)
        self.assertEqual(5,cleanup.preview(r)['steps'])

    def test_prefix_keeps_later_deltas_leaves_no_copy_and_can_continue(self):
        old=r.git('rev-parse','main~2')
        self.case.f.write_text('pending working copy')
        f=r.HOME/'reports/keep.txt'
        f.parent.mkdir(exist_ok=True);f.write_text('user export')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'scan',side_effect=AssertionError):
            after=self.apply(1,2)
        self.assertEqual(after['steps'],2)
        self.assertEqual([e['action'] for e in report.history(r)],['change','change'])
        self.assertEqual(self.case.f.read_text(),'pending working copy')
        self.assertFalse((r.HOME/'undo-clear').exists())
        self.assertFalse((r.HOME/'reset-stage').exists())
        self.assertEqual(f.read_text(),'user export')
        with self.assertRaises(RuntimeError):r.git('cat-file','-e',old)
        r.snapshot('filesystem','local','change')
        self.assertEqual(cleanup.preview(r)['steps'],3)
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'pending working copy')
        self.assertFalse(r.git('fsck','--unreachable'))

    def test_middle_replay_and_tail_are_explicit_and_no_deleted_blob(self):
        blob=r.git('rev-parse','main~2:pair-lab/maker.gd')
        tree=r.git('rev-parse','main^{tree}')
        last_deleted=r.git('rev-parse','main~1:pair-lab/maker.gd')
        self.apply(2,3)
        self.assertEqual(tree,r.git('rev-parse','main^{tree}'))
        with self.assertRaises(RuntimeError):r.git('cat-file','-e',blob)
        with self.assertRaises(RuntimeError):r.git('cat-file','-e',last_deleted)
        events=report.history(r)
        self.assertEqual([v['action'] for v in events],['change','boundary','change'])
        self.assertEqual(events[1]['source'],'note')
        out=report.build(r,None,r.HOME/'reports',standalone=True)
        self.assertIn('清理', (out/'index.html').read_text())
        self.assertTrue(r.read(out/'timeline.json')['history_trimmed'])
        for i,body in enumerate((None,'one','four','four')):
            dest=r.HOME/('restore'+str(i))
            replay.verify(out,dest,step=i)
            f=dest/'pair-lab/maker.gd'
            self.assertEqual(f.read_text() if f.exists() else None,body)
        self.apply(2,3)
        self.assertEqual(report.history(r)[-1]['action'],'boundary')
        self.assertEqual(tree,r.git('rev-parse','main^{tree}'))
        self.assertIsNone(r.snapshot('filesystem','local','change'))

    def test_single_removed_file_cannot_survive_as_a_bridge_or_patch(self):
        path=r.ROOT/'experimental.py'
        path.write_text('temporary = 837452')
        sha=r.snapshot('filesystem','local','change')
        blob=r.git('rev-parse',sha+':experimental.py')
        path.unlink()
        r.snapshot('filesystem','local','change')
        self.apply(5,5)
        with self.assertRaises(RuntimeError):r.git('cat-file','-e',blob)
        self.assertNotIn('experimental.py',r.git('log','--format=%B'))
        for standalone in (False,True):
            out=report.build(r,None,r.HOME/'reports',standalone=standalone)
            self.assertFalse(any(b'837452' in patch.read_bytes() for patch in out.glob('*.patch')))
            if standalone:
                replay.verify(out,r.HOME/'restored')
                self.assertFalse((r.HOME/'restored/experimental.py').exists())
        blob=r.git('rev-parse','main~3:pair-lab/maker.gd')
        self.apply(1,2)
        with self.assertRaises(RuntimeError):r.git('cat-file','-e',blob)
        self.assertEqual(r.git('rev-parse','main~3^{tree}'),r.git('rev-parse','main~2^{tree}'))

    def test_unrelated_active_round_is_preserved_and_removed_active_round_never_falls_back(self):
        row=dict(cwd=str(r.ROOT),session_id='same',turn_id=1,hook_event_name='UserPromptSubmit')
        r.record('codex',row|dict(prompt='first request'))
        r.record('codex',row|dict(hook_event_name='Stop'))
        self.assertEqual(len(share.closed_sessions(r)),1)
        r.record('codex',row|dict(prompt='[Image #1]',turn_id=2))
        pointer=r.HOME/'current'/r.fingerprint('codex|same')
        key=r.read(pointer)['round']
        self.assertEqual(share.closed_sessions(r),[])
        self.apply(1,1)
        self.assertTrue(r.relationship(key))
        self.assertEqual(r.read(pointer)['round'],key)
        self.assertEqual(share.closed_sessions(r),[])
        r.record('codex',row|dict(hook_event_name='Stop',turn_id=2))
        r.record('codex',row|dict(prompt='another active request',turn_id=3))
        self.assertEqual(share.closed_sessions(r),[])
        self.apply(5,5)
        self.assertEqual(share.closed_sessions(r),[])
        with patch.object(r.time,'time',return_value=time.time()+10):
            r.record('codex',row|dict(prompt='brand new work',turn_id=4))
            r.record('codex',row|dict(hook_event_name='Stop',turn_id=4))
        self.assertEqual(len(share.closed_sessions(r)),1)

    def test_prompt_retry_cannot_resurrect_a_removed_turn(self):
        row=dict(cwd=str(r.ROOT),session_id='one',turn_id=1,prompt='first isolated request',hook_event_name='UserPromptSubmit')
        for i in (1,2):
            r.record('codex',row|dict(turn_id=i))
            if i==1:
                self.case.f.write_text('new edit')
                r.record('codex',row|dict(hook_event_name='PostToolUse',tool_name='edit'))
        self.apply(5,5)
        self.apply(6,6)
        head=r.head()
        for i in (1,2):r.record('codex',row|dict(turn_id=i))
        self.assertEqual(r.head(),head)
        self.assertNotIn(row['prompt'],r.git('log','--format=%B','main'))
        self.assertNotIn(row['prompt'],(r.HOME/'trimmed.json').read_text())
        r.record('codex',row|dict(turn_id=3,prompt='new independent request'))
        self.assertIn('new independent request',r.git('log','--format=%B','main'))

    def test_extra_refs_cannot_be_discarded(self):
        r.git('update-ref','refs/heads/saved',self.head)
        with self.assertRaises(ValueError):self.apply(1,1)
        self.verify.assert_not_called()
        self.assertEqual(r.git('rev-parse','refs/heads/saved'),self.head)

    def test_replaced_store_with_identical_history_is_rejected_at_review(self):
        import shutil
        before=cleanup.preview(r)
        folder=r.HOME/'history.git'
        folder.rename(r.HOME/'original.git')
        shutil.copytree(r.HOME/'original.git',folder)
        with self.assertRaisesRegex(ValueError,'stale'):self.apply(2,3,state=before)
        self.assertEqual(self.head,r.head())
        self.verify.assert_not_called()

    def test_prompt_removal_and_same_tree_retain_other_turns(self):
        for sid,text in [('keep','Keep a separate prompt'),('drop','Temporary request'),('next','Another prompt')]:
            r.record('codex',dict(cwd=str(r.ROOT),session_id=sid,turn_id=1,
                                  hook_event_name='UserPromptSubmit',prompt=text))
        old=report.history(r)
        self.assertEqual([e['action'] for e in old[-3:]],['prompt']*3)
        before,discard,last=old[-3:]
        indexes={e['commit']+':sample':e['round'] for e in old[-3:]}
        r.write(r.HOME/'candidates.json',indexes)
        r.write(r.HOME/'verified-results.json',{e['commit']:e['round'] for e in old[-3:]})
        r.write(r.HOME/'association.json',dict(checked=2,after=self.head,offset=777))
        r.write(r.HOME/'sources.json',{'kimi-cli':dict(since=1,files={'key':dict(offset=400,pending='old',turn='past',ignored_turns=[['aux',True]])})})
        r.write(r.HOME/'calls.json',{'pending':'outdated'})
        self.apply(6,6)
        events=report.history(r)
        self.assertEqual([e['round'] for e in events[-2:]],[before['round'],last['round']])
        self.assertFalse(r.relationship(discard['round']))
        self.assertTrue(r.relationship(last['round']))
        self.assertFalse((r.HOME/'calls.json').exists())
        self.assertEqual(r.read(r.HOME/'sources.json')['kimi-cli']['files']['key'],dict(offset=400))
        self.assertEqual(r.read(r.HOME/'association.json'),dict(checked=2,offset=777,after=r.head()))
        self.assertEqual(r.read(r.HOME/'verified-results.json'),{e['commit']:e['round'] for e in events[-2:]})
        self.assertEqual(r.read(r.HOME/'candidates.json'),{e['commit']+':sample':e['round'] for e in events[-2:]})
        log=r.git('log','--format=%B','main')
        self.assertNotIn('Temporary request',log)
        self.assertIn('Keep a separate prompt',log)
        self.assertIn('Another prompt',log)
        self.assertFalse(r.git('fsck','--unreachable'))
        r.record('codex',dict(cwd=str(r.ROOT),session_id='next',turn_id=2,prompt='continue',
                              hook_event_name='UserPromptSubmit'))
        self.assertEqual(report.history(r)[-1]['action'],'prompt')

    def test_complete_clear_releases_previous_commits(self):
        before=r.git('rev-parse','main^{tree}')
        result=self.apply(1,4,'clear')
        self.assertEqual(result['steps'],0)
        self.assertIsNone(result['backup'])
        self.assertEqual(before,r.git('rev-parse','main^{tree}'))
        self.assertFalse((r.HOME/'undo-clear').exists())
        with self.assertRaises(RuntimeError):r.git('cat-file','-e',self.head)
        self.case.f.write_text('subsequent')
        self.assertTrue(r.snapshot('filesystem','local','change'))
        self.assertEqual(len(report.history(r)),1)

    def test_synced_only_confirmed_prefix_preserves_remote_and_push_ancestry(self):
        r.git('init','--bare','--template=','-b','main',str(self.case.remote))
        with patch.object(r,'REPO','example/fixture'),patch.dict(r.CFG,repo='example/fixture'),patch.object(r,'private'):
            r.write(r.HOME/'settings.json',r.CFG)
            self.assertFalse(cleanup.preview(r)['synced'])
            r.sync()
            state=cleanup.preview(r)
            self.assertTrue(state['synced'])
            for lo,hi in ((2,3),(1,4)):
                with self.assertRaises(ValueError):self.apply(lo,hi)
            with patch.object(r,'private',side_effect=AssertionError):
                after=self.apply(1,2)
            self.assertEqual(self.head,r.head())
            self.assertEqual(len(report.history(r)),2)
            self.assertEqual(after['steps'],2)
            self.assertEqual(r.git('rev-list','--count','main',repo=self.case.remote),'5')
            self.case.f.write_text('after')
            r.snapshot('filesystem','local','change')
            self.assertFalse(cleanup.preview(r)['synced'])
            r.sync()
            self.assertEqual(r.git('rev-list','--count','main',repo=self.case.remote),'6')
            self.assertEqual(r.git('rev-parse','main',repo=self.case.remote),r.head())
            # A second prefix can be removed from the existing shallow repo.
            next_state=self.apply(1,1)
            self.assertEqual(next_state['steps'],2)
            self.assertEqual(r.git('rev-list','--count','main',repo=self.case.remote),'6')
            out=report.build(r,None,r.HOME/'reports',standalone=True)
            replay.verify(out,r.HOME/'synced-tree')
            self.assertEqual((r.HOME/'synced-tree/pair-lab/maker.gd').read_text(),'after')
            obj=r.read(out/'timeline.json')
            self.assertTrue(obj['history_trimmed'])
            self.assertTrue(obj['retained_start'])
            self.assertEqual(obj['base'],obj['steps'][0]['commit'])
            self.assertIsNone(obj['steps'][0]['parent'])
            self.assertEqual(obj['base_tree'],obj['steps'][0]['tree'])
            self.assertEqual(obj['format'],5)
            replay.verify(out,r.HOME/'synced-start',step=0)
            self.assertEqual((r.HOME/'synced-start/pair-lab/maker.gd').read_text(),'four')
