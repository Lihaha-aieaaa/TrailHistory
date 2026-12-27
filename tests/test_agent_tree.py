"""Exercise collaboration using only fixture hooks and local archive metadata."""
import contextlib,io,json,unittest,time
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_recorder,report

class CollaborationTree(unittest.TestCase):
    def setUp(self):
        self.case=test_recorder.Pilot()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.a=r.extension('adapters')
        self.env={}
        self.clock=int(time.time())
    def send(self,who='codex',sid='owner0001',event='UserPromptSubmit',turn='first',env=None,**extra):
        data=dict(session_id=sid,turn_id=turn,cwd=str(r.ROOT),hook_event_name=event,**extra)
        if event=='UserPromptSubmit':data.setdefault('prompt','sample task')
        row=self.a.hook(who,data,env or {})
        r.record(who,row)
        self.assertFalse((r.HOME/'hook.issue').exists())
        return r.event(who,row)[1]
    def spawn(self,child='reader001',**kw):
        return self.send(event='PostToolUse',tool_name='spawn_agent',tool_response={'agent_id':child},**kw)
    def tree(self,*args):
        result=io.StringIO()
        with contextlib.redirect_stdout(result):r.command(['timeline','agents',*args])
        return json.loads(result.getvalue())
    def test_bridge_reload_keeps_live_round_and_reports_possible_gap(self):
        sid='reload-sample'
        turn=self.send('deepseek',sid,turn=5,model='deepseek-flash')
        child=self.send('deepseek','helper05',turn=2,session_origin='subagent',parent_session=sid)
        cursor=r.head()
        original=self.tree()
        def gap(session=sid,number=5):
            self.send('deepseek',session,'BridgeGap',str(number),prompt='discard',model='deepseek-chat')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'snapshot',side_effect=AssertionError):
            gap(number=6)
            self.assertFalse(r.relationship(r.turn_key('deepseek',sid,6)))
            gap()
            gap('helper05',2)
            with patch.object(r,'write',side_effect=AssertionError):gap()
        self.assertEqual(cursor,r.head())
        self.assertEqual(r.relationship(turn)['reported_model'],'deepseek-flash')
        self.assertEqual(r.relationship(child)['parent_round'],turn)
        self.assertNotEqual(original['revision'],self.tree()['revision'])
        self.assertFalse(r.relationship(turn).get('closed'))
        self.assertTrue(r.relationship(turn)['bridge_gap'])
        self.send('deepseek',sid,'PostToolUse',5,tool_name='bash',tool_input={'command':'node --test'},tool_response={'exit_code':1})
        self.send('deepseek',sid,'Stop',5)
        self.send('deepseek','helper05','Stop',2)
        self.send('deepseek',sid,turn=6)
        self.send('deepseek',sid,'Stop',6)
        gap(number=6)
        self.assertFalse(r.relationship(r.turn_key('deepseek',sid,6)).get('bridge_gap'))
        seen=[row for row in self.tree()['rows'] if 'bridge-gap' in row['tags']]
        self.assertEqual({turn,child},{row['id'] for row in seen})
        self.assertTrue(all('缺口' in row['summary'] and row['status']=='ended' for row in seen))
        self.assertIn('exit=1',str(seen))
        self.assertNotIn('discard',r.git('log','--format=%B'))
        self.assertTrue(all('缺口' in row['tags'] for row in seen))

    def test_new_agent_read_only_finish_duplicates_timeout(self):
        self.send(model='gpt-5.4')
        self.spawn()
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            pending=self.tree()
            self.assertEqual(pending['counts']['pending'],1)
            self.assertEqual(pending['counts']['children'],0)
            self.assertEqual(pending['rows'][1]['status'],'dispatched')
            self.assertEqual(pending['rows'][1]['steps'],[])
            self.send(event='PostToolUse',agent_id='reader001',model='gpt-5.4',tool_name='Read')
            head=r.head()
            live=self.tree()
            self.assertNotEqual(pending['revision'],live['revision'])
            self.assertEqual(live['counts']['children'],1)
            self.assertEqual(live['counts']['recent'],1)
            self.assertEqual(live['counts']['pending'],0)
            self.assertTrue(live['expires'])
            with patch.object(r,'git',side_effect=AssertionError),patch.object(r,'write',side_effect=AssertionError):
                self.send(event='PostToolUse',agent_id='reader001',model='gpt-5.4',tool_name='Read')
            with patch('time.time',return_value=self.clock+3600):
                stale=self.tree()
                self.assertEqual(stale['counts']['unknown'],1)
                self.assertEqual(stale['counts']['recent'],0)
                self.assertEqual(stale['expires'],0)
        for _ in range(2):
            self.send(event='Stop',agent_id='reader001',last_assistant_message='private response')
        done=self.tree()
        self.assertEqual(r.head(),head)
        self.assertNotEqual(done['revision'],live['revision'])
        self.assertEqual(done['counts']['recent'],0)
        self.assertEqual(done['counts']['ended'],1)
        self.assertEqual(len(done['rows']),2)
        parent,child=done['rows']
        self.assertEqual(child['id'],live['rows'][1]['id'])
        self.assertEqual(child['parent'],parent['id'])
        self.assertEqual(child['lane'],1)
        self.assertEqual(child['model_relation'],'same')
        self.assertTrue(child['reply'])
        self.assertIn('未见文件变更',child['summary'])
        self.assertNotIn('private response',str(done))
        self.assertNotIn('reader001',str(done))
        self.assertNotIn('sample task',str(done))
        self.assertNotIn('owner0001',str(done))
        self.assertNotIn('gpt-5.4',str(report.history(r)))
    def test_cross_client_then_native_interleaved_same_step_filter(self):
        self.send(model='gpt-5.4')
        call='task-314159265358979'
        self.send('deepseek','middle',env=dict(CODEX_THREAD_ID='owner0001',CODEX_TOOL_CALL_ID=call),model='deepseek-flash')
        sub=dict(session_origin='subagent',parent_session='middle',model='deepseek-v4-pro')
        self.send('deepseek','end',**sub)
        self.send(event='PostToolUse',tool_name='Bash',tool_use_id=call)
        self.case.f.write_text('result')
        self.send('deepseek','end','PostToolUse',tool_name='edit',**sub)
        self.send('deepseek','middle','PostToolUse',tool_name='Bash',tool_input={'command':'pytest'},tool_response={'exit_code':2})
        self.send('deepseek','end','PostToolUse',tool_name='Bash',tool_input={'command':'pytest'},tool_response={'exit_code':0},**sub)
        self.send('deepseek','end','Stop',**sub)
        self.send('deepseek','middle','Stop')
        self.send(event='Stop')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError),\
             patch.object(r,'read_selected',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git:
            data=self.tree()
            self.assertEqual(git.call_count,1)
        root,mid,leaf=data['rows']
        self.assertEqual([n['state'] for n in data['rows']],['root','call','native'])
        self.assertEqual([n['lane'] for n in data['rows']],[0,1,2])
        self.assertEqual([mid['parent'],leaf['parent']],[root['id'],mid['id']])
        self.assertEqual(mid['model_relation'],'different')
        self.assertEqual(leaf['model_relation'],'different')
        self.assertEqual(mid['intervals'],[[2,2],[5,5]])
        self.assertEqual(leaf['intervals'],[[3,4],[6,6]])
        filtered=r.extension('agent_tree').select(data['rows'],leaf['short'])
        self.assertEqual([n['matched'] for n in filtered],[False,False,True])
        self.assertEqual(data['counts']['ended'],2)
        self.assertEqual(leaf['steps'][-1]['tone'],'ok')
        self.assertEqual(mid['steps'][-1]['tone'],'bad')
        self.assertIn('验证失败',mid['summary'])
        self.assertIn('验证通过',leaf['summary'])
        self.assertEqual((leaf['check_tone'],mid['check_tone']),('ok','bad'))
        self.assertNotIn(call,str(data))
        self.assertNotIn('maker.gd',str(data))
        self.assertNotIn('middle',str(data))
        self.assertNotIn('sample task',str(data))
        for q,expected in [('#3-#4 验证',[]),('#5 deepseek-v4-pro',[]),('已结束 #3–6 编辑',[leaf['id']]),
                           ('#5 验证 失败',[mid['id']]),('#6 通过',[leaf['id']]),('#1 主会话',[root['id']])]:
            res=io.StringIO()
            with contextlib.redirect_stdout(res):r.command(['tree','--find',q,'--json'])
            found=json.loads(res.getvalue())['rows']
            self.assertEqual([s['id'] for s in found if s['matched']],expected,q)
            if expected:self.assertEqual(found[0]['id'],root['id'])
    def test_candidate_and_legacy_are_not_converted_to_confirmed_edges(self):
        main=self.send()
        self.send('deepseek','assistant',env={'CODEX_THREAD_ID':'owner0001'})
        c=self.send('deepseek','legacy',session_origin='subagent',parent_session='assistant')
        link=r.relationship(c)
        link.pop('edge')
        r.write(r.HOME/'links'/(c+'.json'),link)
        rows=self.tree()['rows']
        self.assertEqual({row['state'] for row in rows},{'root','candidate','legacy'})
        self.assertFalse(any(row['parent'] for row in rows))
        self.assertNotIn('assistant',str(rows))
        self.assertNotIn('候选',r.tree(main))
    def test_same_name_parallel_callers_remain_distinct_and_late_arrival(self):
        self.send()
        for i in range(4):
            self.send(agent_id='child'+str(i),turn='round'+str(i),model='gpt-5.4')
        unbound=self.tree()
        self.assertEqual(unbound['counts']['children'],4)
        self.assertEqual([n['lane'] for n in unbound['rows']],[0]*5)
        for i in (3,1,0,2):self.spawn('child'+str(i))
        for i in (2,3):self.send(event='Stop',agent_id='child'+str(i),turn='round'+str(i))
        done=self.tree()
        self.assertEqual({s['id'] for s in done['rows']},{s['id'] for s in unbound['rows']})
        self.assertEqual(done['counts']['recent'],2)
        self.assertEqual(done['counts']['ended'],2)
        self.assertEqual([n['lane'] for n in done['rows']],[0,1,1,1,1])
        self.assertEqual(done['rows'][0]['lines'],[[0,0,0],[0,1,1]])
        self.assertEqual(done['rows'][-2]['lines'],[[0,1,1]])
        self.assertEqual(done['rows'][-1]['lines'],[])
    def test_pulse_is_bounded_and_does_not_invoke_recorders(self):
        graph=r.extension('agent_tree')
        with patch.object(r,'git',side_effect=AssertionError),patch.object(r,'read',side_effect=AssertionError),\
             patch.object(Path,'iterdir',side_effect=AssertionError),patch.object(Path,'glob',side_effect=AssertionError):
            first=graph.revision(r.HOME)
            self.assertEqual(graph.revision(r.HOME),first)
        self.send()
        self.assertNotEqual(graph.revision(r.HOME),first)
        self.assertEqual(graph.revision(r.HOME),self.tree()['revision'])
    def test_deferred_only_stop_does_not_close_a_new_turn_of_same_child(self):
        self.send()
        self.spawn()
        self.send(agent_id='reader001',turn='new',model='gpt-5.4')
        self.send(event='Stop',agent_id='reader001',turn='old')
        tree=self.tree()
        self.assertEqual(tree['counts'],dict(children=1,recent=1,ended=0,unknown=0,pending=0))
        self.assertEqual([row['status'] for row in tree['rows'] if row['state']=='native'],['recent'])
        self.send(event='Interrupt',agent_id='reader001',turn='new')
        self.assertEqual(self.tree()['counts']['ended'],1)

    def test_no_prompt_dispatch_and_read_model_change(self):
        self.send(prompt='secret'+'=sample-test-placeholder',model='gpt-5.4')
        self.spawn()
        tree=self.tree()
        self.assertEqual(tree['counts']['pending'],1)
        self.assertEqual(tree['rows'][0]['steps'],[])
        self.assertNotIn('placeholder',str(tree))
        def read(model):
            self.send(agent_id='reader001',event='PostToolUse',tool_name='Read',model=model)
        read('')
        head=r.head()
        read('gpt-5.4')
        child=self.tree()['rows'][1]
        self.assertEqual(child['model_relation'],'same')
        self.assertEqual(child['state'],'native')
        read('gpt-5.3-codex')
        self.assertEqual(head,r.head())
        self.assertEqual(self.tree()['rows'][1]['model_relation'],'unknown')
        self.assertNotIn('placeholder',r.git('log','--format=%B','main'))

    def test_exact_model_match_and_first_time_only(self):
        self.send(model='gpt-5.4')
        for name,model in (('one','gpt-5.4'),('two','deepseek-v4-pro')):
            self.spawn(name)
            self.send(agent_id=name,turn='child',model=model)
        tree=self.tree()
        agent=r.extension('agent_tree')
        rows=tree['rows']
        for term,relation in [('同模型','same'),('不同模型','different'),('跨模型','different'),('same-model','same')]:
            result=agent.select(rows,term)
            self.assertEqual([row['model_relation'] for row in result if row['matched']],[relation])
        # Historical captures sometimes used "subagent" as action on candidate turns.
        self.assertEqual(rows[1]['steps'][0]['action'],'启动')
        self.assertFalse(agent.select(rows,'#1 子代理'))

    def test_versions_are_aligned_even_on_return(self):
        self.send()
        for body in ('first version','second version','first version'):
            self.case.f.write_text(body)
            self.send(event='PostToolUse',tool_name='edit')
        view=r.extension('version_view')
        archive=view.archive(r,view.tr('zh'))['rows']
        graph=r.extension('agent_tree')
        tree=self.tree()['rows']
        expected={s['id']:(v['label'],v['state']) for v in archive for s in v['steps']}
        self.assertEqual(len(tree),1)
        self.assertEqual({s['id']:(s['version'],s['version_state']) for s in tree[0]['steps']},expected)
        self.assertEqual(len(graph.select(tree,'已回退 编辑 #3')),1)
        self.assertEqual(graph.select(tree,'已回退 #2'),[])

    def test_minute_ranges_filter_same_step_even_across_midnight(self):
        g=r.extension('agent_tree')
        row=dict(time='2026-02-02 00:05',title='Codex',tags='主会话',steps=[
            dict(id='a',n=1,action='编辑',time='2026-02-01 23:47'),dict(id='b',n=4,action='验证',time='2026-02-02 00:05')])
        index=[g.agent_index(row)]
        self.assertEqual(g.agent_matches(index,'23:42–00:07 编辑'),{0:'a'})
        self.assertEqual(g.agent_matches(index,'00:05-0:05 验证'),{0:'b'})
        for q in ('2026-02-02 编辑','00:04-00:08 编辑','23:47 验证','23:00-00:04 #4','24:00-25:00'):
            self.assertEqual(g.agent_matches(index,q),{},q)

    def test_conflicting_and_oversized_receipts_are_isolated(self):
        main=self.send()
        marker=r.HOME/'calls.json'
        receipt={'spawn:agent-'+'a'*24:dict(parent=main,time=self.clock,blocked=True)}
        r.write(marker,receipt)
        self.assertFalse(self.tree()['counts']['pending'])
        marker.write_bytes(b' '*(1024**2+1))
        self.assertFalse(self.tree()['counts']['pending'])
        marker.unlink()
        with patch.object(r.host,'regular_file',side_effect=ValueError):
            self.assertEqual(r.extension('agent_tree').pending(r),{})
    def test_participants_group_by_round_not_model_and_leave_evidence_local(self):
        parent=self.send(model='gpt-5.4')
        self.spawn('one')
        self.spawn('two')
        a=self.send(agent_id='one',model='gpt-5.4-mini')
        b=self.send(agent_id='two',model='gpt-5.4-mini')
        self.case.f.write_text('result')
        self.send(event='PostToolUse',agent_id='one',tool_name='Edit',model='gpt-5.4-mini')
        self.send(event='PostToolUse',agent_id='two',tool_name='Bash',tool_input={'command':'pytest'},tool_response=dict(exit_code=1))
        self.send(event='PostToolUse',agent_id='one',tool_name='Bash',tool_input={'command':'pytest'},tool_response=dict(exit_code=0))
        view=r.extension('version_view')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git:
            data=view.archive(r,view.tr('zh'))
            self.assertEqual(git.call_count,1)
        changes=data['rows'][0]['participants']
        self.assertEqual([person['id'] for person in changes],[a,b])
        actual={item['id']:item['label'] for item in self.tree()['rows']}
        self.assertEqual([person['label'] for person in changes],[actual[a],actual[b]])
        self.assertEqual(len({person['label'] for person in changes}),2)
        self.assertEqual(data['rows'][0]['summary'].count('gpt-5.4-mini'),1)
        self.assertNotIn('gpt-',data['rows'][0]['rollup'])
        self.assertNotIn('gpt-',data['rows'][0]['detail'])
        self.assertTrue(all(person['role']=='child' for person in changes))
        self.assertIn('编辑 #4',changes[0]['work'])
        self.assertIn(self.case.f.name,changes[0]['work'])
        self.assertNotIn(self.case.f.name,changes[1]['work'])
        self.assertIn('pytest',changes[0]['work'])
        self.assertIn('pytest',changes[1]['work'])
        self.assertIn('验证通过 #6',changes[0]['work'])
        self.assertIn('验证失败 #5',changes[1]['work'])
        self.assertNotIn('#5',changes[0]['work'])
        self.assertIn('触发',changes[0]['evidence'])
        self.assertEqual(data['rows'][1]['participants'][0]['role'],'main')
        self.assertEqual(data['rows'][1]['participants'][0]['id'],parent)
        self.assertFalse(data['rows'][-1]['participants'])
        self.assertNotIn('owner0001',str(changes))
        self.assertNotIn('sample task',str(data))
        self.assertNotIn('participants',str(report.history(r)))
    def test_participants_patch_and_self_report_stay_distinct(self):
        view=r.extension('version_view')
        self.case.f.write_text('unattributed edit')
        sha=r.snapshot('filesystem','local','change')
        a=r.extension('associations')
        a.record(r,[(sha,'codex','a'*12,'patch','pair-lab/maker.gd','subagent','')])
        fake=[dict(client='deepseek',role='main',model='deepseek-v4-pro')]
        with patch.object(r.extension('milestones'),'index',return_value={sha:fake}):
            data=view.archive(r,view.tr('en'))['rows'][0]
        cards=data['participants']
        self.assertEqual([c['role'] for c in cards],['candidate','reported'])
        self.assertTrue(all(not c['id'] for c in cards))
        self.assertEqual(cards[0]['role_text'],'Subagent')
        self.assertIn('Model not reported',cards[0]['title'])
        self.assertFalse(any(c['label'] for c in cards))
        self.assertIn('Patch match 1/1',cards[0]['evidence'])
        self.assertIn(self.case.f.name,cards[0]['work'])
        self.assertNotIn(self.case.f.name,cards[1]['work'])
        self.assertNotIn('a'*12,str(cards))
        self.assertIn('Self-reported',cards[1]['evidence'])

    def test_evidence_groups_show_file_coverage_not_agent_liveness(self):
        view=r.extension('version_view')
        tree=r.extension('agent_tree')
        a=r.extension('associations')
        target='pair-lab/maker.gd'
        self.case.f.write_text('first')
        one=r.snapshot('filesystem','local','change')
        self.case.f.write_text('second')
        (r.ROOT/'model.js').write_text('unlinked')
        two=r.snapshot('filesystem','local','change')
        a.record(r,[(sha,'codex','e'*12,'patch',target,'desktop/IDE','') for sha in (one,two)])
        r.write(r.HOME/a.BINDING,dict(alias='e'*12,role='desktop/IDE',user_thread=True))
        with patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
            data=tree.build(r,view.tr('zh'))
            rows=view.archive(r,view.tr('zh'))['rows']
        self.assertEqual(len(data['rows']),1)
        group=data['rows'][0]
        self.assertEqual((group['state'],group['status']),('related','partial'))
        self.assertIn('2/3',group['status_text'])
        self.assertIn('主会话',group['title'])
        self.assertNotIn('未报告型号',group['title'])
        self.assertFalse(tree.select(data['rows'],'状态未确认'))
        self.assertFalse(tree.select(data['rows'],'#1 部分匹配'))
        self.assertTrue(tree.select(data['rows'],'#2 部分匹配'))
        self.assertEqual(data['counts'],dict(children=0,recent=0,ended=0,unknown=0,pending=0))
        full=next(row for row in rows if row['id']==one)['participants'][0]
        self.assertEqual(full['role'],'candidate')
        self.assertEqual(full['role_text'],'主对话')
        self.assertEqual(full['coverage'],'patch')
        self.assertNotIn('作者未核实',full['evidence'])
        self.assertNotIn('未报告型号',full['title'])
        self.assertIn('1/1',full['evidence'])
        self.assertIn('1/2',rows[0]['participants'][0]['evidence'])
        self.assertEqual(rows[0]['participants'][0]['coverage'],'partial')
        a.record(r,[(two,'codex','e'*12,'patch','model.js','desktop/IDE','')])
        self.assertEqual(tree.build(r,view.tr('en'))['rows'][0]['status'],'patch')

    def test_path_only_and_missing_end_are_distinct(self):
        view=r.extension('version_view')
        tree=r.extension('agent_tree')
        self.send('deepseek','helper05',turn=2,session_origin='subagent',parent_session='other',model='deepseek-flash')
        self.case.f.write_text('saved')
        sha=r.snapshot('filesystem','local','change')
        r.extension('associations').record(r,[(sha,'codex','c'*12,'file','pair-lab/maker.gd','cli','')])
        with patch.object(tree.time,'time',return_value=self.clock+3600):
            data=tree.build(r,view.tr('zh'))
        self.assertEqual(data['counts']['unknown'],1)
        groups={row['status']:row for row in data['rows']}
        self.assertEqual(set(groups),{'unknown','path'})
        self.assertIn('缺结束回执',groups['unknown']['status_text'])
        self.assertIn('路径',groups['path']['status_text'])
        self.assertNotIn('补丁匹配',groups['path']['status_text'])
        self.assertFalse(groups['path']['parent'])
        self.assertEqual(tree.select(data['rows'],'缺结束回执')[0]['status'],'unknown')

    def test_card_matches_only_its_files_and_a_safe_check_label(self):
        view=r.extension('version_view')
        self.case.f.write_text('two updates')
        (r.ROOT/'model.js').write_text('other file')
        sha=r.snapshot('filesystem','local','change')
        r.extension('associations').record(r,[(sha,'codex','c'*12,'patch','pair-lab/maker.gd','subagent','')])
        row=view.archive(r,view.tr('en'))['rows'][0]
        self.assertEqual(len(row['files']),2)
        card=row['participants'][0]
        self.assertIn('maker.gd',card['work'])
        self.assertNotIn('model.js',card['work'])
        self.assertIn('1/2',card['evidence'])
        self.send('deepseek','tester',model='deepseek-flash')
        self.send('deepseek','tester','PostToolUse',tool_name='Bash',
                  tool_input=dict(command='pytest tests/fake_private_arg.py --flag should-not-be-copied'),
                  tool_response=dict(exit_code=0))
        person=view.archive(r,view.tr('en'))['rows'][0]['participants'][-1]
        self.assertIn('pytest',person['work'])
        self.assertNotIn('fake_private_arg',str(person))
        self.assertNotIn('should-not-be-copied',str(person))
        self.assertNotIn('maker.gd',str(person))

    def test_unknown_root_has_same_role_in_both_views_until_proven(self):
        main=self.send()
        view=r.extension('version_view')
        archive=lambda:view.archive(r,view.tr('zh'))['rows'][0]['participants'][0]
        self.assertEqual(archive()['role'],'unknown')
        root=self.tree()['rows'][0]
        self.assertEqual(root['state'],'root')
        self.assertIn('角色未确认',root['role_text'])
        for q in ('主对话','主会话'):
            self.assertFalse(r.extension('agent_tree').select(self.tree()['rows'],q))
        self.spawn('helper')
        self.send(agent_id='helper',model='gpt-5.4-mini')
        self.assertEqual(archive()['role'],'main')
        for q in ('主对话','主会话'):
            rows=r.extension('agent_tree').select(self.tree()['rows'],q)
            self.assertEqual([s['id'] for s in rows if s['matched']],[main])
