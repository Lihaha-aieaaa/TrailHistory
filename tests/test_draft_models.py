"""Draft model notes use real isolated archive commits and a local upload double."""
import unittest
from unittest.mock import patch
import recorder as r,share,test_safety

class DraftModels(unittest.TestCase):
    def setUp(self):
        self.c=test_safety.Share()
        self.c.setUp()
        self.addCleanup(self.c.doCleanups)
        self.link=self.c.link
        self.link.update(mode='cli',edge='root',confidence='independent',explicit_turn=True)
        (r.ROOT/'model.js').write_text('let x=1')
        r.snapshot('baseline','local','initial')
        self.sha=self.step(self.link,'Orion-7')
        self.clean=self.c.folder/'trace.cleaned.jsonl'
        self.body=self.clean.read_bytes()

    def step(self,link,value='',turn=False):
        r.write(r.HOME/'links'/(link['round']+'.json'),link)
        r.snapshot(link['agent'],link['round'],'test','node --check exit=0',metadata_only=True)
        sha=r.head()
        if value:self.save(sha,value,turn=turn)
        return sha

    def save(self,sha,value,previous='',turn=False):
        request=dict(id=sha,value=value,previous=previous,custom=True,turn=turn)
        self.assertEqual(r.extension('model_notes').save(r,request)['status'],'saved')

    def choices(self,link=None):
        return r.extension('draft_models').options(r,link or self.link)

    def prepare(self,selection):
        return share.prepare_draft(r,self.link,self.c.folder,self.c.meta,model_notes=selection)

    def send(self,selection):
        prompt,dispatch=self.prepare(selection)
        dispatch('DRAFT '+prompt.split()[-2])
        args,=self.c.sent
        self.assertNotIn('--publish',args)
        self.assertNotIn('--anonymous',args)
        self.assertIn('--no-images',args)
        self.assertEqual(self.clean.read_bytes(),self.body)
        notes=args[args.index('--notes')+1]
        self.assertIn(notes,prompt)
        return notes

    def test_cloned_history_cannot_reuse_another_projects_draft_selection(self):
        import shutil
        primary=self.choices()
        # Same client, session, turn, commit, label and even the same folder name.
        other=r.HOME.parent/'projects'/'copy'
        shutil.copytree(r.HOME,other)
        with patch.multiple(r,HOME=other,ROOT=other/'game'):
            secondary=self.choices()
            self.assertEqual(secondary[0].text,primary[0].text)
            self.assertEqual(secondary[0].commits,primary[0].commits)
            with self.assertRaisesRegex(ValueError,'型号说明'):
                r.extension('draft_models').verify(r,self.link,primary)
            r.extension('draft_models').verify(r,self.link,secondary)
            self.save(self.sha,'Altair-8','Orion-7')
            self.assertIn('Altair-8',self.choices()[0].text)
        self.assertEqual(self.choices(),primary)
        notes=self.send(primary)
        self.assertNotIn('Altair-8',notes)
        self.assertNotIn(primary[0].project,notes)

    def test_default_and_deselected_do_not_read_notes_or_send_labels(self):
        with patch.object(r.extension('model_notes'),'read',side_effect=AssertionError):
            self.assertEqual(self.send(()),'sample only')

    def test_custom_model_goes_only_in_confirmed_notes(self):
        note,=self.choices()
        text=self.send((note,))
        self.assertIn(note.text,text)
        for word in ('Codex','CLI','main','user','step','Orion-7'):self.assertIn(word,text)
        for private in ('abc',self.link['round'],self.sha,'model.js',str(r.HOME)):self.assertNotIn(private,text)
        self.assertEqual(self.c.meta['notes'],'sample only')
        self.assertNotIn('Orion-7',(self.c.folder/'checks.json').read_text())

    def test_forward_preference_is_a_user_label_and_withdrawal_invalidates_review(self):
        labels=r.extension('model_notes')
        self.link['trace']=self.link['round']
        r.write(r.HOME/'links'/(self.link['round']+'.json'),self.link)
        data=dict(id=self.sha,previous='Orion-7',value='Orion-7',custom=True)
        self.assertEqual(labels.save(r,dict(data,session=True))['status'],'saved')
        item,=self.choices()
        self.assertIn('user, session preference',item.text)
        prompt,dispatch=self.prepare((item,))
        self.assertEqual(labels.save(r,dict(data,was_session=True))['status'],'saved')
        with self.assertRaises(ValueError):dispatch('DRAFT '+prompt.split()[-2])
        self.assertFalse(self.c.sent)

    def test_same_session_multiple_turns_keep_sources_and_skip_parallel_sessions(self):
        self.step(dict(self.link,round='0123456789',time=1),'新型号 9',turn=True)
        self.step(dict(self.link,round='0123456789',time=1))
        self.step(dict(self.link,round='1212121212',time=2,reported_model='gpt-5'))
        self.step(dict(self.link,round='1313131313',time=3),'unknown')
        self.step(dict(self.link,round='2323232323',session='parallel'),'Other-7')
        self.step(dict(self.link,round='3434343434',agent='claude'),'Different-7')
        child=dict(self.link,round='4545454545',session='child-1',mode='subagent',edge='native',confidence='confirmed')
        self.step(child,'Child-7')
        self.assertIn('child',self.choices(child)[0].text)
        choices=self.choices()
        self.assertEqual(len(choices),4)
        self.assertTrue(any('unknown' in c.text for c in choices))
        text=self.send(tuple(c for c in choices if 'Orion' not in c.text))
        for word in ('新型号 9','turn','gpt-5','client','unknown'):self.assertIn(word,text)
        for word in ('Orion','Other','Different','Child-7'):self.assertNotIn(word,text)

    def test_revocation_or_late_receipt_invalidates_preview_but_not_the_copy(self):
        choice=self.choices()
        for change in (dict(reported_model='gpt-5'),dict(mode='desktop/IDE'),
                       dict(edge='native',mode='subagent'),dict(share_blocked=True)):
            prompt,dispatch=self.prepare(choice)
            path=r.HOME/'links'/(self.link['round']+'.json')
            r.write(path,dict(self.link,**change))
            with self.assertRaises(ValueError):dispatch('DRAFT '+prompt.split()[-2])
            r.write(path,self.link)
        prompt,dispatch=self.prepare(choice)
        self.save(self.sha,'','Orion-7')
        with self.assertRaises(ValueError):dispatch('DRAFT '+prompt.split()[-2])
        with self.assertRaises(ValueError):self.prepare(choice)
        self.assertFalse(self.c.sent)
        self.assertFalse((self.c.folder/'draft.attempt').exists())
        self.assertEqual(self.clean.read_bytes(),self.body)
        self.assertEqual(self.send(()),'sample only')

    def test_length_is_checked_after_composition_without_silent_truncation(self):
        self.c.meta['notes']='文'*4001
        with self.assertRaisesRegex(ValueError,'4000'):self.prepare(())
        self.c.meta['notes']='文'*4000
        with self.assertRaisesRegex(ValueError,'4000'):self.prepare(self.choices())
        self.c.meta['notes']=' '
        with self.assertRaises(ValueError):self.prepare(self.choices())
        self.c.meta['notes']='文'*4000
        self.assertEqual(len(self.send(())),4000)

    def test_invented_option_and_unrelated_session_cannot_be_injected(self):
        item,=self.choices()
        other=dict(self.link,session='another',round='0123456789')
        self.step(other,'Other-7')
        for items in ((item._replace(text='unreviewed'),),self.choices(other),(item,item)):
            with self.assertRaises(ValueError):self.prepare(items)
        self.assertFalse(self.c.sent)

    def test_mixed_receipts_and_override_stop_turn_rule_and_reject_old_selection(self):
        self.save(self.sha,'gpt-5','Orion-7',turn=True)
        original=self.choices()
        self.assertIn('user, turn',original[0].text)
        prompt,dispatch=self.prepare(original)
        other=self.step(self.link,'gpt-6')
        with self.assertRaises(ValueError):dispatch('DRAFT '+prompt.split()[-2])
        self.assertFalse(self.c.sent)
        self.assertTrue(all('user, step' in x.text for x in self.choices()))
        self.link.update(reported_model='multiple',model_steps={self.sha:'gpt-5.4',other:'gpt-6.3-astra'})
        r.write(r.HOME/'links'/(self.link['round']+'.json'),self.link)
        options=self.choices()
        self.assertEqual(len(options),2)
        text=self.send(options)
        self.assertTrue(all(s in text for s in ('gpt-5.4','gpt-6.3-astra')))
        self.assertEqual(text.count('client, step'),2)
        self.assertNotIn('(user,',text)

    def test_same_turn_dedup_is_stable_and_unrelated_new_steps_do_not_invalidate_it(self):
        for _ in range(3):self.step(self.link,'Orion-7')
        items=self.choices()
        self.assertEqual(len(items),1)
        self.assertEqual(len(items[0].commits),4)
        prompt,send=self.prepare(items)
        self.step(dict(self.link,round='9999999999',session='parallel'),'Other-7')
        send('DRAFT '+prompt.split()[-2])
        self.assertEqual(len(self.c.sent),1)
        self.assertEqual(prompt.count('Orion-7'),1)

    def test_selection_reuses_review_and_avoids_raw_sessions_paths_and_file_only_notes(self):
        (r.ROOT/'model.js').write_text('let y=2')
        sha=r.snapshot('filesystem','local','edit')
        self.save(sha,'Manual-Only')
        api=r.extension('privacy_search')
        rows=api.history(r)
        scope=share.coverage(r,rows,[self.link])[0]
        index=api.archive_for_review(r,rows,scope)
        self.assertNotIn(self.sha,str(index.public()))
        with (patch.object(r,'git',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError),
              patch.object(r,'scan',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError)):
            choices=r.extension('draft_models').options(r,self.link,index.model_refs)
        self.assertEqual(choices,self.choices())
        self.assertNotIn('Manual-Only',str(choices))

    def test_cli_uses_interactive_selection_and_checks_combined_value_for_private_terms(self):
        api=r.extension('draft_models')
        with patch('builtins.input',return_value='1'):
            self.assertEqual(api.choose(r,self.link),self.choices())
        with patch('builtins.input',return_value=''):
            self.assertFalse(api.choose(r,self.link))
        with patch('builtins.input',return_value='2'),self.assertRaises(ValueError):api.choose(r,self.link)
        from email.headerregistry import Address
        self.c.meta['notes']='email '+Address(username='sample',domain='example.net').addr_spec
        with self.assertRaises(ValueError):self.prepare(self.choices())
        self.assertFalse(self.c.sent)

    def test_malformed_private_store_cannot_send_but_unselected_draft_remains_usable(self):
        before=self.choices()
        (r.HOME/'model-notes.json').write_text('{"malformed":"secret"}')
        with self.assertRaises(ValueError):self.prepare(before)
        self.assertEqual(self.send(()),'sample only')

    def test_late_ambiguous_receipt_requires_reselecting_even_if_rendered_text_is_identical(self):
        choice=self.choices()
        prompt,dispatch=self.prepare(choice)
        r.write(r.HOME/'links'/(self.link['round']+'.json'),dict(self.link,reported_model='multiple'))
        with self.assertRaises(ValueError):dispatch('DRAFT '+prompt.split()[-2])
        self.assertFalse(self.c.sent)
