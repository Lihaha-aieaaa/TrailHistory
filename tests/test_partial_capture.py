"""Only the approved delta enters Git. All inputs live in a disposable project."""
import contextlib,secrets,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_recorder

class SourceFixtures(unittest.TestCase):
    def test_no_literal_email_in_test_sources(self):
        # Even synthetic addresses (including URL userinfo) isolate a monitored file.
        category=r.extension('privacy').category
        hits=[]
        for path in sorted(Path(__file__).parent.glob('test_*.py')):
            text=path.read_text(encoding='utf-8')
            for match in r.BLOCK.finditer(text):
                if category(match) in ('email','url_userinfo'):
                    hits.append((path.name,1+text.count('\n',0,match.start())))
        self.assertEqual(hits,[])

    def test_url_userinfo_and_contacts_still_blocked(self):
        address='person+test'+'@example.invalid'
        for value in (address,'https://'+address+'/item/x','https://example.invalid/?contact='+address):
            self.assertTrue(r.blocked_source('sample.py',value))
        self.assertFalse(r.blocked_source('sample.py','https://commontraces.org/item/x'))

class PartialCapture(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.base=case.base
        self.good=case.f
        self.bad=r.ROOT/'model.js'
        self.issue=r.HOME/'capture.issue'
        self.unsafe='fixture'+'@example.invalid'
        self.api=r.extension('capture')

    def change(self):return r.snapshot('filesystem','local','change')
    def flags(self):
        return [self.api.partial(title) for title in r.git('log','--reverse','--format=%s').splitlines()]

    def test_existing_file_keeps_previous_content_and_peer_edits_need_one_read(self):
        self.bad.write_text(self.unsafe)
        self.good.write_text('one')
        with patch.object(r,'scan',wraps=r.scan) as scan,patch.object(r,'read_selected',wraps=r.read_selected) as read:
            commit=self.change()
            self.assertEqual((read.call_count,scan.call_count),(2,1))
            self.assertNotEqual(self.base,commit)
            for _ in range(4):
                with self.assertRaises(r.SourceBlocked):self.change()
            self.assertEqual((read.call_count,scan.call_count),(2,1))
            self.good.write_text('two')
            self.assertTrue(self.change())
            self.assertEqual((read.call_count,scan.call_count),(3,2))
            self.assertEqual(read.call_args.args[0],'pair-lab/maker.gd')
            self.assertEqual(r.git('show','main:model.js'),'let x = 1;')
            self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'two')
            self.assertEqual(r.read(self.issue)['isolated'],1)
            self.assertNotIn('model.js',self.issue.read_text())
            self.assertNotIn(self.unsafe,self.issue.read_text())
            self.assertNotEqual(r.saved_inventory(),r.inventory())
            self.bad.write_text('repaired')
            self.assertTrue(self.change())
            self.assertEqual((read.call_count,scan.call_count),(4,3))
            self.assertIsNone(self.change())
        self.assertFalse(self.issue.exists())
        self.assertEqual(r.saved_inventory(),r.inventory())
        self.assertEqual(self.flags(),[False,True,True,False])
        self.assertNotIn(self.unsafe,r.git('log','--format=%B','-p','main'))

    def test_no_overwrite_when_distinct_source_names_collapse_in_staging(self):
        with tempfile.TemporaryDirectory(dir=r.HOME) as tmp:
            stage=Path(tmp)/'files'
            stage.mkdir()
            (stage/'model.js').write_bytes(b'first')
            with self.assertRaises(RuntimeError):
                self.api.checked(r,stage,r.inventory(),['model.js'],set())
            self.assertEqual((stage/'model.js').read_bytes(),b'first')

    def test_batch_and_rejected_new_files_are_never_staged(self):
        self.good.write_text(self.unsafe)
        folder=self.good.parent
        (folder/'odd.py').write_bytes(b'\xff\xfe')
        for i in range(100):(folder/('module%d.py'%i)).write_text('x=1')
        start=dict(r.COUNTS)
        self.assertTrue(self.change())
        self.assertEqual([r.COUNTS[k]-start[k] for k in ('source_reads','source_scans','snapshots')],[102,1,1])
        self.assertEqual(r.read(self.issue)['isolated'],2)
        for name in ('pair-lab/maker.gd','pair-lab/odd.py'):
            self.assertNotIn(name,r.git('ls-tree','-r','main'))
            self.assertNotIn(name,r.saved_inventory())
            self.assertNotIn(name,self.issue.read_text())
        status=r.extension('privacy').inspect_delta(r,True)
        self.assertEqual(status['isolated'],2)
        self.assertEqual({row['kind'] for row in status['findings']},{'binary','email'})
        self.assertEqual(status['checked'],2)
        self.good.unlink()
        (folder/'odd.py').unlink()
        with patch.object(r,'scan',side_effect=AssertionError),patch.object(r,'read_selected',side_effect=AssertionError):
            self.change()
        self.assertFalse(self.issue.exists())
        self.assertFalse(self.flags()[-1])
        self.assertEqual(r.git('rev-parse','HEAD^{tree}'),r.git('rev-parse','HEAD~^{tree}'))

    def test_polling_after_a_removed_quarantined_addition_clears_warning(self):
        self.good.write_text(self.unsafe)
        self.bad.write_text('approved')
        self.poll_drop()

    def test_hook_between_poll_cycles_and_immediate_revert(self):
        self.poll_drop(hook=True)

    def poll_drop(self,hook=False):
        monitor=r.extension('monitor')
        seconds=[0]
        dropped=[]
        def wait(timeout):seconds[0]+=1
        def tick():
            if hook and seconds[0]==4:
                self.good.write_text(self.unsafe)
                self.bad.write_text('approved')
                self.change()
            if not dropped and self.issue.is_file():
                dropped.append(True)
                self.good.unlink()
            return seconds[0]<80
        clock=type('Clock',(),dict(monotonic=lambda:seconds[0],time=lambda:0))
        watch=contextlib.nullcontext((lambda files:False,wait,{}))
        with patch.object(monitor,'time',clock),patch.object(r,'REPO',''),patch.object(
                r.extension('watch_backend'),'open_watcher',return_value=watch):
            monitor.run(r,tick)
        self.assertTrue(dropped)
        self.assertFalse(self.issue.exists())
        self.assertEqual(self.flags(),[False,True,False])
        self.assertEqual(r.COUNTS['source_reads'],2)
        self.assertEqual(r.COUNTS['source_scans'],1)
        self.assertLessEqual(r.COUNTS['inventories'],14)

    def test_default_scanner_path_exemptions_do_not_bypass_review(self):
        names=['package-lock.json','yarn.lock','pnpm-lock.yaml','jquery.min.js']
        for name in names:(r.ROOT/name).write_text('glpat-'+secrets.token_hex(10))
        self.good.write_text('good')
        with patch.object(r,'scan',wraps=r.scan) as scan:
            self.assertTrue(self.change())
            scan.assert_called_once()
        self.assertEqual(r.read(self.issue)['isolated'],len(names))
        files=r.git('ls-tree','-r','main')
        for name in names:self.assertNotIn(name,files)
        self.assertIn('maker.gd',files)

    def test_removing_warning_cannot_make_partial_tree_verified(self):
        self.good.write_text(self.unsafe)
        self.bad.write_text('safe')
        self.assertTrue(self.change())
        self.issue.unlink()
        with self.assertRaises(r.SourceBlocked):
            r.snapshot('codex','local','test','pytest exit=0',metadata_only=True)
        r.record('codex',dict(session_id='sample',turn_id=1,cwd=str(r.ROOT),prompt='Inspect the change',
                               hook_event_name='UserPromptSubmit'))
        self.assertNotIn('exit=0',r.git('log','--format=%s','main'))
        self.assertEqual(self.flags(),[False,True,True])
        self.assertTrue(self.issue.exists())

    def test_real_scanner_isolates_only_an_exact_match_and_writes_no_secret_blob(self):
        fixture='glpat-'+secrets.token_hex(10)
        self.assertFalse(r.BLOCK.search(fixture))
        self.good.write_text('safe')
        bad=self.good.with_name('sample space.js')
        bad.write_bytes(fixture.encode())
        with patch.object(r,'scan',wraps=r.scan) as scan:
            self.assertTrue(self.change())
            scan.assert_called_once()
        self.assertNotIn(bad.name,r.git('ls-tree','-r','main'))
        self.assertNotIn(fixture,self.issue.read_text())
        self.assertNotIn(bad.name,self.issue.read_text())
        blob=r.git('hash-object','--stdin',stdin=fixture.encode())
        with self.assertRaises(RuntimeError):r.git('cat-file','-e',blob)
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'safe')
        diag=r.extension('privacy').inspect_delta(r,True)
        self.assertEqual(diag['findings'],[dict(file='pair-lab/'+bad.name,kind='scanner',line=0)])

    def test_unmappable_scanner_report_or_failure_never_advances(self):
        self.good.write_text('one')
        self.bad.write_text('two')
        original=subprocess.run
        for output in (b'[]',b'invalid',b'[{"File":"../other.py"}]',b'[{}]',b'[{"File":1}]',b'null',
                       b'[{"File":"model.js","File":"pair-lab/maker.gd"}]',
                       b'[{"File":"model.js","Line":1,"Line":2}]'):
            def corrupt(args,**kw):
                if args[0]==str(r.SCANNER):return subprocess.CompletedProcess(args,23,output,b'')
                return original(args,**kw)
            with patch.object(subprocess,'run',side_effect=corrupt):
                with self.assertRaises(r.SourceBlocked):self.change()
            self.assertEqual(r.head(),self.base)
            self.assertNotIn('other.py',self.issue.read_text())
            self.issue.unlink()
        with patch.object(r,'scan',side_effect=RuntimeError('scanner offline')):
            with self.assertRaises(RuntimeError):self.change()
        self.assertEqual(r.head(),self.base)
        self.assertTrue(self.change())

    def test_tests_are_never_attached_to_a_partial_tree(self):
        self.good.write_text(self.unsafe)
        self.bad.write_text('changed')
        self.assertTrue(r.snapshot('codex','local','test','node --test exit=0'))
        with self.assertRaises(r.SourceBlocked):
            r.snapshot('codex','local','test','node --test exit=0',metadata_only=True)
        self.assertNotIn('exit=0',r.git('log','--format=%B'))
        self.assertTrue(self.flags()[-1])
        self.bad.unlink()
        self.assertTrue(self.change())
        self.assertNotIn('model.js',r.git('ls-tree','-r','main'))
        self.assertTrue(self.flags()[-1])

    def test_interrupted_capture_keeps_the_warning_and_reconciles_the_commit(self):
        self.good.write_text('safe')
        self.bad.write_text(self.unsafe)
        write=r.write
        for failure in ('files.json','last.json'):
            def fail(path,data):
                if path.name==failure:raise OSError('injected interruption')
                write(path,data)
            self.good.write_text('new '+failure)
            with patch.object(r,'write',side_effect=fail),self.assertRaises(OSError):self.change()
            head=r.head()
            self.assertTrue(self.issue.exists())
            with self.assertRaises(r.SourceBlocked):self.change()
            self.assertEqual(r.head(),head)
            self.assertEqual(r.read(r.HOME/'last.json')['head'],head)
            self.assertNotIn('recovered',r.read(r.HOME/'last.json'))
            self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'new '+failure)
        self.bad.write_text('fixed')
        self.assertTrue(self.change())
        self.assertFalse(self.issue.exists())

    def test_trimming_last_equal_tree_keeps_final_coverage(self):
        self.bad.write_text('one')
        self.change()
        self.good.write_text(self.unsafe)
        self.bad.write_text('two')
        self.change()
        self.good.unlink()
        self.change()
        segments=r.extension('segments')
        base,rows=segments.history(r)
        self.assertEqual(rows[-2].tree,rows[-1].tree)
        self.assertNotEqual(rows[-2].partial,rows[-1].partial)
        stage=r.HOME/'rebuilt'
        stage.mkdir()
        segments.rebuild(r,stage,base,rows,3,3,synced=False)
        self.assertFalse(r.read(stage/'last.json')['partial'])
        _,kept=segments.history(r,stage/'history.git')
        self.assertEqual(kept[-1].action,'boundary')
        self.assertEqual([x.partial for x in kept],[False,True,False])

    def test_partial_baseline_and_durable_marker_across_retained_steps(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(r,'HOME',Path(tmp).resolve()):
            self.good.write_text(self.unsafe)
            self.assertTrue(r.snapshot('baseline','local','initial',initial=r.inventory()))
            self.assertEqual(self.flags(),[True])
            self.bad.write_text('two')
            self.change()
            self.bad.write_text('three')
            self.change()
            self.good.write_text('fixed')
            self.change()
            segments=r.extension('segments')
            base,rows=segments.history(r)
            self.assertTrue(base.partial)
            self.assertEqual([row.partial for row in rows],[True,True,False])
            stage=r.HOME/'alternate'
            stage.mkdir()
            segments.rebuild(r,stage,base,rows,1,1,synced=False)
            rebuilt,kept=segments.history(r,stage/'history.git')
            self.assertTrue(rebuilt.partial)
            self.assertEqual([x.partial for x in kept],[True,False])
