import json,unittest
from unittest.mock import patch
import recorder as r,test_recorder,report

class Calls(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.call='exec-314159265358979'
    def send(self,agent,sid,turn,**kw):
        data=dict(cwd=str(r.ROOT),session_id=sid,turn_id=turn,hook_event_name='UserPromptSubmit',prompt='ordinary input')|kw
        r.record(agent,data)
        self.assertFalse((r.HOME/'capture.issue').exists())
        return r.event(agent,data)[1]
    def finish(self,turn,call):
        return self.send('codex','launch',turn,tool_name='Bash',hook_event_name='PostToolUse',tool_use_id=call)
    def test_out_of_order(self):
        a=self.send('codex','launch',1,prompt='[任务:old] previous')
        b=self.send('deepseek','worker',1,_launcher='launch',_call=self.call)
        c=self.send('deepseek','native',1,session_origin='subagent',parent_session='worker')
        self.send('codex','launch',2,prompt='[任务:new] latest')
        self.assertFalse(r.relationship(b)['parent_round'])
        self.finish(2,'exec-111111111111')
        self.assertFalse(r.relationship(b)['parent_round'])
        self.finish(1,self.call)
        self.assertEqual(r.relationship(b)['parent_round'],a)
        self.assertEqual(r.relationship(c)['trace'],a)
        self.assertIn('跨模型调用',r.tree(a))
        self.assertNotIn(self.call,r.git('log','--format=%B','main'))
        self.assertEqual(r.relationship(c)['depth'],2)
        self.assertNotIn('worker',json.dumps(report.history(r)))
        self.assertNotIn(self.call,(r.HOME/'calls.json').read_text())
        replay=self.send('deepseek','unrelated',1,_launcher='launch',_call=self.call)
        self.assertFalse(r.relationship(replay)['parent_round'])
    def test_parent_first_and_wrong_session(self):
        a=self.send('codex','launch',1)
        self.finish(1,self.call)
        other=self.send('deepseek','unrelated',1,_launcher='wrong',_call=self.call)
        self.assertFalse(r.relationship(other)['parent_round'])
        self.send('codex','launch',2)
        b=self.send('deepseek','worker',1,_launcher='launch',_call=self.call,prompt='hidden delegation')
        self.assertEqual(r.relationship(b)['parent_round'],a)
        self.assertNotIn('hidden delegation',r.git('log','--format=%B','main'))
    def test_conflict_and_expiry(self):
        self.send('codex','launch',1)
        ids=[self.send('deepseek',sid,1,_launcher='launch',_call=self.call) for sid in ('a','b')]
        self.finish(1,self.call)
        for task in ids:self.assertFalse(r.relationship(task)['parent_round'])
        self.finish(1,self.call+'x')
        with patch('time.time',return_value=2000000000):
            c=self.send('deepseek','c',1,_launcher='launch',_call=self.call+'x')
        self.assertFalse(r.relationship(c)['parent_round'])
    def test_verified_completion_fallback(self):
        log=r.HOME/'rollout-launch.jsonl'
        with patch.object(r,'SESSIONS',r.HOME):
            log.write_text('{"payload":{}}\n')
            a=self.send('codex','launch','first',transcript_path=str(log))
            b=self.send('deepseek','child',1,_launcher='launch',_call=self.call)
            item=dict(type='CommandExecution',id=self.call)
            completion=dict(type='item_completed',thread_id='launch',turn_id='first',item=item)
            with log.open('a') as f:f.write(json.dumps(dict(payload=completion))+'\n')
            self.send('codex','launch','second',transcript_path=str(log),hook_event_name='Stop')
            self.assertFalse(r.relationship(b)['parent_round'])
            self.send('codex','launch','first',transcript_path=str(log),hook_event_name='Stop')
            self.assertEqual(r.relationship(b)['parent_round'],a)
    def test_poll_backend(self):
        import watch_backend
        with patch.object(watch_backend,'select',object()):
            with watch_backend.open_watcher(r) as (register,wait,files):
                self.assertFalse(register({}))
                self.assertFalse(files)
                self.assertIsNone(wait(0))
    def test_expired_and_unrelated_receipts_do_not_read_a_rollout(self):
        link=dict(session='owner',rollout='rollout-owner.jsonl')
        receipt=dict(child='a'*10,launcher=r.fingerprint('owner'),time=1000)
        r.write(r.HOME/'calls.json',{'expired':receipt,'spawn:example':dict(receipt,time=100000)})
        with patch('time.time',return_value=100001),patch.object(r,'open_rollout',side_effect=AssertionError):
            r.extension('calls').complete(r,link,dict(turn_id='turn'))
