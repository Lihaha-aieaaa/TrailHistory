"""All protection tests use disposable files. Never interact with an OS prompt."""
import contextlib,io,json,os,time,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,test_recorder

class Protection(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.guard=r.extension('file_guard')
        stat=r.ROOT.stat()
        cfg=dict(r.CFG,root=str(r.ROOT),identity=[stat.st_dev,stat.st_ino],scope=['pair-lab','model.js'],
                 scope_types={'pair-lab':'directory','model.js':'file'},include_top=False,repo='',repo_id=None,codex=True,deepseek=True,
                 excluded_files=['pair-lab/excluded.md'])
        params=patch.multiple(r,CFG=cfg,BASE=r.HOME,REPO='',SCOPE=set(cfg['scope']),EXTRA=set())
        params.start();self.addCleanup(params.stop)
        r.write(r.HOME/'settings.json',cfg)
        self.assertNotEqual(r.HOME,r.ROOT)
        self.file=r.ROOT/'pair-lab/only-copy 记录.dat'
        self.content='protected data 保留 + /sample with NUL'.encode()+bytes(1)
        self.file.write_bytes(self.content)
        self.out=r.HOME.parent/'elsewhere'
        self.out.mkdir()
        self.window=object()
        provider=patch.object(r.extension('owner_check'),'verify',return_value=True)
        self.verify=provider.start()
        self.addCleanup(provider.stop)
        self.watch=self.guard.Observer(r)
        self.module=self.guard.Manager(r,'zh')
        self.private_marker='do-not-save-synthetic'
    def add(self,path=None):
        self.id=self.module.protect(path or self.file,self.window)
        return self.item()
    def item(self):
        return next(i for i in self.module.load()['items'] if i['id']==self.id)
    def test_corrupt_watch_status_does_not_make_backups_inaccessible(self):
        item=self.add()
        for raw in (b'{"broken',b'{"time":"yesterday"}',b'[]'):
            (r.HOME/'heartbeat.json').write_bytes(raw)
            view=self.module.load()
            self.assertFalse(view['active'])
            self.assertEqual(view['items'][0]['id'],item['id'])
            self.assertEqual(self.file.read_bytes(),self.content)
    def op(self,action,item=None):
        item=item or self.item()
        return getattr(self.module,action)(self.id,item['revision'],self.window)
    def changed(self):
        self.file.write_bytes(b'revised')
        self.watch.check()
        return self.item()
    def test_restore_reports_unchanged_without_overwriting_safety_copy(self):
        self.add()
        self.assertIs(self.op('restore'),False)
        self.changed()
        self.assertIs(self.op('restore'),True)
        current=self.item()
        self.assertIs(self.op('restore'),False)
        self.assertEqual(self.item(),current)
        self.assertEqual(self.file.read_bytes(),self.content)

    def test_no_scope_expansion_readonly_original_and_no_export(self):
        s=self.file.stat();head=r.head()
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            item=self.add()
            self.assertTrue(item['watching'])
            self.assertEqual(item['status'],'unchanged')
            self.assertFalse(item['events'])
            self.assertEqual(item['size'],len(self.content))
            self.assertEqual(r.stamp(s),r.stamp(self.file.stat()))
            self.assertEqual(self.file.read_bytes(),self.content)
            copy=self.out/'returned'
            self.module.save_copy(self.id,item['revision'],copy)
            self.assertEqual(copy.read_bytes(),self.content)
            with self.assertRaises((OSError,ValueError)):self.module.save_copy(self.id,item['revision'],copy)
            self.assertEqual(copy.read_bytes(),self.content)
            for path in (r.ROOT/'pair-lab/write.js',r.HOME/'bypass',self.file):
                with self.assertRaises(ValueError):self.module.save_copy(self.id,item['revision'],path)
        self.assertEqual(head,r.head())
        self.assertNotIn(self.file.name,r.git('ls-tree','-r','main'))
        self.assertNotIn(self.file.name,str(r.extension('projects').overview(r,{})))
        self.assertNotIn(self.file.name,json.dumps(r.extension('agent_tree').build(r,r.extension('version_view').tr('en'))))
    def test_only_explicit_regular_project_files(self):
        for name in ('skip.py','pair-lab/.hidden','pair-lab/.env','pair-lab/private/a.txt',
                     'pair-lab/excluded.md','pair-lab/EXCLUDED.md','pair-lab/credentials.json','pair-lab/../other.md'):
            path=r.ROOT/name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'outside')
            with self.assertRaises((ValueError,OSError),msg=name):self.module.protect(path,self.window)
        for target in (self.out/'outside',r.ROOT/'pair-lab',Path('pair-lab/a.md')):
            with self.assertRaises((ValueError,OSError)):self.module.protect(target,self.window)
        p=self.file.with_name('linked')
        os.link(self.file,p)
        with self.assertRaises(ValueError):self.add()
        p.unlink()
        if os.name!='nt':
            p.symlink_to(self.file)
            with self.assertRaises(ValueError):self.add(p)
        huge=self.file.with_name('oversize.data')
        with huge.open('wb') as f:f.truncate(16*1024**2+1)
        with self.assertRaises(ValueError):self.add(huge)
        self.assertEqual(self.module.load()['items'],[])
    def test_restore_requires_owner_has_undo_and_no_cli(self):
        original=self.add()
        before=self.changed()
        self.assertGreater(before['unread'],0)
        self.assertTrue(self.guard.summary(r.HOME)['unread'])
        self.verify.return_value=False
        for action in ('restore','remove'):
            with self.assertRaises(ValueError):self.op(action,before)
        with self.assertRaises(ValueError):self.op('purge')
        self.assertEqual(self.file.read_bytes(),b'revised')
        self.assertTrue(self.item()['watching'])
        self.verify.return_value=True
        self.op('restore')
        after=self.item()
        self.assertTrue(after['watching'])
        self.assertTrue(after['previous'])
        self.assertEqual(self.file.read_bytes(),self.content)
        self.assertEqual(after['events'][0]['kind'],'recovered')
        self.module.save_previous(self.id,after['revision'],self.out/'prior')
        self.assertEqual((self.out/'prior').read_bytes(),b'revised')
        with self.assertRaises(ValueError):self.op('remove',original)
        self.module.acknowledge(self.id,after['revision'])
        self.assertEqual(self.item()['unread'],0)
        self.assertTrue(self.item()['events'])
        with contextlib.redirect_stderr(io.StringIO()):
            for args in (['protect','remove'],['guard','purge'],['guard','restore']):
                with self.assertRaises(SystemExit):r.command(args)
        self.assertEqual(self.verify.call_count,4)
    def test_delete_recreate_atomic_replace_and_stop_are_distinct(self):
        self.add()
        self.file.unlink()
        self.watch.check()
        self.assertEqual(self.item()['status'],'deleted')
        self.op('restore')
        self.assertEqual(self.file.read_bytes(),self.content)
        self.assertFalse(self.item()['previous'])
        other=self.file.with_name('other')
        other.write_bytes(b'more')
        other.replace(self.file)
        self.watch.check()
        self.assertEqual(self.item()['events'][0]['kind'],'replaced')
        self.op('remove')
        stopped=self.item()
        self.assertFalse(stopped['watching'])
        self.assertFalse(self.guard.summary(r.HOME)['watching'])
        self.file.write_text('new data')
        self.watch.check()
        self.assertEqual(self.item()['events'],stopped['events'])
        self.module.save_copy(self.id,self.item()['revision'],self.out/'kept')
        self.assertEqual((self.out/'kept').read_bytes(),self.content)
        self.assertEqual(self.module.protect(self.file,self.window),self.id)
        self.assertTrue(self.item()['watching'])
        self.op('restore')
        self.assertEqual(self.file.read_bytes(),self.content)
        self.op('remove')
        self.verify.return_value=False
        with self.assertRaises(ValueError):self.op('purge')
        self.assertEqual(self.file.read_bytes(),self.content)
        self.verify.return_value=True
        self.op('purge')
        self.assertEqual(self.module.load()['items'],[])
        self.assertEqual(self.file.read_bytes(),self.content)
        self.assertEqual([c.args[0] for c in self.verify.call_args_list],['guard-add','guard-restore','guard-stop','guard-add','guard-restore','guard-stop','guard-purge','guard-purge'])
    def test_restore_stale_window_does_not_overwrite_concurrent_data(self):
        self.add()
        first=self.changed()
        def concurrent(*args,**kwargs):
            self.file.write_bytes(b'edit during approval')
            return True
        self.verify.side_effect=concurrent
        with self.assertRaises(ValueError):self.op('restore',first)
        self.assertEqual(self.file.read_bytes(),b'edit during approval')
        self.watch.check()
        before=self.item()
        self.verify.side_effect=lambda *a,**kw:(self.module.acknowledge(self.id,before['revision']) is None)
        with self.assertRaises(ValueError):self.op('remove',before)
        self.assertTrue(self.item()['watching'])
    def test_irregular_destination_switch_and_damaged_copy(self):
        self.add()
        self.file.unlink()
        target=self.out/'other'
        target.write_text('unrelated file')
        if os.name!='nt':self.file.symlink_to(target)
        else:os.link(target,self.file)
        self.watch.check()
        before=self.item()
        self.assertEqual(before['status'],'unsafe')
        with self.assertRaises(ValueError):self.op('restore')
        self.assertEqual(target.read_text(),'unrelated file')
        self.file.unlink()
        self.file.write_bytes(b'modified')
        self.watch.check()
        vault=r.HOME/self.guard.FOLDER
        backup=next(vault.glob('*.bin'))
        backup.write_bytes(b'wrong body')
        self.watch.check()
        self.assertEqual(self.item()['status'],'damaged')
        with self.assertRaises(ValueError):self.op('restore')
        with self.assertRaises(ValueError):self.module.save_copy(self.id,self.item()['revision'],self.out/'bad')
        self.assertEqual(self.file.read_bytes(),b'modified')
        self.assertFalse((self.out/'bad').exists())
    def test_guard_does_not_promote_an_unknown_role_to_main(self):
        self.add()
        hooks=r.extension('adapters')
        base=dict(session_id='noproof',turn_id='one',cwd=str(r.ROOT))
        r.record('codex',hooks.hook('codex',dict(base,hook_event_name='UserPromptSubmit',prompt='fixture'),{}))
        self.file.write_bytes(b'changed by a tool')
        action=dict(base,hook_event_name='PostToolUse',tool_name='Edit',tool_input=dict(file_path=str(self.file)))
        r.record('codex',hooks.hook('codex',action,{}))
        latest=self.item()['events'][0]
        self.assertEqual((latest['role'],latest['client'],latest['evidence']),('unknown','Codex','target'))

    def test_tool_receipt_without_raw_user_data_or_false_author(self):
        self.add()
        self.file.write_bytes(b'modified')
        def send(sid,kind='Edit',**kw):
            data=r.extension('adapters').hook('codex',dict(hook_event_name='PostToolUse',cwd=str(r.ROOT),
                session_id=sid,turn_id='one',tool_name=kind,model='gpt-5.4',agent_id=sid+'-worker',
                tool_input={'file_path':str(self.file),'extra':self.private_marker},**kw),{})
            r.record('codex',data)
        send('the-first-session')
        row=self.item()
        first=row['events'][0]
        self.assertEqual(first['evidence'],'target')
        self.assertEqual((first['role'],first['client'],first['model']),('subagent','Codex','gpt-5.4'))
        self.assertNotIn('the-first-session',str(row))
        self.assertNotIn(self.private_marker,str(row))
        send('the-first-session')
        self.assertEqual(self.item()['unread'],1)
        send('the-second-session')
        event=self.item()['events'][0]
        self.assertEqual((event['evidence'],event['model'],event['round']),('mixed','',''))
        self.file.write_bytes(b'later')
        send('the-third-session',kind='Bash')
        self.watch.check()
        self.assertEqual(self.item()['events'][0]['evidence'],'unknown')
        self.file.write_bytes(b'something')
        send('the-third-session',tool_response={'error':'not a success'})
        self.watch.check()
        self.assertEqual(self.item()['events'][0]['evidence'],'unknown')
    def test_idle_no_repeated_content_reads_or_writes(self):
        self.add()
        self.watch.check()
        with patch.object(r,'git',side_effect=AssertionError),patch.object(r,'inventory',side_effect=AssertionError),\
             patch.object(self.guard,'read_file',side_effect=AssertionError),patch.object(self.guard,'persist',side_effect=AssertionError):
            for _ in range(10):self.watch.check()
        self.assertFalse(self.item()['events'])
    def test_only_watched_change_is_reopened(self):
        self.add()
        path=self.file.with_name('second.txt')
        path.write_bytes(b'second')
        self.module.protect(path,self.window)
        self.watch.check()
        with patch.object(self.guard,'read_file',wraps=self.guard.read_file) as read:
            self.file.write_bytes(b'modified')
            self.watch.check()
            self.assertEqual(read.call_count,1)
            self.assertEqual(read.call_args.args[1],self.file)
            self.watch.check()
            self.assertEqual(read.call_count,1)
    def test_guard_survives_history_clear_and_ordinary_pause_cannot_stop_it(self):
        self.add()
        self.changed()
        with self.assertRaises(ValueError):r.command(['pause'])
        self.assertFalse((r.HOME/'paused').exists())
        self.assertNotIn(self.guard.FOLDER,r.extension('cleanup').STATE)
        self.assertNotIn(self.guard.FOLDER,r.extension('cleanup').MEASURE)
        with self.assertRaises(ValueError):r.command(['stop'])
        (r.ROOT/'pair-lab/project.godot').write_text('Changed')
        r.snapshot('filesystem','local','change')
        cleanup=r.extension('cleanup')
        state=cleanup.preview(r)
        self.assertGreater(state['steps'],0)
        self.assertEqual(cleanup.apply(r,state,'clear',1,state['steps'],self.window,'zh')['steps'],0)
        self.assertTrue(self.item()['watching'])
        self.op('restore')
        self.assertEqual(self.file.read_bytes(),self.content)
    def test_invalid_event_and_broken_notifier_do_not_interrupt_capture(self):
        self.add()
        self.changed()
        index=r.HOME/self.guard.FOLDER/self.guard.INDEX
        healthy=index.read_bytes()
        invalid=json.loads(healthy)
        del invalid['items'][self.id]['events'][0]['at']
        index.write_text(json.dumps(invalid))
        self.assertTrue(self.guard.summary(r.HOME)['issue'])
        self.watch.tick(60)
        self.assertTrue((r.HOME/'guard-watch.issue').exists())
        index.write_bytes(healthy)
        with patch.object(self.guard,'notify',side_effect=OSError()):
            self.watch.tick(120)
        self.assertFalse((r.HOME/'guard-watch.issue').exists())
        self.assertTrue((r.HOME/'guard-notify.issue').exists())
        with patch.object(self.guard,'notify') as send:
            self.watch.tick(200)
            self.watch.tick(240)
            send.assert_called_once_with(r)
        self.assertFalse((r.HOME/'guard-notify.issue').exists())
        self.assertTrue(self.item()['unread'])
    def test_backup_damage_does_not_stop_observation(self):
        self.add()
        self.changed()
        self.op('restore')
        self.guard.copy_path(r,self.id,1).unlink()
        item=self.item()
        self.assertTrue(item['previous_error'])
        self.assertFalse(item['previous'])
        backup=self.guard.copy_path(r,self.id)
        backup.write_bytes(b'damaged')
        self.file.write_bytes(b'edit after damage')
        self.watch.check()
        items=self.item()
        self.assertEqual(items['status'],'damaged')
        self.assertEqual([e['kind'] for e in items['events'][:2]],['modified','damaged'])
        with patch.object(self.guard,'read_file',side_effect=AssertionError):
            self.assertFalse(self.watch.check())
        backup.write_bytes(self.content)
        self.watch.check()
        self.assertEqual(self.item()['status'],'modified')
        self.op('remove')
        backup.unlink()
        self.assertEqual(self.item()['status'],'damaged')
    def test_enrollment_requires_owner_and_fresh_file(self):
        self.verify.return_value=False
        with self.assertRaises(ValueError):self.add()
        self.assertFalse((r.HOME/self.guard.FOLDER).exists())
        def edit(*args,**kwargs):
            self.file.write_bytes(b'more')
            return True
        self.verify.side_effect=edit
        with self.assertRaises(ValueError):self.add()
        self.assertEqual(self.module.load()['items'],[])
        self.assertEqual(self.file.read_bytes(),b'more')
    def test_last_instant_editor_save_preserved(self):
        self.add()
        self.changed()
        mod=r.extension('file_restore')
        swap=mod.exchange
        for replacement in (False,True):
            self.file.write_bytes(b'edited')
            self.watch.check()
            calls=[]
            def race(*args):
                if not calls:
                    calls.append(True)
                    if replacement:
                        temp=self.file.with_name('incoming')
                        temp.write_bytes(b'latest!')
                        temp.replace(self.file)
                    else:self.file.write_bytes(b'latest!')
                swap(*args)
            with patch.object(mod,'exchange',side_effect=race):
                with self.assertRaises(ValueError):self.op('restore')
            self.assertEqual(self.file.read_bytes(),b'latest!')
            self.assertEqual([],list(self.file.parent.glob('.trail-restore-*')))
        self.assertNotEqual(self.item()['events'][0]['kind'],'recovered')
    def test_rejected_exchange_keeps_last_successful_recovery(self):
        self.add()
        self.changed()
        self.op('restore')
        self.file.write_bytes(b'current')
        self.watch.check()
        mod=r.extension('file_restore')
        with patch.object(mod,'exchange',side_effect=OSError('Exchange unavailable')):
            with self.assertRaises(OSError):self.op('restore')
        self.module.save_previous(self.id,self.item()['revision'],self.out/'old')
        self.assertEqual((self.out/'old').read_bytes(),b'revised')
        self.assertEqual(self.file.read_bytes(),b'current')
        self.assertEqual(len(list((r.HOME/'file-guard').glob('*.alternate'))),0)

    def test_copy_destination_aliases_and_passive_revision(self):
        self.assertIsNone(self.module.revision())
        self.add()
        before=self.module.revision()
        self.assertIsNotNone(before)
        with patch.object(self.guard,'read_file',side_effect=AssertionError),patch.object(
                self.guard,'read_index',side_effect=AssertionError),patch.object(
                self.guard,'source_stamp',side_effect=AssertionError):
            self.assertEqual(self.module.revision(),before)
        item=self.changed()
        self.assertNotEqual(self.module.revision(),before)
        with patch.object(self.guard,'new_file',side_effect=AssertionError):
            for dest in (r.ROOT.with_name(r.ROOT.name.swapcase())/'file',
                         r.BASE.with_name(r.BASE.name.swapcase())/'file'):
                with self.assertRaises(ValueError):self.module.save_copy(self.id,item['revision'],dest)
        self.assertTrue(self.guard.inside(Path('/a/cafe\u0301/a'),Path('/a/CAFÉ')))
        self.assertFalse(self.guard.inside(Path('/a/cafe-new/a'),Path('/a/cafe')))

    def test_staged_contents_must_match_before_exchange(self):
        self.add()
        self.changed()
        mod=r.extension('file_restore')
        temp=self.file.parent
        def tamper():
            staged,=temp.glob('.trail-restore-*')
            staged.write_bytes(b'other program data')
            return True
        with patch.object(mod,'exchange',side_effect=AssertionError):
            with self.assertRaises(ValueError):mod.install(self.file,self.content,0o600,b'revised',tamper)
        self.assertEqual(self.file.read_bytes(),b'revised')
        self.assertEqual(next(temp.glob('.trail-restore-*')).read_bytes(),b'other program data')

    def test_disk_full_does_not_corrupt_last_recovery_copy(self):
        self.add()
        if os.name!='nt':self.file.chmod(0o640)
        self.changed()
        self.op('restore')
        if os.name!='nt':self.assertEqual(self.file.stat().st_mode&0o777,0o640)
        self.file.write_bytes(b'subsequent')
        self.watch.check()
        item=self.item()
        with patch.object(self.guard,'persist',side_effect=OSError('Full')):
            with self.assertRaises(OSError):self.op('restore',item)
        self.module.save_previous(self.id,item['revision'],self.out/'try1')
        self.assertEqual((self.out/'try1').read_bytes(),b'revised')
        self.assertEqual(self.file.read_bytes(),b'subsequent')
        self.op('restore')
        self.module.save_previous(self.id,self.item()['revision'],self.out/'try2')
        self.assertEqual((self.out/'try2').read_bytes(),b'subsequent')
        self.assertEqual(self.file.read_bytes(),self.content)
    def test_parent_patch_only_marks_the_exact_guard_and_no_conversation(self):
        self.add()
        self.file.write_bytes(b'scoped')
        original=r.head()
        patch_text='*** Begin Patch\n*** Update File: '+str(self.file)+'\n@@\n-old\n+new\n*** End Patch'
        event=dict(hook_event_name='PostToolUse',session_id='outersecret',tool_name='apply_patch',
                   tool_input=patch_text,cwd=str(r.ROOT.parent),prompt='Never read outside',model='gpt-5.4')
        payload=r.extension('adapters').hook('codex',event,{})
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'snapshot',side_effect=AssertionError),\
             patch.object(r,'open_rollout',side_effect=AssertionError):
            r.extension('projects').parent_edit(r,'codex',payload)
        item=self.item()
        activity=item['events'][0]
        self.assertEqual(activity['evidence'],'target')
        self.assertEqual(activity['model'],'gpt-5.4')
        self.assertFalse(activity['round'])
        self.assertEqual(self.guard.summary(r.HOME)['unread'],1)
        self.assertEqual(r.head(),original)
        for text in ('outersecret','Never read outside','*** Update File:'):
            self.assertNotIn(text,str(item))

    def test_native_patch_targets_only_and_same_trigger_multiple_files(self):
        self.add()
        other=self.file.with_name('second.txt')
        other.write_bytes(b'second')
        second=self.module.protect(other,self.window)
        third=self.file.with_name('third.txt')
        third.write_bytes(b'third')
        self.module.protect(third,self.window)
        first=self.file.relative_to(r.ROOT).as_posix()
        change='*** Begin Patch\n*** Update File: '+first+'\n@@\n-'+self.private_marker+'\n+*** Delete File: pair-lab/third.txt\n*** Delete File: pair-lab/second.txt\n*** End Patch\n'
        self.file.write_bytes(b'1')
        other.unlink()
        third.write_bytes(b'3')
        data=dict(hook_event_name='PostToolUse',tool_name='apply_patch',tool_input=dict(input=change),
                  session_id='codex_session',turn_id='turn',cwd=str(r.ROOT),model='gpt-5.4-mini')
        hook=r.extension('adapters').hook('codex',data,{})
        self.guard.receipt(r,'codex',hook)
        self.watch.check()
        rows={row['id']:row for row in self.module.load()['items']}
        self.assertEqual(rows[self.id]['events'][0]['model'],'gpt-5.4-mini')
        self.assertEqual(rows[second]['events'][0]['evidence'],'target')
        self.assertEqual(rows[second]['events'][0]['kind'],'deleted')
        self.assertEqual(next(row['events'][0]['evidence'] for row in rows.values() if row['name'].endswith('third.txt')),'unknown')
        self.assertNotIn(self.private_marker,str(rows))
        self.assertNotIn('codex_session',str(rows))
        for text in ('run '+change,change.replace(first,'../file'),change[:-5],{'file_path':first,'patch':change}):
            self.assertFalse(r.extension('associations').edit_targets(dict(hook,tool_input=text)))
    def test_filtered_edit_does_not_inherit_previous_public_model(self):
        self.add()
        a=r.extension('adapters')
        base=dict(session_id='trial',turn_id='t',cwd=str(r.ROOT))
        r.record('codex',a.hook('codex',dict(base,hook_event_name='UserPromptSubmit',prompt='edit',model='gpt-5.4'),{}))
        self.file.write_bytes(b'changed')
        event=dict(base,hook_event_name='PostToolUse',tool_name='edit',model='not-for-index',tool_input=dict(path=str(self.file)))
        self.guard.receipt(r,'codex',a.hook('codex',event,{}))
        self.assertFalse(self.item()['events'][0]['model'])
        self.assertNotIn('not-for-index',str(self.item()))
    def test_harness_no_shell_exit_and_antigravity_failure(self):
        self.add()
        self.file.write_bytes(b'from harness')
        a=r.extension('adapters')
        data=dict(hook_event_name='PostToolUse',session_id='sid',turn_id='1',tool_name='edit',cwd=str(r.ROOT),
                  model='deepseek-v4-pro',session_origin='subagent',tool_input=dict(path=str(self.file)),
                  tool_response=dict(exit_code=None,tool_error=False,output=self.private_marker))
        r.record('deepseek',a.hook('deepseek',data,{}))
        first=self.item()['events'][0]
        self.assertEqual(first['model'],'deepseek-v4-pro')
        self.assertEqual(first['role'],'subagent')
        self.assertNotIn(self.private_marker,str(first))
        data=dict(hookEventName='PostToolUse',conversationId='sample',cwd=str(r.ROOT),modelName='gemini-3-pro',
                  toolCall=dict(name='write_file',args=dict(Path=str(self.file))))
        with patch.dict(r.CFG,antigravity=True):
            self.file.write_bytes(b'unknown')
            r.record('antigravity',a.hook('antigravity',data|dict(error=self.private_marker),{}))
            self.assertEqual(self.item()['events'][0]['evidence'],'unknown')
            self.file.write_bytes(b'from antigravity')
            r.record('antigravity',a.hook('antigravity',data,{}))
            self.assertEqual(self.item()['events'][0]['model'],'gemini-3-pro')
    def test_guard_runs_during_privacy_block_without_capturing_document(self):
        self.add()
        monitor=r.extension('monitor')
        now=[0]
        (r.ROOT/'pair-lab/maker.gd').write_text('password'+' = "dummy-fixture"')
        def wait(timeout):
            if now[0]<8<=now[0]+timeout:self.file.write_bytes(b'new')
            now[0]+=timeout
        clock=type('Clock',(),dict(monotonic=lambda:now[0],time=lambda:0))
        with patch.object(r,'build_id',return_value='fixture'),patch.object(monitor,'time',clock), \
             patch.object(self.guard,'notify') as notify,patch.object(
                r.extension('watch_backend'),'open_watcher',return_value=contextlib.nullcontext((lambda items:True,wait,{}))):
            monitor.run(r,lambda:now[0]<20)
        notify.assert_called_once_with(r)
        self.assertTrue((r.HOME/'capture.issue').exists())
        self.assertEqual(self.item()['unread'],1)
        self.assertNotIn(self.file.name,r.git('ls-tree','-r','main'))
    def test_delayed_source_not_evidence_for_unrelated_edit(self):
        self.add(r.ROOT/'model.js')
        (r.HOME/'sources.enabled').touch()
        sources=r.extension('sources')
        reader=sources.Reader(r,r.HOME/'client')
        reader.paths={'kimi-cli':reader.paths['kimi-cli']}
        def report(path,recorder,state,emit,*args):
            emit('kimi','fixture','turn','activity','kimi-cli','',file='model.js',event_ms=int((time.time()-delay)*1000))
        with patch.object(sources,'kimi',report):
            for delay in (300,0):
                (r.ROOT/'model.js').write_text('x='+str(delay))
                reader.poll()
                self.assertEqual(self.item()['events'][0]['evidence'],'unknown' if delay else 'target')
