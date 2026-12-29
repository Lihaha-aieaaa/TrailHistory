"""Opt-in local discussion links. Synthetic conversations; no client account or GUI."""
import datetime,json,os,time,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_recorder

class Discussion(unittest.TestCase):
    def setUp(self):
        pilot=test_recorder.Pilot()
        pilot.setUp()
        self.addCleanup(pilot.doCleanups)
        cfg=dict(r.CFG,root=str(r.ROOT),codex=True,repo='')
        env=patch.multiple(r,BASE=r.HOME,SESSIONS=r.ROOT.parent/'sessions',CFG=cfg,REPO='')
        env.start();self.addCleanup(env.stop)
        r.write(r.HOME/'settings.json',cfg)
        r.SESSIONS.mkdir()
        self.sid='thread-local'
        self.file=r.SESSIONS/('rollout-demo-'+self.sid+'.jsonl')
        self.start=int(time.time())-55
        self.header(r.ROOT)
        self.turn='work'
        self.key=r.turn_key('codex',self.sid,self.turn)
        self.pointer=dict(agent='codex',session=self.sid,round=self.key,rollout=self.file.name,explicit_turn=True,
                          edge='root',confidence='independent',mode='cli',time=self.start)
        (r.HOME/'links').mkdir(exist_ok=True)
        self.link(self.pointer)
        pilot.f.write_text('var n=2')
        self.sha=r.snapshot('codex',self.key,'edit')
        self.assertIn('discussion.py',r.RUNTIME)
        self.api=r.extension('discussion')
    def header(self,cwd):
        self.file.write_bytes(b'')
        self.row('session_meta',dict(id=self.sid,cwd=str(cwd),source='cli'),self.start-1)
    def link(self,value):
        r.write(r.HOME/'links'/(self.key+'.json'),value)
    def row(self,kind,payload,stamp=None,**fields):
        stamp=datetime.datetime.fromtimestamp(stamp or self.start,datetime.timezone.utc).isoformat()
        data=dict(timestamp=stamp,ordinal=1,type=kind,payload=payload,**fields)
        with self.file.open('ab') as f:f.write(json.dumps(data,ensure_ascii=False).encode()+b'\n')
    def say(self,role,text,turn='work',**extra):
        part=dict(type='text' if role=='user' else 'Text',text=text)
        item=dict(type='UserMessage' if role=='user' else 'AgentMessage',content=[part],**extra)
        self.row('event_msg',dict(type='item_completed',thread_id=self.sid,turn_id=turn,item=item))
        self.start+=1
    def pair(self):
        self.say('user','先讨论设计')
        self.say('assistant','讨论回复')
    def reader(self):
        return self.api.Discussion(r,self.sha)
    def test_new_feature_is_packaged(self):
        self.assertIn('discussion_panel.py',r.RUNTIME)
    def test_open_requires_consent_and_timeline_never_reads_bodies(self):
        self.pair()
        with patch.object(r,'open_rollout',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
            reader=self.reader()
            self.assertEqual(reader.kind,'round')
            for flag in (False,None,1,'yes'):
                with self.assertRaises(ValueError):reader.preview(approved=flag)
            view=r.extension('version_view')
            data=view.archive(r,view.tr('zh'))
            self.assertEqual(data['rows'][0]['steps'][0]['discussion'],'round')
            for item in ('讨论回复',self.sid,self.file.name,str(r.SESSIONS)):
                self.assertNotIn(item,json.dumps(data,ensure_ascii=False))
        self.assertFalse((r.HOME/self.api.FILE).exists())
    def test_only_visible_text_no_environment_reasoning_tools_or_duplicates(self):
        self.row('response_item',dict(type='message',role='user',content=[dict(type='input_text',text='<environment_context>untouched')]))
        self.row('event_msg',dict(type='item_completed',turn_id='work',thread_id=self.sid,
                   item=dict(type='Reasoning',content=[dict(type='Text',text='untouched')])))
        self.row('response_item',dict(type='message',role='developer',content='untouched'))
        self.row('event_msg',dict(type='item_completed',thread_id='other',turn_id='work',
                   item=dict(type='UserMessage',content=[dict(type='text',text='untouched')])))
        self.say('user','地图怎么做？')
        self.row('response_item',dict(type='message',role='user',content=[dict(type='input_text',text='地图怎么做？')]))
        self.row('response_item',dict(type='function_call_output',output='untouched'))
        self.say('assistant','先测接缝。',phase='final_answer')
        self.row('response_item',dict(type='message',role='assistant',content=[dict(type='output_text',text='先测接缝。')]))
        self.say('assistant','untouched',phase='analysis')
        reader=self.reader()
        with patch.object(Path,'glob',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError):
            result=reader.preview(approved=True)
        self.assertEqual([(x.role,x.text) for x in result.rows],[('user','地图怎么做？'),('assistant','先测接缝。')])
        self.assertTrue(all(x.steps==(1,) for x in result.rows))
        self.assertNotIn('untouched',repr(result.rows))
        self.assertFalse((r.HOME/self.api.FILE).exists())
    def test_context_and_other_turn_are_not_author_evidence(self):
        self.say('user','以前的讨论','discussion')
        self.pair()
        other=r.snapshot('codex',self.key,'test','pytest exit=0',metadata_only=True)
        self.row('event_msg',dict(type='user_message',message='old format',images=['not-text']))
        self.row('event_msg',dict(type='agent_message',message='legacy reply'))
        reader=self.reader()
        result=reader.preview(approved=True)
        self.assertEqual(result.rows[0].steps,())
        self.assertEqual(result.rows[1].steps,(1,2))
        self.assertEqual(result.rows[-1].steps,())
        self.assertEqual(result.steps[2],other)
        self.assertEqual(result.kind,'round')
        self.assertEqual(result.rows[-1].text,'legacy reply')
    def test_restricted_turn_and_phases(self):
        self.say('user','请勿记录这段内容','refusal')
        self.say('assistant','also withheld','refusal')
        self.say('user','只在本地查看','local')
        self.say('assistant','可在本机阅读','local')
        self.say('user','正常问题','work')
        self.say('assistant','保留回复','work')
        result=self.reader().preview(approved=True)
        self.assertEqual([v.text for v in result.rows],['只在本地查看','可在本机阅读','正常问题','保留回复'])
    def test_choose_and_remove_stores_pointers_not_a_trace(self):
        self.say('user','before','other')
        self.pair()
        self.say('assistant','after','next')
        reader=self.reader()
        result=reader.preview(approved=True)
        with self.assertRaises(ValueError):reader.pin(result,1,2,approved=False)
        reader.pin(result,1,2,approved=True)
        raw=(r.HOME/self.api.FILE).read_text()
        for item in ('before','after','讨论回复',self.sid,self.file.name,self.turn,'先讨论设计'):
            self.assertNotIn(item,raw)
        self.assertEqual(r.head(),self.sha)
        self.assertNotIn('讨论回复',r.git('log','--format=%B'))
        self.assertNotIn('discussion',str(r.extension('report').history(r)))
        self.say('user','new content')
        reopened=self.reader()
        self.assertTrue(reopened.saved)
        selected=reopened.preview(approved=True,saved=True)
        self.assertEqual([x.text for x in selected.rows],['先讨论设计','讨论回复'])
        with patch.object(r,'open_rollout',side_effect=AssertionError):reopened.forget()
        self.assertFalse(self.reader().saved)
        self.assertTrue(self.file.is_file())
    def test_pin_requires_reviewed_bytes_and_current_permissions(self):
        self.pair()
        reader=self.reader()
        page=reader.preview(approved=True)
        self.file.write_bytes(self.file.read_bytes().replace('回复'.encode(),'更改'.encode()))
        with self.assertRaises(ValueError):reader.pin(page,0,1,approved=True)
        self.assertFalse(self.reader().saved)
        for name in ('paused','prompts.disabled'):
            (r.HOME/name).touch()
            with self.assertRaises(ValueError):reader.preview(approved=True)
            (r.HOME/name).unlink()
        r.write(r.HOME/'settings.json',dict(r.CFG,codex=False))
        with self.assertRaises(ValueError):reader.preview(approved=True)
    def test_path_and_identity_cannot_switch(self):
        self.pair()
        reader=self.reader()
        page=reader.preview(approved=True)
        reader.pin(page,0,1,approved=True)
        moved=self.file.with_name('elsewhere')
        self.file.rename(moved)
        self.file.write_bytes(moved.read_bytes())
        with self.assertRaises(ValueError):self.reader().preview(approved=True,saved=True)
        self.file.unlink()
        if os.name!='nt':
            self.file.symlink_to(moved)
            with self.assertRaises(ValueError):reader.preview(approved=True)
            self.file.unlink()
        os.link(moved,self.file)
        with self.assertRaises(ValueError):reader.preview(approved=True)
        self.file.unlink()
        self.header(r.ROOT.parent)
        self.pair()
        with self.assertRaises(ValueError):reader.preview(approved=True)
        self.link(dict(self.pointer,rollout='../'+self.file.name))
        with self.assertRaises(ValueError):self.reader().preview(approved=True)
    def test_parent_requires_binding_and_distinct_consent(self):
        self.header(r.ROOT.parent)
        self.pair()
        (r.ROOT/'model.js').write_text('let x = 3;')
        self.sha=r.snapshot('filesystem','local','change')
        with self.assertRaises(ValueError):self.reader().preview(approved=True)
        assoc=r.extension('associations')
        assoc.bind(r,self.file,history=True)
        reader=self.reader()
        self.assertEqual(reader.kind,'parent')
        with self.assertRaises(ValueError):reader.preview(approved=True)
        page=reader.preview(approved=True,cross=True)
        self.assertTrue(all(not x.steps for x in page.rows))
        reader.pin(page,0,1,approved=True)
        assoc.forget(r)
        with self.assertRaises(ValueError):reader.preview(approved=True,cross=True)
        self.assertFalse((r.HOME/self.api.FILE).exists())
    def test_future_only_binding_and_time_limits(self):
        self.header(r.ROOT.parent)
        self.pair()
        (r.ROOT/'model.js').write_text('let x = 3;')
        self.sha=r.snapshot('filesystem','local','change')
        assoc=r.extension('associations')
        assoc.bind(r,self.file)
        self.start=int(time.time())+2
        self.say('user','new')
        self.say('assistant','newer')
        self.start+=7200
        self.say('user','beyond')
        reader=self.reader()
        page=reader.preview(approved=True,cross=True)
        self.assertEqual([x.text for x in page.rows],['new','newer'])
        with self.assertRaises(ValueError):reader.preview(approved=True,cross=True,minutes=9999)

    def test_large_log_uses_bounded_window_and_ignores_unfinished_record(self):
        self.header(r.ROOT)
        earlier=self.start-60000
        pad='x'*32000
        for i in range(640):self.row('response_item',dict(type='function_call_output',output=pad),earlier+i)
        self.pair()
        with self.file.open('ab') as f:f.write(b'{"timestamp":"2036-04-01')
        with patch.object(Path,'glob',side_effect=AssertionError):
            page=self.reader().preview(approved=True)
        self.assertLess(page.bytes_read,1024*1024)
        self.assertEqual([v.text for v in page.rows],['先讨论设计','讨论回复'])
    def test_old_discovery_only_by_explicit_user_window(self):
        self.start-=2500
        self.say('user','older request')
        self.start+=2500
        self.pair()
        reader=self.reader()
        self.assertNotIn('older request',str(reader.preview(approved=True)))
        earlier=reader.preview(approved=True,minutes=10,shift=-40)
        self.assertEqual([v.text for v in earlier.rows],['older request'])
        reader.pin(earlier,0,0,approved=True)
        self.assertEqual(self.reader().preview(approved=True,saved=True).rows[0].text,'older request')
    def test_cannot_reuse_preview_after_revocation_or_wrong_step(self):
        self.pair()
        reader=self.reader()
        page=reader.preview(approved=True)
        self.sha=r.snapshot('codex',self.key,'test','pytest exit=0',metadata_only=True)
        with self.assertRaises(ValueError):self.reader().pin(page,0,1,approved=True)
        reader.pin(page,0,1,approved=True)
        previous=self.api.Discussion(r,reader.sha)
        reader.forget()
        with self.assertRaises(ValueError):previous.pin(page,0,1,approved=True)
        self.assertFalse(self.api.Discussion(r,reader.sha).saved)
        self.link(dict(self.pointer,prompt_reason='opt_out'))
        with self.assertRaises(ValueError):reader.preview(approved=True)

    def test_revoke_after_link_display_and_old_view_cannot_overwrite_new_link(self):
        self.pair()
        newer,older=self.reader(),self.reader()
        v=newer.preview(approved=True)
        stale=older.preview(approved=True)
        newer.pin(v,0,1,approved=True)
        with self.assertRaises(ValueError):older.pin(stale,0,0,approved=True)
        view=r.extension('version_view')
        archive=view.archive(r,view.tr('en'))
        self.assertEqual(archive['rows'][0]['steps'][0]['discussion'],'saved')
        self.assertNotIn('讨论回复',str(archive))
        self.assertNotIn('先讨论设计',str(archive))
        r.write(r.HOME/'settings.json',dict(r.CFG,codex=False))
        with self.assertRaises(ValueError):newer.preview(approved=True,saved=True)
        newer.forget()
        self.assertFalse((r.HOME/self.api.FILE).exists())

    def test_selected_window_does_not_revive_refused_or_trimmed_prompts(self):
        self.start-=1900
        self.say('user','请不要保存','earlier')
        self.start+=1900
        self.say('assistant','not safe to infer consent','earlier')
        self.say('user','not retained','trimmed')
        self.say('assistant','not retained either','trimmed')
        self.pair()
        salt='local'
        key=r.fingerprint(self.sid+'|trimmed')
        r.write(r.HOME/'trimmed.json',dict(salt=salt,ignored=[r.extension('segments')._marker(salt,'codex',key)]))
        page=self.reader().preview(approved=True)
        self.assertEqual([x.text for x in page.rows],['先讨论设计','讨论回复'])

    def test_conversation_repeats_do_not_cross_threads_or_return_old_content(self):
        self.say('user','later','work')
        reader=self.reader()
        first=reader.preview(approved=True)
        self.say('assistant','answer','work')
        second=reader.preview(approved=True)
        with self.assertRaises(ValueError):reader.pin(first,0,0,approved=True)
        reader.pin(second,1,1,approved=True)
        saved=self.reader().preview(approved=True,saved=True)
        self.assertEqual([m.text for m in saved.rows],['answer'])
        r.write(r.HOME/'prompts.since',dict(ms=int(time.time()*1000)))
        with self.assertRaises(ValueError):self.reader().preview(approved=True,saved=True)
        self.assertFalse(self.reader().preview(approved=True).rows)

    def test_cancel_partial_and_oversized_requests_are_never_stored(self):
        self.pair()
        reader=self.reader()
        with self.assertRaises(ValueError):reader.preview(approved=True,cancel=lambda:True)
        with patch.object(r.extension('codex_dialogue'),'TEXT_LIMIT',1):
            with self.assertRaises(r.extension('codex_dialogue').Wide):reader.preview(approved=True)
        with patch.object(r.extension('codex_dialogue'),'WINDOW_LIMIT',120):
            with self.assertRaises(r.extension('codex_dialogue').Wide):reader.preview(approved=True)
        page=reader.preview(approved=True)
        with self.assertRaises(ValueError):reader.pin(page,0,0,approved=True,cancel=lambda:True)
        self.assertFalse((r.HOME/self.api.FILE).exists())

    def test_no_duplicate_json_keys_or_embedded_images(self):
        self.say('user','visible')
        self.say('assistant','data:image/png;base64,'+'a'*60)
        self.say('assistant','answer')
        page=self.reader().preview(approved=True)
        self.assertEqual([m.text for m in page.rows],['visible','answer'])
        self.file.write_bytes(self.file.read_bytes().replace(b'"text": "answer"',b'"text": "ignored", "text": "answer"'))
        with self.assertRaises(ValueError):self.reader().preview(approved=True)

    def test_filtered_questions_do_not_lend_the_previous_question_to_a_reply(self):
        for kind,body in (('user','earlier question'),('agent','earlier answer'),
                          ('user','[Image #1] 请别记录'),('agent','withheld'),
                          ('user','later question'),('agent','later answer')):
            self.row('event_msg',dict(type=kind+'_message',message=body))
        self.say('user','first request','nested')
        self.say('user','<environment_context>private','nested')
        self.say('assistant','withheld','nested')
        self.assertEqual([m.text for m in self.reader().preview(approved=True).rows],
                         ['earlier question','earlier answer','later question','later answer'])

    def test_only_steps_from_this_source_appear_on_return(self):
        self.say('user','Question','other')
        self.say('assistant','A different round','other')
        self.pair()
        unrelated=r.turn_key('codex','different-client','other')
        r.write(r.HOME/'links'/(unrelated+'.json'),dict(self.pointer,session='different-client',round=unrelated))
        r.snapshot('codex',unrelated,'test','pytest exit=1',metadata_only=True)
        p=self.reader().preview(approved=True)
        self.assertEqual(p.steps,{1:self.sha})
        self.assertEqual([x.steps for x in p.rows],[(),(),(1,),(1,)])

    def test_future_binding_is_a_byte_boundary_even_when_client_clock_is_ahead(self):
        self.header(r.ROOT.parent)
        self.start=int(time.time())+60
        self.pair()
        (r.ROOT/'model.js').write_text('let x = 12;')
        self.sha=r.snapshot('filesystem','local','change')
        r.extension('associations').bind(r,self.file)
        self.say('user','after consent','other')
        self.say('assistant','reply','other')
        page=self.reader().preview(approved=True,cross=True)
        self.assertEqual([x.text for x in page.rows],['after consent','reply'])

    def test_scope_and_identity_are_checked_again_before_pinning(self):
        self.pair()
        reader=self.reader()
        page=reader.preview(approved=True)
        for change in (dict(demo=True),dict(scope=['new']),dict(excluded_files=['pair-lab/maker.gd'])):
            r.write(r.HOME/'settings.json',r.CFG|change)
            with self.assertRaises(ValueError):reader.pin(page,0,1,approved=True)
            self.assertFalse((r.HOME/self.api.FILE).exists())
        r.write(r.HOME/'settings.json',r.CFG)

    def test_disconnect_expunges_parent_links_but_not_other_readers(self):
        self.pair()
        direct=self.reader()
        direct.pin(direct.preview(approved=True),0,1,approved=True)
        source=self.file
        self.sid='another'
        self.file=source.with_name('rollout-demo-another.jsonl')
        self.header(r.ROOT.parent)
        self.pair()
        (r.ROOT/'model.js').write_text('let x = 12;')
        self.sha=r.snapshot('filesystem','local','change')
        assoc=r.extension('associations')
        assoc.bind(r,self.file,history=True)
        other=self.reader()
        other.pin(other.preview(approved=True,cross=True),0,1,approved=True)
        assoc.forget(r)
        self.assertEqual(set(r.read(r.HOME/self.api.FILE)),{direct.sha})
        self.assertEqual(len(direct.preview(approved=True,saved=True).rows),2)
