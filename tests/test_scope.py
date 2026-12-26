"""Enforce the same user selection in the watcher, hooks and optional sources."""
import contextlib,json,os,time,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,sources,test_recorder

class Scope(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.case=case
        self.other=r.ROOT/'other'
        self.other.mkdir()
        self.selected=r.ROOT/'pair-lab'

    def reader(self,home=None):
        (r.HOME/'sources.enabled').touch()
        return sources.Reader(r,home or r.HOME/'clients')

    def test_outside_hook_does_no_work(self):
        with patch.object(r,'scan',wraps=r.scan) as scan,patch.object(r,'inventory',wraps=r.inventory) as inventory:
            for d in (self.other,self.selected/'private',self.selected/'.hidden',self.selected/'node_modules'):
                d.mkdir(exist_ok=True)
                r.record('codex',dict(cwd=str(d),session_id='sample',turn_id=1,hook_event_name='UserPromptSubmit',
                                      prompt='outside message'))
            self.assertEqual(scan.call_count,0)
            self.assertEqual(inventory.call_count,0)
        self.assertFalse((r.HOME/'links').exists())
        self.assertEqual(r.head(),self.case.base)

    def test_explicit_target_not_selected(self):
        marker=self.other/'ignore.py'
        marker.write_text('not selected')
        with patch.object(r,'inventory',wraps=r.inventory) as inventory:
            for target in (str(marker),'../sibling.py','pair-lab/.env','pair-lab/private/test.py'):
                r.record('deepseek',dict(cwd=str(r.ROOT),session_id='sample',turn_id=1,
                    hook_event_name='PostToolUse',tool_name='write',tool_input={'path':target}))
            self.assertEqual(inventory.call_count,0)
        self.assertFalse((r.HOME/'links').exists())

    def test_unselected_kimi_session_is_never_opened(self):
        reader=self.reader()
        base=reader.paths['kimi-cli']
        session=base/'sessions'/'not-ours'
        wire=session/'agents/main/wire.jsonl'
        wire.parent.mkdir(parents=True)
        (base/'session_index.jsonl').write_text(json.dumps(dict(sessionId=session.name,sessionDir=str(session),
                                                               workDir=str(self.other)))+'\n')
        wire.write_text(json.dumps(dict(time=int(time.time()*1000),type='turn.prompt',turnId='a',
                                       input='other work',origin={'kind':'user'}))+'\n')
        opened=[]
        original=Path.open
        def observe(p,*a,**kw):
            opened.append(p)
            return original(p,*a,**kw)
        with patch.object(Path,'open',observe):reader.poll()
        self.assertNotIn(wire,opened)
        self.assertEqual(self.case.base,r.head())

    def test_empty_then_recreate(self):
        for path in (self.selected/'project.godot',r.ROOT/'model.js'):path.unlink()
        r.snapshot('filesystem','local','change')
        self.assertEqual(r.read(r.HOME/'files.json'),{})
        r.git('fsck','--full','--no-dangling')
        self.case.f.write_text('recreated')
        try:r.snapshot('filesystem','local','change')
        except RuntimeError as exc:self.fail(str(exc))
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'recreated')
        self.assertEqual(r.git('rev-list','--count','main'),'3')

    def test_selected_file_metadata_is_checked_once_per_inventory(self):
        calls=[]
        real=Path.lstat
        def observe(p):
            if p.parent==self.selected:calls.append(p)
            return real(p)
        self.case.f.write_text('selected')
        with patch.object(Path,'lstat',observe),patch.object(r.host,'open_source',side_effect=AssertionError):
            self.assertIn('pair-lab/maker.gd',r.inventory())
            self.assertEqual(calls.count(self.case.f),1)
        self.case.f.unlink()
        self.case.f.symlink_to(self.other/'outside')
        with self.assertRaises(RuntimeError):r.inventory()

    def test_idle_metrics_do_not_trigger_work(self):
        m=r.extension('monitor')
        t=[0]
        def wait(timeout):t[0]+=1
        def tick():
            if t[0]==4:self.case.f.write_text('sample')
            return t[0]<31
        clock=type('Clock',(),dict(monotonic=lambda:t[0],time=lambda:0))
        with patch.object(m,'time',clock),patch.object(r,'REPO',''),patch.object(
                r.extension('watch_backend'),'open_watcher',return_value=contextlib.nullcontext((lambda items:False,wait,{}))),patch.object(
                r,'inventory',wraps=r.inventory) as inv,patch.object(r,'scan',wraps=r.scan) as scans,patch.object(
                r,'write',wraps=r.write) as writes,patch.object(r.host,'open_source',wraps=r.host.open_source) as reads:
            m.run(r,tick)
            beat=r.read(r.HOME/'heartbeat.json')
            self.assertIn('counts',beat)
            counts=beat['counts']
            self.assertEqual(counts['inventories'],inv.call_count)
            self.assertEqual(counts['source_reads'],reads.call_count)
            self.assertEqual(counts['source_scans'],scans.call_count)
            self.assertEqual(counts['source_reads'],1)
            self.assertEqual(counts['source_bytes'],6)
            self.assertEqual(counts['snapshots'],1)
            self.assertLessEqual(writes.call_count,7)
            self.assertNotIn('maker.gd',json.dumps(beat))
    def test_adapter_file_paths_survive_normalization(self):
        adapters=r.extension('adapters')
        original=dict(cwd=str(r.ROOT),session_id='sample',prompt_id='one',
                      hook_event_name='PostToolUse',tool_name='Edit',
                      tool_input=dict(file_path='other/skip.py',content='unselected'))
        for kind,data in [('claude',original),('gemini',original|dict(hook_event_name='AfterTool',tool_name='write_file')),
                          ('antigravity',dict(cwd=str(r.ROOT),hookEventName='PostToolUse',conversationId='sample',
                                              toolCall=dict(name='write_to_file',args={'TargetFile':'other/skip.py'})))]:
            with self.subTest(kind=kind):
                event=adapters.hook(kind,data,{})
                self.assertIn('other/skip.py',json.dumps(event))
                self.assertNotIn('unselected',json.dumps(event))
    def test_prompt_retries_are_idempotent(self):
        event=dict(cwd=str(r.ROOT),session_id='sample',turn_id='stable',hook_event_name='UserPromptSubmit',prompt='build a demo')
        with patch.object(r,'scan',wraps=r.scan) as scan,patch.object(r,'inventory',wraps=r.inventory) as inv:
            for _ in range(5):r.record('codex',event)
            self.assertEqual(scan.call_count,1)
            self.assertEqual(inv.call_count,1)
            r.record('codex',event|{'prompt':'then run tests'})
            self.assertEqual(scan.call_count,2)
        self.assertEqual(r.git('rev-list','--count','main'),'3')
    def test_swapped_file_in_kimi_index(self):
        reader=self.reader()
        base=reader.paths['kimi-cli']
        session=base/'sessions'/'sample'
        wire=session/'agents/main/wire.jsonl'
        wire.parent.mkdir(parents=True)
        rows=[dict(sessionId=session.name,sessionDir=str(session),workDir=str(folder))
              for folder in (r.ROOT,self.other)]
        (base/'session_index.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
        wire.write_text(json.dumps(dict(time=int(time.time()*1000),type='turn.prompt',turnId='a',
                                       input='other work',origin={'kind':'user'}))+'\n')
        reader.poll()
        self.assertEqual(r.head(),self.case.base)
    def test_excluded_file_is_not_opened_or_routed(self):
        skip=self.selected/'local.py'
        skip.write_text('test')
        self.case.f.write_text('included')
        with patch.dict(r.CFG,excluded_files=['pair-lab/local.py']),patch.object(
                r.host,'open_source',wraps=r.host.open_source) as opened:
            self.assertFalse(r.scope.accepts(r,dict(cwd=str(r.ROOT),tool_input=dict(file_path=str(skip)))))
            self.assertNotIn('pair-lab/local.py',r.inventory())
            r.snapshot('filesystem','local','change')
            self.assertNotIn(skip,[c.args[0] for c in opened.call_args_list])
            self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'included')
            skip.unlink()
            skip.mkdir()
            (skip/'nested.py').write_text('outside')
            self.assertFalse(r.allowed('pair-lab/local.py/nested.py'))
            self.assertFalse(r.allowed('pair-lab/LOCAL.py/nested.py'))
            self.assertFalse(r.accepts_directory(skip))
            self.assertNotIn('pair-lab/local.py/nested.py',r.inventory())

    def test_hook_block_is_shared_and_metadata_cannot_clear_it(self):
        self.case.f.write_text('password'+' = "sample placeholder"')
        with patch.object(r.host,'open_source',wraps=r.host.open_source) as reads:
            with self.assertRaises(r.SourceBlocked):r.snapshot('filesystem','local','change')
            marker=r.HOME/'capture.issue'
            before=marker.read_bytes()
            self.assertNotIn(b'placeholder',before)
            event=dict(cwd=str(r.ROOT),session_id='writer',turn_id='one',
                       hook_event_name='PostToolUse',tool_name='shell',tool_input=dict(command='pytest'),
                       tool_response=dict(exit_code=0))
            for _ in range(4):r.record('antigravity',event)
            self.assertEqual(reads.call_count,1)
            self.assertEqual(r.read(r.HOME/'antigravity.seen')['action'],'test')
            self.assertEqual(self.case.base,r.head())
            r.record('kimi',dict(event,hook_event_name='UserPromptSubmit',session_id='example',tool_name=''),True)
            self.assertEqual(marker.read_bytes(),before)
            self.case.f.unlink()
            r.snapshot('filesystem','local','change')
            self.assertFalse(marker.exists())

    def test_optional_readers_skip_linked_files(self):
        for kind in ('index','session','database','sidecar'):
            with self.subTest(kind=kind):
                client=r.HOME/('clients-'+kind)
                reader=self.reader(client)
                base=reader.paths['kimi-cli']
                session=base/'sessions'/'demo'
                wire=session/'agents/main/wire.jsonl'
                wire.parent.mkdir(parents=True)
                index=base/'session_index.jsonl'
                index.write_text(json.dumps(dict(sessionId='demo',sessionDir=str(session),workDir=str(r.ROOT)))+'\n')
                wire.write_text(json.dumps(dict(time=int(time.time()*1000)+10,type='turn.prompt',turnId=kind,
                                input='Do not accept this fixture',origin={'kind':'user'}))+'\n')
                db=reader.paths['zcode']
                if kind in ('database','sidecar'):
                    db.parent.mkdir(parents=True)
                    db.touch()
                    wire.write_bytes(b'')
                    file=db if kind=='database' else Path(str(db)+'-wal')
                    file.touch()
                else:file=index if kind=='index' else wire
                outside=self.other/kind
                file.rename(outside)
                if kind in ('session','database'):os.link(outside,file)
                else:file.symlink_to(outside)
                opened=[]
                real=Path.open
                def observe(p,*a,**kw):
                    opened.append(p)
                    return real(p,*a,**kw)
                with patch.object(Path,'open',observe),patch.object(sources.sqlite3,'connect') as connect:
                    reader.poll()
                    connect.assert_not_called()
                self.assertNotIn(file,opened)
                self.assertEqual(r.head(),self.case.base)

    def test_linked_agent_is_skipped_before_probing_its_children(self):
        reader=self.reader()
        base=reader.paths['kimi-cli']
        folder=base/'sessions'/'sample'
        agent=folder/'agents'/'main'
        agent.parent.mkdir(parents=True)
        agent.symlink_to(self.other,target_is_directory=True)
        (self.other/'wire.jsonl').touch()
        (base/'session_index.jsonl').write_text(json.dumps(dict(sessionId=folder.name,sessionDir=str(folder),workDir=str(r.ROOT)))+'\n')
        with patch.object(r.host,'regular_file',wraps=r.host.regular_file) as probes:
            reader.poll()
            self.assertNotIn(agent/'wire.jsonl',[c.args[0] for c in probes.call_args_list])

    def test_database_shared_memory_not_part_of_the_change_key(self):
        db=r.HOME/'fixture.db'
        db.touch()
        first=sources.database_stamp(r,db)
        shm=db.with_name(db.name+'-shm')
        shm.touch()
        self.assertEqual(first,sources.database_stamp(r,db))
        shm.unlink()
        shm.symlink_to(self.other/'file')
        with self.assertRaises(ValueError):sources.database_stamp(r,db)

    def test_unselected_session_paths_and_unchanged_indexes_are_not_read(self):
        reader=self.reader()
        base=reader.paths['kimi-cli']
        folder=base/'sessions'/'sample'
        base.mkdir(parents=True)
        index=base/'session_index.jsonl'
        index.write_text(json.dumps(dict(sessionId=folder.name,sessionDir=str(folder),workDir=str(self.other)))+'\n')
        with patch.object(r.host,'open_source',wraps=r.host.open_source) as reads:
            for _ in range(5):reader.poll()
            self.assertEqual([c.args[0] for c in reads.call_args_list],[index])
        self.assertEqual(self.case.base,r.head())

    def test_kimi_pending_never_retains_outside_path(self):
        reader=self.reader()
        base=reader.paths['kimi-cli']
        session=base/'sessions'/'example'
        wire=session/'agents/main/wire.jsonl'
        wire.parent.mkdir(parents=True)
        (base/'session_index.jsonl').write_text(json.dumps(dict(sessionId=session.name,sessionDir=str(session),
                                                               workDir=str(r.ROOT)))+'\n')
        now=int(time.time()*1000)+20
        items=[dict(time=now,type='context.append_loop_event',event=dict(type='tool.call',name='Edit',
                turnId='x',toolCallId=str(i),args=dict(path=target))) for i,target in enumerate(
                    ('other/restricted.py','pair-lab/private/omit.py','pair-lab/maker.gd'))]
        wire.write_text(''.join(json.dumps(row)+'\n' for row in items))
        os.utime(wire,(now/1000,now/1000))
        reader.poll()
        pending=reader.path.read_text()
        self.assertNotIn('restricted.py',pending)
        self.assertNotIn('omit.py',pending)
        self.assertIn('pair-lab/maker.gd',pending)
