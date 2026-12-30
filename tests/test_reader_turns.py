"""Local readers must validate the selected turn independently of unrelated turns."""
import datetime,json,secrets,sqlite3,time,unittest
from contextlib import closing
from unittest.mock import patch
import recorder as r,test_discussion_clients as clients,test_trace_samples as samples

class Turns(unittest.TestCase):
    def setUp(self):
        self.f=f=clients.Clients()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.api=r.extension('client_dialogue')
        self.ask='Check the parser test and explain the result.'
        self.answer='I checked the parser and verified the result.'

    def read(self,link,span=None,**options):
        with r.lock('readers.lock'):
            return [row.text for row in self.api.read(r,link,span,None,**options).rows]

    def poll(self,agent,turn):
        r.write(r.HOME/'sources.enabled',{agent:100})
        self.reader=r.extension('sources').Reader(r)
        self.reader.poll()
        link=r.relationship(r.turn_key(agent,self.f.sid,turn))
        self.assertEqual(link['prompt_reason'],'stored')
        return link

    def kimi(self,rows):
        base=self.f.roots['kimi-cli']
        folder=base/'sessions/wd_1'/self.f.sid
        self.path=folder/'agents/main/wire.jsonl'
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(samples.encoded([dict(time=500)|row for row in rows]))
        r.write(base/'session_index.jsonl',dict(sessionId=self.f.sid,sessionDir=str(folder),workDir=str(r.ROOT)))
        return self.poll('kimi','0')

    def zcode(self):
        self.path=self.f.roots['zcode']
        self.path.parent.mkdir(parents=True)
        samples.zcode_db(self.path,self.f.sid,r.ROOT)
        return self.poll('zcode','q')

    def test_kimi_interrupt_rejected_at_receipt_and_reread(self):
        rows=samples.kimi_wire(r.ROOT)
        rows[-1]['reason']='interrupted'
        link=self.kimi(rows)
        self.assertTrue(link.get('interrupted'))
        with self.assertRaises(ValueError):self.read(link)

    def test_kimi_hidden_parts_are_not_discussion_or_backup_text(self):
        rows=samples.kimi_wire(r.ROOT)
        rows[3]['input'].append(dict(type='text',text='omit helper request',ignored=True))
        rows.insert(-2,dict(type='context.append_loop_event',agentId='main',event=dict(type='content.part',
                     step=2,turnId=0,part=dict(type='text',text='omit helper reply',synthetic=True))))
        link=self.kimi(rows)
        self.assertEqual(self.read(link),[self.ask,self.answer])
        self.assertEqual(self.read(link,backup=True),[self.ask,self.answer])

    def test_kimi_queued_turn_rechecks_index_conflict_without_rescanning(self):
        vault=r.extension('vault_store')
        vault.create(r,secrets.token_hex(16),automatic=True,approved=True)
        now=int(time.time()*1000)
        link=self.kimi([dict(row,time=now) for row in samples.kimi_wire(r.ROOT)])
        self.assertEqual(vault.status(r)['queued'],1)
        index=self.f.roots['kimi-cli']/'session_index.jsonl'
        conflict=dict(r.read(index),workDir=str(r.ROOT.parent/'other'))
        with patch.object(r.host,'open_source',wraps=r.host.open_source) as opened:
            self.assertEqual(self.read(link),[self.ask,self.answer])
            self.assertNotIn(index,[call.args[0] for call in opened.call_args_list])
            with index.open('ab') as out:out.write(b'\n'+samples.encoded([conflict]))
            self.reader.poll()
            with patch.object(r.host,'read_stable',wraps=r.host.read_stable) as read:
                status=r.extension('vault_jobs').run_one(r,int(time.time())+60)
                self.assertNotEqual(status,'saved')
                read.assert_not_called()
            self.assertEqual([call.args[0] for call in opened.call_args_list].count(index),1)
        self.assertEqual(vault.entries(r),[])

    def test_kimi_index_change_during_read_and_missing_binding(self):
        link=self.kimi(samples.kimi_wire(r.ROOT))
        index=self.f.roots['kimi-cli']/'session_index.jsonl'
        first=r.read(index)
        read=r.host.read_stable
        def moved(*args):
            original=read(*args)
            r.write(index,dict(first,sessionDir=str(self.path.parent/'elsewhere')))
            return original
        with patch.object(r.host,'read_stable',side_effect=moved):
            with self.assertRaises(ValueError):self.read(link)
        with patch.object(r.host,'read_stable',side_effect=AssertionError):
            with self.assertRaises(ValueError):self.read(link)
            index.unlink()
            with self.assertRaises((ValueError,FileNotFoundError)):self.read(link)

    def test_deepseek_local_completion_is_bound_to_the_requested_turn(self):
        f=self.f
        db=f.roots['deepseek']
        f.path=db.parent.parent/f.org.deepseek_project_key(str(r.ROOT))/f.sid/'session.v4.jsonl'
        f.path.parent.mkdir(parents=True)
        f.rows=samples.sample('deepseek',f.sid,str(r.ROOT))
        ask='Check the failing parser test and report what changed.'
        reply='Ran the parser test. It passed after the follow-up change.'
        f.ref=dict(kind='deepseek',cwd='.')
        f.install('deepseek','1','harness',local_launcher='headless',accepted_prompt=self.api.prompt_key(ask))
        interrupted=dict(kind='interrupted')
        f.rows[-1]['data']['reason']=interrupted
        f.write()
        with self.assertRaises(ValueError):self.read(f.link)
        self.assertIn(reply.encode(),r.extension('trace_sources').read(r,f.link,f.path,r.accepts_directory)[2])
        f.rows[-1]['data']['reason']=dict(kind='completed')
        f.rows.append(dict(seq=len(f.rows)-1,type='turn/start',data=dict(turn=2)))
        f.rows.append(dict(seq=len(f.rows)-1,type='turn/end',data=dict(turn=2,reason=interrupted)))
        f.write()
        self.assertEqual(self.read(f.link),[ask,reply])

    def test_kimi_completed_target_between_older_and_active_rounds(self):
        rows=samples.kimi_wire(r.ROOT)
        old=[dict(rows[3],turnId=1,time=10,input='outside permission'),dict(rows[-1],turnId=1,time=20)]
        later=dict(rows[3],turnId=2,time=600,input='in progress')
        mixed=[*rows[:3],*old,*rows[3:],later]
        link=self.kimi(mixed)
        self.assertEqual(self.read(link),[self.ask,self.answer])
        with self.assertRaises(ValueError):
            r.extension('trace_sources').read(r,link,self.path,r.accepts_directory)
        for update in (dict(turnId=0),dict(agentId='child')):
            self.path.write_bytes(samples.encoded([*mixed[:-1],dict(later,**update)]))
            with self.assertRaises(ValueError):self.read(link)
        self.path.write_bytes(samples.encoded([*mixed[:-1],dict(rows[1],workspaceAdditionalDirs=['other'])]))
        with self.assertRaises(ValueError):self.read(link)

    def test_zcode_local_wal_reads_committed_answer_only(self):
        link=self.zcode()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone(),('wal',))
            db.execute("UPDATE part SET data=? WHERE message_id='m3'",(json.dumps(dict(type='text',text='committed')),))
            db.commit()
            db.execute("UPDATE part SET data=? WHERE message_id='m3'",(json.dumps(dict(type='text',text='pending')),))
            self.assertEqual(self.read(link),[self.ask,'committed'])
            with self.assertRaises(ValueError):
                r.extension('trace_sources').read(r,link,self.path,r.accepts_directory)

    def test_zcode_missing_wal_index_and_conflicting_terminal_state(self):
        link=self.zcode()
        wal=self.path.with_name(self.path.name+'-wal')
        shm=self.path.with_name(self.path.name+'-shm')
        wal.write_bytes(b'7\x7f\x06\x82'+bytes(28))
        with self.assertRaises(ValueError):self.read(link)
        self.assertFalse(shm.exists())
        wal.unlink()
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("UPDATE session SET last_outcome='interrupted'")
        with self.assertRaises(ValueError):self.read(link)

    def test_zcode_selected_turn_only_and_current_scope(self):
        link=self.zcode()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE session SET last_outcome='running'")
            db.execute("UPDATE message SET sequence=sequence+1 WHERE session_id=?",(self.f.sid,))
            for key,seq,start,status,end in [('old',0,10,'completed',20),('next',5,600,'running',None)]:
                db.execute('INSERT INTO turn_usage VALUES(?,?,?,?,?,?)',(self.f.sid,key,key,start,status,end))
                raw=json.dumps(dict(role='user',anchor=dict(turnId=key,origin='realUser')))
                db.execute('INSERT INTO message VALUES(?,?,?,?)',(self.f.sid,key,seq,raw))
                db.execute("INSERT INTO part VALUES(?,?,0,'null')",(self.f.sid,key))
            db.commit()
            self.assertEqual(self.read(link),[self.ask,self.answer])
            with self.assertRaises(ValueError):
                r.extension('trace_sources').read(r,link,self.path,r.accepts_directory)
            for sql,undo in (("UPDATE session SET owner_project_path='other'","UPDATE session SET owner_project_path=directory"),
                             ("UPDATE turn_usage SET status='running' WHERE turn_id='q'",
                              "UPDATE turn_usage SET status='completed' WHERE turn_id='q'"),
                             ("UPDATE turn_usage SET started_at=90 WHERE turn_id='q'",
                              "UPDATE turn_usage SET started_at=500 WHERE turn_id='q'"),
                             ("UPDATE message SET sequence=42 WHERE id='m2'","UPDATE message SET sequence=3 WHERE id='m2'"),
                             ("UPDATE session SET parent_id='other'","UPDATE session SET parent_id=NULL")):
                db.execute(sql)
                db.commit()
                with self.assertRaises(ValueError,msg=sql):self.read(link)
                db.execute(undo)
                db.commit()
            self.assertEqual(self.read(link),[self.ask,self.answer])
            r.write(r.HOME/'sources.enabled',dict(zcode=700))
            with self.assertRaises(ValueError):self.read(link)

    def test_zcode_null_part_is_a_local_format_error(self):
        link=self.zcode()
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("UPDATE part SET data='null' WHERE message_id='m3'")
        with self.assertRaises(ValueError):self.read(link)

    def test_gemini_automatic_requires_current_reply(self):
        f=self.f
        f.conversation('gemini')
        link=dict(f.link,backup_scope=['epoch',(f.now+5)*1000,None])
        self.assertEqual(self.read(f.link),[f.ask,f.reply])
        with self.assertRaises(ValueError):self.read(link)
        f.rows[-1]['timestamp']=datetime.datetime.fromtimestamp(f.now+6,datetime.timezone.utc).isoformat()
        f.write()
        self.assertEqual(self.read(link),[f.ask,f.reply])
        with self.assertRaises(ValueError):self.read(dict(link,backup_reply=self.api.prompt_key('different reply')))
        current=dict(link,backup_reply=self.api.prompt_key(f.reply))
        self.assertEqual(self.read(current),[f.ask,f.reply])
        del f.rows[-1]['timestamp']
        f.write()
        with self.assertRaises(ValueError):self.read(link)
        self.assertEqual(self.read(current),[f.ask,f.reply])

    def test_manual_reply_only_still_checks_backup_refusal(self):
        f=self.f
        f.conversation()
        veto='请不要备份本轮对话。'
        f.rows[1]['message']['content']=veto
        f.write()
        f.link['accepted_prompt']=self.api.prompt_key(veto)
        with r.lock('readers.lock'):window=self.api.read(r,f.link,None,None)
        span=dict(identity=window.identity,header=window.header,start=1,end=2)
        self.assertEqual(self.read(f.link,span),[f.reply])
        with self.assertRaises(ValueError):self.read(f.link,span,backup=True)

    def test_claude_tool_progress_cannot_be_the_final_reply_even_without_a_stop_digest(self):
        f=self.f
        f.conversation()
        progress=dict(f.rows[-1],uuid='checking',parentUuid='question',message=dict(role='assistant',
                      content=[dict(type='text',text='Checking.'),dict(type='tool_use')],stop_reason='tool_use'))
        tool=dict(f.rows[-2],parentUuid='checking')
        for suffix in ([progress],[progress,tool]):
            f.path.write_bytes(samples.encoded([f.rows[1],*suffix]))
            with self.assertRaises(ValueError):self.read(f.link)
        f.path.write_bytes(samples.encoded([f.rows[1],progress,tool,f.rows[-1]]))
        self.assertEqual(self.read(f.link),[f.ask,'Checking.',f.reply])
