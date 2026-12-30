"""Synthetic, selected originals only. A mocked transport must never receive a raw trace."""
import hashlib,json,os,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_safety
from test_trace_samples import sample,encoded,kimi_wire,agy_db,harness_db,opencode_db

class Sources(unittest.TestCase):
    def setUp(self):
        self.base=test_safety.Share()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.home=r.ROOT.parent/'mock-account'
        self.home.mkdir()
        self.api=r.extension('share')
        self.sid=self.base.link['session']
        self.sent=self.base.sent
        self.calls=[]
        self.agent=None
        self.overrides={}
        for p in (patch.object(Path,'home',return_value=self.home),patch.dict(r.CFG,claude=True,gemini=True,deepseek=True,antigravity=True),
                  patch.object(self.api,'cli',self.tool)):
            p.start()
            self.addCleanup(p.stop)
        r.write(r.BASE/'settings.json',r.CFG)
    def tool(self,cmd,*args,**opts):
        self.calls.append(cmd)
        if cmd=='list':self.fail('do not discover unrelated client files')
        if cmd=='prep':
            self.assertEqual(Path(args[0]),self.path)
            self.assertIn('--model',args)
            self.assertIn('--no-images',args)
            self.assertNotIn(b'omitme',opts['input_data'])
            self.payload=opts['input_data']
            with patch.object(self.base,'source',self.path):
                data=self.base.fake(cmd,*args)
            harnesses={'claude':'claude-code','gemini':'gemini-cli','deepseek':'deepseek-harness','opencode':'opencode'}
            data.update(harness=harnesses[self.agent],folder=str(r.ROOT))
            return data|self.overrides
        if cmd=='check':self.fail('must not invoke the native Codex check for a converted session')
        return self.base.fake(cmd,*args)
    def source(self,agent,sid=None,rows=None):
        self.agent=agent
        org=r.extension('originals')
        sid=sid or self.sid
        self.path={'claude':self.home/'.claude/projects/name'/(sid+'.jsonl'),
                   'gemini':self.home/'.gemini/tmp/name/chats'/('session-2026-01-02T00-13-'+sid[:8]+'.jsonl'),
                   'deepseek':self.home/'.dsh/sessions'/org.deepseek_project_key(str(r.ROOT))/sid/'session.v4.jsonl'}[agent]
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.path.write_bytes(encoded(sample(agent,sid,str(r.ROOT)) if rows is None else rows))
        data=dict(session_id=sid,cwd=str(r.ROOT),transcript_path=str(self.path))
        ref=org.reference(r,agent,data)
        key={'claude':'a','gemini':'b','deepseek':'c'}[agent]*10
        self.link=dict(agent=agent,session=sid,round=key,time=100,closed=True,mode='cli',edge='root',confidence='independent',**ref)
        self.save(self.link)
        return self.path
    def save(self,link):
        r.write(r.HOME/'links'/(link['round']+'.json'),link)
    def prep(self):
        path=self.api.locate(r,self.link)
        self.assertEqual(path,self.path)
        return self.api.prepare(r,r.HOME/'share',path,self.link['round'])
    def test_same_id_different_clients_and_related_steps(self):
        rows=[]
        for agent in ('claude','gemini','deepseek'):
            self.source(agent)
            rows.append(dict(source=agent,session=r.fingerprint(self.sid),round=self.link['round'],action='prompt',files=[],trace='a'*10))
        rows[1].update(parent_round='a'*10,edge='call',parent_agent='claude')
        rows[2].update(candidate_parent_round='a'*10,edge='root',confidence='inferred')
        with patch.object(r.host,'open_source',side_effect=AssertionError):
            items=self.api.closed_sessions(r)
            result=self.api.coverage(r,rows,items)
        self.assertEqual({l['agent'] for l in items},{'claude','gemini','codex','deepseek'})
        by_client={s['agent']:s for s in result}
        self.assertEqual(by_client['claude']['prompt_steps'],[1])
        self.assertEqual(by_client['gemini']['prompt_steps'],[2])
        self.assertEqual(by_client['deepseek']['prompt_steps'],[3])
        self.assertEqual(by_client['claude']['related'],[dict(agent='gemini',round='b'*10,relation='child')])
        self.assertEqual(by_client['gemini']['related'],[dict(agent='claude',round='a'*10,relation='parent')])
        self.assertEqual(by_client['deepseek']['related'],[])
        self.assertNotIn('omitme',json.dumps(result))
        self.assertNotIn(str(self.home),json.dumps(result))
        self.assertFalse(self.calls)
        explain=r.extension('privacy_search').evidence
        self.assertIn('gemini',str(explain(by_client['claude'])))
        self.assertNotIn('deepseek',str(explain(by_client['claude'])))
    def test_plan_distinguishes_candidates_from_index_only_without_discovery(self):
        self.source('claude')
        self.save(dict(self.link,round='d'*10,agent='zcode',original={}))
        self.save(dict(self.link,round='e'*10,agent='gemini',closed=False))
        self.save(dict(self.link,round='f'*10,agent='deepseek',original={}))
        with patch.object(r.extension('originals'),'verify',side_effect=AssertionError):
            info=self.api.plan(r,[])
        self.assertEqual(info['sessions'],[])
        self.assertIn(dict(agent='claude',round=self.link['round']),info['candidates'])
        self.assertEqual(info['skipped'],dict(zcode={'unbound':1},gemini={'open':1},deepseek={'unbound':1}))
        self.assertNotIn(self.sid,json.dumps(info))
        self.assertEqual(self.calls,['folders'])
    def test_cli_attributes_direct_child_to_the_correct_client(self):
        from contextlib import redirect_stdout
        from io import StringIO
        self.source('claude')
        self.source('gemini')
        self.save(dict(self.link,parent_agent='claude',parent=self.sid,parent_round='a'*10,edge='call'))
        out=StringIO()
        with redirect_stdout(out):r.list_traces()
        lines={line.split(' | ')[1]:line.split(' | ')[4] for line in out.getvalue().splitlines()[1:]}
        self.assertEqual(lines['claude'],'1')
        self.assertEqual(lines['gemini'],'0')
    def test_malformed_optional_reader_marker_does_not_hide_other_sessions(self):
        self.source('claude')
        (r.HOME/'sources.enabled').write_bytes(b'{')
        self.assertIn('claude',[i['agent'] for i in self.api.closed_sessions(r)])
    def test_grant_is_checked_before_full_read_and_again_after_prep(self):
        self.source('claude')
        adapter=r.extension('trace_sources')
        with patch.object(r.host,'read_stable',side_effect=AssertionError):
            with self.assertRaises(ValueError):adapter.read(r,self.link,self.path,lambda _:False)
        def revoke(phase,**info):
            if phase=='validating':r.write(r.BASE/'settings.json',r.CFG|dict(claude=False))
        original=self.api.digest
        def checked(path):
            self.assertNotEqual(path,self.path)
            return original(path)
        with patch.object(self.api,'digest',checked),self.assertRaises(ValueError):
            self.api.prepare(r,r.HOME/'share',self.path,self.link['round'],progress=revoke)
        self.assertFalse(list((r.HOME/'share').glob(self.link['round']+'-*/checks.json')))
    def test_each_source_reuses_checked_copy_and_needs_explicit_confirmation(self):
        for agent in ('claude','gemini','deepseek'):
            with self.subTest(agent=agent):
                self.source(agent)
                raw=self.path.read_bytes()
                folder=self.prep()
                state=self.api.receipt(r,folder)
                self.assertEqual(state['agent'],agent)
                self.assertNotIn(str(self.home),json.dumps(state))
                self.assertEqual(state['hashes'][0],hashlib.sha256(raw).hexdigest())
                self.assertEqual({p.name for p in folder.iterdir()},{'trace.cleaned.jsonl','trace.review.json','checks.json'})
                with patch.object(self.api,'digest',side_effect=AssertionError):
                    self.api.inspect_copy(r,self.link,folder)
                self.api.redact_local(r,self.link,folder,['exam'])
                prompt,send=self.api.prepare_draft(r,self.link,folder,self.base.meta)
                self.assertIn(r.extension('adapters').CLIENTS[agent].title,prompt)
                with self.assertRaises(ValueError):send('DRAFT wrong')
                self.assertEqual(self.path.read_bytes(),raw)
        self.assertEqual(self.sent,[])
    def test_real_dsh_fields_including_tool_results(self):
        self.source('deepseek')
        self.prep()
        rows=[json.loads(line) for line in self.payload.splitlines()]
        self.assertEqual(rows[0]['harness'],'deepseek-harness')
        messages=[v['message'] for v in rows[1:]]
        self.assertEqual([v['role'] for v in messages],['user','assistant','tool','assistant'])
        self.assertEqual(messages[1]['toolCalls'][0]['id'],messages[2]['toolCallId'])
        self.assertEqual(messages[2]['content'],'one test failed')
        self.assertNotIn(b'omitme',self.payload)
    def test_no_unverified_files_lists_or_automatic_new_clients(self):
        for agent in ('claude','gemini','deepseek'):
            self.source(agent)
            self.assertFalse(r.extension('redactions').eligible(self.link))
            with self.assertRaises(ValueError):
                self.api.prepare(r,r.HOME/'share',self.path,self.link['round'],local_only=True,progress=lambda *a,**k:None)
            self.save(dict(self.link,original={}))
            self.assertNotIn(agent,[x['agent'] for x in self.api.closed_sessions(r)])
            with self.assertRaises(ValueError):self.api.locate(r,dict(self.link,original={}))
        self.assertNotIn('prep',self.calls)
    def test_source_change_revocation_wrong_agent_and_scope_block_send(self):
        for agent in ('claude','gemini','deepseek'):
            self.source(agent)
            folder=self.prep()
            def issue():return self.api.prepare_draft(r,self.link,folder,self.base.meta)
            for change in ('source','access','scope','link'):
                raw=self.path.read_bytes()
                prompt,send=issue()
                if change=='source':self.path.write_bytes(raw+b'\n')
                if change=='access':r.write(r.BASE/'settings.json',r.CFG|{agent:False})
                if change=='scope':self.base.allowed=False
                if change=='link':self.save(dict(self.link,agent='codex'))
                with self.assertRaises(ValueError):send('DRAFT '+prompt.split()[-2])
                self.path.write_bytes(raw)
                self.base.allowed=True
                r.write(r.BASE/'settings.json',r.CFG)
                self.save(self.link)
            state=self.api.receipt(r,folder)
            r.write(folder/'checks.json',state|dict(agent='codex'))
            with self.assertRaises(ValueError):issue()
        self.assertFalse(self.sent)
    def test_opencode_rechecks_permissions_after_confirmation_opens(self):
        self.agent='opencode'
        r.CFG['opencode']=True
        r.write(r.BASE/'settings.json',r.CFG)
        org=r.extension('originals')
        sid='ses_fixture'
        self.path=org.roots(r)[self.agent]
        self.path.parent.mkdir(parents=True)
        opencode_db(self.path,sid,r.ROOT)
        data=dict(cwd=str(r.ROOT),session_id=sid,_default_db=True)
        self.link=dict(agent=self.agent,session=sid,round=r.turn_key(self.agent,sid,'msg_001'),
                       time=100,closed=True,mode='app-cli',edge='root',**org.reference(r,self.agent,data))
        self.save(self.link)
        folder=self.prep()
        def open_dialog():
            prompt,send=self.api.prepare_draft(r,self.link,folder,self.base.meta)
            return lambda:send('DRAFT '+prompt.split()[-2])
        send=open_dialog()
        r.write(r.BASE/'settings.json',dict(r.CFG,opencode=False))
        with self.assertRaises(ValueError):send()
        self.assertFalse(self.api.attempted(folder))
        r.write(r.BASE/'settings.json',r.CFG)
        # A rejected confirmation must stay spent even after permissions recover.
        with self.assertRaises(ValueError):send()
        send=open_dialog()
        self.base.allowed=False
        with self.assertRaises(ValueError):send()
        self.assertFalse(self.api.attempted(folder))
        self.base.allowed=True
        with self.assertRaises(ValueError):send()
        send=open_dialog()
        images=folder/'trace.images'
        images.mkdir()
        (images/'sample.png').write_bytes(b'synthetic image')
        with self.assertRaises(ValueError):send()
        self.assertFalse(self.api.attempted(folder))
        self.assertFalse(self.sent)
        (images/'sample.png').unlink()
        images.rmdir()
        with self.assertRaises(ValueError):send()
        send=open_dialog()
        send()
        self.assertTrue((folder/'draft.sent').is_file())
        with self.assertRaises(ValueError):open_dialog()
        self.assertEqual(len(self.sent),1)
        self.assertIn('--no-images',self.sent[0])
    def test_mixed_identity_closed_turn_truncation_and_branch_rejected(self):
        def change(rows,at,**items):
            rows[at].update(items)
            return rows
        for agent in ('claude','gemini','deepseek'):
            new=lambda:sample(agent,self.sid,str(r.ROOT))
            cases=[change(new(),-1,sessionId='other'),change(new(),-1,cwd=str(self.home))]
            if agent=='deepseek':
                cases+=[new()[:-1],change(new(),1,seq=10),change(new(),0,version=3),
                        change(new(),0,isSeeded=True),change(new(),0,id='x'),change(new(),0,cwd=str(self.home))]
            if agent=='gemini':cases+=[change(new(),0,projectHash='x')]
            for rows in cases:
                self.source(agent,rows=rows)
                with self.assertRaises(ValueError):self.prep()
        self.assertNotIn('prep',self.calls)
    def test_gemini_setup_message_is_not_a_user_and_patches_cannot_restore_it(self):
        prefix='<session_context>\nThis is the Gemini CLI. We are setting up the context for our chat.\n'
        rows=sample('gemini',self.sid,str(r.ROOT))
        rows[0]['kind']='main'
        rows.insert(1,dict(type='user',id='setup',content=[dict(text=prefix+'omitme\n</session_context>')]))
        rows.insert(2,{'$set':{'lastUpdated':'today'}})
        rows.append({'$patch':dict(updates=[dict(id='setup',content='omitme'),
                                        dict(id='2',thoughts=['omitme'],content='revised')])})
        self.source('gemini',rows=rows)
        self.prep()
        self.assertNotIn(b'omitme',self.payload)
        self.assertIn(b'revised',self.payload)
        self.assertEqual([json.loads(line).get('type') for line in self.payload.splitlines()].count('user'),1)
        rows[0]['kind']='subagent'
        self.source('gemini',rows=rows)
        with self.assertRaises(ValueError):self.prep()
    def test_excluded_before_reading_and_no_fallback(self):
        self.source('deepseek')
        self.base.allowed=False
        with patch.object(r.extension('originals'),'verify',side_effect=AssertionError):
            with self.assertRaises(ValueError):self.prep()
        self.base.allowed=True
        self.path.with_suffix('.jsonl.zstd').write_bytes(b'wrong')
        with self.assertRaises(ValueError):self.prep()
        self.assertNotIn('prep',self.calls)
    def test_harness_receipt_pins_only_the_selected_root_in_an_indexed_database(self):
        import sqlite3
        from contextlib import closing
        stale=self.source('deepseek')
        self.path=r.extension('originals').roots(r)['deepseek']
        self.path.parent.mkdir(parents=True)
        marker=self.path.with_name(hashlib.sha256(self.sid.encode()).hexdigest()+'.json')
        r.write(marker,dict(id=self.sid,database=str(self.path)))
        harness_db(self.path,self.sid,r.ROOT)
        names=set(self.path.parent.iterdir())
        with patch.object(r.host,'read_stable',side_effect=AssertionError):
            folder=self.prep()
        self.assertEqual(set(self.path.parent.iterdir()),names)
        self.assertIn(b'one test failed',self.payload)
        self.assertNotIn(b'omitme',self.payload)
        self.assertNotEqual(self.api.receipt(r,folder)['hashes'][0],self.api.digest(self.path))
        def change(sql):
            with closing(sqlite3.connect(self.path)) as db:
                db.execute(sql)
                db.commit()
        change('UPDATE events SET data="unrelated change" WHERE segment_id=2')
        prompt,send=self.api.prepare_draft(r,self.link,folder,self.base.meta)
        change('UPDATE events SET time=time+1 WHERE segment_id=1')
        with self.assertRaises(ValueError):send('DRAFT '+prompt.split()[-2])
        self.assertFalse(self.sent)
        journal=Path(str(self.path)+'-wal')
        journal.write_bytes(b'active')
        with self.assertRaises(ValueError):self.prep()
        journal.unlink()
        change('UPDATE sessions SET inherited_count=1 WHERE head_segment_id=1')
        with self.assertRaises(ValueError):self.prep()
        change('UPDATE sessions SET inherited_count=0')
        change('INSERT INTO cold_segments VALUES (1)')
        with self.assertRaises(ValueError):self.prep()
        change('DELETE FROM cold_segments')
        change('UPDATE events SET codec=255 WHERE segment_id=1 AND seq=0')
        with self.assertRaises(ValueError):self.prep()
        self.assertTrue(stale.is_file())
        self.assertEqual(self.calls.count('prep'),1)
    def test_antigravity_requires_one_project_root_and_one_quiet_database(self):
        adapters=r.extension('adapters')
        raw=dict(cwd=str(r.ROOT),workspacePaths=[str(r.ROOT)],conversationId=self.sid,
                 rootConversationId=self.sid,hookEventName='PreInvocation',lastUserInput='Check the parser')
        org=r.extension('originals')
        def original(data):
            event=adapters.hook('antigravity',data,{})
            return org.reference(r,'antigravity',event)
        self.assertFalse(original(raw|dict(rootConversationId='other')))
        self.assertFalse(original({k:v for k,v in raw.items() if k!='workspacePaths'}))
        self.assertFalse(original({k:v for k,v in raw.items() if k!='rootConversationId'}))
        ref=original(raw)
        self.assertEqual(ref,dict(original=dict(kind='antigravity',cwd='.')))
        link=dict(agent='antigravity',session=self.sid,round='f'*10,time=100,closed=True,mode='app-cli',**ref)
        self.save(link)
        paths=[self.home/'.gemini'/app/'conversations'/(self.sid+'.db') for app in ('antigravity-cli','antigravity')]
        for path in paths:path.parent.mkdir(parents=True)
        primary,second=paths
        agy_db(primary,r.ROOT)
        adapter=r.extension('trace_sources')
        with patch.object(Path,'glob',side_effect=AssertionError):
            path=adapter.resolve(r,link,r.accepts_directory)
        self.assertEqual(path,primary)
        rel=adapter.reference(r,link,path)
        self.assertEqual(adapter.location(r,link,rel),path)
        with self.assertRaises(ValueError):adapter.location(r,link,'other/conversations/abc.db')
        for shadow in (Path(str(primary)+'-wal'),Path(str(primary)+'-journal'),second):
            shadow.write_bytes(b'other')
            with self.assertRaises(ValueError):adapter.resolve(r,link,r.accepts_directory)
            shadow.unlink()
        primary.rename(second)
        self.assertEqual(adapter.resolve(r,link,r.accepts_directory),second)
        self.assertNotEqual(adapter.location(r,link,rel),second)

class ReaderCase(unittest.TestCase):
    def setUp(self):
        import test_recorder
        self.case=test_recorder.Pilot()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.home=r.ROOT.parent/'trial-account'
        self.home.mkdir()
        for p in (patch.object(Path,'home',return_value=self.home),patch.object(r,'BASE',r.HOME),
                  patch.object(r,'CFG',dict(r.CFG,root=str(r.ROOT)))):
            p.start()
            self.addCleanup(p.stop)
        r.write(r.BASE/'settings.json',r.CFG)
        r.write(r.HOME/'sources.enabled',dict(kimi=1))
        self.jobs=r.extension('sources').Reader(r)
        self.api=r.extension('share')
        self.adapter=r.extension('trace_sources')
class Kimi(ReaderCase):
    def install(self,key):
        base=self.jobs.paths[key]
        sid='fixture-'+key
        folder=base/'sessions/wd_1'/sid
        wire=folder/'agents/main/wire.jsonl'
        wire.parent.mkdir(parents=True)
        r.write(base/'session_index.jsonl',dict(sessionId=sid,sessionDir=str(folder),workDir=str(r.ROOT)))
        rows=kimi_wire(r.ROOT)
        wire.write_bytes(encoded([row|dict(time=500) for row in rows[:-1]]))
        self.jobs.poll()
        self.assertFalse(self.api.closed_sessions(r))
        head=r.head()
        with wire.open('ab') as f:f.write(encoded([rows[-1]|dict(time=502)]))
        with patch.object(r,'inventory',side_effect=AssertionError):
            self.jobs.poll()
            self.jobs.poll()
        self.assertEqual(r.head(),head)
        link,=self.api.closed_sessions(r)
        return wire,link
    def test_cli_closure_and_user_tool_reply(self):
        wire,link=self.install('kimi-cli')
        self.assertEqual(link['mode'],'kimi-cli')
        with patch.object(Path,'glob',side_effect=AssertionError):
            path=self.adapter.resolve(r,link,r.accepts_directory)
            cwd,sha,raw=self.adapter.read(r,link,path,r.accepts_directory)
        self.assertEqual(cwd,r.ROOT)
        self.assertEqual(sha,hashlib.sha256(wire.read_bytes()).hexdigest())
        self.assertNotIn(b'fixture-not-for-export',raw)
        self.assertIn(b'value=1',raw)
        self.assertEqual([json.loads(line)['message']['role'] for line in raw.splitlines()[1:]],
                         ['user','assistant','tool','assistant'])
        r.write(r.HOME/'sources.enabled',dict(kimi=501))
        with self.assertRaises(ValueError):self.adapter.read(r,link,path,r.accepts_directory)
        (r.HOME/'sources.enabled').unlink()
        with self.assertRaises(ValueError):self.api.require_closed(r,link)
        self.assertFalse(self.api.closed_sessions(r))
        with self.assertRaises(ValueError):self.adapter.read(r,link,path,r.accepts_directory)
    def test_unrelated_end_does_not_close_or_create_turn(self):
        path,link=self.install('kimi-cli')
        count=len(list((r.HOME/'links').glob('*.json')))
        with path.open('ab') as f:f.write(encoded([dict(type='turn.ended',agentId='main',turnId=99,time=504)]))
        self.jobs.poll()
        self.assertEqual(count,len(list((r.HOME/'links').glob('*.json'))))
        with self.assertRaises(ValueError):self.adapter.read(r,link,path,r.accepts_directory)
    def test_kimi_hidden_parts_do_not_reappear_on_original_read(self):
        wire,link=self.install('kimi-cli')
        path=self.adapter.resolve(r,link,r.accepts_directory)
        rows=kimi_wire(r.ROOT)
        rows[3]['input']+=[dict(type='text',synthetic=True,text='omitme'),dict(type='text',ignored=True,text='omitme')]
        rows.insert(-2,dict(type='context.append_loop_event',agentId='main',event=dict(type='content.part',turnId='0',
                           step=2,part=dict(type='text',text='omitme',ignored=True))))
        wire.write_bytes(encoded(rows))
        _,_,raw=self.adapter.read(r,link,path,r.accepts_directory)
        self.assertNotIn(b'omitme',raw)
        self.assertIn(b'Check the parser test',raw)
        self.assertIn(b'verified the result',raw)
        for i,field in [(3,'synthetic'),(3,'ignored'),(6,'ignored')]:
            with self.subTest(i=i,flag=field):
                rows=kimi_wire(r.ROOT)
                rows[i][field]=True
                wire.write_bytes(encoded(rows))
                with self.assertRaises(ValueError):self.adapter.read(r,link,path,r.accepts_directory)

    def test_app_refuses_incomplete_mixed_or_replaced_original(self):
        wire,link=self.install('kimi-app')
        path=self.adapter.resolve(r,link,r.accepts_directory)
        self.assertTrue(self.adapter.read(r,link,path,r.accepts_directory)[2])
        for field,value in [(1,{'workspaceAdditionalDirs':[str(self.home)]}),(6,dict(agentId='other')),
                            (2,dict(type='turn.ended')),(1,{'workspacePrimaryByWorkspace':{}}),
                            (9,dict(type='turn.prompt')),(0,{'protocol_version':'9999'})]:
            rows=kimi_wire(r.ROOT)
            rows[field].update(value)
            wire.write_bytes(encoded(rows))
            with self.assertRaises(ValueError):self.adapter.read(r,link,path,r.accepts_directory)
        wire.write_bytes(encoded(kimi_wire(r.ROOT)[:-1]))
        with self.assertRaises(ValueError):self.adapter.read(r,link,path,r.accepts_directory)
        wire.rename(wire.with_suffix('.old'))
        wire.write_bytes(encoded(kimi_wire(r.ROOT)))
        with self.assertRaises(ValueError):self.adapter.resolve(r,link,r.accepts_directory)

class ZCode(ReaderCase):
    def setUp(self):
        import sqlite3
        from contextlib import closing
        from test_trace_samples import zcode_db
        super().setUp()
        r.write(r.HOME/'sources.enabled',dict(zcode=1))
        self.path=self.jobs.paths['zcode']
        self.path.parent.mkdir(parents=True)
        zcode_db(self.path,'fixture',r.ROOT)
        def change(sql):
            with closing(sqlite3.connect(self.path)) as db:
                db.execute(sql)
                db.commit()
        self.change=change
        self.read=lambda:self.adapter.read(r,self.link,self.path,r.accepts_directory)
    def test_ignored_message_or_reply_cannot_become_visible(self):
        self.jobs.poll()
        self.link,=self.api.closed_sessions(r)
        self.read()
        for table,where in [('message',"id='m0'"),('message',"id='m3'"),('part',"message_id='m3'")]:
            with self.subTest(table=table,where=where):
                self.change(f"UPDATE {table} SET data=json_set(data,'$.ignored',1) WHERE {where}")
                with self.assertRaises(ValueError):self.read()
                self.change(f"UPDATE {table} SET data=json_remove(data,'$.ignored') WHERE {where}")

    def test_late_stop_binding_and_stable_selected_digest(self):
        self.change("UPDATE turn_usage SET status='running',completed_at=NULL")
        self.assertTrue(self.jobs.poll())
        self.assertFalse(self.api.closed_sessions(r))
        head=r.head()
        self.change("UPDATE turn_usage SET status='completed',completed_at=510")
        self.assertTrue(self.jobs.poll())
        self.assertFalse(self.jobs.poll())
        self.assertEqual(r.head(),head)
        self.link,=self.api.closed_sessions(r)
        self.assertEqual(self.adapter.resolve(r,self.link,r.accepts_directory),self.path)
        _,sha,data=self.read()
        self.assertIn(b'value=1',data)
        self.assertNotIn(b'omitme',data)
        self.assertEqual([json.loads(line)['message']['role'] for line in data.splitlines()[1:]],
                         ['user','assistant','tool','assistant'])
        self.change("UPDATE message SET data='new text' WHERE session_id='outside'")
        self.assertEqual(sha,self.read()[1])
        self.change("UPDATE part SET data=replace(data,'value=1','value=2')")
        self.assertNotEqual(sha,self.read()[1])
        r.write(r.HOME/'sources.enabled',dict(zcode=501))
        with self.assertRaises(ValueError):self.read()
    def test_unverified_version_fork_scope_sequence_index_and_busy_database(self):
        self.jobs.poll()
        self.link,=self.api.closed_sessions(r)
        self.read()
        wal=Path(str(self.path)+'-wal')
        wal.write_bytes(b'active')
        with self.assertRaises(ValueError):self.read()
        wal.unlink()
        for sql,undo in [("UPDATE session SET version='unknown'","UPDATE session SET version='0.18.4'"),
                ("UPDATE session SET parent_id=1","UPDATE session SET parent_id=NULL"),
                ("UPDATE session SET owner_project_path='other'","UPDATE session SET owner_project_path=directory"),
                ("UPDATE turn_usage SET status='pending'","UPDATE turn_usage SET status='completed'"),
                ("UPDATE message SET sequence=9 WHERE id='m2'","UPDATE message SET sequence=2 WHERE id='m2'"),
                ("UPDATE part SET message_id='other' WHERE message_id='m0'","UPDATE part SET message_id='m0' WHERE message_id='other'")]:
            self.change(sql)
            with self.assertRaises(ValueError,msg=sql):self.read()
            self.change(undo)
        self.read()
        self.change('DROP INDEX parts')
        with self.assertRaises(ValueError):self.read()
