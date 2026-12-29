"""Only local evidence from the same client event or the same validated turn."""
import unittest
from unittest.mock import patch
import adapters,recorder as r,report,test_recorder

class Evidence(unittest.TestCase):
    def setUp(self):
        self.p=test_recorder.Pilot()
        self.p.setUp()
        self.addCleanup(self.p.doCleanups)
        self.tree=r.extension('agent_tree')
        self.view=r.extension('version_view')
        self.t=self.view.tr('zh')

    def send(self,tool='',turn='one',**fields):
        data=dict(cwd=str(r.ROOT),session_id='trial',turn_id=turn,
                  hook_event_name='PostToolUse' if tool else 'UserPromptSubmit',tool_name=tool)
        if not tool:data['prompt']='Try a small change'
        row=adapters.hook('codex',dict(data,**fields),{})
        r.record('codex',row)
        self.assertFalse((r.HOME/'hook.issue').exists())
        return r.turn_key('codex',row['session_id'],turn)

    def test_model_labels_are_optional_scoped_overridable_and_not_receipts(self):
        import cleanup
        notes=r.extension('model_notes')
        self.send()
        self.p.f.write_text('adjust')
        self.send('Edit')
        sha=r.head()
        start=cleanup.preview(r)
        request=dict(id=sha,previous='',value='gpt-6.3-astra')
        def show():
            return {s['id']:s for row in self.view.archive(r,self.t)['rows'] for s in row['steps']}
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            self.assertEqual(show()[sha]['model_note']['value'],'')
            self.assertEqual(notes.save(r,request),dict(status='saved'))
            self.assertEqual(notes.save(r,request),dict(status='stale'))
            self.assertEqual(notes.save(r,dict(request,value='customer/project')),dict(status='invalid'))
            self.assertNotEqual(start['store_id'],cleanup.preview(r)['store_id'])
            self.assertIn('本机补填',show()[sha]['info'])
            self.assertEqual(r.head(),sha)
            self.assertNotIn('gpt-6.3',str(report.history(r)))
            self.assertNotIn('gpt-6.3',r.git('log','--format=%B'))
            self.assertNotIn('gpt-6.3',str(r.relationship(r.turn_key('codex','trial','one'))))
        self.send(turn='two')
        nxt=r.head()
        self.assertEqual(show()[nxt]['model_note']['value'],'')
        self.assertIn('gpt-6.3-astra',show()[nxt]['model_note']['choices'])
        self.send('Read',turn='one',model='gpt-5.4')
        self.assertIn('gpt-5.4',show()[sha]['source'])
        self.assertTrue(show()[sha]['model_note']['reported'])
        self.assertEqual(notes.save(r,dict(request,previous='gpt-6.3-astra',value='gpt-5')),dict(status='stale'))
        self.assertEqual(notes.save(r,dict(request,previous='gpt-6.3-astra',value='')),dict(status='saved'))
        self.assertNotIn('model_note',show()[sha])
        self.assertFalse((r.HOME/notes.FILE).exists())

    def test_unknown_is_optional_and_does_not_erase_child_or_late_reports(self):
        notes=r.extension('model_notes')
        root=self.send(model='gpt-5.4')
        self.send('spawn_agent',tool_response={'agent_id':'helper'})
        child=self.send(turn='work',agent_id='helper')
        sha=r.head()
        request=dict(id=sha,previous='',value='unknown')
        self.assertEqual(notes.save(r,request)['status'],'saved')
        def row():return next(n for n in self.tree.build(r,self.t)['rows'] if n['id']==child)
        saved=row()
        self.assertEqual(saved['parent'],root)
        self.assertEqual(saved['model_relation'],'unknown')
        self.assertIn('Codex',saved['title'])
        self.assertIn('型号未知',saved['steps'][0]['info'])
        self.assertNotIn('gpt-5.4',saved['title'])
        self.send('Read',turn='work',agent_id='helper',model='gpt-6')
        self.assertIn('gpt-6',row()['title'])
        self.assertNotIn('型号未知',row()['steps'][0]['info'])
        self.assertEqual(notes.save(r,dict(request,value='',previous='unknown'))['status'],'saved')

    def test_free_entry_is_private_explicit_bounded_and_never_a_receipt(self):
        notes=r.extension('model_notes')
        key=self.send()
        request=dict(id=r.head(),previous='',value='Orion 12.4 Max')
        self.assertEqual(notes.save(r,request)['status'],'invalid')
        for bad in ('auto','default','partial','filtered','multiple','--','1234','a/b','test@name','x\ny','key='+'hidden','a'*49,'密钥-3'):
            self.assertEqual(notes.save(r,dict(request,custom=True,value=bad))['status'],'invalid',bad)
        self.assertEqual(notes.save(r,dict(request,custom=True))['status'],'saved')
        request.update(previous=request['value'],value='星河-3',custom=True,turn=True)
        self.assertEqual(notes.save(r,request)['status'],'saved')
        self.p.f.write_text('updated')
        self.send('Edit')
        shown=[s['model_note'] for row in self.view.archive(r,self.t)['rows'] for s in row['steps'] if s.get('model_note')]
        self.assertEqual(shown[0]['inherited'],'星河-3')
        self.assertEqual(self.view.archive(r,self.t)['rows'][0]['steps'][-1]['execution']['model'],'unknown')
        self.assertTrue(shown[-1]['custom'])
        self.assertFalse(shown[0]['choices'])
        self.assertNotIn('星河',str(r.relationship(key))+str(report.history(r))+r.git('log','--format=%B'))
        self.assertFalse(adapters.selection('星河-3'))

    def test_common_harness_model_choices_never_cross_adapters_or_roles(self):
        notes=r.extension('model_notes')
        for client in ('codex','claude','gemini','deepseek','kimi','opencode','antigravity','zcode'):
            event=dict(source=client,action='edit',mode='cli',edge='root',confidence='independent',session='s',round='1234567890',commit='a'*40)
            rows=[dict(event,step_model='gpt-10.2-preview'),dict(event),dict(event,mode='subagent',edge='native'),
                  dict(event,source='claude' if client=='codex' else 'codex'),dict(event,reported_model='multiple')]
            self.assertTrue(notes.decorate(r,rows))
            self.assertNotIn('model_note',rows[0])
            self.assertEqual(rows[1]['model_note']['choices'],['gpt-10.2-preview'])
            self.assertEqual(rows[4]['model_note']['value'],'')
            for i in (2,3):self.assertFalse(rows[i]['model_note']['choices'])
        for new in ('gpt-10.2-preview','deepseek-v10.12-pro','gemini-10.2-flash','claude-opus-10-2','kimi-k10.1','glm-10.2'):
            self.assertEqual(adapters.selection(new),new)
        for invalid in ('gpt-10-team','claude-private','default','auto','tenant/gpt-10','gpt-1234567890'):
            self.assertFalse(adapters.selection(invalid))
        bridge=(r.BASE/'bridge.mjs').read_text()
        self.assertIn('const publicModel=/^'+adapters.MODEL.pattern+'$/;',bridge)

    def test_no_model_hints_leak_to_unrelated_or_removed_steps(self):
        labels=r.extension('model_notes')
        self.send()
        key=r.head()
        request=dict(id=key,value='gpt-5',previous='')
        self.assertEqual(labels.save(r,request)['status'],'saved')
        self.send(turn='two',session_id='different')
        other=self.view.archive(r,self.t)['rows'][0]['steps'][-1]
        self.assertEqual(other['model_note']['choices'],[])
        self.assertNotIn('model_note',self.view.archive(r,self.t)['rows'][-1])
        self.assertRaises(ValueError,labels.save,r,dict(request,id=self.p.base))
        self.assertRaises(ValueError,labels.save,r,dict(request,id='--help'))
        with patch.object(r,'HOME',r.ROOT):
            self.assertRaises(RuntimeError,labels.save,r,request)
        target=r.HOME/labels.FILE
        target.write_text('{"malformed":"private-alias"}')
        archived=self.view.archive(r,self.t)
        self.assertNotIn('private-alias',str(archived))
        self.assertNotIn('model_note',str(archived))
        self.assertRaises(ValueError,labels.save,r,request)
        self.assertEqual(target.read_text(),'{"malformed":"private-alias"}')

    def test_bounded_step_evidence_never_overwrites_a_conflict_or_guesses_at_overflow(self):
        link={}
        for n in range(257):
            adapters.remember_step(link,f'{n:040x}','gpt-5.4')
        self.assertEqual(len(link['model_steps']),256)
        self.assertFalse(adapters.step_model(link,f'{256:040x}'))
        key=f'{1:040x}'
        adapters.remember_step(link,key,'kimi-k2.6')
        self.assertFalse(adapters.remember_step(link,key,'gpt-5.4'))
        self.assertEqual(adapters.step_model(link,key),'multiple')
        self.assertEqual(adapters.step_model(link,f'{2:040x}'),'gpt-5.4')

    def test_read_enriches_only_an_existing_same_turn_without_scanning(self):
        key=self.send()
        before=r.head()
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError):
            missing=self.send('Read','other',model='gpt-6.3-astra')
            self.assertFalse(r.relationship(missing))
            self.assertFalse(r.relationship(key).get('reported_model'))
            self.send('Read',model='gpt-6.3-astra')
            self.assertEqual(r.relationship(key).get('reported_model'),'gpt-6.3-astra')
            with patch.object(r,'write',side_effect=AssertionError):
                self.send('Read',model='gpt-6.3-astra')
        self.assertEqual(r.head(),before)
        self.assertIn('gpt-6.3-astra',self.tree.build(r,self.t)['rows'][0]['title'])

    def test_switched_turn_keeps_edit_and_check_separate_without_model_in_git(self):
        key=self.send(model='gpt-5.4')
        self.p.f.write_text('change')
        self.send('Edit',model='gpt-5.4')
        self.send('Bash',model='deepseek-v4-pro',tool_input={'command':'pytest'},tool_response={'exit_code':1})
        self.send('Bash',tool_input={'command':'pytest'},tool_response={'exit_code':0})
        self.assertEqual(r.relationship(key)['reported_model'],'multiple')
        with patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
            rows=self.view.archive(r,self.t)['rows']
            graph=self.tree.build(r,self.t)['rows']
        people=rows[0]['participants']
        self.assertEqual([p['id'] for p in people],[key]*3)
        self.assertIn('gpt-5.4',people[0]['title'])
        self.assertIn('deepseek-v4-pro',people[1]['title'])
        self.assertIn('失败',people[1]['work'])
        self.assertNotIn('通过',people[1]['work'])
        self.assertIn('多个模型',people[2]['title'])
        self.assertIn('多个模型',graph[0]['title'])
        for q in ('gpt-5.4 编辑','deepseek-v4-pro 验证失败','#3 deepseek-v4-pro'):
            self.assertTrue(self.tree.select(graph,q),q)
        for q in ('gpt-5.4 验证失败','deepseek-v4-pro 验证通过','#2 deepseek-v4-pro'):
            self.assertFalse(self.tree.select(graph,q),q)
        for model in ('gpt-5.4','deepseek-v4-pro'):
            self.assertNotIn(model,str(report.history(r)))
            self.assertNotIn(model,r.git('log','--format=%B','main'))

    def test_filtered_name_is_discarded_and_does_not_inherit_known_label(self):
        key=self.send(model='openai/gpt-5.4')
        self.p.f.write_text('change')
        self.send('Edit',model='internal-team/gpt-5.4')
        link=r.relationship(key)
        self.assertNotIn('internal-team',str(link))
        self.assertNotIn('internal-team',r.git('log','--format=%B','main'))
        data=self.view.archive(r,self.t)['rows']
        self.assertIn('gpt-5.4',data[1]['participants'][0]['title'])
        self.assertIn('型号已过滤',data[0]['participants'][0]['title'])
        self.assertNotIn('gpt-5.4',data[0]['steps'][0]['source'])
        self.assertNotIn('internal-team',str(data))

    def test_safe_structured_ids_only_at_client_boundary(self):
        for v in ('openai/gpt-6.3-astra',{'modelID':'gpt-6.3-astra','providerID':'private-team'},
                  {'id':'gpt-6.3-astra'},'GPT-6.3-Astra'):
            event=adapters.hook('codex',dict(model=v),{})
            self.assertEqual(event.get('_model'),'gpt-6.3-astra')
            self.assertNotIn('private-team',str(event))
        for v in ('foo/gpt-5','openai/team/gpt-5','openai/deepseek-flash','gpt-5\n',{'modelID':'gpt-5','id':'gpt-6'},
                  {'alias':'gpt-6'},{'id':'local-alias'},['gpt-5']):
            self.assertNotIn('_model',adapters.hook('codex',dict(model=v),{}))
        for kind,fields in (('gemini',dict(session_id='trial',hook_event_name='BeforeAgent',model='gemini-2.5-flash')),
                            ('antigravity',dict(conversationId='trial',hookEventName='PreInvocation',modelName='models/gemini-2.5-flash'))):
            self.assertEqual(adapters.hook(kind,fields,{})['_model'],'gemini-2.5-flash')
        for kind in ('claude','codex','deepseek'):
            event=adapters.hook(kind,dict(session_id='s',turn_id='t',hook_event_name='PostToolUse',
                _model='gpt-6',_model_filtered=True,tool_input=dict(model='gpt-6'),tool_response=dict(model='gpt-6')),{})
            self.assertNotIn('_model',event)
            self.assertNotIn('_model_filtered',event)

    def test_filtered_turn_and_missing_are_distinct_and_parent_never_fills_child(self):
        root=self.send(model='gpt-5.4')
        self.send('spawn_agent',tool_response={'agent_id':'child'})
        child=self.send(turn='worker',agent_id='child',model='internal')
        self.send('spawn_agent',tool_response={'agent_id':'orphan'})
        missing=self.send(turn='helper',agent_id='orphan')
        nodes={n['id']:n for n in self.tree.build(r,self.t)['rows']}
        self.assertIn('gpt-5.4',nodes[root]['title'])
        self.assertIn('型号已过滤',nodes[child]['title'])
        self.assertIn('未报告型号',nodes[missing]['title'])
        self.assertIn('model_note',nodes[missing]['steps'][0])
        self.assertFalse(nodes[missing]['steps'][0]['model_note']['choices'])
        for k in (child,missing):
            self.assertNotIn('gpt-5.4',nodes[k]['title'])
            self.assertEqual(nodes[k]['model_relation'],'unknown')
        self.assertNotIn('internal',str(r.relationship(child)))

    def test_explicit_turn_rule_never_relabels_another_child_or_overrules_a_late_receipt(self):
        notes=r.extension('model_notes')
        key=self.send()
        sha=r.head()
        request=dict(id=sha,previous='',value='gpt-5.4',turn=True)
        self.assertEqual(notes.save(r,request)['status'],'saved')
        self.p.f.write_text('single change')
        self.send('Edit')
        edit=r.head()
        self.send('spawn_agent',tool_response={'agent_id':'second'})
        self.send(turn='worker',agent_id='second')
        sub=r.head()
        self.send(turn='other')
        other=r.head()
        def show():
            return {s['id']:s['model_note'] for node in self.view.archive(r,self.t)['rows'] for s in node['steps'] if 'model_note' in s}
        placed=show()
        self.assertEqual(placed[edit]['inherited'],'gpt-5.4')
        self.assertIn('Codex',placed[sub]['hint'])
        self.assertNotIn('inherited',placed[sub])
        self.assertNotIn('inherited',placed[other])
        self.assertEqual(notes.save(r,dict(request,id=edit))['status'],'stale')
        self.send('Read',model='gpt-6')
        self.assertNotIn(edit,show())
        self.assertTrue(show()[sha]['reported'])
        self.send('Read',model='gpt-5')
        self.assertNotIn('inherited',show()[edit])
        self.assertNotIn('can_turn',show()[edit])
        self.assertEqual(notes.save(r,dict(request,previous=request['value'],value='',turn=False,was_turn=True))['status'],'saved')
        self.assertNotIn('gpt-5.4',str(r.relationship(key)))
        self.assertNotIn('gpt-5.4',str(report.history(r)))

    def test_only_explicit_turns_can_extend_and_no_default_or_inferred_matches(self):
        notes=r.extension('model_notes')
        for args in (dict(turn='no',model='default'),dict(turn='auto',model='auto'),dict(turn='')):
            self.send(**args)
            self.assertEqual(notes.save(r,dict(id=r.head(),previous='',value='claude-opus-5',turn=True))['status'],'stale')
        self.assertEqual(notes.read(r),{})

    def test_notifications_require_client_changes_and_group_a_burst(self):
        notes=r.extension('model_notes')
        for n in range(4):
            self.p.f.write_text(str(n))
            r.snapshot('filesystem','local','change')
        manual=r.head()
        def alerts():
            links={}
            events=report.history(r,local=True,links=links)
            with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError):
                return notes.reminders(r,events,links,1,events[-1]['timestamp'])
        self.assertEqual(alerts(),[])
        self.assertEqual(notes.save(r,dict(id=manual,previous='',value='gpt-5'))['status'],'saved')
        self.assertRaises(ValueError,notes.save,r,dict(id=manual,previous='gpt-5',value='gpt-5',turn=True))
        self.send()
        self.assertFalse(alerts())
        for n in range(4):
            self.p.f.write_text('editor '+str(n))
            self.send('Edit')
            if not n:target=r.head()
        self.assertEqual([s['id'] for s in alerts()],[target])
        self.send('Read',model='gpt-6')
        self.assertFalse(alerts())
        self.send(turn='another')
        self.p.f.write_text('next')
        self.send('Edit',turn='another')
        self.assertEqual([s['id'] for s in alerts()],[r.head()])
        self.assertNotIn('trial',str(alerts()))
        self.assertEqual(notes.save(r,dict(id=r.head(),previous='',value='deepseek-v4-pro'))['status'],'saved')
        self.assertFalse(alerts())

    def test_two_main_sessions_same_client_same_turn_number_cannot_cross(self):
        notes=r.extension('model_notes')
        targets={}
        with patch.object(r,'origin',return_value=('cli','')):
            for session in ('left','right'):
                self.send(turn='1',session_id=session)
                self.p.f.write_text(session)
                self.send('Edit',turn='1',session_id=session)
                targets[session]=r.head()
            links={}
            events=report.history(r,local=True,links=links)
            now=events[-1]['timestamp']
            notices=notes.reminders(r,events,links,1,now)
            self.assertEqual([o['role'] for o in notices],['main','main'])
            self.assertEqual([o['id'] for o in notices],list(targets.values()))
            self.assertNotEqual(notices[0]['key'],notices[1]['key'])
            self.assertEqual(notes.save(r,dict(id=targets['left'],previous='',turn=True,value='gpt-5'))['status'],'saved')
            self.assertEqual(notes.reminders(r,events,links,1,now),notices[1:])
            self.assertFalse(notes.reminders(r,events,links,now+1,now+2))
            for session in ('left','right'):
                self.p.f.write_text('edited '+session)
                self.send('Edit',turn='1',session_id=session)
                note=self.view.archive(r,self.t)['rows'][0]['steps'][-1]['model_note']
                self.assertEqual(note.get('inherited'),'gpt-5' if session=='left' else None)
                self.assertIn('主会话',note['hint'])
                self.assertRegex(note['hint'],r'\n会话 [a-f0-9]{6} · 轮次 [a-f0-9]{6}\n')
            self.send('Read',turn='1',session_id='right',model='claude-sonnet-4')
            latest=self.view.archive(r,self.t)['rows']
            self.assertIn('claude-sonnet-4',latest[0]['steps'][-1]['source'])
            self.assertEqual(latest[1]['steps'][-1]['model_note']['inherited'],'gpt-5')
            self.assertNotIn('gpt-5',str(report.history(r)))

    def test_session_preference_is_opt_in_forward_only_and_stops_on_a_signal(self):
        notes=r.extension('model_notes')
        def edit(turn,session='left',**kwargs):
            self.send(turn=turn,session_id=session,**kwargs)
            self.p.f.write_text(turn+session)
            self.send('Edit',turn=turn,session_id=session,**kwargs)
            return r.head()
        def show():
            return {s['id']:s for v in self.view.archive(r,self.t)['rows'] for s in v['steps']}
        def alerts():
            links={}
            events=report.history(r,local=True,links=links)
            with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError):
                return {x['id'] for x in notes.reminders(r,events,links,1,events[-1]['timestamp'])}
        with patch.object(r,'origin',return_value=('cli','')):
            old=edit('past')
            start=edit('one')
            data=dict(id=start,previous='',value='gpt-5',session=True)
            self.assertTrue(show()[start]['model_note']['can_session'])
            self.assertEqual(notes.save(r,data)['status'],'saved')
            other=edit('one','right')
            same=edit('matching',model='gpt-5')
            after=edit('two')
            rows=show()
            self.assertNotIn('model_note',rows[same])
            self.assertEqual(rows[after]['model_note']['inherited'],'gpt-5')
            self.assertIn('本会话沿用',rows[after]['info'])
            self.assertIn('#'+str(rows[start]['n']),rows[after]['info'])
            self.assertFalse(rows[other]['model_note']['choices'])
            for sha in (old,other):self.assertNotIn('inherited',rows[sha]['model_note'])
            self.assertEqual(alerts(),{old,other})
            edit('switch',model='auto')
            stopped=edit('three')
            self.assertIn(stopped,alerts())
            self.assertNotIn('inherited',show()[stopped]['model_note'])
            self.send('Read',turn='two',session_id='left',model='gpt-6')
            self.assertNotIn('model_note',show()[after])
            self.assertEqual(notes.save(r,dict(id=start,previous='gpt-5',value=''))['status'],'stale')
            self.assertEqual(notes.save(r,dict(id=start,previous='gpt-5',value='',was_session=True))['status'],'saved')
            self.assertEqual(notes.read(r),{})

    def test_harness_filtered_alias_stops_the_preference_without_importing_the_alias(self):
        notes=r.extension('model_notes')
        def run(turn,**extra):
            event=dict(session_id='harness',turn_id=turn,cwd=str(r.ROOT),hook_event_name='UserPromptSubmit',
                       harness_profile='headless',prompt='do a check',**extra)
            r.record('deepseek',adapters.hook('deepseek',event,{}))
            return r.head()
        first=run('1')
        self.assertEqual(notes.save(r,dict(id=first,previous='',value='deepseek-flash',session=True))['status'],'saved')
        run('2',model_filtered=True)
        last=run('3')
        rows={s['id']:s for row in self.view.archive(r,self.t)['rows'] for s in row['steps']}
        self.assertNotIn('inherited',rows[last]['model_note'])
        self.assertTrue(r.relationship(r.turn_key('deepseek','harness','2')).get('model_filtered'))

    def test_session_policy_rejects_ambiguous_and_routed_sources_and_isolated_children(self):
        notes=r.extension('model_notes')
        base=dict(edge='root',confidence='independent',session='main-A',explicit_turn=True,trace='task')
        def rows_for(links):
            links={str(i):dict(link,round=str(i)) for i,link in enumerate(links)}
            events=[dict(link,commit=f'{i:040x}',source=link['agent'],action='edit') for i,link in enumerate(links.values())]
            with patch.object(notes,'read',return_value={'0'*40:{'session':'Orion-7'}}):
                notes.decorate(r,events,links)
            return [e.get('model_note',{}) for e in events]
        for name,mode,launcher,ok in (
            ('codex','cli','',True),('codex','desktop/IDE','',True),('claude','cli','',True),
            ('deepseek','harness','headless',True),('deepseek','harness','desktop',True),
            ('kimi','kimi-cli','',True),('kimi','kimi-app','',True),('deepseek','harness','',False),
            ('opencode','app-cli','',False),('gemini','cli','',False),('zcode','app-cli','',False),
            ('antigravity','app-cli','',False),('codex','cli','antigravity',False),('codex','unknown','',False)):
            link=dict(base,agent=name,mode=mode,local_launcher=launcher)
            notes_list=rows_for([link,dict(link,session='child',edge='native',confidence='confirmed'),link])
            self.assertEqual(bool(notes_list[0].get('can_session')),ok,name)
            self.assertFalse(notes_list[1].get('inherited'))
            self.assertEqual(notes_list[2].get('inherited'),'Orion-7' if ok else None,name)
        root=dict(base,agent='codex',mode='cli')
        for change in (dict(trace='another'),dict(mode='desktop/IDE'),dict(edge='call',confidence='confirmed'),
                       dict(bridge_gap=True),dict(explicit_turn=False),dict(pending_call='call'),
                       dict(reported_model='multiple'),dict(model_steps={'1'*40:'gpt-5'}),
                       dict(reported_model='gpt-5'),dict(model_filtered=True),dict(reported_model='unvalidated-id'),
                       dict(share_blocked=True),dict(candidate_parent_round='1234567890')):
            self.assertFalse(rows_for([root,dict(root,**change),root])[-1].get('inherited'),change)

    def test_reminder_cache_is_opt_in_private_and_limited(self):
        import time
        notes=r.extension('model_notes')
        pref=r.BASE.parent/'trail-history-model-alerts'
        path=r.HOME/notes.REMINDERS
        self.assertFalse(pref.exists())
        self.addCleanup(lambda:pref.unlink(missing_ok=True))
        self.send()
        self.p.f.write_text('my edit')
        self.send('Edit')
        with patch.object(r.host,'MAC',True):
            links={}
            events=report.history(r,local=True,links=links)
            notes.publish_hints(r,events,links)
            self.assertFalse(path.exists())
            # Pending OS permission must not process events or write per-project markers.
            with patch.object(notes,'reminders',side_effect=AssertionError):
                for invalid in ('0','-1','','invalid','01','+1','1_1',str(int(time.time())+3600)):
                    pref.write_text(invalid)
                    notes.publish_hints(r,events,links)
                    self.assertFalse(path.exists())
            pref.write_text(str(int(time.time())-100))
            notes.publish_hints(r,events,links)
            self.assertEqual(r.read(path)['rows'][0]['id'],r.head())
            self.assertNotIn('trial',path.read_text())
            with patch.object(r,'write',side_effect=AssertionError):notes.publish_hints(r,events,links)
            notes.save(r,dict(id=r.head(),value='gpt-5',previous=''))
            notes.publish_hints(r,events,links)
            self.assertFalse(path.exists())
