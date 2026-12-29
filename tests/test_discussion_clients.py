"""Only the selected, authorized turn may appear, independent of draft support."""
import datetime,hashlib,json,sqlite3,time,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_recorder,test_trace_samples as samples

class Clients(unittest.TestCase):
    def setUp(self):
        self.pilot=test_recorder.Pilot()
        self.pilot.setUp()
        self.addCleanup(self.pilot.doCleanups)
        self.home=r.ROOT.parent/'isolated account'
        self.home.mkdir()
        cfg=dict(r.CFG,root=str(r.ROOT),repo='',codex=False,claude=True,gemini=True,opencode=True,deepseek=True)
        for cm in (patch.object(Path,'home',return_value=self.home),patch.multiple(r,BASE=r.HOME,CFG=cfg,REPO='')):
            cm.start();self.addCleanup(cm.stop)
        r.write(r.HOME/'settings.json',cfg)
        (r.HOME/'links').mkdir(exist_ok=True)
        self.org=r.extension('originals')
        self.roots=self.org.roots(r)
        self.api=r.extension('discussion')
        self.sid='ses_discussion'
        self.now=int(time.time())-2
    def install(self,agent,turn,mode='cli',**kw):
        key=r.turn_key(agent,self.sid,turn)
        self.link=dict(agent=agent,session=self.sid,round=key,mode=mode,edge='root',confidence='independent',
                       time=self.now,closed=True,prompt_reason='stored',explicit_turn=agent!='gemini',
                       original=self.ref,**kw)
        self.save()
        self.pilot.f.write_text(agent+' '+turn)
        self.sha=r.snapshot(agent,key,'edit')
    def save(self):
        r.write(r.HOME/'links'/(self.link['round']+'.json'),self.link)
    def reader(self):return self.api.Discussion(r,self.sha)
    def review(self):return self.reader().preview(approved=True)
    def conversation(self,kind='claude'):
        rel={'claude':'project/'+self.sid+'.jsonl',
             'gemini':'project/chats/session-2026-12-01T10-00-'+self.sid[:8]+'.jsonl'}[kind]
        self.path=self.roots[kind]/rel
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.ref=dict(kind=kind,cwd='.',relative=rel)
        self.rows=samples.sample(kind,self.sid,str(r.ROOT))
        self.ask='Check the failing parser test and report what changed.'
        self.reply='Ran the parser test. It passed after the follow-up change.'
        if kind=='claude':
            ask,reply=self.rows
            ask.update(promptId='turn-1',uuid='question',parentUuid=None)
            reply.update(uuid='answer',parentUuid='tool')
            self.rows=[dict(ask,uuid='other',promptId='other',message=dict(role='user',content='omitme')),
                       ask,dict(type='attachment',uuid='attachment',parentUuid='question',attachment='omitme'),
                       dict(ask,uuid='tool',parentUuid='attachment',toolUseResult='omitme',
                            message=dict(role='user',content=[dict(type='tool_result',content='omitme')])),reply]
        else:
            self.rows[1]['content']=[{'text':self.ask}]
            self.rows.insert(1,dict(id='init',type='user',content=[dict(text='<session_context>omitme</session_context>')]))
        for i,line in enumerate(self.rows):
            line['timestamp']=datetime.datetime.fromtimestamp(self.now+i,datetime.timezone.utc).isoformat()
        self.write()
        self.install(kind,'turn-1',accepted_prompt=hashlib.sha256(self.ask.encode()).hexdigest())
    def write(self):
        self.path.write_bytes(samples.encoded(self.rows))
    def check(self,agent,ask,reply):
        with patch.object(Path,'glob',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError),\
             patch.object(r.extension('share'),'cli',side_effect=AssertionError):
            reader=self.reader()
            self.assertEqual(reader.client,agent)
            with self.assertRaises(ValueError):reader.preview()
            with self.assertRaises(ValueError):reader.preview(approved=True,shift=10)
            page=reader.preview(approved=True)
            self.assertEqual([(x.role,x.text) for x in page.rows],[('user',ask),('assistant',reply)])
            self.assertNotIn('omitme',str(page))
            self.assertEqual(page.steps,{} if agent=='gemini' else {reader.number:self.sha})
            reader.pin(page,1,1,approved=True)
            view=r.extension('version_view')
            result=view.archive(r,view.tr('zh'))
            step=next(s for node in result['rows'] for s in node['steps'] if s['id']==self.sha)
            self.assertIn('已关联讨论',step['info'])
            self.assertNotIn(reply,str(result))
            data=(r.HOME/'discussion.json').read_text()
            for token in (self.sid,self.path.name,ask,reply,'omitme',str(self.home)):self.assertNotIn(token,data)
            another=self.reader()
            self.assertEqual(another.preview(approved=True,saved=True).rows,page.rows[1:])
            another.forget()
            self.assertFalse((r.HOME/'discussion.json').exists())
    def test_claude_turn_through_attachments_and_tools(self):
        self.conversation()
        self.check('claude',self.ask,self.reply)
    def test_claude_does_not_join_alternatives_or_detached_turns(self):
        self.conversation()
        reply=self.rows[-1]
        sibling=dict(reply,uuid='alternative',message=dict(role='assistant',content='alternative'))
        self.path.write_bytes(samples.encoded([*self.rows,sibling]))
        with self.assertRaises(ValueError):self.review()
        self.path.write_bytes(samples.encoded([*self.rows[:-1],dict(reply,uuid=None)]))
        with self.assertRaises(ValueError):self.review()
        self.rows[1].pop('cwd')
        self.write()
        with self.assertRaises(ValueError):self.review()
    def test_claude_one_pass_and_no_false_message_timestamps(self):
        self.conversation()
        with patch.object(self.org,'header',side_effect=AssertionError),patch.object(r.host,'read_stable',wraps=r.host.read_stable) as data:
            page=self.review()
            self.assertEqual(data.call_count,1)
        self.assertTrue(all(row.time is None for row in page.rows))
        self.assertEqual(page.bytes_read,self.path.stat().st_size)
    def test_gemini_unique_approved_prompt_is_context_only(self):
        self.conversation('gemini')
        self.check('gemini',self.ask,self.reply)
        self.rows.append(dict(self.rows[2],id='duplicate'))
        self.write()
        with self.assertRaises(ValueError):self.review()
    def test_gemini_patch_removed_answer_or_changed_prompt_cannot_be_revived(self):
        self.conversation('gemini')
        for change in (dict(removeIds=['2']),dict(updates=[dict(id='1',content='changed')])):
            self.path.write_bytes(samples.encoded([*self.rows,{'$patch':change}]))
            with self.assertRaises(ValueError):self.review()
    def test_gemini_unknown_role_edits_and_reused_ids_are_not_inferred(self):
        self.conversation('gemini')
        for extra in ([{'$patch':dict(updates=[dict(id='2',type='user')])}],
                      [{'$patch':dict(removeIds=['2'])},dict(self.rows[-1],content='new')]):
            self.path.write_bytes(samples.encoded([*self.rows,*extra]))
            with self.assertRaises(ValueError):self.review()
    def test_gemini_local_edits_require_review_and_do_not_move_between_turns(self):
        self.conversation('gemini')
        reader=self.reader()
        page=reader.preview(approved=True)
        self.rows.extend([{'$patch':dict(updates=[dict(id='2',content=[dict(text='new')])])},
                          dict(id='3',type='user',content='later'),
                          dict(id='4',type='gemini',content='unrelated')])
        self.write()
        with self.assertRaises(ValueError):reader.pin(page,0,1,approved=True)
        self.assertEqual([row.text for row in self.review().rows],[self.ask,'new'])
    def test_claude_refuses_wrong_project_broken_parent_and_injected_prompt(self):
        self.conversation()
        for change in (dict(cwd=str(r.ROOT.parent)),dict(isSidechain=True),dict(sessionId='other'),
                       dict(parentUuid='other'),dict(parentUuid='unknown')):
            self.path.write_bytes(samples.encoded([*self.rows[:-1],dict(self.rows[-1],**change)]))
            with self.assertRaises(ValueError):self.review()
        for body in ('请别记录这一条', '<task-notification>omitme</task-notification>'):
            self.rows[1]['message']['content']=body
            self.write()
            with self.assertRaises(ValueError):self.review()
    def test_no_reads_during_timeline_and_recheck_after_revocation(self):
        self.conversation()
        with patch.object(r.host,'read_stable',side_effect=AssertionError),patch.object(Path,'glob',side_effect=AssertionError):
            view=r.extension('version_view')
            data=view.archive(r,view.tr('zh'))
            self.assertEqual(data['rows'][0]['steps'][0]['discussion'],'round')
            self.assertNotIn(self.reply,str(data))
            reader=self.reader()
        page=reader.preview(approved=True)
        r.write(r.HOME/'settings.json',dict(r.CFG,claude=False))
        with self.assertRaises(ValueError):reader.pin(page,0,1,approved=True)
        with self.assertRaises(ValueError):reader.preview(approved=True)
        self.assertFalse((r.HOME/'discussion.json').exists())
    def test_same_size_change_to_question_invalidates_saved_reply(self):
        self.conversation()
        reader=self.reader()
        page=reader.preview(approved=True)
        reader.pin(page,1,1,approved=True)
        self.rows[1]['message']['content'][0]['text']=self.ask.replace('test','plan')
        self.write()
        with self.assertRaises(ValueError):reader.preview(approved=True,saved=True)
        reader.forget()
    def test_unfinished_trimmed_or_uncertain_client_fails_closed(self):
        self.conversation()
        orig=self.link.copy()
        for change in (dict(explicit_turn=False),dict(closed=False),dict(mode='subagent'),dict(interrupted=True),
                       dict(prompt_reason='opt_out'),dict(agent='codex'),dict(retrospective=True),
                       dict(edge='call'),dict(edge='unresolved'),dict(accepted_prompt='')):
            self.link=orig|change
            self.save()
            with self.assertRaises(ValueError):self.review()
        self.link=orig
        self.save()
        marker=r.extension('segments')._marker('salt','claude',self.link['round'])
        r.write(r.HOME/'trimmed.json',dict(salt='salt',ignored=[marker]))
        with self.assertRaises(ValueError):self.review()
    def test_reenabled_or_filtered_prompts_are_not_disclosed(self):
        self.conversation()
        for reason in ('disabled','context','credential','private','scanner_unavailable','child','masked','unavailable'):
            self.link['prompt_reason']=reason
            self.save()
            with patch.object(r.host,'read_stable',side_effect=AssertionError):
                with self.assertRaises(ValueError):self.review()
        self.link['prompt_reason']='stored'
        self.save()
        r.write(r.HOME/'prompts.since',dict(ms=self.now*1000))
        with self.assertRaises(ValueError):self.review()
    def test_no_open_if_cancelled_and_no_pin_during_revocation(self):
        self.conversation()
        reader=self.reader()
        with patch.object(r.host,'read_stable',side_effect=AssertionError):
            with self.assertRaises(ValueError):reader.preview(approved=True,cancel=lambda:True)
        page=reader.preview(approved=True)
        def disable(*args):
            r.write(r.HOME/'settings.json',dict(r.CFG,claude=False))
            return self.path.read_bytes()
        with patch.object(r.host,'read_stable',side_effect=disable):
            with self.assertRaises(ValueError):reader.pin(page,0,1,approved=True)
        self.assertFalse((r.HOME/'discussion.json').exists())
    def test_corrupt_and_replaced_original_does_not_follow_symlinks(self):
        self.conversation()
        self.path.write_bytes(self.path.read_bytes()+b'{"type":"user","type":"user"}\n')
        with self.assertRaises(ValueError):self.review()
        self.write()
        reader=self.reader()
        page=reader.preview(approved=True)
        self.path.rename(self.path.with_suffix('.moved'))
        self.write()
        with self.assertRaises(ValueError):reader.pin(page,0,1,approved=True)
    def test_opencode_only_requested_session_and_turn(self):
        self.path=self.roots['opencode']
        self.path.parent.mkdir(parents=True)
        samples.opencode_db(self.path,self.sid,r.ROOT)
        self.ref=dict(kind='opencode',cwd='.',schema=1)
        self.install('opencode','msg_001','app-cli',
                     accepted_prompt=hashlib.sha256(b'Check the parser in demo.js and explain.').hexdigest())
        self.check('opencode','Check the parser in demo.js and explain.','The parser passed.')
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('UPDATE session SET directory=?',(str(r.ROOT.parent),))
            db.commit()
        with self.assertRaises(ValueError):self.review()
    def test_deepseek_v4_and_indexed_store(self):
        self.path=self.roots['deepseek'].parent.parent/self.org.deepseek_project_key(str(r.ROOT))/self.sid/'session.v4.jsonl'
        self.path.parent.mkdir(parents=True)
        self.rows=samples.sample('deepseek',self.sid,str(r.ROOT))
        self.write()
        self.ref=dict(kind='deepseek',cwd='.')
        self.install('deepseek','1','harness',local_launcher='headless',
                     accepted_prompt=hashlib.sha256(b'Check the failing parser test and report what changed.').hexdigest())
        self.assertIn('CLI',self.reader().title)
        args=('deepseek','Check the failing parser test and report what changed.',
              'Ran the parser test. It passed after the follow-up change.')
        self.check(*args)
        self.path=self.roots['deepseek']
        self.path.parent.mkdir(parents=True)
        samples.harness_db(self.path,self.sid,r.ROOT)
        r.write(self.path.with_name(hashlib.sha256(self.sid.encode()).hexdigest()+'.json'),dict(id=self.sid,database=str(self.path)))
        self.check(*args)
    def reader_case(self,agent):
        mode='kimi-cli' if agent=='kimi' else 'app-cli'
        self.path=self.roots[mode]/'sessions'/'wd_1'/self.sid/'agents/main/wire.jsonl' if agent=='kimi' else self.roots[agent]
        self.path.parent.mkdir(parents=True)
        self.ref=dict(kind=agent,cwd='.',since=100)
        if agent=='kimi':
            self.path.write_bytes(samples.encoded(samples.kimi_wire(r.ROOT)))
            self.ref.update(kind=mode,relative=self.path.relative_to(self.roots[mode]).as_posix())
        else:samples.zcode_db(self.path,self.sid,r.ROOT)
        info=self.path.stat()
        self.ref.update(identity=[info.st_dev,info.st_ino])
        r.write(r.HOME/'sources.enabled',{agent:100})
        self.install(agent,'0' if agent=='kimi' else 'q',mode,
                     accepted_prompt=hashlib.sha256(b'Check the parser test and explain the result.').hexdigest())
        self.check(agent,'Check the parser test and explain the result.','I checked the parser and verified the result.')
        r.write(r.HOME/'sources.enabled',{agent:200})
        with self.assertRaises(ValueError):self.review()
    def test_kimi_main_wire_honors_reader_cutoff(self):self.reader_case('kimi')
    def test_zcode_indexed_main_honors_reader_cutoff(self):self.reader_case('zcode')
