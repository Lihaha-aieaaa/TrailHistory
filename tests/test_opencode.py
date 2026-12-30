"""OpenCode native turn boundaries, project ownership and selected SQLite sessions."""
import contextlib,json,os,shutil,sqlite3,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,adapters,hooks,test_recorder,test_trace_samples

class OpenCode(unittest.TestCase):
    def setUp(self):
        trial=test_recorder.Pilot()
        trial.setUp()
        self.addCleanup(trial.doCleanups)
        self.home=r.ROOT.parent/'demo account'
        self.home.mkdir()
        cfg=dict(r.CFG,opencode=True,root=str(r.ROOT),python=sys.executable)
        for cm in (patch.object(Path,'home',return_value=self.home),patch.multiple(r,BASE=r.HOME,CFG=cfg)):
            cm.start()
            self.addCleanup(cm.stop)
        r.write(r.BASE/'settings.json',cfg)
        self.sid='ses_fixture'
        self.cwd=str(r.ROOT)
        self.adapter=r.extension('trace_sources')
        self.org=r.extension('originals')
    def event(self,name='start',sid=None,turn='msg_001',**extra):
        data=dict(event=name,session=sid or self.sid,turn=turn,cwd=self.cwd,project=self.cwd,**extra)
        return adapters.hook('opencode',data,{})
    def bridge(self,script):
        if not shutil.which('node'):self.skipTest('OpenCode bridge needs Node.js')
        (r.BASE/'opencode.mjs').write_bytes(r.extension('opencode_plugin').BRIDGE)
        (r.BASE/'recorder.py').write_text("""import sys
from pathlib import Path
with Path(__file__).with_name('fixture.jsonl').open('ab') as out:
    out.write(sys.stdin.buffer.read())
""")
        source='import {attach,attachV2} from "./opencode.mjs"; const directory=process.argv[2];\n'+script
        env=dict(os.environ,HOME=str(self.home),USERPROFILE=str(self.home))
        subprocess.run(['node','--input-type=module','-',self.cwd],input=source,text=True,cwd=r.BASE,
                       env=env,check=True,timeout=20)
        return [json.loads(line) for line in (r.BASE/'fixture.jsonl').read_bytes().splitlines()]
    def test_v1_automatic_input_preserves_pending_turn_child_and_checks(self):
        rows=self.bridge("""
const hooks=attach({directory},directory), main="ses_main";
const event=(sessionID,type,fields={})=>hooks.event({event:{type,properties:{sessionID,...fields}}});
const bind=(id,parentID)=>event(id,"session.updated",{info:{id,directory,parentID}});
const chat=(sessionID,id,parts,flags={})=>hooks["chat.message"]({sessionID},{
  message:{sessionID,id,role:"user",...flags},parts:parts?.map(p=>({sessionID,messageID:id,...p}))});
const assistant=(sessionID,parentID)=>event(sessionID,"message.updated",{info:{
  sessionID,parentID,id:"msg_"+sessionID,role:"assistant",path:{cwd:directory},finish:"stop",time:{completed:1}}});
const part=(sessionID,fields)=>event(sessionID,"message.part.updated",{
  part:{sessionID,messageID:"msg_"+sessionID,type:"tool",...fields}});
const hidden=[{type:"text",text:"omitme",synthetic:true},{type:"text",text:"omitme",ignored:true}];
const compaction={type:"compaction",auto:true};
await chat(main,"msg_real",[{type:"text",text:"Verify "},...hidden,compaction,
  {type:"text",text:"omitme",sessionID:undefined,messageID:undefined},{type:"text",text:"this."}]);
await chat(main,"msg_pending",hidden);
await bind(main);
await assistant(main,"msg_real");
await chat(main,"msg_auto",hidden);
await chat(main,"msg_flagged",[{type:"text",text:"omitme"}],{synthetic:true});
await chat(main,"msg_missing",[{...hidden[0],sessionID:undefined,messageID:undefined}]);
await chat(main,"msg_compact",[...hidden,compaction]);
await chat(main,"msg_compact_only",[compaction]);
await chat(main,"msg_unrelated",[{type:"text",text:"omitme",sessionID:"ses_other"}]);
for(const child of ["ses_child","ses_late"]){
  await part(main,{id:child,tool:"task",state:{status:"running",metadata:{parentSessionId:main,sessionId:child}}});
  if(child==="ses_child")await bind(child,main);
  await chat(child,"msg_task",hidden);
  if(child==="ses_late")await bind(child,main);
  await assistant(child,"msg_task");
  await event(child,"session.idle");
}
await part(main,{id:"test",tool:"bash",state:{status:"completed",input:{command:"node --check model.js"},metadata:{exit:1}}});
await part(main,{type:"text",text:"Checked."});
await event(main,"session.idle");
await chat("ses_file","msg_background",hidden);
await bind("ses_file");
await chat("ses_file","msg_legacy");
await chat("ses_file","msg_attachment",[{type:"file"}]);
await chat("ses_file","msg_file",[{type:"file"},...hidden]);
await assistant("ses_file","msg_file");
await event("ses_file","session.idle");
""")
        self.assertNotIn('omitme',str(rows))
        main=[row for row in rows if row['session']=='ses_main']
        self.assertEqual([(x['event'],x['turn']) for x in main],[(k,'msg_real') for k in ('start','tool','stop')])
        self.assertEqual(main[0]['prompt'],'Verify this.')
        self.assertTrue(main[-1]['reply'])
        self.assertEqual(r.event('opencode',adapters.hook('opencode',main[1],{}))[2:],('test','node --check exit=1'))
        for sid in ('ses_child','ses_late'):
            child=[row for row in rows if row['session']==sid]
            self.assertEqual([x['event'] for x in child],['start','stop'])
            self.assertEqual((child[0]['parent'],child[0]['parentTurn']),('ses_main','msg_real'))
            self.assertNotIn('prompt',child[0])
        self.assertEqual([(x['event'],x['turn']) for x in rows if x['session']=='ses_file'],
                         [('start','msg_legacy'),('interrupt','msg_legacy'),('start','msg_attachment'),
                          ('interrupt','msg_attachment'),('start','msg_file'),('stop','msg_file')])
    def test_v2_automatic_inbox_items_do_not_replace_delivered_turn(self):
        rows=self.bridge("""
const location={directory,project:{id:"fixture"}},events=[],sessionID="ses_main",child="ses_child",assistantMessageID="msg_reply";
const emit=(name,fields)=>events.push({type:"session."+name,location,data:{sessionID,assistantMessageID,...fields}});
function deliver(inboxID,item,id=sessionID){
  emit("inbox.enqueued",{sessionID:id,inboxID,item});
  emit("inbox.delivered",{sessionID:id,inboxID});
}
deliver("msg_real",{type:"user",payload:{text:"Verify this."}});
emit("step.started");
emit("tool.input.started",{id:"delegate",name:"subagent"});
emit("tool.progress",{id:"delegate",metadata:{sessionID:child}});
emit("inbox.enqueued",{sessionID:child,inboxID:"msg_late",item:{type:"user",ignored:true}});
deliver("msg_child",{type:"user",synthetic:true,payload:{text:"omitme"}},child);
emit("step.started",{sessionID:child});
emit("inbox.delivered",{sessionID:child,inboxID:"msg_late"});
emit("step.ended",{sessionID:child,finish:"stop"});
emit("tool.input.started",{id:"check",name:"shell"});
emit("tool.called",{id:"check",input:{command:"node --check model.js"}});
emit("step.started");
deliver("msg_system",{type:"system",payload:{text:"omitme"}});
deliver("msg_auto",{type:"user",payload:{text:"omitme",synthetic:true}});
deliver("msg_ignored",{type:"user",ignored:true,payload:{text:"omitme"}});
const overlap={assistantMessageID:"msg_other"};
emit("step.started",overlap);
emit("tool.input.started",{...overlap,id:"check",name:"shell"});
emit("tool.called",{...overlap,id:"check",input:{command:"node --check other.js"}});
emit("tool.success",{...overlap,id:"check",metadata:{exit:9}});
emit("step.ended",{...overlap,finish:"stop"});
emit("tool.success",{id:"check",metadata:{exit:0}});
emit("step.ended",{finish:"tool-calls"});
const next={assistantMessageID:"msg_next"};
emit("step.started",{...next,model:{id:"gpt-5"}});
emit("step.ended",{...next,finish:"tool-calls"});
emit("tool.input.started",{...next,id:"retry",name:"shell"});
emit("tool.called",{...next,id:"retry",input:{command:"node --check model.js"}});
emit("step.started",{assistantMessageID:"msg_done",model:{id:"gpt-6"}});
emit("tool.success",{...next,id:"retry",metadata:{exit:1}});
emit("text.ended",{assistantMessageID:"msg_done",text:"Checked."});
emit("step.ended",{assistantMessageID:"msg_done",finish:"stop"});
deliver("msg_file",{type:"user",payload:{files:[{name:"demo.js"}]}},"ses_file");
emit("step.started",{sessionID:"ses_file"});
emit("step.ended",{sessionID:"ses_file",finish:"stop"});
const session={get:({sessionID:id})=>({id,projectID:location.project.id,location,parentID:id===child?sessionID:undefined})};
const dispose=attachV2({location,session,event:{subscribe:()=>events}},directory);
await dispose();
""")
        self.assertNotIn('omitme',str(rows))
        main=[x for x in rows if x['session']=='ses_main']
        self.assertEqual([(x['event'],x['turn']) for x in main],[(k,'msg_real') for k in ('start','tool','tool','stop')])
        self.assertEqual(main[0]['prompt'],'Verify this.')
        self.assertEqual([x['code'] for x in main[1:-1]],[0,1])
        self.assertEqual((main[2]['model'],main[-1]['model']),('gpt-5','gpt-6'))
        self.assertTrue(main[-1]['reply'] and main[-1]['background'])
        child=[x for x in rows if x['session']=='ses_child']
        self.assertEqual([(x['event'],x['turn']) for x in child],[('start','msg_child'),('stop','msg_child')])
        self.assertEqual((child[0]['parent'],child[0]['parentTurn']),('ses_main','msg_real'))
        self.assertEqual([(x['event'],x['turn']) for x in rows if x['session']=='ses_file'],
                         [('start','msg_file'),('stop','msg_file')])
    def install_db(self):
        self.path=self.org.roots(r)['opencode']
        self.path.parent.mkdir(parents=True,exist_ok=True)
        test_trace_samples.opencode_db(self.path,self.sid,r.ROOT)
        r.record('opencode',self.event(prompt='Check the parser in demo.js and explain.'))
        r.record('opencode',self.event('stop',reply=True))
        self.link,=r.extension('share').closed_sessions(r)
        self.read=lambda:self.adapter.read(r,self.link,self.path,r.accepts_directory)
    def test_project_install_consent_collision_and_rollback(self):
        self.assertFalse(adapters.enabled('opencode',{}))
        cfg=dict(r.CFG,codex=False)
        path=r.ROOT/'.opencode/plugins/trailhistory.js'
        with contextlib.ExitStack() as tx:
            hooks.update(cfg,r.BASE/'recorder.py',tx)
            self.assertTrue(path.is_file())
            self.assertNotIn(str(self.home),path.read_text())
            self.assertNotIn(str(r.ROOT),path.read_text())
            with self.assertRaises(ValueError):hooks.update(cfg,r.BASE/'recorder.py',tx)
            hooks.update(cfg,r.BASE/'recorder.py',tx,True)
            self.assertFalse(path.exists())
        self.assertFalse(path.parent.exists())
        path.parent.mkdir(parents=True)
        path.write_text('other plugin')
        with self.assertRaises(ValueError),contextlib.ExitStack() as tx:hooks.update(cfg,r.BASE/'recorder.py',tx)
        with contextlib.ExitStack() as tx:hooks.update(cfg,r.BASE/'recorder.py',tx,True)
        self.assertEqual(path.read_text(),'other plugin')
    def test_native_child_binds_actual_invoking_turn(self):
        for turn in ('msg_first','msg_second'):
            r.record('opencode',self.event(turn=turn,prompt='Check the parser.',model='gpt-5'))
        child=self.event(sid='ses_child',turn='msg_child',parent=self.sid,parentTurn='msg_first',
                         prompt='omitme',_model='gpt-6',model='omitme',_launcher='fake')
        self.assertNotIn('omitme',str(child))
        r.record('opencode',child)
        parent=r.turn_key('opencode',self.sid,'msg_first')
        link=r.relationship(r.event('opencode',child)[1])
        self.assertEqual((link['mode'],link['edge'],link['parent_round']),('subagent','native',parent))
        self.assertEqual(r.relationship(parent)['reported_model'],'gpt-5')
        self.assertNotIn('omitme',r.git('log','--format=%B','main'))
        missing=self.event(sid='ses_orphan',parent=self.sid,turn='msg_child2')
        r.record('opencode',missing)
        self.assertFalse(r.relationship(r.event('opencode',missing)[1])['parent_round'])
    def test_event_fields_and_custom_db(self):
        tool=self.event('tool',tool='bash',command='node --check model.js',code=1,output='omitme',reasoning='omitme')
        self.assertNotIn('omitme',str(tool))
        self.assertEqual(r.event('opencode',tool)[2:],('test','node --check exit=1'))
        for args in (dict(event='other'),dict(event='start',session='ses_../bad'),
                     dict(event='start',session='ses_good',turn='../x'),dict(event='tool',tool='read')):
            with self.assertRaises(ValueError):adapters.hook('opencode',args,{})
        for env in ({'XDG_DATA_HOME':'/other'},{'OPENCODE_DB':'custom.db'}):
            data=adapters.hook('opencode',dict(event='start',cwd=self.cwd,project=self.cwd,session=self.sid,turn='msg_a'),env)
            self.assertEqual(self.org.reference(r,'opencode',data),{})
    def test_selected_session_only_and_wal(self):
        self.install_db()
        self.assertEqual(self.adapter.resolve(r,self.link,r.accepts_directory),self.path)
        _,sha,data=self.read()
        self.assertNotIn(b'omitme',data)
        self.assertIn(b'The parser passed.',data)
        self.assertEqual([json.loads(row)['message']['role'] for row in data.splitlines()[1:]],
                         ['user','assistant','tool','assistant'])
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('pragma journal_mode=WAL').fetchone()[0],'wal')
            db.execute("UPDATE message SET data='other' WHERE session_id='other'")
            db.commit()
            self.assertEqual(sha,self.read()[1])
            db.execute("UPDATE part SET data=replace(data,'passed','failed') WHERE session_id=?",(self.sid,))
            db.commit()
            self.assertEqual(self.adapter.resolve(r,self.link,r.accepts_directory),self.path)
            _,changed,text=self.read()
            self.assertNotEqual(sha,changed)
            self.assertIn(b'The parser failed.',text)
        self.assertEqual(self.read()[1],changed)
    def test_unknown_schemas_incomplete_or_cross_project_rejected(self):
        self.install_db()
        raw=self.path.read_bytes()
        for sql in ("UPDATE session SET parent_id='other'", "UPDATE session SET directory='other'",
                    "UPDATE session SET version='2.0.0'","UPDATE session SET revert='{}'",
                    "INSERT INTO session_message VALUES ('a','ses_fixture')","DROP INDEX parts",
                    "DELETE FROM message WHERE id='msg_003'","UPDATE part SET data='{}' WHERE id='prt_21'",
                    "UPDATE message SET data=replace(data,'msg_001','msg_999') WHERE id='msg_003'",
                    "UPDATE message SET data=replace(data,'stop','length') WHERE id='msg_003'"):
            with self.subTest(sql=sql):
                self.path.write_bytes(raw)
                with contextlib.closing(sqlite3.connect(self.path)) as db:
                    db.execute(sql)
                    db.commit()
                with self.assertRaises(ValueError):self.read()
        self.path.write_bytes(raw)
        self.link['round']='d'*10
        with self.assertRaises(ValueError):self.read()
    def test_patch_is_a_single_scoped_edit_without_file_content(self):
        names=['model.js','pair-lab/maker.gd','model.js']
        event=self.event('tool',tool='apply_patch',paths=names,input='omitme')
        self.assertTrue(r.scope.accepts(r,event))
        self.assertEqual(r.event('opencode',event)[2],'edit')
        self.assertEqual(r.extension('associations').edit_targets(event),{r.ROOT/name for name in names})
        self.assertNotIn('omitme',str(event))
        outside=self.event('tool',tool='apply_patch',paths=names+['../other.js'])
        self.assertFalse(r.scope.accepts(r,outside))
        for paths in ([],['model.js']*129,[None]):
            with self.assertRaises(ValueError):self.event('tool',tool='apply_patch',paths=paths)
    def test_unexamined_user_input_does_not_allow_whole_session_sharing(self):
        for schema in (1,2):
            sid='ses_absent'+str(schema)
            r.record('opencode',self.event(sid=sid,schema=schema))
            r.record('opencode',self.event('stop',sid=sid,schema=schema,reply=True))
            r.record('opencode',self.event(sid=sid,turn='msg_next',schema=schema,prompt='Check the parser.'))
            r.record('opencode',self.event('stop',sid=sid,turn='msg_next',schema=schema,reply=True))
        skipped={}
        self.assertFalse(r.extension('share').closed_sessions(r,skipped))
        self.assertEqual(skipped['opencode'],dict(withheld=2))
    def test_v2_actual_rows_and_synthetic_background_are_distinct(self):
        path=self.org.roots(r)['opencode']
        path.parent.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.executescript("""
              CREATE TABLE session_v2(id TEXT PRIMARY KEY,directory,parent_id,version,workspace_id,time_archived,time_compacting,
                  revert,fork_session_id,fork_boundary,time_suspended,time_busy,time_idle,idle_outcome);
              CREATE TABLE session_message(id TEXT PRIMARY KEY,session_id,seq,type,data);
              CREATE UNIQUE INDEX messages ON session_message(session_id,seq);
              CREATE TABLE session_part(session_id,message_id,ordinal,type,call_id,data);
              CREATE INDEX parts ON session_part(session_id,message_id,ordinal);
            """)
            db.execute("INSERT INTO session_v2 VALUES (?,?,NULL,'2.6.7',NULL,NULL,NULL,NULL,NULL,NULL,NULL,2,9,'succeeded')",
                       (self.sid,self.cwd))
            for n,(role,body) in enumerate([('user',dict(text='Check the parser.',files=[])),
                         ('assistant',dict(finish='tool-calls',content=[],time=dict(completed=5))),
                         ('assistant',dict(finish='stop',content=[],time=dict(completed=7))),
                         ('idle',dict(outcome='succeeded'))],1):
                db.execute("INSERT INTO session_message VALUES (?,?,?,?,?)",('msg_00'+str(n),self.sid,n*3,role,json.dumps(body)))
            tool=dict(type='tool',id='test',name='shell',state=dict(input=dict(command='node --check demo.js'),
                      status='completed',content=[dict(type='text',text='All good')],metadata=dict(excluded='omitme')))
            for mid,i,p in [('msg_002',0,tool),('msg_003',0,dict(type='reasoning',text='omitme')),
                            ('msg_003',1,dict(type='text',text='Parser passed.'))]:
                db.execute("INSERT INTO session_part VALUES (?,?,?,?,?,?)",(self.sid,mid,i,p['type'],p.get('id'),json.dumps(p)))
            db.commit()
        r.record('opencode',self.event(schema=2,prompt='Check the parser.'))
        r.record('opencode',self.event('stop',schema=2,reply=True))
        link,=r.extension('share').closed_sessions(r)
        self.assertEqual(self.adapter.resolve(r,link,r.accepts_directory),path)
        def read():return self.adapter.read(r,link,path,r.accepts_directory)[2]
        text=read()
        self.assertIn(b'All good',text)
        self.assertIn(b'Parser passed.',text)
        self.assertNotIn(b'omitme',text)
        raw=path.read_bytes()
        for sql in ("UPDATE session_v2 SET fork_session_id='other'","UPDATE session_v2 SET time_idle=NULL",
                    "UPDATE session_message SET type='synthetic' WHERE seq=3","UPDATE session_part SET ordinal=4 WHERE ordinal=1",
                    "UPDATE session_part SET call_id='bad' WHERE type='tool'","DELETE FROM session_message WHERE type='idle'",
                    "UPDATE session_part SET data=replace(data,'shell','subagent') WHERE type='tool'",
                    "UPDATE session_message SET data=json_set(data,'$.ignored',1) WHERE type='user'",
                    "UPDATE session_part SET data=json_set(data,'$.ignored',1) WHERE type='tool'",
                    "UPDATE session_part SET data=json_set(data,'$.state.content[0].synthetic',1) WHERE type='tool'"):
            with self.subTest(sql=sql):
                path.write_bytes(raw)
                with contextlib.closing(sqlite3.connect(path)) as db:
                    db.execute(sql)
                    db.commit()
                with self.assertRaises(ValueError):read()
        for turn in ('msg_005','msg_006'):
            r.record('opencode',self.event(turn=turn,schema=2,prompt='Check again.'))
            r.record('opencode',self.event('stop',turn=turn,schema=2,reply=True,background=turn=='msg_005'))
            skipped={}
            self.assertFalse(r.extension('share').closed_sessions(r,skipped))
            self.assertEqual(skipped['opencode'],dict(background=1))
    def test_exact_invocation_and_conflicting_or_revoked_grants(self):
        ticket='25daf3cf-021b-41e1-9191-f25212e74b19'
        env=dict(DSH_SESSION_ID='main_dsh',DSH_TRAIL_CALL=ticket)
        def child(session,extra=None):
            return adapters.hook('opencode',dict(event='start',cwd=self.cwd,project=self.cwd,
                                 session=session,turn='msg_test',prompt='Check the parser.'),env|(extra or {}))
        parent=dict(cwd=self.cwd,session_id='main_dsh',turn_id=8)
        r.record('deepseek',dict(parent,hook_event_name='UserPromptSubmit',prompt='Verify parser handling.'))
        r.record('deepseek',dict(parent,hook_event_name='PreToolUse',tool_name='bash',tool_use_id=ticket))
        item=child('ses_dshchild')
        r.record('opencode',item)
        task=r.turn_key('opencode','ses_dshchild','msg_test')
        link=r.relationship(task)
        self.assertEqual((link['edge'],link['mode'],link['parent_agent']),('call','terminal-child','deepseek'))
        self.assertEqual(link['parent_round'],r.turn_key('deepseek','main_dsh',8))
        self.assertNotIn(ticket,r.git('log','--format=%B','main'))
        other=child('ses_other',dict(CODEX_THREAD_ID='other',CODEX_TOOL_CALL_ID='call_from_codex'))
        self.assertFalse(other['_call'])
        wrong=adapters.hook('codex',dict(parent),{'TRAILHISTORY_OC_CALL':'claude:'+('a'*32)+':'+ticket})
        self.assertFalse(wrong.get('_call'))
        with patch.dict(r.CFG,deepseek=False):
            r.record('opencode',child('ses_revoked'))
            self.assertFalse(r.relationship(r.turn_key('opencode','ses_revoked','msg_test')).get('pending_call'))
    def test_unbound_project_and_changed_hook(self):
        raw=dict(event='start',session=self.sid,turn='msg_002',cwd=self.cwd,project=str(r.ROOT.parent))
        projects=r.extension('projects')
        with patch.object(r,'record') as write:
            projects.deliver(r,adapters,'opencode',raw)
            write.assert_not_called()
            projects.deliver(r,adapters,'opencode',dict(raw,project=self.cwd))
            write.assert_called_once()
        with contextlib.ExitStack() as tx:
            hooks.update(dict(r.CFG,codex=False),r.BASE/'recorder.py',tx)
            state=lambda:r.extension('client_check').hook_state(r,hooks,'opencode')
            self.assertEqual(state(),'missing')
            runtime=r.BASE/'opencode.mjs'
            runtime.write_bytes(r.extension('opencode_plugin').BRIDGE)
            self.assertEqual(state(),'configured')
            runtime.write_bytes(b'changed')
            self.assertEqual(state(),'changed')
