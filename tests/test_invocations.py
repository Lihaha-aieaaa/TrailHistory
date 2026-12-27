"""Evidence for a direct invocation belongs to a turn, never to a synthetic commit."""
import json,unittest
from unittest.mock import patch
import recorder as r,test_recorder,report

class Invocations(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.a=r.extension('adapters')
        self.g=r.extension('agent_tree')
        self.v=r.extension('version_view')
        self.t=self.v.tr('zh')
        self.sid='sample-harness-session'
        self.one='exec-tool-0000000001'
        self.two='exec-tool-0000000002'
    def emit(self,turn,event='UserPromptSubmit',*,agent='deepseek',sid=None,env=None,**fields):
        data=dict(session_id=sid or self.sid,cwd=str(r.ROOT),turn_id=str(turn),hook_event_name=event,**fields)
        if event=='UserPromptSubmit':data.setdefault('prompt','inspect the local module')
        row=self.a.hook(agent,data,env or {})
        r.record(agent,row)
        self.assertFalse((r.HOME/'hook.issue').exists())
        return r.event(agent,row)[1]
    def invoke(self,turn,key,*,retry=None,post=False,code=None,**result):
        return self.emit(turn,'PostToolUse' if post else 'PreToolUse',tool_use_id=key,tool_name='bash',
                         invocation=dict(target='codex',retry_of=retry),tool_input=dict(command=''),
                         tool_response=dict(exit_code=code,tool_error=False,output='do-not-log-output',**result))
    def child(self,key,sid='codex-fresh-session'):
        return self.emit(1,agent='codex',sid=sid,env=dict(DSH_SESSION_ID=self.sid,DSH_TRAIL_CALL=key))
    def tree(self):
        return self.g.build(r,self.t)['rows']
    def child_log(self,*,meta=None,commands=None):
        sid='codex-test-child'
        path=r.HOME/('rollout-check-'+sid+'.jsonl')
        header=dict(id=sid,cwd=str(r.ROOT),source='exec')
        header.update(meta or {})
        rows=[dict(type='session_meta',payload=header)]
        for i,change in enumerate(commands if commands is not None else [{}]):
            item=dict(type='CommandExecution',id='exec-0000000000'+str(i),cwd=r.ROOT.as_uri(),
                      command=['/bin/zsh','-c','node --check model.js'],status='completed',exit_code=0,
                      aggregated_output='private-output-must-not-leak')
            owner=dict(thread_id=sid,turn_id='1')
            for k,v in change.items():(owner if k in owner else item)[k]=v
            rows.append(dict(type='event_msg',payload=dict(type='item_completed',item=item,**owner)))
        path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
        return dict(agent='codex',sid=sid,transcript_path=str(path),
                    env=dict(DSH_SESSION_ID=self.sid,DSH_TRAIL_CALL=self.one))
    def test_child_check_from_typed_stop_without_tool_hook(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            data=self.child_log()
            child=self.emit(1,**data)
            before=r.head()
            with patch.object(r,'open_rollout',wraps=r.open_rollout) as reads:
                self.emit(1,'Stop',**data)
                self.emit(1,'Stop',**data)
                self.assertEqual(reads.call_count,1)
            self.assertEqual(r.head(),before)
            with patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
                row=next(n for n in self.tree() if n['id']==child)
                archive=self.v.archive(r,self.t)['rows']
            self.assertEqual(len(row['steps']),1)
            self.assertEqual(row['steps'][0]['result'],'exit=0')
            self.assertIn('node --check',row['steps'][0]['info'])
            self.assertIn('执行回执',row['steps'][0]['info'])
            self.assertEqual(row['check_tone'],'ok')
            self.assertIn('node --check exit=0',str(archive))
            self.assertNotIn('node --check',str(report.history(r)))
            for raw in ['private-output-must-not-leak','model.js','exec-00000000000']:
                self.assertNotIn(raw,str(r.relationship(child))+str(row))
    def test_closed_child_check_does_not_duplicate_real_tool_step(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            data=self.child_log()
            child=self.emit(1,**data)
            self.emit(1,'PostToolUse',tool_name='Bash',tool_input=dict(command='node --check model.js'),
                      tool_response=dict(exit_code=0),**data)
            self.emit(1,'Stop',**data)
            row=next(n for n in self.tree() if n['id']==child)
            self.assertEqual([s['result'] for s in row['steps']],['','exit=0'])
            self.assertNotIn('执行回执',str(row))
    def test_child_check_rejects_ambiguous_wrong_scope_and_untyped_evidence(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            data=self.child_log()
            child=self.emit(1,**data)
            link=r.relationship(child)
            check=r.extension('calls').complete
            stop=dict(hook_event_name='Stop',turn_id='1',session_id=data['sid'],cwd=str(r.ROOT))
            for change in [dict(turn_id='2'),dict(thread_id='other'),dict(cwd=r.ROOT.parent.as_uri()),
                           dict(status='inProgress'),dict(exit_code=True),dict(exit_code=None),
                           dict(command=['sh','-c','node --check model.js; echo dummy']),
                           dict(command=['sh','-c','node --check ../outside.js']),
                           dict(command=['sh','-c','node --check model.js | cat'])]:
                self.child_log(commands=[change])
                self.assertIsNone(check(r,link,stop))
            self.child_log(commands=[{},dict(exit_code=1)])
            self.assertIsNone(check(r,link,stop))
            self.child_log(meta=dict(id='unrelated'))
            self.assertIsNone(check(r,link,stop))
            self.child_log(commands=[dict(status='failed',exit_code=2)])
            self.assertEqual(check(r,link,stop),['node --check',2])
            with patch.object(r,'open_rollout',side_effect=AssertionError):
                self.assertIsNone(check(r,dict(link,confidence='unknown'),stop))
                self.assertIsNone(check(r,link,dict(stop,hook_event_name='PostToolUse')))
                self.assertIsNone(check(r,dict(link,closed=True),stop))
    def test_failure_retry_pair_late_receipt_and_privacy(self):
        first=self.emit(1)
        self.emit(1,'PostToolUse',tool_name='bash',tool_input=dict(command='node --check model.js'),tool_response=dict(exit_code=0))
        base=r.head()
        with patch.object(r,'inventory',wraps=r.inventory) as scans:
            self.invoke(1,self.one)
            self.assertEqual(scans.call_count,0)
            self.invoke(1,self.one,post=True,code=1,denied=True)
            self.assertLessEqual(scans.call_count,1)
        self.assertEqual(r.head(),base)
        row=self.tree()[0]
        self.assertEqual(row['check_tone'],'bad')
        self.assertIn('权限受限',row['summary'])
        self.assertIn('exit=1',row['detail'])
        self.assertEqual(row['steps'][-1]['result'],'exit=0')
        self.assertEqual(len(self.tree()),1)
        self.emit(1,'Stop')
        second=self.emit(2)
        self.invoke(2,self.two,retry=self.one)
        self.assertEqual(len(self.g.select(self.tree(),'等待子代理')),1)
        self.invoke(2,self.two,post=True,code=0)
        row=self.g.select(self.tree(),'重试')[0]
        self.assertIn('子会话未确认',row['detail'])
        self.assertEqual(row['check_tone'],'warn')
        child=self.child(self.two)
        self.assertEqual(r.relationship(child)['parent_round'],second)
        self.assertEqual(r.relationship(child)['edge'],'call')
        self.emit(2,'Stop')
        # Pairing lasts beyond the lifetime of the rendezvous table.
        r.write(r.HOME/'calls.json',{})
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git:
            rows=self.tree()
            archive=self.v.archive(r,self.t)['rows']
            self.assertEqual(git.call_count,2)
        by={n['id']:n for n in rows}
        self.assertEqual(len(by),3)
        self.assertEqual(by[child]['parent'],second)
        self.assertEqual(by[second]['attempts'][0]['retry_of'],by[first]['label']+' · 1')
        self.assertEqual(by[second]['attempts'][0]['child'],by[child]['label'])
        self.assertIn('重试成功',by[second]['summary'])
        self.assertEqual(by[second]['check_tone'],'ok')
        self.assertEqual(self.g.select(rows,'调用失败')[0]['id'],first)
        for q in ('权限受限','重试成功','子代理已关联'):
            self.assertTrue(self.g.select(rows,q))
            self.assertIn(q,str(archive))
        public=json.dumps(report.history(r))
        self.assertNotIn('attempts',public)
        text=str(rows)+str(archive)+public+r.git('log','--format=%B')+(r.HOME/'calls.json').read_text()
        for value in (self.one,self.two,'do-not-log-output',self.sid):self.assertNotIn(value,text)
        for f in (r.HOME/'links').glob('*.json'):
            self.assertNotIn('do-not-log-output',f.read_text())
            self.assertNotIn(self.one,f.read_text())
    def test_retry_in_one_turn_duplicates_out_of_order_and_conflicting_child(self):
        self.emit(1)
        self.invoke(1,self.one)
        self.invoke(1,self.one,post=True,code=1)
        self.invoke(1,self.two,retry=self.one)
        self.child(self.two)
        self.invoke(1,self.two,post=True,code=0)
        self.invoke(1,self.two,post=True,code=0)
        self.invoke(1,self.two)
        row=self.tree()[0]
        self.assertEqual([e['state'] for e in row['attempts']],['failed','ok'])
        self.assertEqual(row['attempts'][1]['retry_of'],'A01 · 1')
        self.assertIn('调用失败',row['summary'])
        self.assertIn('重试成功',row['summary'])
        self.child(self.two,'conflict-codex-session')
        row=next(n for n in self.tree() if n.get('attempts'))
        self.assertFalse(row['attempts'][-1]['child'])
        self.assertNotIn('重试成功',str(row))
    def test_no_git_anchor_and_reload_without_result(self):
        first=self.emit(1,prompt='secret'+'=sample-test-placeholder')
        start=r.head()
        self.invoke(1,self.one)
        self.emit(1,'BridgeGap')
        self.assertEqual(start,r.head())
        row=self.tree()[0]
        self.assertEqual(row['id'],first)
        self.assertFalse(row['steps'])
        self.assertIn('结果未确认',row['detail'])
        self.assertNotIn('等待子代理',row['summary'])
        self.assertNotIn('placeholder',str(row))
        self.assertNotIn('子代理已关联',str(row))
    def test_different_session_and_zero_do_not_prove_retry(self):
        self.emit(1)
        self.invoke(1,self.one)
        self.invoke(1,self.one,post=True,code=1)
        self.sid='unrelated-session'
        self.emit(2)
        self.invoke(2,self.two,retry=self.one)
        self.invoke(2,self.two,post=True,code=0)
        self.assertFalse(self.g.select(self.tree(),'重试'))
        self.assertFalse(self.g.select(self.tree(),'子代理已关联'))
    def test_typed_outcomes_only_and_conflicts_fail_closed(self):
        self.emit(1)
        for i,(result,state) in enumerate([({'timed_out':True},'timeout'),({'aborted':True},'interrupted'),
               ({'runner_failed':True},'error'),({'exitCode':1},'unknown'),({},'ok')]):
            key=self.one+str(i)
            self.invoke(1,key)
            self.invoke(1,key,post=True,code=0,**result)
            self.assertEqual(self.tree()[0]['attempts'][i]['state'],state)
        self.invoke(1,self.one+'4',post=True,code=1)
        self.assertEqual(self.tree()[0]['attempts'][-1]['state'],'unknown')
        self.emit(1,'PostToolUse',tool_name='bash',tool_input={'command':'echo codex exec'},tool_response={'exit_code':1})
        self.assertEqual(len(self.tree()[0]['attempts']),5)
        for lang in ('en','zh-Hant'):
            tree=self.g.build(r,self.v.tr(lang))['rows']
            self.assertIn('Timeout' if lang=='en' else '逾時',str(tree))

    def test_removed_turn_cannot_be_recreated_by_late_completion(self):
        self.emit(1)
        first=self.invoke(1,self.one)
        self.emit(2)
        self.invoke(2,self.two)
        self.emit(2,'Stop')
        stage=r.HOME/'rebuild'
        stage.mkdir()
        base,steps=r.extension('segments').history(r)
        r.extension('segments').rebuild(r,stage,base,steps,1,1,synced=False)
        r.write(stage/'files.json',r.read(r.HOME/'files.json'))
        with patch.object(r,'HOME',stage):
            self.assertFalse(r.relationship(first))
            self.invoke(1,self.one,post=True,code=1)
            self.assertFalse(r.relationship(first))
            self.assertFalse(any(v.get('parent')==first for v in r.read(stage/'calls.json',{}).values()))

    def test_receipts_preserve_raw_edges_and_follow_prompt_removal(self):
        owner=self.emit(1)
        path=r.HOME/'links'/(owner+'.json')
        link=r.read(path)
        link.update(edge='native',parent_round='0123456789',parent='delayed')
        r.write(path,link)
        r.extension('invocations').observe(r,owner,'0'*64,dict(state='pending'))
        self.assertEqual(r.read(path)['edge'],'native')
        stage=r.HOME/'rebuild'
        stage.mkdir()
        r.extension('segments')._retained_links(r,stage,set(),{owner})
        self.assertNotIn('attempts',r.read(stage/'links'/path.name))

    def test_out_of_scope_and_non_bridge_cannot_submit_outcomes(self):
        self.emit(1)
        self.emit(1,'PreToolUse',agent='codex',sid='unrelated',tool_use_id=self.one,tool_name='bash',
                  invocation={'target':'codex'},tool_input={'command':''})
        self.emit(1,'PreToolUse',tool_use_id=self.two,tool_name='bash',invocation={'target':'codex'},
                  tool_input={'command':'','workdir':str(r.ROOT.parent)})
        self.assertFalse(any(row.get('attempts') for row in self.tree()))
        # An injected, invalid stored record is not display text.
        turn=self.emit(2)
        path=r.HOME/'links'/(turn+'.json')
        obj=r.read(path)
        obj['attempts']=[dict(target='do-not-show',state='ok',key='a'*16,started=3),
                         dict(target='codex',state='ok',key='b'*16,exit_code='redacted-value',started=2)]
        r.write(path,obj)
        self.assertNotIn('do-not-show',str(self.tree()))
        self.assertNotIn('redacted-value',str(self.tree()))
