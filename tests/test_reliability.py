import os,unittest,time,sys,subprocess,threading
from pathlib import Path
from unittest.mock import patch
import test_recorder,recorder as r,report

class Reliability(unittest.TestCase):
    def setUp(self):
        c=test_recorder.Pilot()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.c=c

    def test_limits_and_batch(self):
        for i in range(71):(r.ROOT/f'x{i}.js').write_text('x')
        r.snapshot('filesystem','local','change')
        base=r.head()
        r.execute(['/usr/bin/git','init','--bare','-b','main',str(self.c.remote)])
        with patch.object(r,'private'):r.sync()
        code="""import recorder as r,sys,resource
r.ROOT=r.Path(sys.argv[1]);r.HOME=r.Path(sys.argv[2]);r.URL=sys.argv[3]
assert r.URL.startswith('file:///')
r.private=lambda:None
resource.setrlimit(resource.RLIMIT_NOFILE,(40,40))
r.watch()"""
        child=subprocess.Popen([sys.executable,'-B','-c',code,str(r.ROOT),str(r.HOME),r.URL])
        try:
            def wait(check,timeout):
                end=time.monotonic()+timeout
                while time.monotonic()<end:
                    self.assertIsNone(child.poll())
                    if check():return
                    time.sleep(.25)
                self.fail('timeout')
            wait(lambda:r.read(r.HOME/'heartbeat.json',{}).get('mode')=='poll',7)
            for i in range(71):
                (r.ROOT/f'x{i}.js').write_text('y')
                time.sleep(.038)
            wait(lambda:r.synced()!=base,32)
            self.assertEqual(r.git('rev-list','--count',base+'..main'),'1')
            self.assertEqual(r.git('show','main:x70.js',repo=self.c.remote),'y')
            self.assertEqual(r.synced(),r.head())
            self.assertEqual(r.read(r.HOME/'heartbeat.json')['pushes'],1)
        finally:
            child.terminate();child.wait(timeout=5)

    def test_malformed_cursors_and_links_do_not_break_other_history(self):
        for sid in ['one','two']:
            self.c.f.write_text(sid)
            r.record('codex',dict(cwd=str(r.ROOT),session_id=sid,turn_id=1,tool_name='edit'))
        key=r.fingerprint('one|1')
        good=r.fingerprint('two|1')
        bad=r.HOME/'links'/(key+'.json')
        for payload in [b'{"sess',b'[]',b'{"session":[]}',b'{"session":"x","depth":"bad"}',b'{"parent_round":[]}',b'\xff']:
            bad.write_bytes(payload)
            with self.subTest(data=payload):
                self.assertFalse(r.relationship(key))
                self.assertTrue(r.relationship(good))
                events=report.history(r,local=True,timeline=True)
                self.assertIsNone(next(e for e in events if e['round']==key)['session'])
                self.assertEqual(next(e for e in events if e['round']==good)['session'],r.fingerprint('two'))
                self.assertEqual(bad.read_bytes(),payload)

    def test_corrupt_derived_cursors_rebuilt_without_duplicate_or_lost_deletion(self):
        for name in ['last.json','usage.json','graph.json','sync.json','verified-results.json']:
            (r.HOME/name).write_bytes(b'{"partial')
        with patch.object(r,'REPO',''):
            self.assertEqual(r.reconcile()['head'],self.c.base)
            self.assertFalse(r.synced())
            self.assertIsNone(r.snapshot('filesystem','local','change'))
            (r.HOME/'files.json').write_bytes(b'{"pair')
            self.c.f.write_text('fresh')
            (r.ROOT/'model.js').unlink()
            self.assertTrue(r.snapshot('filesystem','local','change'))
            self.assertEqual(set(r.git('ls-tree','--name-only','-r','main').splitlines()),set(r.inventory()))
            self.assertEqual(r.git('rev-list','--count','main'),'2')
            self.assertEqual(r.read(r.HOME/'files.json'),r.inventory())
            self.assertIsNone(r.snapshot('filesystem','local','change'))
            self.assertTrue(report.history(r,local=True,timeline=True))
            self.assertTrue(report.build(r,None,r.HOME,True))

    def test_missing_inventory_cannot_hide_a_large_deletion_or_bypass_scanning(self):
        more=[r.ROOT/'pair-lab'/('q%d.py'%i) for i in range(9)]
        for item in more:item.write_text('old')
        previous=r.snapshot('filesystem','local','change')
        (r.HOME/'files.json').unlink()
        for item in more:item.unlink()
        with self.assertRaisesRegex(RuntimeError,'large removal'):r.snapshot('filesystem','local','change')
        for item in more:item.write_text('old')
        self.c.f.write_text('password'+' = "temporary fixture"')
        with self.assertRaises(r.SourceBlocked):r.snapshot('filesystem','local','change')
        self.assertEqual(r.head(),previous)
        self.c.f.write_text('after')
        r.snapshot('filesystem','local','change')
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'after')

    def test_corrupt_inventory_without_changes_does_not_commit_or_touch_unselected(self):
        for payload in [b'{"x":',b'null',b'[]',b'{"../note.md":[1]}']:
            (r.HOME/'files.json').write_bytes(payload)
            with patch.object(r,'read_selected',wraps=r.read_selected) as seen:
                self.assertIsNone(r.snapshot('filesystem','local','change'))
                self.assertEqual(set(c.args[0] for c in seen.call_args_list),set(r.inventory()))
                self.assertEqual(r.read(r.HOME/'files.json'),r.inventory())
                self.assertEqual(r.head(),self.c.base)

    def test_invalid_preferences_or_untrusted_index_are_not_recovery_defaults(self):
        (r.HOME/'trimmed.json').write_bytes(b'{"x":')
        with self.assertRaises(ValueError):r.extension('share').generation(r)
        (r.HOME/'projects.json').write_bytes(b'{"y":')
        with self.assertRaises(ValueError):r.extension('projects').entries(r)
    def test_private_stage_is_independent_of_interrupted_shared_index(self):
        stale=r.HOME/'history.git/index.lock'
        stale.write_bytes(b'interrupted by another Git client')
        self.c.f.write_text('after restart')
        r.snapshot('filesystem','local','change')
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'after restart')
        self.assertEqual(stale.read_bytes(),b'interrupted by another Git client')
        self.assertEqual(r.git('rev-list','--count','main'),'2')

    def test_empty_archive_reconstructs_empty_index_only_once(self):
        for rel in r.inventory():(r.ROOT/rel).unlink()
        r.snapshot('filesystem','local','change')
        (r.HOME/'files.json').write_bytes(b'broken')
        self.assertIsNone(r.snapshot('filesystem','local','change'))
        self.assertEqual(r.read(r.HOME/'files.json'),{})
        with patch.object(r,'git',side_effect=AssertionError),patch.object(r,'scan',side_effect=AssertionError):
            self.assertIsNone(r.snapshot('filesystem','local','change'))

    def test_watcher_captures_batch_despite_irrelevant_broken_indexes(self):
        import contextlib
        m=r.extension('monitor')
        for name in ('usage.json','last.json','files.json','graph.json','redactions.json','verified-results.json'):
            (r.HOME/name).write_bytes(b'{"broken')
        t=[0]
        def wait(_):t[0]+=1
        for i in range(9):(r.ROOT/'pair-lab'/f'fresh{i}.py').write_text('n=1')
        clock=type('Clock',(),dict(monotonic=lambda:t[0],time=lambda:0))
        with patch.object(m,'time',clock),patch.object(r,'REPO',''),patch.object(
                r.extension('watch_backend'),'open_watcher',return_value=contextlib.nullcontext((lambda items:False,wait,{}))):
            m.run(r,lambda:t[0]<65)
        self.assertEqual(r.read(r.HOME/'last.json')['head'],r.head())
        self.assertTrue((r.HOME/'redactions.issue').is_file())
        self.assertEqual((r.HOME/'redactions.json').read_bytes(),b'{"broken')
        self.assertEqual(r.git('rev-list','--count','main'),'2')
        self.assertEqual(r.git('show','main:pair-lab/fresh8.py'),'n=1')
    def test_optional_evidence_corruption_never_hides_the_timeline(self):
        r.record('codex',dict(cwd=str(r.ROOT),session_id='owner',turn_id='1',
                 hook_event_name='UserPromptSubmit',prompt='Check changes in example'))
        self.c.f.write_text('work')
        r.snapshot('filesystem','local','change')
        revision=r.head()
        view=r.extension('version_view')
        original_rows=r.extension('agent_tree').build(r,view.tr('zh'))['rows']
        self.assertTrue(original_rows)
        for name in ('actions.json','candidates.json','calls.json','verified-results.json'):
            (r.HOME/name).write_bytes(b'{"partial')
        self.assertTrue(view.archive(r,view.tr('zh'))['rows'])
        self.assertEqual([x['id'] for x in r.extension('agent_tree').build(r,view.tr('zh'))['rows']],
                         [x['id'] for x in original_rows])
        self.assertTrue(report.build(r,None,r.HOME,True))
        with self.assertRaises(ValueError):r.extension('actions').load(r)
        self.assertEqual(r.head(),revision)
        self.assertEqual((r.HOME/'candidates.json').read_bytes(),b'{"partial')
        self.assertEqual((r.HOME/'actions.json').read_bytes(),b'{"partial')

    def test_repair_does_not_allow_in_scope_symlink_or_untrusted_inventory(self):
        entry=r.HOME/'files.json'
        entry.unlink()
        outside=r.HOME/'outside'
        outside.write_bytes(b'{}')
        entry.symlink_to(outside)
        with self.assertRaises((RuntimeError,ValueError)):r.snapshot('filesystem','local','change')
        self.assertTrue(entry.is_symlink())
        self.assertEqual(outside.read_bytes(),b'{}')
        entry.unlink()
        self.c.f.symlink_to(outside)
        with self.assertRaises(RuntimeError):r.snapshot('filesystem','local','change')
        self.assertEqual(r.head(),self.c.base)

    def test_interruption_while_writing_review_state_keeps_committed_snapshot(self):
        target=r.HOME/'last.json'
        previous=target.read_bytes()
        with patch.object(r.os,'replace',side_effect=OSError('disk full')),self.assertRaises(OSError):
            r.write(target,{'head':'uncommitted'})
        self.assertEqual(target.read_bytes(),previous)
        self.assertFalse(list(r.HOME.glob('.last.json.*.new')))

    def test_child_ambiguity_is_not_upgraded_to_confirmed_when_sibling_is_damaged(self):
        case=dict(cwd=str(r.ROOT),session_id='parent',hook_event_name='UserPromptSubmit',prompt='example')
        r.record('deepseek',dict(case,turn_id='a'))
        r.record('deepseek',dict(case,turn_id='b'))
        old=r.fingerprint('parent|a')
        (r.HOME/'links'/(old+'.json')).write_bytes(b'{"partial')
        r.record('deepseek',dict(case,session_id='branch',turn_id='c',session_origin='subagent',parent_session='parent'))
        entry=r.relationship(r.fingerprint('branch|c'))
        self.assertEqual(entry.get('edge'),'unresolved')
        self.assertFalse(entry.get('parent_round'))

    def test_repair(self):
        orig=r.write
        for failure in ('files.json','last.json'):
            def failing(path,data):
                if path.name==failure:raise OSError('injected crash')
                orig(path,data)
            self.c.f.write_text(failure)
            with patch.object(r,'write',side_effect=failing),self.assertRaises(OSError):
                r.snapshot('filesystem','local','change')
            after=r.head()
            r.snapshot('filesystem','local','change')
            self.assertEqual(r.head(),after)
            self.assertEqual(r.read(r.HOME/'last.json')['head'],after)
            self.assertEqual(r.inventory(),r.read(r.HOME/'files.json'))
        (r.HOME/'last.json').unlink()
        self.assertEqual(r.reconcile()['head'],r.head())

    def test_race_and_test(self):
        barrier=threading.Barrier(2)
        def edit(agent,path):
            path.write_text(agent)
            barrier.wait(4)
            r.record(agent,dict(cwd=str(r.ROOT),session_id=agent,turn_id=1,tool_name='edit'))
        threads=[threading.Thread(target=edit,args=args) for args in [('codex',self.c.f),('deepseek',r.ROOT/'model.js')]]
        for t in threads:t.start()
        for t in threads:t.join()
        self.c.f.write_text('after')
        r.record('codex',dict(cwd=str(r.ROOT),session_id='codex',turn_id=1,tool_name='Bash',tool_input={'command':'node --test'},tool_response={'exit_code':7}))
        obj=r.read(report.build(r,None,r.HOME/'reports')/'timeline.json')
        first,second=obj['steps']
        self.assertEqual(len(first['files']),2)
        self.assertEqual(first['attribution'],'unknown')
        self.assertEqual(first['trigger'],first['source'])
        self.assertIn('exit=7',second['result'])
        self.assertIn('exit=7',r.collaboration())
        self.assertIn('作者未确认',r.collaboration())

    def test_noop(self):
        with patch.object(r,'git',wraps=r.git) as git,patch.object(r,'inventory',wraps=r.inventory) as inv:
            r.record('codex',dict(cwd=str(r.ROOT),tool_name='Read'))
            inv.assert_not_called()
            r.snapshot('filesystem','local','change')
            git.assert_not_called()

    def test_independent_export(self):
        import replay
        self.c.f.write_text('one\n')
        self.c.f.chmod(0o755)
        r.snapshot('filesystem','local','change')
        self.c.f.write_text('two  \n')
        r.snapshot('filesystem','local','change')
        out=report.build(r,None,r.HOME/'reports',standalone=True)
        self.assertEqual(r.read(out/'timeline.json')['trailhistory_version'],r.VERSION)
        self.assertIn('TrailHistory v'+r.VERSION,(out/'index.html').read_text())
        (r.HOME/'history.git').rename(r.HOME/'disconnected')
        target=r.HOME/'restored'
        self.assertEqual(replay.verify(out,target),2)
        self.assertEqual((target/'pair-lab/maker.gd').read_text(),'two  \n')
        self.assertTrue(os.access(target/'pair-lab/maker.gd',os.X_OK))
        self.assertFalse((target/'.env').exists())
        (out/'base.patch').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'checksum'):replay.verify(out)

    def test_missing_steps(self):
        for n,task in enumerate(['a','b','a']):
            self.c.f.write_text(str(n))
            ident=r.fingerprint(task)
            (r.HOME/'links').mkdir(exist_ok=True)
            r.write(r.HOME/'links'/(ident+'.json'),{'group':task})
            r.snapshot('codex',ident,'edit')
        with self.assertRaisesRegex(ValueError,'contiguous'):
            report.build(r,'a',r.HOME/'reports',standalone=True)

    def test_fold_without_squash(self):
        for value in ('a','b','c'):
            self.c.f.write_text(value)
            r.record('codex',dict(cwd=str(r.ROOT),session_id='same',turn_id=1,tool_name='edit'))
        out=report.build(r,None,r.HOME/'reports')
        page=(out/'index.html').read_text()
        self.assertEqual(page.count('<details>'),1)
        self.assertIn('3 步连续改动',page)
        self.assertEqual(len(list(out.glob('*.patch'))),3)
        self.assertEqual(len(r.read(out/'timeline.json')['steps']),3)
