"""Queue real recorder events against disposable client files, no account."""
import secrets,sqlite3,time,unittest
from contextlib import closing
from unittest.mock import patch
import recorder as r,test_discussion as codex,test_discussion_clients as clients,test_trace_samples as samples

class Auto(unittest.TestCase):
    def setUp(self):
        self.f=clients.Clients()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.v=r.extension('vault_store')
        self.jobs=r.extension('vault_jobs')
        self.pw=secrets.token_hex(16)
        self.now=int(time.time()*1000)
        self.ask='Check the parser test and explain the result.'
        self.answer='I checked the parser and verified the result.'
    def enable(self):
        self.v.create(r,self.pw,automatic=True,approved=True)
    def setup_reader(self,agent,mode=None,**extra):
        f=self.f
        mode=mode or ('kimi-cli' if agent=='kimi' else 'app-cli')
        f.path=f.roots[mode]/'sessions'/'wd_1'/f.sid/'agents/main/wire.jsonl' if agent=='kimi' else f.roots[agent]
        f.path.parent.mkdir(parents=True)
        ref=dict(kind=agent,cwd='.',since=self.now)
        if agent=='kimi':
            rows=samples.kimi_wire(r.ROOT)
            rows[3]['time']=int(time.time()*1000)
            f.path.write_bytes(samples.encoded(rows))
            ref.update(kind=mode,relative=f.path.relative_to(f.roots[mode]).as_posix())
        else:
            samples.zcode_db(f.path,f.sid,r.ROOT)
            now=int(time.time()*1000)
            with closing(sqlite3.connect(f.path)) as db,db:
                db.execute('UPDATE turn_usage SET started_at=?,completed_at=?',(now,now+1))
        info=f.path.stat()
        ref.update(identity=[info.st_dev,info.st_ino])
        r.write(r.HOME/'sources.enabled',{agent:self.now})
        data=dict(_original=ref,session_origin=mode,turn_id='0' if agent=='kimi' else 'q',session_id=f.sid,
                  cwd=str(r.ROOT),event_ms=int(time.time()*1000))
        return dict(data,**extra)
    def send(self,agent,data,prompt=None):
        r.record(agent,dict(data,prompt=prompt or self.ask,hook_event_name='UserPromptSubmit'),metadata_only=True)
        r.record(agent,dict(data,hook_event_name='Stop'),metadata_only=True)
    def drain(self,offset=60):
        return self.jobs.run_one(r,int(time.time())+offset)
    def test_claude_stop_waits_for_final_reply_after_progress_and_tool(self):
        self.enable()
        f=self.f
        path=f.roots['claude']/'project'/(f.sid+'.jsonl')
        path.parent.mkdir(parents=True)
        def send(event,**extra):
            data=dict(cwd=str(r.ROOT),session_id=f.sid,prompt_id='q',transcript_path=str(path),
                      hook_event_name=event,**extra)
            row=r.extension('adapters').hook('claude',data,{})
            self.assertNotIn('last_assistant_message',row)
            r.record('claude',row,metadata_only=True)
        def msg(role,uid,parent,content):
            return dict(type=role,sessionId=f.sid,cwd=str(r.ROOT),promptId='q',uuid=uid,parentUuid=parent,
                        message=dict(role=role,content=content))
        progress='I am still running checks.'
        rows=[msg('user','u',None,self.ask),
              msg('assistant','a','u',[dict(type='text',text=progress),dict(type='tool_use')]),
              msg('user','t','a',[dict(type='tool_result',content='not part of the visible reply')])]
        path.write_bytes(samples.encoded(rows))
        send('UserPromptSubmit',prompt=self.ask)
        send('Stop',last_assistant_message=self.answer)
        self.assertEqual(self.drain(),'retry')
        self.assertFalse(self.v.entries(r))
        with path.open('ab') as out:out.write(samples.encoded([msg('assistant','done','t',self.answer)]))
        self.assertEqual(self.drain(300),'saved')
        uid,=self.v.entries(r)
        self.assertEqual(self.v.restore(r,uid['uid'],self.pw)['rows'],
                         [['user',self.ask],['assistant',progress],['assistant',self.answer]])

    def test_automatic_backup_survives_log_move_and_db_removal(self):
        self.enable()
        for agent,mode in [('kimi','kimi-cli'),('zcode','app-cli')]:
            with self.subTest(agent=agent):
                data=self.setup_reader(agent,mode)
                self.send(agent,data)
                self.assertEqual(self.v.status(r)['queued'],1)
                r.record(agent,dict(data,hook_event_name='Stop'),metadata_only=True)
                with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r.extension('share'),'cli',side_effect=AssertionError):
                    self.assertEqual(self.drain(),'saved')
                self.assertEqual(self.v.status(r)['queued'],0)
                if agent=='kimi':
                    self.f.path.rename(self.f.path.with_suffix('.away'))
                    self.f.path.write_text('other',encoding='utf-8')
                else:self.f.path.unlink()
                uid=next(x['uid'] for x in self.v.entries(r) if x['agent']==agent)
                (r.HOME/'sources.enabled').unlink()
                recovered=self.v.restore(r,uid,self.pw)
                self.assertEqual(recovered['rows'],[['user',self.ask],['assistant',self.answer]])
    def test_no_scans_if_off_and_no_late_enrollment(self):
        data=self.setup_reader('kimi','kimi-app')
        with patch.object(self.v,'settings',side_effect=AssertionError):
            r.record('kimi',dict(data,prompt=self.ask,hook_event_name='UserPromptSubmit'),metadata_only=True)
        self.enable()
        r.record('kimi',dict(data,hook_event_name='Stop'),metadata_only=True)
        self.assertEqual(self.v.status(r)['queued'],0)
        self.send('kimi',dict(data,turn_id='2',event_ms=self.now-100))
        self.send('kimi',dict(data,turn_id='3',event_ms=int(time.time()*1000)),prompt='不要备份这条讨论')
        self.assertEqual(self.v.status(r)['queued'],0)
    def test_replaced_or_revoked_source_never_saved(self):
        self.enable()
        data=self.setup_reader('kimi','kimi-app')
        self.send('kimi',data)
        p=self.f.path
        blob=p.read_bytes()
        p.rename(p.with_suffix('.moved'))
        p.write_bytes(blob)
        self.assertNotEqual(self.drain(),'saved')
        (r.HOME/'sources.enabled').unlink()
        with patch.object(r.extension('client_dialogue'),'read',side_effect=AssertionError):
            self.drain(200)
        self.assertEqual(self.v.status(r)['queued'],0)
        self.assertFalse(self.v.entries(r))
    def test_revocation_during_read_prevents_commit(self):
        self.enable()
        data=self.setup_reader('zcode')
        self.send('zcode',data)
        api=r.extension('client_dialogue')
        original=api.read
        def revoke(*args):
            result=original(*args)
            self.v.configure(r,automatic=False)
            return result
        with patch.object(api,'read',side_effect=revoke) as called:
            self.assertNotEqual(self.drain(),'saved')
            called.assert_called_once()
        self.assertFalse(self.v.entries(r))
    def test_wait_then_restart_if_temporarily_missing(self):
        self.enable()
        data=self.setup_reader('kimi','kimi-app')
        self.send('kimi',data)
        p=self.f.path
        moved=p.rename(p.with_suffix('.away'))
        self.assertEqual(self.drain(),'retry')
        self.assertFalse(self.v.entries(r))
        moved.rename(p)
        self.assertEqual(self.drain(300),'saved')
        self.assertEqual(len(self.v.entries(r)),1)
    def test_manual_selection_rechecks_same_authorized_span(self):
        self.v.create(r,self.pw,approved=True)
        self.f.conversation()
        reader=self.f.reader()
        page=reader.preview(approved=True)
        with self.assertRaises(ValueError):reader.backup(page,1,1)
        uid=reader.backup(page,1,1,approved=True)
        self.f.rows[-1]['message']['content']='substitute'
        self.f.write()
        with self.assertRaises(ValueError):reader.backup(page,0,1,approved=True)
        self.f.path.unlink()
        self.assertEqual(self.v.restore(r,uid,self.pw)['rows'],[['assistant',self.f.reply]])
        self.assertFalse(reader.saved)

    def test_crash_after_commit_cannot_resurrect_a_removed_copy(self):
        self.enable()
        self.send('kimi',self.setup_reader('kimi'))
        seal=self.v.seal
        def crash(*a,**kw):
            seal(*a,**kw)
            raise SystemExit()
        with patch.object(self.v,'seal',side_effect=crash):
            with self.assertRaises(SystemExit):self.drain()
        self.v.remove(r,self.v.entries(r)[0]['uid'],self.pw,approved=True)
        self.assertEqual(self.drain(300),'idle')
        self.assertFalse(self.v.entries(r))

    def test_interrupted_closure_retried_on_repeated_stop(self):
        self.enable()
        data=self.setup_reader('kimi')
        r.record('kimi',dict(data,prompt=self.ask,hook_event_name='UserPromptSubmit'),metadata_only=True)
        with patch.object(self.jobs,'enqueue',side_effect=SystemExit):
            with self.assertRaises(SystemExit):r.record('kimi',dict(data,hook_event_name='Stop'),metadata_only=True)
        r.record('kimi',dict(data,hook_event_name='Stop'),metadata_only=True)
        self.assertEqual(self.drain(),'saved')

    def test_malformed_record_does_not_starve_other_queued_turns(self):
        self.enable()
        self.send('kimi',self.setup_reader('kimi'))
        self.send('zcode',self.setup_reader('zcode'))
        r.write(r.HOME/'sources.enabled',dict(kimi=self.now,zcode=self.now))
        with patch.object(self.jobs,'_messages',side_effect=AttributeError('bad data')):
            self.assertEqual(self.drain(),'retry')
        self.assertEqual(self.drain(),'saved')
        self.assertEqual(len(self.v.entries(r)),1)

    def bridge_prompt(self):
        self.enable()
        f=self.f
        f.path=f.roots['deepseek'].parent.parent/f.org.deepseek_project_key(str(r.ROOT))/f.sid/'session.v4.jsonl'
        f.path.parent.mkdir(parents=True)
        f.path.write_bytes(samples.encoded(samples.sample('deepseek',f.sid,str(r.ROOT))))
        data=dict(session_id=f.sid,turn_id='1',cwd=str(r.ROOT),_profile='headless')
        r.record('deepseek',dict(data,hook_event_name='UserPromptSubmit',
                 prompt='Check the failing parser test and report what changed.'),metadata_only=True)
        self.assertTrue(r.relationship(r.turn_key('deepseek',f.sid,'1')).get('backup_scope'))
        return data

    def test_worker_sees_new_bridge_permission_without_a_restart(self):
        access=r.extension('client_access')
        access.clients(r,['--disable','deepseek'])
        previous=dict(r.CFG)
        access.clients(r,['--enable','deepseek'])
        data=self.bridge_prompt()
        r.record('deepseek',dict(data,hook_event_name='Stop'),metadata_only=True)
        self.assertEqual(self.v.status(r)['queued'],1)
        with patch.object(r,'CFG',previous):
            self.assertEqual(self.drain(),'saved')
            self.assertFalse(r.CFG['deepseek'])
        item,=self.v.entries(r)
        self.assertEqual(self.v.restore(r,item['uid'],self.pw)['rows'][-1],
                         ['assistant','Ran the parser test. It passed after the follow-up change.'])

    def test_disabled_bridge_stays_revoked_after_reenable(self):
        data=self.bridge_prompt()
        for flag in ('--disable','--enable'):
            r.extension('client_access').clients(r,[flag,'deepseek'])
        r.record('deepseek',dict(data,hook_event_name='Stop'),metadata_only=True)
        self.assertNotEqual(self.drain(),'saved')
        self.assertFalse(self.v.entries(r))

    def test_corrupt_job_cannot_starve_next_turn(self):
        self.enable()
        self.send('kimi',self.setup_reader('kimi'))
        with self.v.database(r,write=True) as db:
            db.execute('INSERT INTO jobs (turn,at,tries) VALUES (?,0,0)',('a'*10,))
        self.assertNotEqual(self.drain(),'saved')
        self.assertEqual(self.drain(),'saved')
        self.assertEqual(self.v.status(r)['queued'],0)

class Codex(unittest.TestCase):
    def setUp(self):
        self.f=codex.Discussion()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.v=r.extension('vault_store')
        self.jobs=r.extension('vault_jobs')
        self.passphrase=secrets.token_hex(16)
        self.v.create(r,self.passphrase,approved=True,automatic=True)
    def test_delayed_prompt_before_scope_revision_never_arms_a_backup(self):
        f=self.f
        cutoff=self.v.settings(r)['since']+100
        data=dict(session_id=f.sid,turn_id='late',cwd=str(r.ROOT),transcript_path=str(f.file))
        r.record('codex',dict(data,prompt='Check parser',hook_event_name='UserPromptSubmit'),metadata_only=True)
        link=r.relationship(r.fingerprint(f.sid+'|late'))
        self.assertIn('backup_scope',link)
        link.pop('backup_scope')
        with patch.dict(r.CFG,scope_since=cutoff):
            self.jobs.arm(r,link,dict(event_ms=cutoff-1),cutoff+1)
            self.assertNotIn('backup_scope',link)
            self.jobs.arm(r,link,dict(event_ms=cutoff),cutoff+1)
            self.assertIn('backup_scope',link)
    def test_native_codex_exact_completed_round_only(self):
        f=self.f
        f.start=time.time()
        f.say('user','Unrelated prompt','other')
        f.say('assistant','Unrelated reply','other')
        data=dict(session_id=f.sid,turn_id='new-turn',cwd=str(r.ROOT),transcript_path=str(f.file))
        ask='Check parser behavior'
        r.record('codex',dict(data,prompt=ask,hook_event_name='UserPromptSubmit'),metadata_only=True)
        f.say('user',ask,turn='new-turn')
        f.row('response_item',dict(type='reasoning',content='private'))
        f.say('assistant','Tests passed.',turn='new-turn')
        r.record('codex',dict(data,hook_event_name='Stop'),metadata_only=True)
        with patch.object(r,'git',side_effect=AssertionError):
            self.assertEqual(self.jobs.run_one(r,int(time.time())+60),'saved')
        record=self.v.restore(r,self.v.entries(r)[0]['uid'],self.passphrase)
        self.assertEqual(record['rows'],[['user',ask],['assistant','Tests passed.']])
    def test_manual_range_survives_trimmed_or_lost_original(self):
        f=self.f
        f.pair()
        reader=f.reader()
        page=reader.preview(approved=True)
        uid=reader.backup(page,0,1,approved=True)
        f.file.unlink()
        with self.assertRaises(ValueError):reader.backup(page,0,1,approved=True)
        self.assertEqual(self.v.restore(r,uid,self.passphrase)['rows'],[['user','先讨论设计'],['assistant','讨论回复']])

    def test_declining_backup_in_question_protects_separately_selected_reply(self):
        f=self.f
        f.say('user','Do not back this conversation up.')
        f.say('assistant','Not to be copied')
        reader=f.reader()
        page=reader.preview(approved=True)
        self.assertEqual(len(page.rows),2)
        with self.assertRaises(ValueError):reader.backup(page,1,1,approved=True)
        self.assertEqual(self.v.entries(r),[])

    def test_refusing_a_copy_prevents_automatic_enrollment(self):
        self.assertEqual(self.issue(time.time(),question='严禁备份本轮对话。'),'idle')
        self.assertEqual(self.v.status(r)['total'],0)
        self.assertEqual(self.v.status(r)['queued'],0)

    def test_backlog_limits_count_only_the_queued_codex_turn_but_check_later_vetoes(self):
        f=self.f
        with patch.object(self.jobs,'run_one',return_value='waiting'):
            self.issue(time.time())
        for i in range(100):
            turn=f'other-{i}'
            f.row('turn_context',dict(turn_id=turn,cwd=str(r.ROOT)))
            f.say('user','A later request',turn)
            for phase in ['commentary','commentary','final_answer']:f.say('assistant','Other work',turn,phase=phase)
        self.assertEqual(self.jobs.run_one(r,int(time.time())+200),'saved')
        only,=self.v.entries(r)
        self.assertEqual(self.v.restore(r,only['uid'],self.passphrase)['rows'],
                         [['user','Review this piece'],['assistant','Visible answer']])

    def test_stop_with_only_progress_retries_and_manual_auto_count_once(self):
        f=self.f
        f.start=time.time()
        data=dict(session_id=f.sid,turn_id='go',cwd=str(r.ROOT),transcript_path=str(f.file))
        ask='Please test'
        r.record('codex',dict(data,prompt=ask,hook_event_name='UserPromptSubmit'),metadata_only=True)
        f.say('user',ask,'go')
        f.say('assistant','Checking','go',phase='commentary')
        r.record('codex',dict(data,last_assistant_message='Done',hook_event_name='Stop'),metadata_only=True)
        self.assertEqual(self.jobs.run_one(r,int(time.time())+60),'retry')
        f.say('assistant','Done','go',phase='final_answer')
        self.assertEqual(self.jobs.run_one(r,int(time.time())+240),'saved')
        reader=f.reader()
        page=reader.preview(approved=True)
        reader.backup(page,1,1,approved=True)
        self.assertEqual(self.v.status(r)['waiting'],1)

    def issue(self,when,question='Review this piece',reply='Visible answer',*,extra=False,outside=False,stop=None):
        f=self.f
        f.start=when
        data=dict(session_id=f.sid,turn_id='verify',cwd=str(r.ROOT),transcript_path=str(f.file))
        r.record('codex',dict(data,prompt=question,hook_event_name='UserPromptSubmit'),metadata_only=True)
        root=r.ROOT.parent/'another' if outside else r.ROOT
        f.row('turn_context',dict(turn_id='verify',cwd=str(root)))
        f.say('user',question,'verify')
        if extra:f.row('event_msg',dict(type='user_message',message='Do not back up this conversation'))
        f.say('assistant',reply,'verify')
        r.record('codex',dict(data,last_assistant_message=stop or reply,hook_event_name='Stop'),metadata_only=True)
        return self.jobs.run_one(r,int(time.time())+120)

    def test_late_prompt_from_before_approval_cannot_be_imported(self):
        self.assertNotEqual(self.issue(time.time()-20),'saved')
        self.assertFalse(self.v.entries(r))

    def test_turn_context_cannot_cross_projects(self):
        self.assertNotEqual(self.issue(time.time(),outside=True),'saved')
        self.assertFalse(self.v.entries(r))

    def test_unkeyed_veto_in_same_turn_blocks_copy(self):
        self.assertNotEqual(self.issue(time.time(),extra=True),'saved')
        self.assertFalse(self.v.entries(r))

    def test_stop_last_reply_must_match(self):
        self.assertEqual(self.issue(time.time(),stop='Different last answer'),'retry')
        self.assertFalse(self.v.entries(r))

    def test_same_turn_veto_after_selection_is_respected(self):
        f=self.f
        f.pair()
        reader=f.reader()
        page=reader.preview(approved=True)
        f.say('user','不要备份此轮讨论')
        with self.assertRaises(ValueError):reader.backup(page,1,1,approved=True)
        self.assertFalse(self.v.entries(r))

    def test_resume_or_changed_scope_drops_pending_turn(self):
        f=self.f
        for index,change in enumerate(('resume','scope')):
            with self.subTest(change=change):
                f.start=time.time()
                turn='paused'+str(index)
                data=dict(session_id=f.sid,turn_id=turn,cwd=str(r.ROOT),transcript_path=str(f.file))
                r.record('codex',dict(data,prompt='Please test',hook_event_name='UserPromptSubmit'),metadata_only=True)
                f.say('user','Please test',turn)
                f.say('assistant','Not allowed',turn)
                if change=='resume':
                    r.write(r.HOME/'resumed.json',dict(since=int(time.time()*1000)+1))
                else:
                    (r.HOME/'resumed.json').unlink()
                    r.CFG.update(scope=['elsewhere.py'])
                    r.write(r.HOME/'settings.json',r.CFG)
                r.record('codex',dict(data,hook_event_name='Stop'),metadata_only=True)
                with patch.object(self.jobs,'_messages',side_effect=AssertionError):
                    self.assertNotEqual(self.jobs.run_one(r,int(time.time())+60),'saved')
        self.assertFalse(self.v.entries(r))

    def test_linked_excerpt_does_not_expand_to_earlier_session(self):
        f=self.f
        for _ in range(12):
            f.say('user','Previous discussion')
            f.say('assistant','Unrelated reply')
        f.pair()
        reader=f.reader()
        page=reader.preview(approved=True)
        reader.pin(page,len(page.rows)-2,len(page.rows)-1,approved=True)
        page=reader.preview(approved=True,saved=True)
        self.assertEqual(len(page.rows),2)
        with patch.object(r.extension('patch_match'),'seek_time',side_effect=AssertionError):
            # Reopening a byte-limited link must not re-read the entire conversation.
            with self.assertRaises(ValueError):reader.backup(page,1,1,approved=True)
        self.assertFalse(self.v.entries(r))

    def test_legacy_context_never_lends_another_projects_question(self):
        f=self.f
        f.row('turn_context',dict(turn_id='other',cwd=str(r.ROOT.parent/'another')))
        f.row('event_msg',dict(type='user_message',message='In another project'))
        f.row('event_msg',dict(type='agent_message',message='Other answer'))
        f.row('turn_context',dict(turn_id='allowed',cwd=str(r.ROOT)))
        f.row('event_msg',dict(type='agent_message',message='Unrelated reply'))
        f.row('event_msg',dict(type='user_message',message='Inside project'))
        f.row('event_msg',dict(type='agent_message',message='Inside reply'))
        reader=f.reader()
        page=reader.preview(approved=True)
        self.assertEqual([x.text for x in page.rows],['Inside project','Inside reply'])
        self.assertTrue(all(not x.turn and not x.steps for x in page.rows))
        uid=reader.backup(page,0,1,approved=True)
        self.assertEqual(self.v.restore(r,uid,self.passphrase)['rows'][0][1],'Inside project')

    def test_legacy_context_veto_after_answer_blocks_earlier_excerpt(self):
        f=self.f
        f.row('turn_context',dict(turn_id='work',cwd=str(r.ROOT)))
        f.row('event_msg',dict(type='user_message',message='First question'))
        f.row('event_msg',dict(type='agent_message',message='First answer'))
        reader=f.reader()
        page=reader.preview(approved=True)
        self.assertEqual(len(page.rows),2)
        f.row('event_msg',dict(type='user_message',message='Do not back up this conversation'))
        with self.assertRaises(ValueError):reader.backup(page,0,1,approved=True)
        self.assertFalse(self.v.entries(r))

    def test_pause_and_opt_out_wait_until_current_source_reader_closes(self):
        import concurrent.futures,threading
        for command in (['pause'],['prompts','--off']):
            with self.subTest(command=command),concurrent.futures.ThreadPoolExecutor() as pool:
                entered=threading.Event()
                def disable():
                    entered.set()
                    r.command(command)
                with r.lock('readers.lock'):
                    result=pool.submit(disable)
                    self.assertTrue(entered.wait(3))
                    with self.assertRaises(concurrent.futures.TimeoutError):result.result(timeout=.3)
                result.result(timeout=5)

    def test_no_unscoped_legacy_copy_after_seeking_past_context(self):
        f=self.f
        project=str(r.ROOT.parent/'other')
        f.row('turn_context',dict(turn_id='work',cwd=project),stamp=f.start-720)
        for _ in range(500):
            f.row('response_item',dict(type='function_call_output',output='a'*800),stamp=f.start-720)
        f.row('event_msg',dict(type='user_message',message='outside'))
        f.row('event_msg',dict(type='agent_message',message='outside reply'))
        reader=f.reader()
        page=reader.preview(approved=True)
        self.assertEqual(page.rows,())
        # A fresh in-scope context restores visibility without lending
        # the previous outside turn's question to a reply.
        f.row('turn_context',dict(turn_id='next',cwd=str(r.ROOT)))
        f.row('event_msg',dict(type='user_message',message='visible'))
        f.row('event_msg',dict(type='agent_message',message='answer'))
        page=reader.preview(approved=True)
        self.assertEqual([m.text for m in page.rows],['visible','answer'])
        self.assertLess(page.bytes_read,1024**2)
        self.assertTrue(reader.backup(page,0,1,approved=True))

    def test_linked_legacy_excerpt_retains_verified_context_boundary(self):
        f=self.f
        f.say('user','Earlier prompt','other')
        f.row('turn_context',dict(turn_id='work',cwd=str(r.ROOT)))
        f.row('event_msg',dict(type='user_message',message='Visible request'))
        f.row('event_msg',dict(type='agent_message',message='Visible reply'))
        reader=f.reader()
        page=reader.preview(approved=True)
        reader.pin(page,1,2,approved=True)
        self.assertEqual([m.text for m in reader.preview(approved=True,saved=True).rows],
                         ['Visible request','Visible reply'])

    def test_unregistered_turn_in_a_truncated_window_has_no_source_evidence(self):
        f=self.f
        f.row('turn_context',dict(turn_id='elsewhere',cwd=str(r.ROOT.parent/'another')),stamp=f.start-720)
        for _ in range(80):
            f.row('response_item',dict(type='function_call_output',output='x'*4096),stamp=f.start-720)
        f.say('user','Not our question','elsewhere')
        f.say('assistant','Not ours either','elsewhere')
        reader=f.reader()
        page=reader.preview(approved=True)
        self.assertFalse(page.rows)

    def test_adjacent_explicit_turn_within_same_project_can_still_be_linked(self):
        f=self.f
        f.pair()
        f.row('turn_context',dict(turn_id='discuss',cwd=str(r.ROOT)))
        f.say('user','A second question','discuss')
        f.say('assistant','Second answer','discuss')
        reader=f.reader()
        page=reader.preview(approved=True)
        reader.pin(page,2,3,approved=True)
        self.assertEqual([m.text for m in reader.preview(approved=True,saved=True).rows],
                         ['A second question','Second answer'])
