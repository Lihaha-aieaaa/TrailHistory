"""Only synthetic indexed metadata and the temporary test account."""
import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import health,health_panel,recorder as r
from test_activity import step

class Coverage(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name).resolve()
        home=base/'store'
        home.mkdir()
        cfg=dict(r.CFG,root=str(base),scope=['src'],excluded_files=['src/excluded.txt'],
                 reviewed_lines=['do-not-display'],limit_mib=32)
        context=patch.multiple(r,BASE=home,HOME=home,ROOT=base,SESSIONS=base/'logs',CFG=cfg,SCOPE={'src'})
        context.start()
        self.addCleanup(context.stop)
        r.write(home/'settings.json',cfg)
        self.groups=dict(tasks=[],unassigned=[])
        self.links={}
    def collect(self,events):
        with (patch.object(r,'open_rollout',side_effect=AssertionError),
              patch.object(r,'inventory',side_effect=AssertionError),
              patch.object(r.extension('vault_crypto'),'decrypt',side_effect=AssertionError),
              patch.object(r,'relationship',side_effect=AssertionError)):
            return health.collect(r,events,self.groups,links=self.links)
    def test_turn_denominators_and_no_private_payloads(self):
        sid='no-session-name'
        model='gpt-6'
        self.links={'1'*10:dict(session=sid,agent='codex',reported_model=model),
                    '2'*10:dict(session='other',agent='codex',reported_model=model)}
        events=[step(1,action='prompt',session=r.fingerprint(sid),reply_observed=True,original_indexed=True),
                step(1,action='shell',session=r.fingerprint(sid),files=['A\tname-to-hide.py']),
                step(2,action='subagent',mode='subagent',parent_round='1'*10,edge='native',confidence='confirmed'),
                step(3,action='stop',prompt_reason='credential'),
                step(4,'filesystem',round='local',files=['M\tprivate-file.py']),
                step(5,'external',action='prompt'),step(6,'background',round='local',action='suggestion'),
                step(7,unconfirmed=True),step(8,retrospective=True)]
        data=self.collect(events)
        b=data['buckets']
        self.assertEqual(b['rounds'],[1,3,4])
        self.assertEqual(data['sessions'],2)
        self.assertEqual(b['main'],[1,4])
        self.assertEqual(b['child'],[3])
        self.assertEqual(b['no_prompt'],[4])
        self.assertEqual(b['no_reply'],[4])
        self.assertEqual(b['withheld'],[4])
        self.assertEqual(b['no_reference'],[3,4])
        self.assertEqual(b['no_model'],[3,4])
        self.assertEqual(b['no_main_model'],[4])
        self.assertEqual(b['no_child_model'],[3])
        self.assertEqual(b['no_tool'],[3,4])
        self.assertEqual(b['direct'],[2])
        self.assertEqual(b['unknown'],[5])
        self.assertEqual(data['prompt_reasons'],dict(credential=1))
        for value in (sid,'name-to-hide','private-file','do-not-display',str(r.ROOT),model):
            self.assertNotIn(value,json.dumps(data))
    def test_conflicting_files_and_partial_patch(self):
        hint=dict(evidence='patch',session='a'*12,client='codex')
        def change(**values):
            return step(1,'filesystem',round='local',action='change',files=['M\ta.py','M\tb.py'],**values)
        events=[change(candidate_files={'a.py':hint,'b.py':None}),change(candidate_files={'a.py':hint}),
                change(candidate_files={'a.py':dict(hint,evidence='file')}),change(candidate_conflict=True),
                change(capture='partial')]
        b=self.collect(events)['buckets']
        self.assertEqual(b['watch'],[1,2,3,4,5])
        self.assertEqual(b['some_files'],b['patch'])
        self.assertEqual(b['patch'],[1,2])
        self.assertEqual(b['candidate'],[2,3])
        self.assertEqual(b['conflict'],[1,4])
        self.assertEqual(b['unknown'],[5])
        self.assertEqual(b['no_patch'],[3,4,5])
        self.assertNotIn('rounds',b)
        self.assertEqual(b['partial'],[5])
    def test_ambiguous_parents_are_not_credited(self):
        events=[step(1,action='prompt'),step(1,session='8'*10,files=['M\tfile.py']),
                step(2,mode='subagent',parent_round='1'*10,edge='native',confidence='confirmed'),
                step(3,session='9'*10)]
        self.groups=r.extension('task_index').collect(r,events,{},links=self.links)
        b=self.collect(events)['buckets']
        self.assertEqual(b['rounds'],[4])
        self.assertEqual(b['conflict'],[2])
        self.assertNotIn('direct',b)
    def test_check_results_are_version_specific(self):
        def check(tree,**values):return step(1,tree=tree,action='test',**values)
        b=self.collect([check(1,result='test exit=0'),check(2,result='test exit=2'),
                        check(3,result='test exit=0',files=['A\tmain.py']),check(4,result='test exit=0',capture='partial'),
                        check(5,result='test exit=?'),check(6,result='test exit=0',verification='tool_error')])['buckets']
        self.assertEqual(b['passed'],[1])
        self.assertEqual(b['failed'],[2])
        self.assertEqual(b['no_result'],[3,4,5,6])
    def test_status_storage_and_gap_actions(self):
        now=time.time()
        r.write(r.HOME/'heartbeat.json',dict(time=now,version=r.VERSION,monitored=41))
        r.write(r.HOME/'last.json',dict(time=now-50,partial=True))
        r.write(r.HOME/'codex.seen',dict(time=now-20))
        r.write(r.HOME/'capture.issue',dict(time=now,isolated=4,problem='untrusted-text'))
        r.write(r.HOME/'backup.issue',dict(time=now,problem='untrusted-text'))
        r.write(r.HOME/'task-index.json',dict(padding='x'*8192))
        r.write(r.HOME/'latest.html',dict(padding='x'*8192))
        (r.HOME/'projects').mkdir()
        r.write(r.HOME/'projects/other.json',dict(padding='x'*100000))
        events=[step(1,'filesystem',round='local',files=['M\tmain.py'])]
        self.groups.update(tasks=[{}],inferred=[1])
        result=self.collect(events)
        self.assertNotIn('untrusted-text',json.dumps(result))
        s=result['status']
        self.assertEqual((s['state'],s['activity'],s['last'],s['isolated']),('running',now-20,now-50,4))
        self.assertTrue(s['partial'])
        self.assertEqual(s['issues'],['capture','backup'])
        self.assertEqual(result['scope']['excluded'],['src/excluded.txt'])
        usage=result['storage']
        self.assertEqual(usage['bytes'],sum(r.extension('storage').usage(r.HOME).values()))
        self.assertGreater(usage['categories']['index'],0)
        self.assertGreater(usage['categories']['cache'],0)
        self.assertLess(usage['bytes'],100000)
        self.assertFalse((r.HOME/'usage.json').exists())
        for lang in ('zh','en','zh-Hant'):
            t=r.extension('version_view').tr(lang)
            rows=list(health_panel.rows(result,t))
            self.assertTrue(any(n=='0 / 1' and ids==[1] and dest=='association' for _,n,ids,_,dest in rows))
            self.assertEqual(len(list(health_panel.details(result,t))),2)
        with patch.object(r.extension('storage'),'usage',side_effect=AssertionError):
            self.assertEqual(health.collect(r,events,self.groups,storage=usage)['storage'],usage)
        with self.assertRaises(InterruptedError):health.collect(r,events,self.groups,cancel=lambda:True)
    def test_only_bound_original_metadata(self):
        r.SESSIONS.mkdir()
        path=r.SESSIONS/'rollout-abc.jsonl'
        path.write_text('synthetic')
        st=path.stat()
        record=dict(file=path.name,alias=r.extension('associations').token(r,'codex','abc'),
                    size=st.st_size,offset=0,identity=[st.st_dev,st.st_ino])
        r.write(r.HOME/'association.json',record)
        self.assertEqual(self.collect([])['binding'],'present')
        path.write_text('x')
        self.assertEqual(self.collect([])['binding'],'truncated')
        path.unlink()
        self.assertEqual(self.collect([])['binding'],'missing')
        (r.HOME/'paused').touch()
        self.assertEqual(self.collect([])['binding'],'unchecked')
        (r.HOME/'paused').unlink()
        r.write(r.HOME/'association.json',dict(record,file='../other.jsonl'))
        self.assertEqual(self.collect([])['binding'],'invalid')
        r.write(r.HOME/'settings.json',dict(r.CFG,codex=False))
        self.assertEqual(self.collect([])['binding'],'unchecked')
