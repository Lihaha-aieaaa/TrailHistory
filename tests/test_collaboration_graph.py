"""Only synthetic metadata in an isolated project. No clients, network or session files."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,collaboration_graph as graph

def attempt(key,state,code,started,**extra):
    return dict(target='codex',key=key*16,state=state,exit_code=code,started=started,**extra)

class Projection(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base=Path(directory.name).resolve()
        config=patch.multiple(r,BASE=base,HOME=base)
        config.start()
        self.addCleanup(config.stop)
        self.events=[];self.links={};self.verified={}

    def add(self,k,agent='codex',*,parent='',edge='root',sid=None,public=True,**extra):
        key=k*10
        link=dict(round=key,agent=agent,session=sid or 'private-session-'+k,trace=key,edge=edge,
                  confidence='independent',mode='cli',closed=True)
        if parent:
            owner=self.links[parent*10]
            link.update(parent=owner['session'],parent_round=parent*10,parent_agent=owner['agent'],
                        trace=owner['trace'],confidence='confirmed',
                        mode={'call':'terminal-child','native':'subagent','declared':'declared-child'}[edge])
        self.links[key]=link|extra
        if public:self.verified[key]='Published'+k
        return self.event(k)

    def event(self,k,**fields):
        link=self.links[k*10]
        data={name:link.get(name) for name in ('round','edge','trace','mode','confidence','parent_round','parent_agent',
                                               'call_id','candidate_parent_round','candidate_parent_session')}
        data.update(source=link['agent'],session=r.fingerprint(link['session']),commit=f'{len(self.events)+1:040x}',
                    tree='b'*40,action='prompt',files=[],task=link.get('group',''))
        data.update(fields)
        self.events.append(data)
        return data

    def project(self):
        before=json.dumps([self.events,self.links,self.verified])
        with patch.object(r,'relationship',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError), \
             patch.object(r,'open_rollout',side_effect=AssertionError):
            data=graph.build(r,self.events,self.links,self.verified)
        self.assertEqual(json.dumps([self.events,self.links,self.verified]),before)
        self.assertEqual(data['format'],'trailhistory.collaboration/1')
        schema=graph.schema()
        self.assertEqual(set(data),set(schema['required']))
        for name in ('nodes','edges','candidates','tasks','checks'):
            row=schema['properties'][name]['items']
            self.assertFalse(row['additionalProperties'])
            for item in data[name]:self.assertEqual(set(item),set(row['required']))
        return data

    def test_nested_parallel_and_retry_without_synthetic_children(self):
        self.add('1','deepseek',mode='harness',local_launcher='headless',reported_model='deepseek-v4-pro',
                 attempts=[attempt('a','denied',None,100,finished=101),attempt('b','ok',0,110,retry='a'*16),
                           attempt('c','ok',0,115),attempt('d','pending',None,116)],attempts_truncated=True)
        self.add('2','deepseek',mode='harness',reported_model='deepseek-v4-pro')
        self.add('3',parent='1',edge='call',call_id='b'*16,client_mode='cli')
        self.add('4',parent='3',edge='native',interrupted=True)
        self.add('5','claude',parent='1',edge='declared')
        self.add('6',parent='3',edge='native')
        self.add('7',confidence='inferred',candidate_parent_round='2'*10)
        self.event('2',files=['M\tprivate.py'])
        self.event('1',action='test',result='pytest exit=0')
        data=self.project()
        self.assertEqual([(e['parent'],e['child'],e['kind']) for e in data['edges']],
                         [('N1','N3','call'),('N3','N4','native'),('N1','N5','declared'),('N3','N6','native')])
        self.assertEqual(data['candidates'],[dict(parent='N2',child='N7',kind='hint')])
        self.assertEqual([t['nodes'] for t in data['tasks']],[['N1','N3','N4','N5','N6'],['N2'],['N7']])
        self.assertTrue(all(t['outcome']=='unsure' for t in data['tasks']))
        main,_,child,grand,declared,*_=data['nodes']
        self.assertEqual((main['model_source'],main['model'],main['environment']),('client','deepseek-v4-pro','cli'))
        self.assertEqual((child['role'],grand['state'],declared['role']),('child','interrupted','declared'))
        self.assertTrue(main['attempts_truncated'])
        failed,retry,exited,pending=main['attempts']
        self.assertEqual((failed['state'],retry['retry_of'],retry['child']),('denied',failed['id'],'N3'))
        self.assertIsNone(exited['child'])
        self.assertEqual(pending['state'],'unknown')

    def test_multiple_rounds_per_public_session_and_cross_round_retry(self):
        self.add('1','deepseek',attempts=[attempt('a','failed',2,11,finished=15)])
        self.add('2','deepseek',sid='private-session-1',trace='1'*10,attempts=[
            attempt('b','ok',0,20,retry='a'*16),attempt('c','ok',0,700,retry='a'*16)])
        self.verified['2'*10]='Published1'
        self.add('3','deepseek',attempts=[attempt('d','ok',0,21,retry='a'*16)])
        data=self.project()
        self.assertEqual([n['trace_id'] for n in data['nodes']],['Published1','Published1','Published3'])
        self.assertEqual([a['retry_of'] for n in data['nodes'] for a in n['attempts']],[None,'N1.1',None,None])
        self.assertEqual(data['tasks'][0]['nodes'],['N1','N2'])
        self.links['1'*10]['attempts'][0]['conflict']=True
        self.assertFalse(any(a['retry_of'] for n in self.project()['nodes'] for a in n['attempts']))

    def test_private_parent_missing_trace_and_conflicts_never_bridge_tasks(self):
        self.add('1','deepseek',public=False)
        self.add('2',parent='1',edge='call',call_id='a'*16)
        self.add('3',parent='1',edge='call',call_id='b'*16)
        self.add('4',confidence='inferred',candidate_parent_round='1'*10)
        self.add('5',share_blocked=True)
        self.add('6',retrospective=True)
        self.add('7')
        self.event('7',session='e'*10)
        self.add('8',parent='7',edge='native')
        self.add('9')
        self.verified['9'*10]='private/path'
        data=self.project()
        self.assertEqual([n['trace_id'] for n in data['nodes']],['Published2','Published3','Published4'])
        self.assertEqual(len(data['tasks']),3)
        self.assertEqual((data['edges'],data['candidates']),([],[]))

    def test_ambiguous_call_parent_or_trace_and_cycle(self):
        self.add('1','deepseek')
        self.add('2',parent='1',edge='call',call_id='a'*16)
        self.add('3',parent='1',edge='call',call_id='a'*16)
        self.add('4',parent='1',edge='call',call_id='c'*16)
        self.links['4'*10]['parent']='stale'
        self.add('5')
        self.add('6')
        self.verified['6'*10]='Published5'
        self.add('7')
        self.add('8',parent='7',edge='native')
        self.links['7'*10].update(edge='native',parent_round='8'*10,parent='private-session-8',
                                parent_agent='codex',confidence='confirmed')
        self.events[-2].update(edge='native',parent_round='8'*10,parent_agent='codex',confidence='confirmed')
        self.assertEqual([n['trace_id'] for n in self.project()['nodes']],['Published1'])

    def test_session_hint_cannot_establish_a_turn_and_conflicting_attempts_are_omitted(self):
        self.add('1','deepseek',attempts=[attempt('b','ok',0,100),attempt('b','failed',3,100),
                                         attempt('a','ok',1,101),attempt('c','error',None,102)])
        self.add('2',confidence='inferred',candidate_parent_round='1'*10,candidate_parent_session='f'*10)
        self.add('3',confidence='inferred',candidate_parent_session=r.fingerprint('private-session-1'))
        data=self.project()
        self.assertFalse(data['edges'] or data['candidates'])
        self.assertEqual([a['state'] for a in data['nodes'][0]['attempts']],['unknown','error'])

    def test_no_verified_nodes_no_projection(self):
        self.add('1',public=False)
        self.event('1',action='test',result='pytest exit=0')
        data=self.project()
        self.assertFalse(any(data[k] for k in ('tasks','edges','nodes','checks','candidates')))

    def test_public_models_only_and_no_free_text_or_identifiers(self):
        user=self.add('1',group='privateLabel',role='privateRole')
        alias=self.add('2',local_launcher='privateLauncher')
        self.add('3',reported_model='privateDeployment')
        self.add('4',reported_model='gpt-5',model_filtered=True)
        self.add('5',reported_model='gpt-5-mini',title='privateTitle')
        self.event('5',action='test',result='pytest tests/private.py exit=1',files=['M\tprivate.py'])
        r.write(r.HOME/'model-notes.json',{user['commit']:'gpt-5-pro',alias['commit']:'privateAlias'})
        data=self.project()
        self.assertEqual([(n['model'],n['model_source']) for n in data['nodes']],
                         [('gpt-5-pro','user'),(None,'unknown'),(None,'unknown'),(None,'unknown'),('gpt-5-mini','client')])
        raw=json.dumps(data)
        for text in ['private','author','pytest',*self.links,*(e['session'] for e in self.events),
                     *(e['commit'] for e in self.events),'b'*40]:
            self.assertNotIn(text,raw)

    def test_checks_keep_exit_and_version_evidence_distinct(self):
        self.add('1')
        self.event('1',action='test',result='pytest exit=3')
        self.event('1',action='test',result='node --check exit=0')
        self.event('1',tree='c'*40,files=['M\tprivate.py'],action='test',result='build exit=0')
        self.event('1',tree='d'*40,action='test',result='pytest exit=0',capture='partial')
        self.event('1',tree='d'*40,action='test',result='pytest exit=1',verification='tool_error')
        self.event('1',tree='d'*40,action='test',result='unittest pytest exit=0 scope=compound')
        data=self.project()
        self.assertEqual([(c['version'],c['category'],c['result'],c['exit_code'],c['changed_after']) for c in data['checks']],
                         [('V1','test','failed',3,True),('V1','syntax','passed',0,True),
                          ('V2','build','unknown',0,False),('V3','test','unknown',0,False),
                          ('V3','test','tool_error',1,False),('V3','mixed','unknown',0,False)])
        self.assertTrue(all(c['task']=='T1' for c in data['checks']))
        self.assertEqual(data['tasks'][0]['basis'],'unverified')

    def test_user_verdict_requires_exact_public_membership(self):
        index=r.extension('task_index')
        for k in '12345':self.add(k)
        edits=[dict(id=str(n)*16,name='privateLabel',outcome=outcome,commits=[self.events[n-1]['commit']])
               for n,outcome in enumerate(('success','partial','failed','abandoned','paused'),1)]
        def save():r.write(r.HOME/index.FILE,dict(project=index._project(r),format=1,edits=edits))
        save()
        data=self.project()
        self.assertEqual([t['outcome'] for t in data['tasks']],['worked','partly','failed','unsure','unsure'])
        self.assertEqual(data['tasks'][0]['basis'],'user')
        self.assertNotIn('privateLabel',json.dumps(data))
        edits[0]['commits'].append(self.add('6',public=False)['commit'])
        save()
        self.assertEqual(self.project()['tasks'][0]['outcome'],'unsure')
