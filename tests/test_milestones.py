"""No real projects, accounts, credentials, AI services or system dialogs."""
import contextlib,io,json,os,sys,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_recorder,cleanup,report

class Collaboration(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.src=r.ROOT/'model.js'
        self.base=case.base
        self.a=r.extension('adapters')
        self.guide=dict(file='model.js',client='codex',role='main',model='gpt-5.4',
                        why='A stale pointer caused a wrong result, so refresh the cursor.',check='Example test passed')
    def call(self,*args):
        out=io.StringIO()
        with contextlib.redirect_stdout(out):r.command(['timeline',*args,'--json'])
        return json.loads(out.getvalue())
    def change(self,body='updated'):
        self.src.write_text(body)
        return r.snapshot('filesystem','local','change')
    def add(self,**kw):
        raw=json.dumps(self.guide|kw).encode()
        return r.extension('milestones').submit(r,io.BytesIO(raw),r.ROOT)
    def send(self,kind='codex',event='PostToolUse',**kw):
        data=dict(session_id='session_1234',turn_id='first',cwd=str(r.ROOT),hook_event_name=event,tool_name='apply_patch')
        row=self.a.hook(kind,data|kw,{})
        r.record(kind,row)
        return row
    def test_copies_only_generic_project_instructions(self):
        with patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError),\
                patch.object(r,'inventory',side_effect=AssertionError):
            for lang in ('zh','en','zh-Hant'):
                obj=self.call('guide','--lang',lang)
                self.assertFalse(obj['notice'] or obj['truncated'])
                self.assertIn('--project default milestone',obj['text'])
                for word in (str(r.ROOT),str(r.HOME),str(Path.home()),'session_1234'):
                    self.assertNotIn(word,obj['text'])
                for word in ('stored','duplicate','id','main/subagent/unknown'):
                    self.assertIn(word,obj['text'])
                self.assertIn({'zh':'改进建议','en':'improvement','zh-Hant':'改進建議'}[lang],obj['text'])
                text=obj['text']
                self.assertEqual(r.extension('prompt_policy').refusal(text),'',lang)
                self.assertEqual(r.prompt_text(text),text,lang)
                self.assertFalse(r.extension('trace_review').unsafe(r,text),lang)
                for extra,decision in (('这轮无需留档','record'),('請勿上傳','share'),('Never log this','record')):
                    self.assertEqual(r.extension('prompt_policy').refusal(text+'\n'+extra),decision)
                example,=[json.loads(line) for line in obj['text'].splitlines() if line.startswith('{')]
                self.assertEqual(set(example),{'file','client','role','model','goal','why','check'})
                self.assertEqual([example[k] for k in ('client','role','model')],['unknown']*3)
                self.assertNotIn('timeline context',obj['text'])
    def test_windows_guide_targets_the_installed_profile(self):
        with patch.object(r.host,'WINDOWS',True):
            template=self.call('guide')['text']
        self.assertIn('& "$env:USERPROFILE/.local/bin/trail-history.cmd" --project default milestone',template)
        self.assertIn('$OutputEncoding',template)
        self.assertNotIn("<<'TRAIL'",template)
    def test_top_level_review_help_is_discoverable(self):
        out=io.StringIO()
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError),\
                contextlib.redirect_stdout(out),self.assertRaises(SystemExit) as e:
            r.command(['--help'])
        self.assertEqual(e.exception.code,0)
        for hint in ('--project NAME','default','privacy --review REVIEW_ID','privacy --plan','timeline context --step N',
                     'timeline guide','milestone'):
            self.assertIn(hint,out.getvalue())
    def test_native_step_number_context_stays_local(self):
        self.send(event='UserPromptSubmit',prompt='请检查边界条件')
        self.src.write_text('revised')
        self.send()
        self.send(event='UserPromptSubmit',prompt='another request',turn_id='later')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            text=io.StringIO()
            with contextlib.redirect_stdout(text):r.command(['timeline','context','--step','2'])
            self.assertIn('请检查边界条件',text.getvalue())
            self.assertNotIn('another request',text.getvalue())
            output=self.call('context','--step','1')
            self.assertEqual(output['notice'],'这一步没有留存模型说明。')
            self.assertEqual(output['notice']+'\n'+output['text'],text.getvalue().strip())
            for lang in ('en','zh-Hant'):
                self.assertTrue(self.call('context','--lang',lang,'--step','2')['notice'])
            self.assertIn('本轮提示词\n请检查边界条件',text.getvalue())
            for value in (0,-1,99):
                self.assertFalse(self.call('context','--step',str(value))['text'])
            self.assertFalse(self.call('context','--step','2','--source','git')['text'])
            self.assertIn('--step',self.call('context','--id','ef01234')['notice'])
    def test_request_one_click_only_in_matching_round(self):
        self.send(event='UserPromptSubmit',prompt='scoped original request',model='gpt-5.4')
        self.src.write_text('revised')
        self.send(model='gpt-5.4')
        edit=r.head()
        self.send(event='UserPromptSubmit',prompt='later instruction',turn_id='later')
        self.change('manual')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            rows=self.call('archive')['rows']
            self.assertNotIn('scoped original request',str(rows))
            self.assertIn('gpt-5.4',str(rows))
            self.assertTrue(next(s['context'] for row in rows for s in row['steps'] if s['id']==edit))
            data=self.call('context','--id',edit)
            self.assertIn('scoped original request',data['text'])
            self.assertNotIn('later instruction',str(data))
            for rev in [r.head(),self.base,'..','HEAD',edit[:7],'0'*40]:
                self.assertFalse(self.call('context','--id',rev)['text'])
            self.assertFalse(self.call('context','--source','git','--id',edit)['text'])
        self.assertNotIn('gpt-5.4',r.git('log','--format=%B'))
        self.assertNotIn('gpt-5.4',str(report.history(r)))
    def test_exact_request_spans_and_ambiguous_followup(self):
        self.send(event='UserPromptSubmit',prompt='an example only')
        self.src.write_text('step two')
        self.send()
        self.change('third unrelated step')
        self.src.write_text('fourth step')
        self.send()
        def inspect():
            rows=self.call('archive')['rows']
            self.assertNotIn('an example only',str(rows))
            return {s['n']:s for row in rows for s in row['steps']}
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            data=inspect()
            self.assertIn('关联步骤 #2、#4',data[1]['info'])
            self.assertIn('提示词来自 #1',data[4]['info'])
            self.assertFalse(data[3]['context'])
        self.send(event='UserPromptSubmit',prompt='a later adjustment')
        data=inspect()
        for n in (1,5):self.assertIn('同轮多条提示词',data[n]['info'])
        for n in (2,4):
            self.assertFalse(data[n]['context'])
            self.assertNotIn('提示词来自',data[n]['info'])
    def test_request_import_without_arbitrary_commit_body(self):
        base=r.head()
        sha=r.git('commit-tree',base+'^{tree}','-p',base,stdin=b'[request abcdef1234] legacy\n\nimported request\n')
        r.git('update-ref','refs/heads/main',sha,base)
        self.assertIn('imported request',self.call('context','--id',sha)['text'])
        self.assertNotIn('imported request',str(self.call('archive')))
        r.git('update-ref','refs/heads/main',base,sha)
        self.assertFalse(self.call('context','--id',sha)['text'])
    def test_full_partial_conflict_and_roles(self):
        f=r.ROOT/'pair-lab/example.py';f.write_text('n=1')
        rev=self.change()
        a=r.extension('associations')
        a.record(r,[(rev,'codex','a'*12,'patch','model.js','cli','antigravity')])
        row=self.call('archive')['rows'][0]
        self.assertIn('Codex CLI',row['summary'])
        self.assertIn('1/2',row['summary'])
        self.assertIn('Antigravity',str(row))
        a.record(r,[(rev,'codex','b'*12,'patch','pair-lab/example.py','subagent','')])
        row=self.call('archive')['rows'][0]
        self.assertIn('子代理',str(row))
        self.assertIn('2/2',row['summary'])
        a.record(r,[(rev,'codex','c'*12,'patch','model.js','cli','')])
        row=self.call('archive')['rows'][0]
        self.assertIn('1/2',row['summary'])
        self.assertIn('冲突',str(row))
        self.assertNotIn('作者未确认',str(row))
        self.assertNotIn('candidate_files',report.history(r)[-1])
        self.assertNotIn('candidate_session',report.history(r)[-1])
        self.assertEqual(report.history(r)[-1]['attribution'],'unknown')
    def test_codex_nested_same_session_and_turn(self):
        self.send(event='UserPromptSubmit',prompt='top input',model='gpt-5.4')
        self.send(tool_name='spawn_agent',tool_response={'agent_id':'child-001'})
        self.src.write_text('child')
        child=self.send(agent_id='child-001',agent_type='worker',model='gpt-5.3-codex')
        self.src.write_text('main')
        self.send(model='gpt-5.4')
        a,start,b,c=report.history(r)
        self.assertEqual(start['action'],'subagent')
        self.assertEqual(start['round'],b['round'])
        self.assertEqual(a['round'],c['round'])
        self.assertNotEqual(a['round'],b['round'])
        self.assertEqual(b['mode'],'subagent')
        self.assertEqual(b['parent_round'],a['round'])
        rows=self.call('archive')['rows']
        self.assertIn('子代理',str(rows[1]))
        self.assertIn('gpt-5.3-codex',str(rows[1]))
        self.assertNotIn('gpt-5.3-codex',str(rows[0]))
        self.assertNotIn('top input',self.call('context','--id',b['commit'])['text'])
        self.assertNotIn('child-001',str(rows))
    def test_note_is_local_no_rewrite_no_read_on_listing(self):
        target=self.change()
        (r.ROOT/'pair-lab/new.js').write_text('later')
        head=r.snapshot('filesystem','local','change')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'sync',side_effect=AssertionError),patch.object(r,'snapshot',side_effect=AssertionError):
            self.assertEqual(self.add()['id'],target)
            self.assertEqual(self.add()['id'],target)
            self.assertEqual(r.head(),head)
            rows=self.call('archive')['rows']
            self.assertNotIn(self.guide['why'],str(rows))
            self.assertIn('自述',str(rows[1]))
            self.assertTrue(rows[1]['steps'][0]['context'])
            data=self.call('context','--id',target)
            self.assertFalse(data['notice'])
            text=data['text']
            self.assertEqual(text.count(self.guide['why']),1)
            self.assertIn(self.guide['check'],text)
            self.assertNotIn(self.guide['why'],r.git('log','--format=%B'))
            self.assertFalse(self.call('context','--id',head)['text'])
        out=r.HOME/'public-test'
        report.build(r,None,out,standalone=True)
        for f in out.rglob('*'):
            if f.is_file():
                self.assertNotIn(self.guide['why'].encode(),f.read_bytes())
                self.assertNotIn(b'gpt-5.4',f.read_bytes())
    def test_wrong_scope_sensitive_ambiguous_and_pending(self):
        target=self.change()
        for bad in ({'why':'do not log this'},{'model':'project-internal'},{'role':'owner'},
                    {'file':'../model.js'},{'file':'pair-lab/project.godot'},{'file':'.env'},{'file':'*.js'},
                    {'file':'note.md'},{'check':'x'*900},{'why':'a\nb'},{'extra':'raw text'}):
            with self.subTest(bad=bad),self.assertRaises(ValueError):self.add(**bad)
        with self.assertRaises(ValueError):
            r.extension('milestones').submit(r,io.BytesIO(json.dumps(self.guide).encode()),r.ROOT.parent)
        self.src.write_text('not yet archived')
        with self.assertRaises(ValueError):self.add()
        self.assertFalse(self.call('context','--id',target)['text'])
    def test_trim_remaps_kept_and_drops_removed_notes(self):
        with patch.object(r,'REPO',''),patch.object(r.extension('owner_check'),'verify',return_value=True),patch.object(cleanup,'_binding',return_value='test'):
            self.change('first')
            dropped=self.change('second')
            self.add(why='discard this sentence')
            kept=self.change('third')
            self.add(why='retain this sentence')
            state=cleanup.preview(r)
            cleanup.apply(r,state,'trim',2,2,object(),'zh')
            self.assertIn('retain this sentence',self.call('context','--id',r.head())['text'])
            self.assertNotIn('discard this sentence',str(self.call('archive')))
            for path in (r.HOME/'milestones').rglob('*.json'):
                self.assertNotIn(b'discard this sentence',path.read_bytes())
            self.assertFalse(self.call('context','--id',dropped)['text'])
    def test_no_guessed_models_and_switches(self):
        for item in ('https://example.invalid/abc','internal-alias','private:gpt-5','gpt-5-AB310','gpt-5\n',None,{},'gpt-5.4@x'):
            self.assertFalse(self.a.model(item))
        for item in ('gpt-5.4','deepseek-v4-pro','claude-opus-4-6[1m]','gemini-3-pro-preview','kimi-k2.6','glm-5.1'):
            self.assertEqual(self.a.model(item),item)
        for k in ('deepseek','codex'):
            self.assertNotIn('_model',self.a.hook(k,dict(model='internal',_model='gpt-5.4'),{}))
        data=dict(hookEventName='PreInvocation',conversationId='example',modelName='gemini-3-pro-preview')
        self.assertEqual(self.a.hook('antigravity',data,{})['_model'],data['modelName'])
        self.send(event='UserPromptSubmit',prompt='keep per-turn identity',model='gpt-5.4')
        self.src.write_text('switch')
        self.send(model='gpt-5.3-codex')
        self.send(model='gpt-5.4')
        rows=self.call('archive','--lang','en')['rows']
        self.assertIn('Multiple models',str(rows))
        # A switch invalidates the turn-wide model, not the two direct receipts.
        self.assertIn('gpt-5.3-codex',rows[0]['steps'][0]['source'])
        self.assertNotIn('gpt-5.4',rows[0]['steps'][0]['source'])
        self.assertIn('gpt-5.4',rows[1]['steps'][0]['source'])
        self.assertNotIn('gpt-5',str(report.history(r)))
        self.assertNotIn('gpt-5',r.git('log','--format=%B'))
    def test_pause_stale_and_blocked_writes(self):
        target=self.change()
        note=r.extension('milestones')
        bad=(b'[]',b'{"why":"ok","why":"x"}',b'x'*4097,b'\xff')
        with patch.object(r,'scan',side_effect=AssertionError):
            for payload in bad:
                with self.assertRaises(ValueError):note.submit(r,io.BytesIO(payload),r.ROOT)
            with self.assertRaises(ValueError):self.add(id='0'*40)
            for block in ('paused','storage.issue','maintenance','capture.issue'):
                (r.HOME/block).touch()
                with self.assertRaises(ValueError):self.add()
                (r.HOME/block).unlink()
        def change_during_check(text):
            self.src.write_text('different')
            return text
        with patch.object(r,'prompt_text',side_effect=change_during_check),self.assertRaises(ValueError):self.add()
        self.assertFalse(note.index(r))
        self.assertFalse(self.call('context','--id',target)['text'])
    def test_only_retained_request_subjects_and_corrupt_note_isolation(self):
        self.send(event='UserPromptSubmit',prompt='current prompt')
        self.src.write_text('keep file')
        self.send()
        rev=r.head()
        turn=report.history(r)[-1]['round']
        # A request-looking line in an unrelated body must never affect the lookup.
        raw=f'[other {turn}] test\n\n[codex {turn}] prompt\nnot the request\n'
        sha=r.git('commit-tree',rev+'^{tree}','-p',rev,stdin=raw.encode())
        r.git('update-ref','refs/heads/main',sha,rev)
        self.assertIn('current prompt',self.call('context','--id',rev)['text'])
        self.add()
        note=next((r.HOME/'milestones').rglob('*.json'))
        note.write_text('damaged')
        self.assertIn('current prompt',self.call('context','--id',rev)['text'])
        self.assertNotIn('damaged',str(self.call('context','--id',rev)))
        (note.parent/'unrelated').touch()
        self.assertIn(rev,str(self.call('archive')))
        self.assertIn('current prompt',self.call('context','--id',rev)['text'])
    def test_resubmission_limits_and_stale_cleanup(self):
        with patch.object(r,'REPO',''),patch.object(r.extension('owner_check'),'verify',return_value=True),patch.object(cleanup,'_binding',return_value='test'):
            self.change('first')
            self.change('second')
            self.change('third')
            self.add()
            state=cleanup.preview(r)
            self.add(check='checked again')
            with self.assertRaisesRegex(ValueError,'stale'):cleanup.apply(r,state,'trim',2,2,object(),'zh')
            self.add(role='subagent')
            with self.assertRaises(ValueError):self.add(check='fourth')
            self.assertTrue(self.add()['duplicate'])
            text=self.call('context','--id',r.head())['text']
            self.assertEqual(text.count(self.guide['why']),3)
            self.assertIn('子代理',text)
    def test_native_spawn_exact_id_new_turn_and_late_parent(self):
        for i in (1,2):
            main='parent'+str(i)
            child='child'+str(i)
            agent='agent-id-'+str(i)
            self.send(event='UserPromptSubmit',turn_id=main,prompt='test parent '+str(i),model='gpt-5.4')
            parent=report.history(r)[-1]['round']
            def announce():
                self.send(turn_id=main,tool_name='spawn_agent',tool_response=json.dumps(dict(agent_id=agent,nickname='unused nickname')))
            if i==1:announce()
            self.send(event='UserPromptSubmit',agent_id=agent,turn_id=child,prompt='omit child input',model='gpt-5.3-codex')
            key=report.history(r)[-1]['round']
            if i==2:
                self.assertFalse(r.relationship(key)['parent_round'])
                self.send(event='UserPromptSubmit',turn_id='later',prompt='unrelated parent')
                announce()
            link=r.relationship(key)
            self.assertEqual(link['edge'],'native')
            self.assertEqual(link['parent_round'],parent)
            self.assertEqual(link['mode'],'subagent')
            self.assertEqual(link['reported_model'],'gpt-5.3-codex')
            for word in (agent,'unused nickname','omit child input'):
                self.assertNotIn(word,str(link)+r.git('log','--format=%B')+(r.HOME/'calls.json').read_text())
            self.send(event='UserPromptSubmit',session_id='other',agent_id=agent,turn_id=child)
            self.assertFalse(report.history(r)[-1]['parent_round'])
    def test_agent_exec_status_is_scoped_to_child_thread(self):
        agent='worker-agent-1'
        log=r.HOME/('rollout-'+agent+'.jsonl')
        data=dict(agent_id=agent,turn_id='child',tool_input=dict(command='node --test'),tool_use_id='sh-record-1234',
                  tool_response='ok',tool_name='Bash',transcript_path=str(log))
        item=dict(type='CommandExecution',id=data['tool_use_id'],exit_code=9)
        def write(thread):
            row=dict(type='item_completed',thread_id=thread,turn_id='child',item=item)
            log.write_text(json.dumps(dict(payload=dict(id=thread,cwd=str(r.ROOT))))+'\n'+json.dumps(dict(payload=row))+'\n')
        with patch.object(r,'SESSIONS',r.HOME):
            write(agent)
            self.send(**data)
            self.assertIn('exit=9',report.history(r)[-1]['result'])
            write('wrong')
            self.send(**data)
            self.assertIn('exit=?',report.history(r)[-1]['result'])
            with patch.object(r,'open_rollout',side_effect=AssertionError):
                self.send(**dict(data,transcript_path=str(r.HOME/'rollout-session_1234.jsonl')))
            self.assertIn('exit=?',report.history(r)[-1]['result'])
    def test_codex_deep_spawn_precedes_shared_root_turn_and_resolves_out_of_order(self):
        self.send(event='UserPromptSubmit',turn_id='root',prompt='parent')
        root=report.history(r)[0]['round']
        def spawn(agent,**kw):
            return self.send(tool_name='spawn_agent',tool_response={'agent_id':agent},**kw)
        def sub(agent,turn):
            self.send(agent_id=agent,turn_id=turn,event='UserPromptSubmit')
            return report.history(r)[-1]['round']
        for suffix,turn in [('a','root'),('b','unique')]:
            parent='parent-'+suffix
            child='child-'+suffix
            child_turn='new-'+suffix
            if suffix=='a':spawn(parent,turn_id='root')
            selected=sub(parent,child_turn)
            spawn(child,agent_id=parent,turn_id=child_turn)
            key=sub(child,turn)
            if suffix=='b':spawn(parent,turn_id='root')
            self.assertEqual(r.relationship(selected)['parent_round'],root)
            self.assertEqual(r.relationship(key)['parent_round'],selected)
            self.assertEqual(r.relationship(key)['depth'],2)
    def test_current_model_slugs(self):
        for item in ('gpt-6.3-astra','gpt-6.2-sol','gpt-6.1-terra','gpt-5.6-luna','deepseek-flash'):
            self.assertEqual(self.a.model(item),item)
        for item in ('gpt-6.3-private','gpt-6.3-astra.internal','gpt-6.3-astra-my-project','deepseek-flash-tenant'):
            self.assertFalse(self.a.model(item))
    def test_duplicate_spawn_with_different_parent_and_reused_turn(self):
        self.send(event='UserPromptSubmit',prompt='a')
        self.send(tool_name='spawn_agent',tool_response={'agent_id':'child'})
        self.send(event='UserPromptSubmit',agent_id='child',turn_id='c')
        first=report.history(r)[-1]['round']
        self.assertEqual(r.relationship(first)['edge'],'native')
        self.send(event='UserPromptSubmit',agent_id='child',turn_id='follow')
        self.assertFalse(report.history(r)[-1]['parent_round'])
        self.send(event='UserPromptSubmit',turn_id='b',prompt='b')
        self.send(turn_id='b',tool_name='spawn_agent',tool_response={'agent_id':'child'})
        self.assertFalse(r.relationship(first)['parent_round'])
    @unittest.skipIf(os.name=='nt','Windows does not track Unix executable bits')
    def test_pending_exec_bit_does_not_attach_to_old_change(self):
        self.change()
        self.src.chmod(0o755)
        with self.assertRaises(ValueError):self.add()
        self.assertEqual(self.add(id=r.snapshot('filesystem','local','change'))['id'],r.head())
    def test_refuse_conflicting_and_failed_launch_results(self):
        for result in (dict(agent_id='child',is_error=True),dict(agent_id='child',tool_error=True),
                       dict(agent_id='child',success=False),'{"agent_id":"one","agent_id":"two"}'):
            event=dict(session_id='root',hook_event_name='PostToolUse',tool_name='spawn_agent',tool_response=result)
            self.assertNotIn('_spawned',self.a.hook('codex',event,{}))
    def test_bound_patch_badge_uses_only_local_pointer(self):
        rev=self.change()
        a=r.extension('associations')
        alias='a'*12
        a.record(r,[(rev,'codex',alias,'patch','model.js','','')])
        r.write(r.HOME/'association.json',dict(alias=alias))
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            row=self.call('archive')['rows'][0]
        self.assertIn('已关联会话',str(row))
        self.assertIn('Codex',row['summary'])
        self.assertNotIn('主代理',str(row))
        self.assertNotIn('子代理',str(row))
        self.assertNotIn('已关联会话',str(report.history(r)))
    def test_late_agent_tool_retains_local_role_without_leaking_model(self):
        self.send(event='UserPromptSubmit',prompt='sample',model='gpt-6.3-astra')
        self.send(tool_name='spawn_agent',tool_response=dict(agent_id='worker'))
        self.send(event='UserPromptSubmit',agent_id='worker',turn_id='child',model='gpt-5.4')
        rev=self.change()
        self.send(tool_name='edit',agent_id='worker',turn_id='child',model='gpt-5.4',
                  tool_input=dict(file_path=str(self.src)))
        first=self.call('archive')['rows'][0]
        self.assertIn('子代理',first['summary'])
        self.assertIn('gpt-5.4',first['summary'])
        self.assertIn('路径候选',first['summary'])
        self.assertEqual(rev,r.head())
        self.assertNotIn('gpt-5.4',str(report.history(r)))
        self.assertNotIn('gpt-5.4',(r.HOME/'candidates.json').read_text())
