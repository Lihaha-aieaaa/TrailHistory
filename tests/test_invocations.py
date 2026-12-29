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
            self.assertEqual(row['steps'][0]['execution'],dict(client='codex',environment='cli',role='child',
                                                              round=child,model='unknown',evidence='missing'))
            self.assertIn('Codex CLI',row['title'])
            self.assertIn('未报告型号',row['title'])
            self.assertIn('Codex CLI 子代理',str(archive))
            self.assertNotIn('client_mode',str(report.history(r)))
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
    def test_parent_result_can_be_the_first_matching_receipt_after_child_stop(self):
        with patch.object(r,'SESSIONS',r.HOME):
            parent=self.emit(1)
            data=self.child_log(commands=[dict(status='failed',exit_code=2)])
            child=self.emit(1,**data)
            self.emit(1,'Stop',**data)
            self.assertNotIn('child_check',r.relationship(child))
            head=r.head()
            with patch.object(r,'open_rollout',wraps=r.open_rollout) as opened:
                self.invoke(1,self.one,post=True,code=0)
                self.invoke(1,self.one,post=True,code=0)
                self.assertEqual(opened.call_count,1)
            self.assertEqual(r.head(),head)
            self.assertEqual(r.relationship(child)['parent_round'],parent)
            self.assertEqual(r.relationship(child)['child_check'],['node --check',2])
            rows={n['id']:n for n in self.tree()}
            self.assertEqual(rows[child]['steps'][0]['result'],'exit=2')
            self.assertEqual(rows[child]['check_tone'],'bad')
            self.assertIn('exit=0',rows[parent]['detail'])
            self.assertIn('node --check exit=2',str(self.v.archive(r,self.t)['rows']))
            self.assertNotIn('private-output-must-not-leak',str(rows))
    def test_final_parent_receipt_retries_only_missing_check_once(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            data=self.child_log(commands=[])
            child=self.emit(1,**data)
            self.emit(1,'Stop',**data)
            self.assertNotIn('child_check',r.relationship(child))
            self.child_log()
            with patch.object(r,'open_rollout',wraps=r.open_rollout) as opened:
                self.invoke(1,self.one,post=True,code=0)
                self.invoke(1,self.one,post=True,code=0)
                self.emit(1,'Stop',**data)
                self.assertEqual(opened.call_count,1)
            self.assertEqual(r.relationship(child)['child_check'],['node --check',0])
            self.child(self.one,'other-codex-session')
            self.assertNotIn('child_check',r.relationship(child))
            self.assertNotIn('执行回执',str(self.tree()))
    def test_never_retry_for_interrupted_or_mismatched_turn(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            data=self.child_log()
            child=self.emit(1,**data)
            self.emit(1,'Interrupt',**data)
            with patch.object(r,'open_rollout',side_effect=AssertionError):
                self.invoke(1,self.one,post=True,code=0)
            self.assertNotIn('child_check',r.relationship(child))
            self.emit(2)
            self.invoke(2,self.two)
            data=self.child_log(commands=[dict(turn_id='another-turn')])
            data['env']['DSH_TRAIL_CALL']=self.two
            child=self.emit(2,**data)
            self.emit(2,'Stop',**data)
            self.invoke(2,self.two,post=True,code=0)
            self.assertNotIn('child_check',r.relationship(child))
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
                           dict(tool_error=True),dict(timed_out=True),dict(success=False),dict(aborted=True),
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
    def test_scoped_test_commands_have_independent_labels_and_codes(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            target=r.ROOT/'pair-lab/test_sample.py'
            target.write_text('pass')
            node=r.ROOT/'pair-lab/chk.mjs'
            node.write_text('export {}')
            data=self.child_log()
            child=self.emit(1,**data)
            stop=dict(hook_event_name='Stop',turn_id='1',session_id=data['sid'],cwd=str(r.ROOT))
            check=r.extension('calls').complete
            link=r.relationship(child)
            for argv,label in [
                (['node','--test','pair-lab/chk.mjs'],'node --test'),
                (['/bin/zsh','-lc',"node --check 'pair-lab/chk.mjs'"],'node --check'),
                (['sh','-c','python3 -IB -m pytest pair-lab/test_sample.py'],'pytest'),
                (['python','-m','unittest','pair-lab/test_sample.py'],'unittest'),
            ]:
                self.child_log(commands=[dict(command=argv)])
                self.assertEqual(check(r,link,stop),[label,0])
            for command in ('node --test ../outside.js','node --test --watch','node --test',
                            'node --test model.js && echo done','pytest ../private.py',
                            'pytest .env','python -m unittest note.md','python -m pytest pair-lab/missing.py',
                            'node --test model.js model.js', 'node --check "model.js; printf bogus"'):
                self.child_log(commands=[dict(command=['bash','-c',command])])
                self.assertIsNone(check(r,link,stop),command)
            self.child_log(commands=[dict(command=['node','--test','pair-lab/chk.mjs'],status='failed',exit_code=7)])
            self.emit(1,'Stop',**data)
            row=next(n for n in self.tree() if n['id']==child)
            self.assertIn('node --test',row['steps'][0]['info'])
            self.assertNotIn('node --check',str(row))
            self.assertIn('node --test exit=7',str(self.v.archive(r,self.t)['rows']))
            self.assertNotIn('chk.mjs',str(row))
    def test_child_results_never_override_paused_or_disabled_scope(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            data=self.child_log()
            child=self.emit(1,**data)
            with patch.dict(r.CFG,deepseek=False),patch.object(r,'open_rollout',side_effect=AssertionError):
                self.emit(1,'Stop',**data)
            self.assertNotIn('child_check',r.relationship(child))
    def test_revoked_bridge_does_not_link_a_new_codex_child_from_stale_environment(self):
        self.emit(1)
        self.invoke(1,self.one)
        with patch.dict(r.CFG,deepseek=False):
            key=self.child(self.one)
        link=r.relationship(key)
        self.assertEqual(link['edge'],'root')
        self.assertNotIn('pending_call',link)
        self.assertNotIn('candidate_parent_session',link)
        self.assertNotIn('call_id',link)
        self.assertEqual(link['confidence'],'independent')
    def test_repeat_of_same_completed_item_is_not_a_second_execution(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            item=dict(id='exec-repeated-0001')
            data=self.child_log(commands=[item,item])
            child=self.emit(1,**data)
            link=r.relationship(child)
            check=r.extension('calls').complete
            stop=dict(hook_event_name='Stop',turn_id='1',session_id=data['sid'],cwd=str(r.ROOT))
            self.assertEqual(check(r,link,stop),['node --check',0])
            for change in (dict(status='failed',exit_code=1),dict(command=['node','--check','other.js']),
                           dict(exit_code=False),dict(cwd=r.ROOT.parent.as_uri()),dict(id='exec-different-0002')):
                self.child_log(commands=[item,dict(item,**change)])
                self.assertIsNone(check(r,link,stop))
    def test_ordinary_codex_stop_does_not_depend_on_dsh_transcript_guard(self):
        with patch.object(r,'SESSIONS',r.HOME):
            data=self.child_log()
            data['env']={}
            key=self.emit(1,**data)
            data['transcript_path']=str(r.HOME/'rollout-replaced.jsonl')
            self.emit(1,'Stop',**data)
            self.assertTrue(r.relationship(key).get('closed'))
            self.assertNotIn('child_check',r.relationship(key))
    def test_harness_profile_is_local_and_does_not_replace_subagent_role(self):
        main=self.emit(1,harness_profile='desktop',model='deepseek-flash')
        sub=self.emit(1,sid='native-worker',session_origin='subagent',parent_session=self.sid,
                      harness_profile='desktop',model='deepseek-v4-pro')
        headless=self.emit(2,harness_profile='headless')
        other=self.emit(3,harness_profile='private-profile')
        self.assertEqual(r.relationship(sub)['parent_round'],main)
        self.assertEqual(r.relationship(sub)['mode'],'subagent')
        self.assertEqual(r.relationship(main)['mode'],'harness')
        self.assertNotIn('private-profile',str(r.relationship(other)))
        rows={n['id']:n for n in self.tree()}
        self.assertEqual(rows[sub]['steps'][0]['execution']['environment'],'desktop')
        self.assertEqual(rows[sub]['steps'][0]['execution']['model'],'deepseek-v4-pro')
        self.assertEqual(rows[headless]['steps'][0]['execution']['model'],'unknown')
        self.assertEqual(rows[headless]['steps'][0]['execution']['environment'],'cli')
        self.assertIn('桌面',rows[main]['title'])
        self.assertIn('桌面',rows[sub]['title'])
        self.assertIn('CLI',rows[headless]['title'])
        self.assertNotIn('CLI',rows[other]['title'])
        self.assertNotIn('桌面',rows[other]['title'])
        archive=str(self.v.archive(r,self.t)['rows'])
        self.assertIn('DeepSeek 桌面',archive)
        self.assertIn('DeepSeek CLI',archive)
        self.assertNotIn('local_launcher',str(report.history(r)))
        self.assertNotIn('headless',r.git('log','--format=%B','main'))
        self.assertNotIn('harness_profile',r.git('log','--format=%B','main'))
    def test_pwsh_receipt_has_the_same_harness_boundary_as_bash(self):
        key=self.emit(1)
        self.emit(1,'PostToolUse',tool_use_id=self.one,tool_name='pwsh',invocation=dict(target='codex'),
                  tool_input=dict(command=''),tool_response=dict(exit_code=1,denied=True))
        self.assertEqual(r.relationship(key)['attempts'][0]['state'],'denied')
        self.assertEqual(self.emit(1,'PostToolUse',tool_name='pwsh',tool_input=dict(command='node --check model.js'),
                                   tool_response=dict(exit_code=0)),key)
        self.assertIn('node --check exit=0',r.git('log','-1','--format=%s','main'))
    def test_both_clients_must_still_be_enabled_for_late_admission(self):
        parent=self.emit(1)
        child=self.child(self.one)
        self.assertIn('pending_call',r.relationship(child))
        with patch.dict(r.CFG,codex=False):
            self.invoke(1,self.one,post=True,code=0)
        self.assertFalse(r.relationship(child).get('parent_round'))
        self.assertNotIn('call_id',r.relationship(child))
        self.assertEqual(r.relationship(parent)['attempts'][0]['state'],'ok')
    def test_revoke_before_parent_result_does_not_reopen_closed_child(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            data=self.child_log(commands=[])
            child=self.emit(1,**data)
            self.emit(1,'Stop',**data)
            self.child_log()
            with patch.dict(r.CFG,codex=False),patch.object(r,'open_rollout',side_effect=AssertionError):
                self.invoke(1,self.one,post=True,code=0)
            self.assertNotIn('child_check',r.relationship(child))
    def test_child_wrong_transcript_on_stop_is_not_an_authorization(self):
        with patch.object(r,'SESSIONS',r.HOME):
            self.emit(1)
            self.invoke(1,self.one)
            data=self.child_log()
            child=self.emit(1,**data)
            data['transcript_path']=str(r.HOME/'rollout-unrelated.jsonl')
            with patch.object(r,'open_rollout',side_effect=AssertionError):
                self.emit(1,'Stop',**data)
            self.assertNotIn('child_check',r.relationship(child))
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
        self.emit(1,'PostToolUse',tool_name='bash',tool_input=dict(command='node --check model.js'),
                  model='deepseek-v4-pro',tool_response=dict(exit_code=0))
        path=r.HOME/'links'/(owner+'.json')
        link=r.read(path)
        link.update(edge='native',parent_round='0123456789',parent='delayed')
        r.write(path,link)
        r.extension('invocations').observe(r,owner,'0'*64,dict(state='pending'))
        self.assertEqual(r.read(path)['edge'],'native')
        self.assertTrue(r.read(path)['attempts'])
        stage=r.HOME/'rebuild'
        stage.mkdir()
        segments=r.extension('segments')
        base,steps=segments.history(r)
        self.assertEqual([s.action for s in steps],['prompt','test'])
        head=segments.rebuild(r,stage,base,steps,1,1,synced=False)
        retained=r.read(stage/'links'/path.name)
        self.assertNotIn('attempts',retained)
        self.assertNotIn('accepted_prompt',retained)
        self.assertEqual(retained['model_steps'],{head:'deepseek-v4-pro'})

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
