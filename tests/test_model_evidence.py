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
        for k in (child,missing):
            self.assertNotIn('gpt-5.4',nodes[k]['title'])
            self.assertEqual(nodes[k]['model_relation'],'unknown')
        self.assertNotIn('internal',str(r.relationship(child)))
