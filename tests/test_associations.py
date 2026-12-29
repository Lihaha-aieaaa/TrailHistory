"""Offline, project-local candidate links must never claim authorship."""
import datetime,json,os,sys,time,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_recorder

class AssociationTests(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.root=r.ROOT.parent
        self.file=r.ROOT/'model.js'
        self.logs=self.root/'client'
        self.logs.mkdir()
        self.sid='example-thread'
        self.path=self.logs/('rollout-2026-'+self.sid+'.jsonl')
        change=patch.object(r,'SESSIONS',self.logs)
        change.start();self.addCleanup(change.stop)
        self.lineage=r.extension('associations')
        self.a='const initialValue = buildExampleFromInput(firstChoice);'
        self.b='const otherValue = preserveAllRecordedExamples(secondChoice);'
        self.call='*** Update File: game/model.js\n+'+self.a+'\n+'+self.b
        self.logs_init()
    def logs_init(self,root=None):
        self.path.unlink(missing_ok=True)
        self.append('session_meta',dict(id=self.sid,cwd=str(root or self.root)))
    def append(self,kind,content,age=0):
        stamp=datetime.datetime.fromtimestamp(time.time()-age,datetime.timezone.utc).isoformat().replace('+00:00','Z')
        with self.path.open('ab') as f:
            f.write(json.dumps(dict(timestamp=stamp,type=kind,payload=content)).encode()+b'\n')
    def tool(self,cmd=None,age=1):
        self.append('response_item',dict(type='custom_tool_call',name='exec',input=cmd or self.call,call_id='sample-001'),age)
    def change(self):
        self.file.write_text(self.a+'\n'+self.b+'\n')
        return r.snapshot('filesystem','local','change')
    def context(self,turn='trial-turn',model='gpt-6.3-astra',directory=None,age=4):
        self.append('event_msg',dict(type='task_started',turn_id=turn),age)
        self.append('turn_context',dict(turn_id=turn,cwd=str(directory or self.root),model=model,
                    developer_instructions='not-for-the-index'),age)
    def receipt(self,turn='trial-turn',call='sample-001',thread=None):
        self.append('event_msg',dict(type='item_completed',thread_id=thread or self.sid,turn_id=turn,
            item=dict(type='CommandExecution',id=call,output='not-for-the-index')),age=.2)
    def hint(self,desktop=True):
        rows=r.extension('report').history(r)
        self.lineage.decorate(r,rows,desktop=desktop)
        return rows[-1]['candidate_session']
    def test_same_turn_model_requires_consent_and_is_local_to_matched_files(self):
        self.context(age=130)
        self.append('response_item',dict(type='message',role='user',content='not-for-the-index'),age=5)
        self.tool()
        self.receipt()
        sha=self.change()
        self.lineage.bind(r,self.path,history=True)
        self.assertNotIn('model',self.hint())
        self.assertNotIn('gpt-6.3-astra',str(r.read(r.HOME/'candidates.json')))
        self.lineage.forget(r)
        with patch.object(r,'inventory',side_effect=AssertionError):
            info=self.lineage.bind(r,self.path,history=True,models=True)
        self.assertTrue(info['models'])
        self.assertEqual(self.hint().get('model'),'gpt-6.3-astra')
        self.assertNotIn('model',self.hint(desktop=False))
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            self.lineage.refresh(r)
            view=r.extension('version_view')
            data=view.archive(r,view.tr('zh'))['rows'][0]
            self.assertIn('gpt-6.3-astra',data['participants'][0]['title'])
            self.assertIn('候选',data['participants'][0]['evidence'])
            self.assertFalse((r.HOME/'links').exists())
            self.assertEqual(r.head(),sha)
            self.assertNotIn('gpt-6.3-astra',r.git('log','--format=%B'))
            self.assertNotIn('gpt-6.3-astra',str(r.extension('report').history(r)))
        for name in ('association.json','candidates.json'):
            raw=(r.HOME/name).read_text()
            for token in ('not-for-the-index','trial-turn','sample-001',self.a):
                self.assertNotIn(token,raw)
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            self.lineage.models(r,False)
            self.assertNotIn('model',self.hint())
            self.assertNotIn('gpt-6.3-astra',str(r.read(r.HOME/'candidates.json')))
            self.assertFalse(self.lineage.status(r)['models'])
        self.lineage.models(r,True,history=True)
        self.assertEqual(self.hint().get('model'),'gpt-6.3-astra')
    def test_model_context_cannot_jump_turn_or_read_private_alias(self):
        self.context(age=12)
        self.append('event_msg',dict(type='task_complete',turn_id='trial-turn'),age=9)
        self.context('next','private-tenant-label',age=7)
        self.tool()
        self.receipt('next')
        self.change()
        self.lineage.bind(r,self.path,history=True,models=True)
        self.assertNotIn('model',self.hint())
        for name in ('association.json','candidates.json'):
            self.assertNotIn('private-tenant-label',str(r.read(r.HOME/name)))
            self.assertNotIn('gpt-6.3-astra',str(r.read(r.HOME/name)))
    def test_conflicting_turn_receipts_do_not_label_a_patch(self):
        self.context(age=9)
        self.tool()
        self.receipt()
        self.receipt('other')
        self.change()
        self.lineage.bind(r,self.path,history=True,models=True)
        self.assertNotIn('model',self.hint())
    def test_wrong_thread_cannot_reuse_model(self):
        self.context(age=6)
        self.tool()
        self.receipt(thread='other')
        self.change()
        self.lineage.bind(r,self.path,history=True,models=True)
        self.assertNotIn('model',self.hint())
    def test_stale_turn_cannot_reuse_model(self):
        self.context(age=6)
        self.append('event_msg',dict(type='task_complete',turn_id='trial-turn'),age=5)
        self.append('event_msg',dict(type='task_started',turn_id='later'),age=4)
        self.append('response_item',dict(type='custom_tool_call',name='exec',input=self.call,
                                        call_id='sample-001',turn_id='trial-turn'),age=1)
        self.receipt()
        self.change()
        self.lineage.bind(r,self.path,history=True,models=True)
        self.assertNotIn('model',self.hint())
    def test_model_history_respects_pause_boundary_and_cannot_read_old_bodies(self):
        self.lineage.bind(r,self.path)
        r.command(['pause'])
        self.context(age=0)
        time.sleep(.01)
        r.command(['resume'])
        self.tool(age=0)
        self.change()
        self.lineage.refresh(r)
        self.lineage.models(r,True,history=True)
        self.assertNotIn('model',self.hint())
    def test_task_started_with_different_context_cannot_label_a_patch(self):
        self.append('event_msg',dict(type='task_started',turn_id='different-turn'),age=5)
        self.append('turn_context',dict(turn_id='trial-turn',cwd=str(self.root),model='gpt-5'),age=4)
        self.tool()
        self.receipt()
        self.change()
        self.lineage.bind(r,self.path,history=True,models=True)
        self.assertNotIn('model',self.hint())
    def test_ordinal_and_attribution_in_real_cli_envelope(self):
        stamp=datetime.datetime.fromtimestamp(time.time()-5,datetime.timezone.utc).isoformat()
        with self.path.open('ab') as f:
            start=dict(type='task_started',turn_attribution=dict(turn_id='same',turn_trigger='user'),turn_id='same')
            f.write(json.dumps(dict(timestamp=stamp,ordinal=1,type='event_msg',payload=start)).encode()+b'\n')
        self.append('turn_context',dict(turn_id='same',cwd=str(self.root),model='gpt-5'),age=4)
        self.tool()
        self.receipt(turn='same')
        self.change()
        self.lineage.bind(r,self.path,history=True,models=True)
        self.assertEqual(self.hint().get('model'),'gpt-5')
    def test_interrupted_opt_out_cannot_restore_old_model_on_future_only_enable(self):
        self.context()
        self.tool()
        self.change()
        self.lineage.bind(r,self.path,history=True,models=True)
        self.assertIn('model',self.hint())
        write=r.write
        def crash(path,*args):
            if path.name=='candidates.json':raise OSError('simulated interruption')
            return write(path,*args)
        with patch.object(r,'write',side_effect=crash),self.assertRaises(OSError):
            self.lineage.models(r,False)
        self.assertNotIn('model',self.hint())
        self.lineage.models(r,True)
        self.assertNotIn('model',self.hint())
        self.assertNotIn('patch_model',(r.HOME/'candidates.json').read_text())
    def test_repeated_patch_model_update_is_persisted_once(self):
        sha=self.change()
        item=(sha,'codex','a'*12,'patch','model.js','cli','')
        self.lineage.record(r,[item])
        key=self.lineage.file_key(sha,'model.js')
        self.lineage.record(r,[item],models={(sha,'model.js'):'gpt-5'})
        self.assertEqual(r.read(r.HOME/'candidates.json')[key]['patch_model'],'gpt-5')
        with patch.object(r,'write',side_effect=AssertionError):
            self.lineage.record(r,[item],models={(sha,'model.js'):'gpt-5'})
        self.lineage.record(r,[item],models={})
        self.assertNotIn('patch_model',r.read(r.HOME/'candidates.json')[key])
    def test_structural_brackets_may_supply_a_candidate(self):
        self.context(age=180)
        self.tool()
        self.change()
        self.lineage.bind(r,self.path,history=True,models=True)
        self.assertEqual(self.hint().get('model'),'gpt-6.3-astra')
    def test_outside_context_cannot_supply_a_model_for_a_matching_patch(self):
        # Keep the call before its own Git snapshot even on slow workers.
        self.context(directory=self.root/'different')
        self.tool()
        self.receipt()
        self.change()
        self.lineage.bind(r,self.path,history=True,models=True)
        hint=self.hint()
        self.assertEqual(hint['evidence'],'patch')
        self.assertNotIn('model',hint)
    def test_later_call_cannot_claim_an_earlier_patch(self):
        self.change()
        self.tool(age=-3)
        self.lineage.bind(r,self.path,history=True,models=True)
        self.assertEqual(self.lineage.status(r)['candidates'],0)
    def test_model_retrospective_never_uses_preconsent_or_paused_context(self):
        self.context()
        self.lineage.bind(r,self.path)
        self.lineage.models(r,True)
        self.tool(age=0)
        self.change()
        self.lineage.refresh(r)
        self.assertNotIn('model',self.hint())
        (r.HOME/'paused').touch()
        with patch.object(r,'open_rollout',side_effect=AssertionError),self.assertRaises(ValueError):
            self.lineage.models(r,True,history=True)
    def test_editor_literal_substitutions_are_scoped_and_never_executed(self):
        matcher=r.extension('patch_match')
        a=self.a.replace('firstChoice','`firstChoice`')
        b=self.b.replace('secondChoice','`secondChoice`')
        cmd="await tools.exec_command({cmd:`"+('game/model.js\n'+a+'\n'+b).replace('`','§')+"`.replaceAll('§','`')})"
        files={'model.js':{a,b}}
        with patch.object(r,'execute',side_effect=AssertionError):
            self.assertTrue(matcher.overlap(cmd,files,r.ROOT))
            for bad in (cmd.replace('.replaceAll(','.someFn('),cmd.replace('game/','other/'),
                        cmd.replace('§secondChoice§','no'),cmd.replace(",'`'",",variable"),
                        cmd.replace(",'`'",",'xx'"),cmd.replace('game/', 'game/$'+'{variable}')):
                self.assertFalse(matcher.overlap(bad,files,r.ROOT))
            # Never match additions split between two unrelated commands.
            self.assertFalse(matcher.overlap(cmd.replace('§secondChoice§','other')+'\n'+b,files,r.ROOT))
    def test_only_explicit_tool_evidence_and_private_by_default(self):
        self.tool()
        sha=self.change()
        before=r.head()
        old=(r.HOME/'last.json').read_bytes()
        self.assertEqual(self.lineage.status(r)['candidates'],0)
        self.lineage.bind(r,self.path,history=True)
        status=self.lineage.status(r)
        self.assertEqual(status['candidates'],1)
        self.assertEqual(r.head(),before)
        self.assertEqual(old,(r.HOME/'last.json').read_bytes())
        self.assertEqual(r.git('log','-1','--format=%s').split(']')[0],'[filesystem local')
        rows=r.extension('report').history(r)
        self.assertFalse(rows[-1].get('session'))
        self.assertEqual(rows[-1]['attribution'],'unknown')
        self.assertNotIn('candidate_session',rows[-1])
        self.lineage.decorate(r,rows)
        self.assertEqual(rows[-1]['commit'],sha)
        self.assertEqual(rows[-1]['candidate_session']['evidence'],'patch')
        for key in (self.sid,self.a,self.b,'sample-001',str(self.root)):
            self.assertNotIn(key,(r.HOME/'candidates.json').read_text())
        self.lineage.forget(r)
        self.assertEqual(self.lineage.status(r)['candidates'],0)
    def test_batch_shows_separate_hints_and_conflicts_per_file(self):
        other='pair-lab/maker.gd'
        (r.ROOT/other).write_text('different source')
        self.tool()
        sha=self.change()
        self.lineage.bind(r,self.path,history=True)
        rows=r.extension('report').history(r)
        self.lineage.decorate(r,rows)
        self.assertNotIn('candidate_session',rows[-1])
        self.assertEqual(list(rows[-1]['candidate_files']),['model.js'])
        alias='a'*12
        self.lineage.record(r,[(sha,'codex',alias,'patch',other,'subagent','')])
        rows=r.extension('report').history(r)
        self.lineage.decorate(r,rows)
        self.assertEqual(rows[-1]['candidate_files'][other]['role'],'subagent')
        self.assertEqual(rows[-1]['candidate_files'][other]['session'],alias)
        self.assertNotIn(other,(r.HOME/'candidates.json').read_text())
        r.extension('report').build(r,None,r.HOME,True)
        self.assertIn(alias,(r.HOME/'latest.html').read_text())
        self.assertNotIn('candidate_files',r.extension('report').history(r)[-1])
        self.lineage.record(r,[(sha,'codex','b'*12,'patch',other,'cli','antigravity')])
        rows=r.extension('report').history(r)
        self.lineage.decorate(r,rows)
        self.assertIsNone(rows[-1]['candidate_files'][other])
        self.assertTrue(rows[-1]['candidate_files']['model.js'])
        self.assertEqual(self.lineage.status(r)['conflicts'],1)
        self.assertEqual(r.head(),sha)
    def test_same_session_conflicting_turns_drop_only_the_file_model(self):
        def event(turn,model,**kw):
            data=dict(cwd=str(r.ROOT),session_id=self.sid,turn_id=turn,model=model,
                      hook_event_name='UserPromptSubmit',prompt='inspect example')|kw
            r.record('codex',r.extension('adapters').hook('codex',data,{}))
        def hint():
            rows=r.extension('report').history(r)
            self.lineage.decorate(r,rows,desktop=True)
            return rows[-1]['candidate_session']
        event('one','gpt-5.4')
        event('two','gpt-5.3-codex')
        sha=self.change()
        edit=dict(hook_event_name='PostToolUse',tool_name='edit',tool_input=dict(file_path=str(self.file)))
        event('one','gpt-5.4',**edit)
        self.assertEqual(hint()['model'],'gpt-5.4')
        before=r.read(r.HOME/'graph.json')
        event('two','gpt-5.3-codex',**edit)
        self.assertNotEqual(r.read(r.HOME/'graph.json'),before)
        alias=self.lineage.token(r,'codex',self.sid)
        self.assertEqual(hint(),dict(client='codex',session=alias,evidence='file'))
        stored=r.read(r.HOME/'candidates.json')[self.lineage.file_key(sha,self.file.name)]
        self.assertNotIn('turn',stored)
        self.assertNotIn(sha,r.relationship(r.turn_key('codex',self.sid,'two')).get('model_steps',{}))
        with patch.object(r,'write',side_effect=AssertionError):
            self.lineage.record(r,[(sha,'codex',alias,'file',self.file.name,'','')],
                                turn=r.turn_key('codex',self.sid,'one'))
        self.assertEqual(r.head(),sha)
    def test_reject_unrelated_or_mixed_content(self):
        self.append('response_item',dict(type='message',role='user',content=[dict(type='input_text',text=self.call)]))
        self.append('response_item',dict(type='function_call_output',output=self.call))
        self.tool(self.call.replace('game/model.js','game/not-model.js'))
        self.tool('game/model.js\n'+self.a)
        self.tool(age=180)
        self.change()
        self.lineage.bind(r,self.path,history=True)
        self.assertEqual(self.lineage.status(r)['candidates'],0)
    def test_opt_in_cutoff_and_incremental_match(self):
        self.tool()
        self.lineage.bind(r,self.path)
        self.change()
        self.lineage.refresh(r)
        self.assertEqual(self.lineage.status(r)['candidates'],0)
        self.a='const nextRevision = computeDifferentValue(initialValue);'
        self.b='const stillAnother = convertSetToList(anotherCollection);'
        self.tool('game/model.js\n'+self.a+'\n'+self.b,0)
        sha=self.change()
        self.lineage.refresh(r)
        self.assertEqual(self.lineage.status(r)['candidates'],1)
        self.assertIn(sha,(r.HOME/'candidates.json').read_text())
        with patch.object(r,'git',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError),patch.object(r.extension('patch_match'),'calls',side_effect=AssertionError):
            self.lineage.refresh(r)
    def test_replaced_scope_or_rollout_is_not_accepted(self):
        self.logs_init(self.root/'unrelated')
        with self.assertRaises(ValueError):self.lineage.bind(r,self.path)
        self.logs_init()
        with self.assertRaises(ValueError):self.lineage.bind(r,self.root/'outside.jsonl')
        self.lineage.bind(r,self.path)
        self.path.rename(self.logs/'moved.jsonl')
        self.logs_init()
        self.tool()
        self.change()
        with self.assertRaises(ValueError):self.lineage.refresh(r)
        self.assertEqual(self.lineage.status(r)['candidates'],0)
    def test_paused_zero_access_and_conflicts_remain_unknown(self):
        self.lineage.bind(r,self.path)
        self.change()
        (r.HOME/'paused').touch()
        with patch.object(r.extension('patch_match'),'calls',side_effect=AssertionError):
            self.lineage.refresh(r)
        (r.HOME/'paused').unlink()
        self.assertEqual(self.lineage.status(r)['candidates'],0)
    def test_late_exact_file_hook_never_rewrites_git(self):
        sha=self.change()
        row=dict(cwd=str(r.ROOT),session_id='sample-session',turn_id='one',tool_name='edit',
                 hook_event_name='PostToolUse',tool_input=dict(file_path=str(self.file)))
        r.record('codex',row)
        self.assertEqual(r.head(),sha)
        self.assertEqual(self.lineage.status(r)['candidates'],1)
        r.record('codex',dict(row,session_id='other-session'))
        self.assertEqual(self.lineage.status(r)['candidates'],0)
        self.assertEqual(self.lineage.status(r)['conflicts'],1)
    def test_shared_basename_in_another_project_is_not_a_match(self):
        self.tool(self.call.replace('game/model.js','different/model.js'))
        self.tool(self.call.replace('game/model.js','/foreign/game/model.js'))
        self.change()
        self.lineage.bind(r,self.path,history=True)
        self.assertEqual(self.lineage.status(r)['candidates'],0)
    def test_windows_paths_match_but_the_code_is_case_sensitive(self):
        from pathlib import PureWindowsPath
        target=PureWindowsPath('D:/work/sample')
        overlap=r.extension('patch_match').overlap
        command=r'D:\\work\\SAMPLE\\src\\App.js'+'\n'+self.a+'\n'+self.b
        files={'src/app.js':{self.a,self.b}}
        self.assertTrue(overlap(command,files,target))
        self.assertFalse(overlap(command.lower(),files,target))
        self.assertFalse(overlap(command.replace('D:', 'E:'),files,target))
    def test_outer_edit_keeps_only_local_hint_and_conflicts_across_clients(self):
        self.file.write_text(self.a)
        event=dict(cwd=str(self.root),tool_name='edit',hook_event_name='PostToolUse',session_id=self.sid,
                   prompt='discarded example',tool_input=dict(file_path=str(self.file)))
        self.lineage.hook(r,'codex',event,outer=True)
        self.assertEqual(self.lineage.status(r)['candidates'],1)
        before=r.head()
        self.lineage.hook(r,'deepseek',dict(event,session_id='other-example'),outer=True)
        self.assertEqual(self.lineage.status(r)['conflicts'],1)
        self.assertEqual(r.head(),before)
        self.assertNotIn('discarded example',r.git('log','--format=%B'))
        self.assertFalse(list((r.HOME/'links').glob('*')))
    def test_cli_launcher_requires_both_hooks_and_remains_local(self):
        origin=r.extension('process_origin')
        data=dict(cwd=str(r.ROOT),hook_event_name='UserPromptSubmit',session_id=self.sid,
                  turn_id='one',prompt='test ordinary start',transcript_path=str(self.path))
        with patch.object(r,'origin',return_value=('cli','')),patch.dict(r.CFG,codex=True,antigravity=True),patch.object(
                origin,'launcher',return_value='antigravity') as detect:
            r.record('codex',data)
            r.record('codex',data)
            r.record('codex',dict(data,hook_event_name='PostToolUse',tool_name='shell'))
            with patch.dict(r.CFG,antigravity=False):
                r.record('codex',dict(data,turn_id='two'))
            self.assertEqual(detect.call_count,1)
        report=r.extension('report')
        events=report.history(r)
        self.assertNotIn('local_launcher',events[0])
        self.assertNotIn('antigravity',r.git('log','--format=%B','main'))
        self.assertNotIn('antigravity',json.dumps(events))
        events=report.history(r,local=True)
        self.assertEqual(events[0]['local_launcher'],'antigravity')
        self.assertEqual(events[0]['local_role'],'cli')
        self.assertNotIn('local_launcher',events[-1])
        self.assertFalse(events[0].get('parent_round'))
        self.assertEqual(events[0]['edge'],'root')
    def test_reject_unrecognized_filename_before_reading(self):
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            with self.assertRaises(ValueError):self.lineage.bind(r,self.logs/'other.jsonl')
    def test_existing_binding_learns_the_entry_once_without_rescanning(self):
        self.path.unlink()
        self.append('session_meta',dict(id=self.sid,cwd=str(self.root),source='vscode',thread_source='user'))
        self.tool()
        rev=self.change()
        self.lineage.bind(r,self.path,history=True)
        binding=r.HOME/'association.json'
        previous=r.read(binding)
        previous.pop('user_thread',None)
        previous['role']=''
        r.write(binding,previous)
        index=r.HOME/'candidates.json'
        entries=r.read(index)
        for ref in entries.values():ref.pop('role',None)
        r.write(index,entries)
        old=index.read_bytes()
        with patch.object(r,'open_rollout',wraps=r.open_rollout) as opens,patch.object(r,'git',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
            self.lineage.refresh(r)
            self.lineage.refresh(r)
            self.assertEqual(opens.call_count,1)
        self.assertEqual(r.read(binding),dict(previous,role='desktop/IDE',user_thread=True))
        self.assertEqual(index.read_bytes(),old)
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            v=r.extension('version_view')
            row=v.archive(r,v.tr('en'))['rows'][0]
            self.assertIn('Codex Desktop/IDE · Main session',row['summary'])
            self.assertIn('Patch match 1/1',row['summary'])
            self.assertNotIn('Main session',str(r.extension('report').history(r)))
        self.assertEqual(r.head(),rev)
    def test_binding_migration_never_relabels_another_or_replaced_session(self):
        self.lineage.bind(r,self.path)
        binding=r.HOME/'association.json'
        old=r.read(binding)
        old.pop('user_thread',None)
        old['role']=''
        r.write(binding,old)
        self.path.rename(self.logs/'saved.jsonl')
        self.append('session_meta',dict(id=self.sid,cwd=str(self.root),source='vscode',thread_source='user'))
        with self.assertRaises(ValueError):self.lineage.refresh(r)
        self.assertEqual(r.read(binding),old)
        r.write(binding,dict(old,role='desktop/IDE',user_thread=True))
        rev=self.change()
        self.lineage.record(r,[(rev,'codex','a'*12,'patch','model.js','subagent','')])
        v=r.extension('version_view')
        row=v.archive(r,v.tr('en'))['rows'][0]
        self.assertIn('subagent',row['summary'])
        self.assertNotIn('Main session',row['summary'])
    def test_render_and_export_are_separate(self):
        import tempfile
        self.lineage.bind(r,self.path)
        self.tool(age=0)
        self.change()
        report=r.extension('report')
        with patch.object(r,'inventory',side_effect=AssertionError):
            result=r.extension('monitor').render(r,report,r.build_id())
        self.assertEqual(result[0],r.head())
        alias=self.lineage.token(r,'codex',self.sid)
        page=(r.HOME/'latest.html').read_text()
        self.assertIn(alias,page)
        self.assertNotIn(self.sid,page)
        self.assertIn('data-kind="hint"',page)
        with tempfile.TemporaryDirectory() as tmp:
            exported=report.build(r,None,Path(tmp).resolve(),standalone=True)
            for path in exported.rglob('*'):
                if path.is_file():self.assertNotIn(alias.encode(),path.read_bytes())
        (r.HOME/'paused').touch()
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            self.lineage.forget(r)
        self.assertNotIn(alias,(r.HOME/'latest.html').read_text())
    def test_forget_drops_old_page_even_when_rebuild_is_rejected(self):
        self.tool()
        self.change()
        self.lineage.bind(r,self.path,history=True)
        page=r.HOME/'latest.html'
        page.write_text(self.lineage.token(r,'codex',self.sid))
        with patch.object(r,'scan',side_effect=r.SourceBlocked('fixture')):
            with self.assertRaises(r.SourceBlocked):self.lineage.forget(r)
        self.assertFalse(page.exists())
        self.assertFalse(self.lineage.status(r)['linked'])

    def test_resume_skips_a_call_from_the_pause(self):
        self.lineage.bind(r,self.path)
        r.command(['pause'])
        self.tool(age=0)
        time.sleep(.01)
        r.command(['resume'])
        self.change()
        self.lineage.refresh(r)
        self.assertEqual(self.lineage.status(r)['candidates'],0)
    def test_multi_file_hook_and_unscoped_edits_do_not_claim_changes(self):
        self.file.write_text('new value')
        (r.ROOT/'pair-lab/model.js').write_text('alternate')
        r.snapshot('filesystem','local','change')
        data=dict(cwd=str(self.root),tool_input=dict(path=str(self.file)),tool_name='write',session_id=self.sid,hook_event_name='PostToolUse')
        self.lineage.hook(r,'codex',data,outer=True)
        self.assertEqual(self.lineage.status(r)['candidates'],0)
        for path in (self.file.parent/'note.md',self.root/'other',self.file.parent/'..'/'game/model.js'):
            with patch.object(r,'inventory',side_effect=AssertionError):
                self.lineage.hook(r,'codex',dict(data,tool_input=dict(path=str(path))),outer=True)
    def test_malformed_or_incomplete_records_are_not_inputs(self):
        import io
        matcher=r.extension('patch_match')
        now=time.time()
        row=json.dumps(dict(timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(),
             type='response_item',payload=dict(type='function_call',name='exec_command',
             arguments=json.dumps(dict(cmd=self.call))))).encode()
        f=io.BytesIO(row+b'\n'+row)
        items=list(matcher.calls(f,0,len(f.getvalue()),[(now-2,now+2)]))
        self.assertEqual([item[1] for item in items],[self.call])
        self.assertEqual(f.tell(),len(row)+1)
        for kind in ('function_call_output','message','reasoning'):
            self.assertIsNone(matcher.command(row.replace(b'"function_call"',json.dumps(kind).encode())))
