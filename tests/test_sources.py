from pathlib import Path
from unittest.mock import patch
import unittest,sqlite3,time,json,os
import recorder as r, sources,report
import test_recorder

class Apps(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.f=case.f
        (r.HOME/'sources.enabled').touch()

    def test_reader_uses_verified_delta_once(self):
        reader=sources.Reader(r,r.HOME/'client')
        reader.paths={'kimi-cli':reader.paths['kimi-cli']}
        def edit(path,recorder,state,emit,*args):
            emit('kimi','fixture','turn','activity','kimi-cli','',file='pair-lab/maker.gd')
        with patch.object(sources,'kimi',edit),patch.object(r,'inventory',wraps=r.inventory) as inventory:
            reader.poll()
            self.assertEqual(inventory.call_count,0)
            self.f.write_text('edit 1')
            before=r.COUNTS['source_scans']
            reader.capture()
            self.assertEqual(inventory.call_count,2)
            self.assertEqual(r.COUNTS['source_scans']-before,1)
            title=r.git('log','-1','--format=%s')
            self.assertTrue(title.startswith('[kimi '+r.fingerprint('fixture|turn')+']'),title)
            self.assertIn('attribution=unknown',title)
            reader.poll()
            self.f.write_text('edit 2')
            (r.ROOT/'model.js').write_text('batch')
            reader.capture()
            self.assertIn('[filesystem local]',r.git('log','-1','--format=%s'))
            self.f.write_text('edit 3')
            reader.capture()
            self.assertIn('[filesystem local]',r.git('log','-1','--format=%s'))
            self.assertEqual(inventory.call_count,6)

    def test_reader_drops_conflicting_and_expired_hints(self):
        reader=sources.Reader(r,r.HOME/'client')
        reader.paths={'kimi-cli':reader.paths['kimi-cli']}
        sessions=['first','second']
        def edit(path,recorder,state,emit,*args):
            for sid in sessions:
                emit('kimi',sid,'turn','activity','kimi-cli','',file='pair-lab/maker.gd')
        with patch.object(sources,'kimi',edit):
            reader.poll()
            self.f.write_text('two sessions')
            reader.capture()
            self.assertIn('[filesystem local]',r.git('log','-1','--format=%s'))
            sessions.pop()
            reader.poll()
            self.f.write_text('late edit')
            with patch.object(sources.time,'monotonic',return_value=time.monotonic()+15):
                reader.capture()
            self.assertIn('[filesystem local]',r.git('log','-1','--format=%s'))

    def test_apps(self):
        home=r.HOME/'client'
        reader=sources.Reader(r,home)
        now=int(time.time()*1000)+50
        for label in ['kimi-cli','kimi-app']:
            base=reader.paths[label]
            sid='session-'+label
            folder=base/'sessions'/'a'/sid
            wire=folder/'agents/main/wire.jsonl'
            wire.parent.mkdir(parents=True)
            index=base/'session_index.jsonl'
            index.write_text(json.dumps(dict(sessionId=sid,sessionDir=str(folder),workDir=str(r.ROOT)))+'\n')
            events=[dict(type='turn.prompt',turnId='a',input=[dict(type='text',text='[任务:join] 检查地图')],origin={'kind':'user'}),
                    dict(type='context.append_loop_event',event=dict(type='tool.call',name='Bash',turnId='a',toolCallId='b',args={'command':'node --test'})),
                    dict(type='context.append_loop_event',event=dict(type='tool.result',toolCallId='b',result={'exitCode':0,'output':'ℹ tests 3'}))]
            wire.write_text(''.join(json.dumps(e|dict(time=now))+'\n' for e in events))
            os.utime(wire,(now/1000,now/1000))
        db=reader.paths['zcode']
        db.parent.mkdir(parents=True)
        con=sqlite3.connect(db)
        con.executescript('''
        CREATE TABLE session (id,directory,parent_id,task_type,time_updated);
        CREATE TABLE session_input(session_id,promoted_message_id,kind,status,payload);
        CREATE TABLE turn_usage(session_id,turn_id,user_message_id,started_at);
        CREATE TABLE tool_usage(session_id,turn_id,tool_call_id,completed_at,exit_code,tool_name);
        CREATE TABLE part(session_id,data);
        ''')
        for sid,cwd in [('z1',r.ROOT),('z2',r.ROOT.parent/'other')]:
            con.execute('insert into session values(?,?,?,?,?)',(sid,str(cwd),None,'interactive',now))
            con.execute('insert into session_input values(?,?,?,?,?)',(sid,'msg','sendText','promoted',json.dumps({'text':'[任务:join] '+sid+' 检查地图'})))
            con.execute('insert into turn_usage values(?,?,?,?)',(sid,'turn','msg',now))
            con.execute('insert into tool_usage values(?,?,?,?,?,?)',(sid,'turn','tc',now+1,1,'Bash'))
            con.execute('insert into part values(?,?)',(sid,json.dumps(dict(callID='tc',state={'input':{'command':'node --test'}}))))
        con.commit();con.close()
        reader.poll()
        self.assertEqual(list(r.HOME.glob('*.issue')),[])
        msg=r.git('log','--format=%B','main')
        self.assertNotIn('z2',msg)
        self.assertIn('z1',msg)
        self.assertIn('kimi-app',msg)
        self.assertIn('kimi-cli',msg)
        for name in ('kimi-cli','kimi-app'):
            ref=r.relationship(r.fingerprint('session-'+name+'|a'))['original']
            self.assertEqual(ref['kind'],name)
            self.assertFalse(Path(ref['relative']).is_absolute())
            self.assertTrue(ref['relative'].endswith('/agents/main/wire.jsonl'))
        self.assertIn('exit=1',msg)
        before=r.head()
        reader.poll()
        sources.Reader(r,home).poll()
        self.assertEqual(before,r.head())
        self.assertEqual(r.git('rev-list','--count','main'),'7')
        self.f.write_text('foo')
        r.snapshot('filesystem','local','change')
        dest=report.build(r,None,r.HOME/'reports')
        obj=r.read(dest/'timeline.json')
        self.assertEqual(len(obj['steps']),7)
        self.assertEqual(len(list(dest.glob('*.patch'))),1)
        self.assertNotIn('检查地图',(dest/'timeline.json').read_text())

        parent=next(x.stem for x in (r.HOME/'links').glob('*.json') if r.read(x)['session']=='z1')
        r.record('kimi',dict(cwd=str(r.ROOT),session_id='new',turn_id='b',hook_event_name='UserPromptSubmit',
                 session_origin='kimi-cli',prompt='[接力:'+parent+'] 跨工具委派'),metadata_only=True)
        link=r.read(r.HOME/'links'/(r.fingerprint('new|b')+'.json'))
        self.assertEqual((link['mode'],link['group'],link['parent_round']),('declared-child','join',parent))
        self.assertNotIn('跨工具委派',r.git('log','--format=%B','main'))
        self.assertEqual(report.build(r,None,r.HOME,True),r.head())
        self.assertIn('指定接力',(r.HOME/'latest.html').read_text())

    def test_kimi_first_turn_and_missing_exit(self):
        reader=sources.Reader(r,r.HOME/'client')
        now=int(time.time()*1000)+50
        for label in ('kimi-cli','kimi-app'):
            base=reader.paths[label]
            folder=base/'sessions'/label
            wire=folder/'agents/main/wire.jsonl'
            wire.parent.mkdir(parents=True)
            index=base/'session_index.jsonl'
            index.write_text(json.dumps(dict(sessionId=label,sessionDir=str(folder),workDir=str(r.ROOT)))+'\n')
            prompt=dict(type='turn.prompt',turnId=0,promptId='m1',input='Check first round',origin={'kind':'user'})
            rows=[prompt]
            for i,err in enumerate([False,True,False]):
                event=dict(type='tool.call',name='Bash',turnId='0' if i==0 else 0,toolCallId=str(i),args={'command':'node --test'})
                result=dict(type='tool.result',toolCallId=str(i),result={'isError':err,'output':'Command failed with exit code: 42.'})
                if i==2:result['result'].update(exitCode=0,exit_code=1)
                rows.extend(dict(type='context.append_loop_event',event=e) for e in [event,result])
            wire.write_text(''.join(json.dumps(x|dict(time=now))+'\n' for x in rows))
            os.utime(wire,(now/1000,now/1000))
        reader.poll()
        events=report.history(r)
        for mode in ('kimi-cli','kimi-app'):
            group=[x for x in events if x['mode']==mode]
            self.assertEqual({x['round'] for x in group},{r.fingerprint(mode+'|0')})
            self.assertEqual([x.get('result') for x in group],[None,'node --test exit=? tool_error=0',
                'node --test exit=? tool_error=1 · 工具错误，未确认测试执行','node --test exit=? tool_error=0'])
        self.assertNotIn('42.',r.git('log','--format=%B','main'))

    def kimi_wire(self):
        reader=sources.Reader(r,r.HOME/'client')
        base=reader.paths['kimi-cli']
        folder=base/'sessions'/'fixture'
        wire=folder/'agents/main/wire.jsonl'
        wire.parent.mkdir(parents=True)
        r.write(base/'session_index.jsonl',dict(sessionId='fixture',sessionDir=str(folder),workDir=str(r.ROOT)))
        now=int(time.time()*1000)+50
        def append(path,*rows):
            with path.open('a') as f:
                for row in rows:f.write(json.dumps(dict(row,time=now))+'\n')
            os.utime(path,(now/1000,now/1000))
        prompt=dict(type='turn.prompt',turnId=0,agentId='main',origin=dict(kind='user'),input='First request')
        end=dict(type='turn.ended',agentId='main',turnId='0',reason='completed')
        return reader,wire,append,prompt,end

    def test_kimi_auxiliary_input_preserves_active_turn_and_child(self):
        home=r.HOME/'client'
        reader,wire,append,prompt,end=self.kimi_wire()
        append(wire,prompt)
        reader.poll()
        task=r.fingerprint('fixture|0')
        before=r.relationship(task)
        append(wire,dict(prompt,origin=dict(kind='system'),input='omit same turn'),dict(end,origin=dict(kind='system')),
               dict(prompt,turnId=1,origin=dict(kind='system'),input='omit automatic'),dict(end,turnId=1),
               dict(prompt,turnId=2,agentId='worker',input='omit wrong agent'))
        self.assertFalse(reader.poll())
        self.assertEqual(r.relationship(task),before)
        self.assertEqual(r.read(r.HOME/'prompt.json')['task'],task)
        self.assertEqual(reader.state['kimi-cli']['files'][sources.key(wire)]['turn'],0)
        child=wire.parents[1]/'worker/wire.jsonl'
        child.parent.mkdir()
        append(child,dict(prompt,agentId='worker',origin=dict(kind='system'),input='omit delegation'))
        loop=dict(type='context.append_loop_event',agentId='main')
        append(wire,dict(loop,event=dict(type='tool.call',toolCallId='c',name='Bash',args=dict(command='node --test'))))
        sources.Reader(r,home).poll()
        branch='branch-'+sources.key('fixtureworker')
        self.assertEqual(r.relationship(r.fingerprint(branch+'|0'))['parent_round'],task)
        mixed=[dict(type='image',text='omit attachment'),dict(type='text',text='Next request')]
        append(wire,dict(loop,event=dict(type='tool.result',toolCallId='c',result=dict(exitCode=0))),end,
               dict(type='turn.prompt',origin=dict(kind='user'),turnId=3,input=mixed))
        sources.Reader(r,home).poll()
        self.assertTrue(r.relationship(task)['closed'])
        self.assertEqual([e['round'] for e in report.history(r) if e['action']=='test'],[task])
        self.assertEqual(r.read(r.HOME/'prompt.json')['task'],r.fingerprint('fixture|3'))
        append(wire,dict(type='turn.prompt',turnId=4,input='omit unknown origin'))
        sources.Reader(r,home).poll()
        self.assertEqual(r.relationship(r.fingerprint('fixture|4'))['prompt_reason'],'unavailable')
        self.assertIn('Next request',r.git('log','--format=%B','main'))
        self.assertNotIn('omit',r.git('log','--format=%B','main'))
        self.assertNotIn('omit',reader.path.read_text())
        self.assertFalse(sources.Reader(r,home).poll())

    def test_kimi_automatic_tools_do_not_steal_a_user_turn_or_a_pending_result(self):
        reader,wire,append,prompt,end=self.kimi_wire()
        def call(cid,**kwargs):
            return dict(type='context.append_loop_event',event=dict(type='tool.call',toolCallId=cid,
                        name='Bash',args=dict(command='node --test'),**kwargs))
        def result(cid,code,**kwargs):
            return dict(type='context.append_loop_event',event=dict(type='tool.result',toolCallId=cid,
                        result=dict(exitCode=code),**kwargs))
        append(wire,prompt,call('old'),dict(prompt,turnId=1,origin=dict(kind='system'),input='omit automatic'))
        reader.poll()
        append(wire,call('implicit'),result('implicit',9),call('explicit',turnId='1'),result('explicit',9),
               result('old',9,turnId=1),result('old',2),dict(end,turnId='1'),
               call('normal'),result('normal',0),end)
        sources.Reader(r,r.HOME/'client').poll()
        task=r.fingerprint('fixture|0')
        self.assertEqual([(e['round'],e['result']) for e in report.history(r) if e['action']=='test'],
                         [(task,'node --test exit=2'),(task,'node --test exit=0')])
        self.assertFalse(r.relationship(r.fingerprint('fixture|1')))
        self.assertTrue(r.relationship(task)['closed'])
        self.assertNotIn('omit',reader.path.read_text())

    def test_kimi_late_automatic_calls_do_not_move_the_user_cursor(self):
        reader,wire,append,prompt,end=self.kimi_wire()
        def auto(t):return dict(prompt,origin=dict(kind='system'),turnId=t,input='omit automatic')
        def loop(kind,call,**kw):return dict(type='context.append_loop_event',agentId='main',
                                            event=dict(type='tool.'+kind,toolCallId=call,**kw))
        def begin(call,**kw):return loop('call',call,name='Bash',args=dict(command='node --test'),**kw)
        def result(call,code):return loop('result',call,result=dict(exitCode=code))
        append(wire,prompt,begin('before'),auto('aux-1'),auto('aux-2'))
        reader.poll()
        append(wire,begin('wrong',turnId='aux-1'),result('wrong',9),dict(end,turnId='aux-2'),
               begin('implicit'),result('implicit',9),begin('user',turnId='0'),result('user',0),
               dict(end,turnId='aux-1'),begin('late',turnId='aux-1'),result('late',9),result('before',1),
               begin('ok'),result('ok',0),end)
        sources.Reader(r,r.HOME/'client').poll()
        task=r.fingerprint('fixture|0')
        self.assertEqual([e.get('result') for e in report.history(r)],
                         [None,'node --test exit=0','node --test exit=1','node --test exit=0'])
        self.assertTrue(r.relationship(task)['closed'])
        self.assertEqual(r.read(r.HOME/'current'/r.fingerprint('kimi|fixture'))['round'],task)
        self.assertNotIn('aux-',reader.path.read_text())
        self.assertFalse(r.relationship(r.fingerprint('fixture|aux-1')))
        append(wire,dict(prompt,turnId='aux-1'),begin('reuse',turnId='aux-1'),result('reuse',0))
        sources.Reader(r,r.HOME/'client').poll()
        self.assertEqual(report.history(r)[-1]['result'],'node --test exit=0')
        self.assertEqual(report.history(r)[-1]['round'],r.fingerprint('fixture|aux-1'))

    def test_kimi_other_agent_cannot_consume_or_create_a_tool_call(self):
        reader,wire,append,prompt,end=self.kimi_wire()
        call=dict(type='tool.call',toolCallId='tc',name='Bash',args=dict(command='node --test'))
        wrong=dict(type='tool.result',toolCallId='tc',result=dict(exitCode=9))
        loop=dict(type='context.append_loop_event')
        append(wire,prompt,dict(loop,event=call),dict(loop,agentId='worker',event=wrong),
               dict(loop,event=dict(wrong,agentId='worker')),dict(loop,event=dict(wrong,ignored=True)),
               dict(loop,synthetic=True,event=wrong),dict(loop,event=dict(wrong,result=dict(exitCode=0))),
               dict(loop,agentId='worker',event=call),dict(loop,event=wrong),end)
        reader.poll()
        self.assertEqual([e['result'] for e in report.history(r) if e['action']=='test'],['node --test exit=0'])

    def test_kimi_mixed_history_preserves_late_known_and_unseen_real_calls(self):
        reader,wire,append,prompt,end=self.kimi_wire()
        rows=[prompt,end,dict(prompt,turnId=1,synthetic=True),dict(end,turnId=1)]
        for turn in ('0','1','unseen'):
            rows.extend([dict(type='context.append_loop_event',event=e) for e in (
                dict(type='tool.call',turnId=turn,toolCallId=turn,name='Bash',args=dict(command='node --test')),
                dict(type='tool.result',turnId=turn,toolCallId=turn,result=dict(exitCode=0)))])
        append(wire,*rows)
        reader.poll()
        self.assertEqual([e['round'] for e in report.history(r) if e['action']=='test'],
                         [r.fingerprint('fixture|'+turn) for turn in ('0','unseen')])

    def test_kimi_reauthorization_discards_both_turns_and_late_results(self):
        reader,wire,append,prompt,end=self.kimi_wire()
        loop=dict(type='context.append_loop_event')
        append(wire,prompt,dict(loop,event=dict(type='tool.call',toolCallId='old',name='Bash',args=dict(command='node --test'))),
               dict(prompt,turnId='automatic',synthetic=True))
        reader.poll()
        state=reader.state['kimi-cli']
        self.assertIn('ignored_turns',state['files'][sources.key(wire)])
        self.assertNotIn('automatic',reader.path.read_text())
        r.write(r.HOME/'sources.enabled',dict(kimi=state['since']+1))
        append(wire,dict(loop,event=dict(type='tool.result',toolCallId='old',result=dict(exitCode=9))),end)
        with patch.object(r,'record') as record:
            self.assertFalse(reader.poll())
            record.assert_not_called()
        cursor=state['files'][sources.key(wire)]
        self.assertFalse({'pending','turn','ignored_turns'} & cursor.keys())

    def test_kimi_explicitly_hidden_input_parts_do_not_replace_the_user_text(self):
        reader,wire,append,prompt,end=self.kimi_wire()
        hidden=[dict(type='text',text='omit detail',synthetic=True),dict(type='text',text='omit context',ignored=True)]
        append(wire,dict(prompt,input=hidden+[dict(type='text',text='First request')]),
               dict(prompt,turnId=1,input=hidden),dict(end,turnId=1),end)
        reader.poll()
        self.assertEqual([e['round'] for e in report.history(r)],[r.fingerprint('fixture|0')])
        self.assertIn('First request',r.git('log','--format=%B','main'))
        self.assertNotIn('omit',r.git('log','--format=%B','main'))
        self.assertTrue(r.relationship(r.fingerprint('fixture|0'))['closed'])

    def zcode_database(self):
        reader=sources.Reader(r,r.HOME/'client')
        path=reader.paths['zcode']
        path.parent.mkdir(parents=True)
        db=sqlite3.connect(path)
        self.addCleanup(db.close)
        db.executescript('''
        CREATE TABLE session (id,directory,parent_id,task_type,time_updated);
        CREATE TABLE session_input(session_id,promoted_message_id,kind,status,payload);
        CREATE TABLE turn_usage(session_id,turn_id,user_message_id,started_at);
        CREATE TABLE tool_usage(session_id,turn_id,tool_call_id,completed_at,exit_code,tool_name);
        CREATE TABLE part(session_id,data);
        CREATE TABLE message(id,session_id,data);
        ''')
        now=int(time.time()*1000)+50
        db.execute('insert into session values(?,?,?,?,?)',('z',str(r.ROOT),None,'interactive',now))
        return reader,db,now

    def test_zcode_old_turn_tool_cannot_cross_scope_change(self):
        reader,db,now=self.zcode_database()
        old=dict(role='user',anchor=dict(turnId='old',origin='realUser'),
                 contextSnapshot=dict(envInfo=dict(cwd=str(r.ROOT/'removed'))))
        db.execute('insert into message values(?,?,?)',('msg','z',json.dumps(old)))
        db.execute('insert into turn_usage values(?,?,?,?)',('z','old','msg',now-1000))
        db.execute('insert into tool_usage values(?,?,?,?,?,?)',('z','old','tc',now+1000,37,'Bash'))
        db.execute('insert into part values(?,?)',('z',json.dumps(dict(callID='tc',state={'input':{'command':'node --test'}}))))
        db.commit()
        with patch.dict(r.CFG,scope_since=now):reader.poll()
        self.assertEqual(report.history(r),[])
        self.assertFalse(r.relationship(r.fingerprint('z|old')))

    def test_zcode_long_turn_arrives_after_live_tool(self):
        reader,db,now=self.zcode_database()
        # During a real ZCode turn the tool finishes before turn_usage exists.
        # Only the completed turn can confirm a user message, even after restart.
        data=dict(role='user',modelSelection=dict(modelId='zai/GLM-5.1'),anchor=dict(turnId='slow',origin='realUser'),
                  contextSnapshot=dict(envInfo=dict(cwd=str(r.ROOT))),
                  metadata=dict(conversationInputIntent=dict(kind='sendText',text='Long CLI turn')))
        db.execute('insert into message values(?,?,?)',('msg','z',json.dumps(data)))
        db.execute('insert into tool_usage values(?,?,?,?,?,?)',('z','slow','tc',now+90000,0,'Bash'))
        db.execute('insert into part values(?,?)',('z',json.dumps(dict(callID='tc',state={'input':{'command':'node --test'}}))))
        db.commit()
        reader.poll()
        self.assertEqual([e['action'] for e in report.history(r)],['test'])
        self.assertNotIn('Long CLI turn',r.git('log','--format=%B','main'))
        db.execute('insert into turn_usage values(?,?,?,?)',('z','slow','msg',now))
        db.commit()
        sources.Reader(r,r.HOME/'client').poll()
        self.assertIn('Long CLI turn',r.git('log','--format=%B','main'))
        self.assertEqual([e.get('reported_model') for e in report.history(r,local=True,timeline=True)[1:]],['glm-5.1']*2)
        self.assertNotIn('glm-5.1',r.git('log','--format=%B','main'))
        self.assertEqual([e['action'] for e in report.history(r)],['test','prompt'])
        head=r.head()
        sources.Reader(r,r.HOME/'client').poll()
        self.assertEqual(head,r.head())

    def test_zcode_direct_cli_and_promoted_input(self):
        reader,db,now=self.zcode_database()
        for n in range(7):
            turn=str(n)
            msg='m'+turn
            text=['Direct sample','skip duplicate','skip synthetic','skip model','skip wrong turn','不要留档 skip private','skip other folder'][n]
            data=dict(role='assistant' if n==3 else 'user',modelSelection=dict(modelId='glm-5' if n==0 else 'glm-5.1'),anchor=dict(turnId='other' if n==4 else turn,origin='system' if n==2 else 'realUser'),
                      contextSnapshot=dict(envInfo=dict(cwd=str(r.ROOT if n!=6 else r.ROOT.parent))),
                      metadata=dict(conversationInputIntent=dict(text=text,kind='sendText')))
            db.execute('insert into message values(?,?,?)',(msg,'z',json.dumps(data)))
            db.execute('insert into turn_usage values(?,?,?,?)',('z',turn,msg,now+n))
        db.execute('insert into session_input values(?,?,?,?,?)',('z','m1','sendText','promoted',json.dumps(dict(text='Primary sample'))))
        db.commit()
        reader.poll()
        log=r.git('log','--format=%B','main')
        self.assertIn('Primary sample',log)
        self.assertEqual([e.get('reported_model') for e in report.history(r,local=True,timeline=True)[1:]],['glm-5','glm-5.1'])
        self.assertIn('Direct sample',log)
        self.assertNotIn('skip',log)
        self.assertEqual(len(report.history(r)),2)
        head=r.head()
        sources.Reader(r,r.HOME/'client').poll()
        self.assertEqual(head,r.head())

    def test_zcode_promoted_and_direct_inputs_reject_conflicting_message_evidence(self):
        reader,db,now=self.zcode_database()
        db.execute('alter table turn_usage add column completed_at')
        db.execute('alter table turn_usage add column status')
        for i,turn in enumerate(('automatic','assistant','synthetic','direct','partial','outside','ignored','legacy','user')):
            data=dict(role='assistant' if turn=='assistant' else 'user',
                      anchor=dict(turnId=turn,origin='system' if turn=='automatic' else 'realUser'),
                      synthetic=turn in ('synthetic','direct'),contextSnapshot=dict(envInfo=dict(cwd=str(r.ROOT))),
                      metadata=dict(conversationInputIntent=dict(text='omit direct',kind='sendText')))
            if turn=='partial':data=dict(anchor=dict(origin='synthetic'))
            if turn=='ignored':data['ignored']=True
            if turn=='outside':
                data['contextSnapshot']['envInfo']['cwd']=str(r.ROOT.parent)
                db.execute('insert into tool_usage values(?,?,?,?,?,?)',('z',turn,'tc',now+1,9,'Bash'))
                db.execute('insert into part values(?,?)',('z',json.dumps(dict(callID='tc',state=dict(input=dict(command='node --test'))))))
            if turn=='legacy':data=dict(role='user',contextSnapshot=data['contextSnapshot'])
            db.execute('insert into message values(?,?,?)',(turn,'z',json.dumps(data)))
            db.execute('insert into turn_usage values(?,?,?,?,?,?)',('z',turn,turn,now+i,now+i+1,'completed'))
            if turn!='direct':
                text=turn if turn in ('legacy','user') else 'omit '+turn
                db.execute('insert into session_input values(?,?,?,?,?)',('z',turn,'sendText','promoted',json.dumps(dict(text=text))))
        db.commit()
        reader.poll()
        self.assertEqual([e['round'] for e in report.history(r)],[r.fingerprint('z|'+turn) for turn in ('legacy','user')])
        self.assertTrue(r.relationship(r.fingerprint('z|user'))['closed'])
        self.assertNotIn('original',r.relationship(r.fingerprint('z|legacy')))
        self.assertNotIn('omit',r.git('log','--format=%B','main'))
        self.assertFalse(sources.Reader(r,r.HOME/'client').poll())

    def test_zcode_child_and_tool_evidence_survive_automatic_input(self):
        reader,db,now=self.zcode_database()
        db.execute('insert into session values(?,?,?,?,?)',('child',str(r.ROOT),'z','subagent_child',now))
        for sid,turn in (('z','start'),('z','automatic'),('child','work')):
            db.execute('insert into turn_usage values(?,?,?,?)',(sid,turn,turn,now))
            db.execute('insert into session_input values(?,?,?,?,?)',(sid,turn,'sendText','promoted',json.dumps(dict(text=turn))))
            if turn!='start':
                db.execute('insert into message values(?,?,?)',(turn,sid,json.dumps(dict(role='user',synthetic=True))))
        for sid,turn,code in (('child','work',0),('z','automatic',9),('z','start',9)):
            db.execute('insert into tool_usage values(?,?,?,?,?,?)',(sid,turn,turn,now+1,code,'Bash'))
            part=dict(callID=turn,synthetic=turn=='start',state=dict(input=dict(command='node --test')))
            db.execute('insert into part values(?,?)',(sid,json.dumps(part)))
        db.commit()
        reader.poll()
        child=r.fingerprint('child|work')
        self.assertEqual(r.relationship(child)['parent_round'],r.fingerprint('z|start'))
        self.assertEqual([(e['action'],e['round']) for e in report.history(r)],
                         [('prompt',r.fingerprint('z|start')),('subagent',child),('test',child)])

    def test_zcode_promoted_turn_preserves_legacy_cursor_and_opt_in(self):
        reader,db,now=self.zcode_database()
        path=reader.paths['zcode']
        for turn,ts in [('prior',now-1),('known',now),('late',now+1)]:
            db.execute('insert into session_input values(?,?,?,?,?)',('z',turn,'sendText','promoted',json.dumps(dict(text=turn))))
            if turn!='late':db.execute('insert into turn_usage values(?,?,?,?)',('z',turn,turn,ts))
        for call,ts in [('old',now),('new',now+120000)]:
            db.execute('insert into tool_usage values(?,?,?,?,?,?)',('z','late',call,ts,1,'Bash'))
            db.execute('insert into part values(?,?)',('z',json.dumps(dict(callID=call,state={'input':{'command':'node --test'}}))))
        db.commit()
        legacy=dict(time=now,recent={sources.key('pknown'):now,sources.key('told'):now})
        state=dict(since=now,seen={sources.key('z'):legacy})
        events=[]
        def emit(agent,sid,turn,kind,mode,parent,**kw):
            events.append((turn,kind,kw.get('prompt'),kw.get('event_ms')))
        sources.zcode(path,r,state,emit,lambda command:command)
        db.execute('insert into turn_usage values(?,?,?,?)',('z','late','late',now+1))
        db.commit()
        for _ in range(2):sources.zcode(path,r,state,emit,lambda command:command)
        self.assertEqual(events,[('late','test',None,now+120000),('late','start','late',now+1)])

    def test_kimi_generated_turn_is_not_a_scope_for_a_preference(self):
        reader=sources.Reader(r,r.HOME/'client')
        now=int(time.time()*1000)+100
        base=reader.paths['kimi-cli']
        folder=base/'sessions'/'fixture'
        wire=folder/'agents/main/wire.jsonl'
        wire.parent.mkdir(parents=True)
        (base/'session_index.jsonl').write_text(json.dumps(dict(sessionId='fixture',sessionDir=str(folder),workDir=str(r.ROOT)))+'\n')
        wire.write_text(json.dumps(dict(time=now,type='turn.prompt',promptId='fallback',agentId='main',
                                        input='No turn supplied',origin={'kind':'user'}))+'\n')
        os.utime(wire,(now/1000,now/1000))
        reader.poll()
        link=r.relationship(r.fingerprint('fixture|fallback'))
        self.assertEqual(link['agent'],'kimi')
        self.assertFalse(link.get('explicit_turn'))
        self.assertFalse(r.extension('model_notes').session_key(link,r.extension('adapters')))

    def test_kimi_model_on_step_end_no_new_steps_or_inferred_names(self):
        reader=sources.Reader(r,r.HOME/'client')
        now=int(time.time()*1000)+100
        base=reader.paths['kimi-cli']
        folder=base/'sessions'/'fixture'
        wire=folder/'agents/main/wire.jsonl'
        wire.parent.mkdir(parents=True)
        (base/'session_index.jsonl').write_text(json.dumps(dict(sessionId='fixture',sessionDir=str(folder),workDir=str(r.ROOT)))+'\n')
        def append(*rows):
            with wire.open('a') as f:
                for row in rows:f.write(json.dumps(row|dict(time=now))+'\n')
            reader.poll()
        def selection(model='kimi-k2.6',turn='0',agent='main'):
            return dict(type='context.append_loop_event',agentId=agent,event=dict(type='step.end',turnId=turn,model=model,modelAlias='company-route'))
        append(dict(type='turn.prompt',agentId='main',turnId=0,input='Keep steps scoped',origin={'kind':'user'}))
        head=r.head()
        key=r.fingerprint('fixture|0')
        with patch.object(r,'snapshot',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
            append(selection('private-alias'),selection(turn='other'),selection(agent='other'))
            self.assertNotIn('reported_model',r.relationship(key))
            self.assertTrue(r.relationship(key).get('model_filtered'))
            self.assertNotIn('private-alias',str(r.relationship(key)))
            append(selection({'modelID':'moonshotai/Kimi-K2.6','providerID':'private-alias'}))
            self.assertEqual(r.relationship(key).get('reported_model'),'kimi-k2.6')
            append(selection('kimi-k2.7-code'))
            self.assertEqual(r.relationship(key).get('reported_model'),'multiple')
        self.assertEqual(r.head(),head)
        self.assertNotIn('company-route',str(r.relationship(key)))
        self.assertNotIn('kimi-k2',r.git('log','--format=%B'))
