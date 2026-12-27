import os,unittest
from unittest.mock import patch
import recorder as r,report,test_recorder

class Lineage(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.c=case

    def start(self,kind,sid,turn=1,env=None,text='test prompt',**more):
        data=dict(cwd=str(r.ROOT),session_id=sid,turn_id=turn,hook_event_name='UserPromptSubmit',prompt=text,**more)
        if env:data['_launcher']=env.get('CODEX_THREAD_ID') or env.get('DSH_SESSION_ID')
        with patch.dict(os.environ,env or {},clear=True):
            r.record(kind,data)
        return r.read(r.HOME/'links'/(r.event(kind,data)[1]+'.json'))

    def test_nested(self):
        a=self.start('codex','first')
        env={'CODEX_THREAD_ID':'first'}
        b=self.start('deepseek','second',env=env,text='nested-only')
        c=self.start('deepseek','third',env=env,text='nested-only',session_origin='subagent',parent_session='second')
        d=self.start('codex','fourth',env={'DSH_SESSION_ID':'third'},text='nested-only')
        self.assertEqual(len({a['trace'],b['trace'],d['trace']}),3)
        self.assertEqual(c['trace'],b['trace'])
        self.assertEqual([b['parent_round'],c['parent_round'],d['parent_round']],['',b['round'],''])
        self.assertEqual(c['edge'],'native')
        self.assertIn('nested-only',r.git('log','--format=%B','main'))
        out=report.build(r,b['trace'],r.HOME/'reports')
        self.assertEqual(len(r.read(out/'timeline.json')['steps']),2)
        self.assertIn('候选',(out/'index.html').read_text())
        self.assertNotIn('deepseek',r.tree(a['trace']))
        self.assertIn('未合并',r.tree(b['trace']))
        # Old v0.3 links must not silently merge trees after an upgrade.
        r.write(r.HOME/'links'/(b['round']+'.json'),dict(b,edge='shell',parent='first',parent_round=a['round'],trace=a['trace']))
        r.write(r.HOME/'links'/(c['round']+'.json'),dict(c,trace=a['trace']))
        self.assertEqual(r.relationship(c['round'])['trace'],b['round'])
        self.assertFalse(r.relationship(b['round'])['parent_round'])

    def test_generic(self):
        import time
        d=self.start('deepseek','d')
        for word in ['continue','yes','ok','继续']:
            r.extension('launches').note_launch(r,d['round'],'kimi -p '+word)
            z=self.start('kimi','new',turn=word,session_origin='kimi-cli',event_ms=time.time()*1000,text=word)
            self.assertFalse(z.get('candidate_parent_round'))
            self.assertFalse(z['parent_round'])
            self.assertIn(word,r.git('log','--format=%B','main'))

    def test_old_antigravity_root_edges_are_downgraded_on_read_only(self):
        root=self.start('antigravity','top',text='[任务:demo] root')
        key='a'*10
        path=r.HOME/'links'/(key+'.json')
        for edge in ('native','unresolved'):
            old=dict(agent='antigravity',session='leaf',round=key,mode='subagent',edge=edge,
                     parent='top',parent_agent='antigravity',parent_round=root['round'] if edge=='native' else '',
                     confidence='confirmed',trace=root['trace'],depth=1,group='demo')
            r.write(path,old)
            link=r.relationship(key)
            self.assertEqual((link['edge'],link['confidence'],link['trace'],link['depth']),('unresolved','unknown',key,0))
            self.assertFalse(link['parent'] or link['parent_agent'] or link['parent_round'] or link['group'])
            self.assertEqual(r.read(path),old)

    def test_stale_and_unrelated(self):
        a=self.start('codex','first')
        b=self.start('deepseek','other')
        self.assertNotEqual(a['trace'],b['trace'])
        r.record('codex',dict(cwd=str(r.ROOT),session_id='first',turn_id=1,hook_event_name='Stop'))
        c=self.start('deepseek','late',env={'CODEX_THREAD_ID':'first'},text='nested-only')
        self.assertFalse(c['parent_round'])
        self.assertIn('nested-only',r.git('log','--format=%B','main'))
        self.assertEqual(c['edge'],'root')
        d=self.start('kimi','another',text='[接力:0000000000] hand-private')
        self.assertNotIn('hand-private',r.git('log','--format=%B','main'))
        self.assertFalse(d['parent_round'])

    def test_parallel_and_resume(self):
        a=self.start('codex','first')
        b=self.start('codex','second')
        c=self.start('deepseek','child',env={'CODEX_THREAD_ID':'first'})
        self.assertFalse(c['parent_round'])
        self.assertNotEqual(c['trace'],b['trace'])
        again=self.start('codex','first',turn=2)
        self.assertEqual(a['trace'],again['trace'])
        self.assertFalse(again['parent_round'])
        late=self.start('deepseek','late',env={'CODEX_THREAD_ID':'first'})
        self.assertFalse(late['parent_round'])
        self.assertEqual(late['candidate_parent_session'],r.fingerprint('first'))
        self.assertEqual(late['confidence'],'inferred')

    def test_command_sources(self):
        import time,datetime,json
        folder=r.HOME/'rollouts'
        folder.mkdir()
        path=folder/'chat-launcher.jsonl'
        now=time.time()
        stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
        path.write_text('\n'.join(json.dumps(x) for x in [
            dict(type='session_meta',payload={'source':'exec'}),
            dict(type='turn_context',payload=dict(cwd=str(r.ROOT),turn_id='1')),
            dict(type='response_item',timestamp=stamp,payload=dict(type='custom_tool_call',name='exec',input='text(await tools.exec_command({cmd:'+chr(96)+'kimi -p "check slope"'+chr(96)+',yield_time_ms:500}))'))])+'\n')
        with patch.object(r,'SESSIONS',folder):
            a=self.start('codex','launcher',transcript_path=str(path))
            b=self.start('kimi','passive',session_origin='kimi-cli',event_ms=now*1000,text='check slope')
            self.assertEqual(b['candidate_parent_round'],a['round'])
            self.assertEqual(b['confidence'],'inferred')
        d=self.start('deepseek','d')
        r.extension('launches').note_launch(r,d['round'],'zcode -p "z-delegated"')
        z=self.start('zcode','z',session_origin='app-cli',event_ms=time.time()*1000,text='z-delegated')
        self.assertEqual(z['candidate_parent_round'],d['round'])
        self.assertIn('z-delegated',r.git('log','--format=%B','main'))
        r.extension('launches').note_launch(r,d['round'],'zcode -p "z-delegated"')
        other=self.start('zcode','other',session_origin='app-cli',event_ms=time.time()*1000,text='z-delegated')
        self.assertEqual(other['edge'],'root')
        self.assertFalse(other['parent_round'])
        self.assertIsNone(r.extension('launches').launch_key('echo kimi -p "check slope"'))

    def test_native_multiple_turns_and_missing_evidence(self):
        self.start('deepseek','parent')
        self.start('deepseek','parent',turn=2)
        b=self.start('deepseek','child',session_origin='subagent',parent_session='parent')
        self.assertEqual(b['parent'],'parent')
        self.assertFalse(b['parent_round'])
        with patch.object(r.extension('launches'),'launch_parent',side_effect=OSError('fault')):
            c=self.start('kimi','independent',session_origin='kimi-cli',text='a distinctive prompt')
            self.assertFalse(c['parent_round'])
            self.assertIn('a distinctive prompt',r.git('log','--format=%B','main'))

    def test_tool_error(self):
        e=r.event('deepseek',dict(tool_name='bash',tool_input={'command':'node --test'},
            tool_response={'tool_error':True,'exit_code':None}))
        self.assertIn('exit=? tool_error=1',e[-1])
