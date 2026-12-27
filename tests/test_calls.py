import json,unittest
from unittest.mock import patch
import recorder as r,test_recorder,report

class Calls(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.call='exec-314159265358979'
    def send(self,agent,sid,turn,env=None,**kw):
        data=dict(cwd=str(r.ROOT),session_id=sid,turn_id=turn,hook_event_name='UserPromptSubmit',prompt='ordinary input')|kw
        if env is not None:data=r.extension('adapters').hook(agent,data,env)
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
        self.assertIn('跨客户端调用',r.tree(a))
        self.assertNotIn(self.call,r.git('log','--format=%B','main'))
        self.assertEqual(r.relationship(c)['depth'],2)
        self.assertNotIn('worker',json.dumps(report.history(r)))
        self.assertNotIn(self.call,(r.HOME/'calls.json').read_text())
        replay=self.send('deepseek','unrelated',1,_launcher='launch',_call=self.call)
        self.assertFalse(r.relationship(replay)['parent_round'])
        self.assertFalse(r.relationship(b)['parent_round'])
        self.assertFalse(r.relationship(c)['parent_round'])
        self.assertNotIn('call_id',r.relationship(b))
        self.assertNotIn(a,(r.relationship(b)['trace'],r.relationship(c)['trace']))
    def test_codex_native_child_launches_another_client(self):
        root=self.send('codex','launch','shared',env={},prompt='review')
        thread='subthread-1234567'
        child=self.send('codex','launch','shared',env={},hook_event_name='PostToolUse',
                        agent_id=thread,tool_name='Bash',tool_use_id=self.call)
        env=dict(CODEX_THREAD_ID=thread,CODEX_TOOL_CALL_ID=self.call)
        outsider=self.send('deepseek','other',1,env=dict(env,CODEX_THREAD_ID='launch'))
        worker=self.send('deepseek','worker',1,env=env)
        self.assertFalse(r.relationship(worker)['parent_round'])
        self.send('codex','launch','shared',env={},hook_event_name='PostToolUse',tool_name='spawn_agent',
                  tool_response={'agent_id':thread})
        self.assertEqual(r.relationship(child)['parent_round'],root)
        self.assertEqual(r.relationship(worker)['parent_round'],child)
        self.assertEqual(r.relationship(worker)['depth'],2)
        self.assertFalse(r.relationship(outsider)['parent_round'])
        for text in (r.git('log','--format=%B','main'),(r.HOME/'calls.json').read_text(),
                     ''.join(p.read_text() for p in (r.HOME/'links').glob('*.json'))):
            self.assertNotIn(thread,text)
            self.assertNotIn(self.call,text)
            self.assertNotIn('_shared_session',text)
    def test_same_native_child_continues_before_late_spawn(self):
        root=self.send('codex','launch','main',env={})
        one,two=[self.send('codex','launch',turn,env={},agent_id='reviewer',prompt='private assignment')
                 for turn in ('start','more')]
        self.send('codex','launch','start',env={},agent_id='reviewer',hook_event_name='Stop',
                  last_assistant_message='private answer')
        self.send('codex','launch','main',env={},hook_event_name='PostToolUse',tool_name='spawn_agent',
                  tool_response={'agent_id':'reviewer'})
        self.assertEqual(r.relationship(one)['parent_round'],root)
        self.assertTrue(r.relationship(one)['reply_observed'])
        self.assertFalse(r.relationship(two)['parent_round'])
        self.assertNotIn('private ',r.git('log','--format=%B','main')+str(r.relationship(one)))
    def test_raw_thread_requires_matching_native_identity(self):
        adapters=r.extension('adapters')
        for thread in ('launch','other'):
            raw=dict(session_id='launch',agent_id=thread,_shared_session='injected',hook_event_name='PostToolUse')
            row=adapters.hook('codex',raw,{})
            link=dict(agent='codex',mode='subagent',session=row['session_id'])
            launch=adapters.launch_session
            self.assertEqual(launch('codex',row,link),'' if thread=='launch' else thread)
            self.assertFalse(launch('codex',dict(row,_shared_session='wrong'),link))
            self.assertFalse(launch('codex',row,dict(link,mode='cli')))
            self.assertFalse(launch('codex',row,dict(link,session='wrong')))
            self.assertFalse(launch('codex',row,dict(link,agent='claude')))
    def test_follow_up_is_not_a_second_launch_before_or_after_parent(self):
        owner=self.send('codex','launch',1)
        def child(turn):
            return self.send('deepseek','worker',turn,_launcher='launch',_call=self.call)
        one,two=child(1),child(2)
        self.finish(1,self.call)
        self.finish(1,self.call)
        three=child(3)
        self.assertEqual(r.relationship(one)['parent_round'],owner)
        for key in (two,three):self.assertFalse(r.relationship(key)['parent_round'])
        self.finish(2,self.call)
        self.assertEqual(r.relationship(one)['edge'],'unresolved')
        self.assertFalse(r.relationship(one)['parent_round'])
        self.finish(1,self.call)
        self.assertFalse(r.relationship(one)['parent_round'])
    def test_different_clients_sharing_child_session_are_a_conflict(self):
        parent=self.send('codex','launch',1)
        self.finish(1,self.call)
        a=self.send('deepseek','shared',1,_launcher='launch',_call=self.call)
        self.assertEqual(r.relationship(a)['parent_round'],parent)
        b=self.send('claude','shared',1,_upstream='codex',_launcher='launch',_call=self.call)
        for key in (a,b):self.assertFalse(r.relationship(key)['parent_round'])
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

    def test_pending_spawn_duplicates_and_conflicts_only_notify_on_change(self):
        calls=r.extension('calls')
        links=r.HOME/'links'
        links.mkdir()
        cid='spawn:agent-'+'c'*24
        owner='a'*10
        with patch.object(calls.os,'utime') as touch:
            calls.observe(r,cid,'parent',owner)
            touch.assert_called_once_with(links,None)
            touch.reset_mock()
            with patch.object(r,'write',side_effect=AssertionError):
                calls.observe(r,cid,'parent',owner)
            touch.assert_not_called()
            calls.observe(r,cid,'parent','b'*10)
            touch.assert_called_once_with(links,None)
            touch.reset_mock()
            with patch.object(r,'write',side_effect=AssertionError):
                calls.observe(r,cid,'parent',owner)
            touch.assert_not_called()
        self.assertTrue(r.read(r.HOME/'calls.json')[cid]['blocked'])
        self.assertFalse((r.HOME/'graph.json').exists())

    def test_pending_spawn_expiration_and_eviction_notify_only_when_visible(self):
        calls=r.extension('calls')
        links=r.HOME/'links'
        links.mkdir()
        cid='spawn:agent-'+'c'*24
        owner='a'*10
        for expired in (True,False):
            for visible in (True,False):
                with self.subTest(expired=expired,visible=visible),patch('time.time',return_value=90000):
                    rows={cid:dict(parent=owner,time=3600 if expired else 3601,blocked=not visible)}
                    if not expired:
                        rows.update({f'{n:064x}':dict(parent=owner,time=4000) for n in range(1023)})
                    r.write(r.HOME/'calls.json',rows)
                    with patch.object(calls.os,'utime') as touch:
                        calls.observe(r,'e'*64,'parent',owner)
                        if visible:touch.assert_called_once_with(links,None)
                        else:touch.assert_not_called()
                    current=r.read(r.HOME/'calls.json')
                    self.assertNotIn(cid,current)
                    self.assertEqual(len(current),1 if expired else 1024)

    def test_pending_spawn_ignores_invalid_ids_and_missing_links_directory(self):
        calls=r.extension('calls')
        cid='spawn:agent-'+'a'*24
        row=dict(parent='b'*10,time=1000)
        self.assertTrue(calls.pending_spawn(cid,row))
        for value in (None,'spawn:agent-a','a'*64,cid+'x'):
            self.assertFalse(calls.pending_spawn(value,row))
        for record in (None,{},dict(row,parent='bad'),dict(row,blocked=True),dict(row,done=True),dict(row,child='c'*10)):
            self.assertFalse(calls.pending_spawn(cid,record))
        with patch.object(calls.os,'utime',side_effect=AssertionError):
            calls.observe(r,cid,'parent',row['parent'])
        self.assertFalse((r.HOME/'links').exists())
