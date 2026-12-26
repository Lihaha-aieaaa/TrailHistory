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
        reader=sources.Reader(r,r.HOME/'clients')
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
        self.case.f.write_text('recreated')
        try:r.snapshot('filesystem','local','change')
        except RuntimeError as exc:self.fail(str(exc))
        self.assertEqual(r.git('show','main:pair-lab/maker.gd'),'recreated')
        self.assertEqual(r.git('rev-list','--count','main'),'3')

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
        reader=sources.Reader(r,r.HOME/'clients')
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

    def test_kimi_pending_never_retains_outside_path(self):
        reader=sources.Reader(r,r.HOME/'clients')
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
