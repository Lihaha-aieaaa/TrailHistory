"""Synthetic local discussions. No account, real client or network required."""
import os,secrets,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r

class Vault(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder=Path(temp.name).resolve()
        cm=patch.multiple(r,HOME=folder/'store',ROOT=folder/'project',BASE=folder/'store')
        cm.start();self.addCleanup(cm.stop)
        r.HOME.mkdir();r.ROOT.mkdir()
        self.v=r.extension('vault_store')
        self.passphrase=secrets.token_hex(16)
        self.ask='private example '+secrets.token_hex(10)
        self.rows=(('user',self.ask),('assistant','Visible reply.'))
        self.out=folder/'copy.thbackup'

    def start(self,**kw):
        self.v.create(r,self.passphrase,approved=True,**kw)
        return self.v.settings(r)

    def save(self,key='turn',sid='session',rows=None,**kw):
        return self.v.seal(r,self.cfg['epoch'],'kimi',sid,key,rows or self.rows,**kw)

    def test_off_by_default_requires_consent(self):
        self.assertIn('vault_store.py',r.RUNTIME)
        self.assertEqual(self.v.status(r)['state'],'off')
        self.assertFalse(list(r.HOME.iterdir()))
        for password,approved in ((self.passphrase,False),('short',True)):
            with self.assertRaises(ValueError):self.v.create(r,password,approved=approved)
        self.assertFalse(list(r.HOME.iterdir()))
        self.cfg=self.start()
        self.assertFalse(self.cfg['automatic'])
        with self.assertRaises(ValueError):self.start()
        with self.assertRaises(ValueError):self.save()
        self.assertEqual(self.v.entries(r),[])

    def test_recover_without_source_index_or_project(self):
        self.cfg=self.start(automatic=True)
        uid=self.save()
        self.assertEqual(uid,self.save())
        self.assertEqual(len(self.v.entries(r)),1)
        self.v.export(r,uid,self.out)
        with self.assertRaises(FileExistsError):self.v.export(r,uid,self.out)
        for path in [self.out]+[f for f in r.HOME.rglob('*') if f.is_file()]:
            for secret in (self.ask,self.passphrase,str(r.ROOT),'session','Visible reply.'):
                self.assertNotIn(secret.encode(),path.read_bytes())
        r.HOME.rename(r.HOME.with_name('moved'))
        r.ROOT.rmdir()
        with self.assertRaises(ValueError):self.v.recover(r,self.out,'wrong passphrase')
        record=self.v.recover(r,self.out,self.passphrase)
        self.assertEqual(record['rows'],[list(x) for x in self.rows])
        self.assertEqual(record['agent'],'kimi')
        self.assertFalse(r.HOME.exists())
        self.out.write_bytes(self.out.read_bytes()[:-1]+b'XX')
        with self.assertRaises(ValueError):self.v.recover(r,self.out,self.passphrase)

    def test_quota_keeps_earlier_rounds_and_refuses_overflow(self):
        self.cfg=self.start(automatic=True,limit=1)
        uid=self.save()
        for i in range(8):
            try:self.save(str(i),rows=(('user','Test'),('assistant',secrets.token_hex(220000))))
            except self.v.Full:break
        else:self.fail('quota bypassed')
        self.assertLessEqual(self.v.status(r)['bytes'],1024**2)
        self.assertEqual(self.v.restore(r,uid,self.passphrase)['rows'][0][1],self.ask)

    def test_reminder_counts_unreviewed_sessions_not_turns(self):
        with patch.object(time,'time',return_value=100000):
            self.cfg=self.start(automatic=True,remind='count')
            ids=[self.save(str(i)) for i in range(8)]
            self.assertEqual(self.v.status(r)['waiting'],1)
            self.assertFalse(self.v.status(r)['due'])
            ids+=[self.save(str(i+8),str(i)) for i in range(4)]
            self.assertTrue(self.v.status(r)['due'])
            self.v.snooze(r)
            self.assertFalse(self.v.status(r)['due'])
        with patch.object(time,'time',return_value=200000):
            self.assertTrue(self.v.status(r)['due'])
            self.v.reviewed(r,self.v.restore(r,ids[-1],self.passphrase))
            self.assertFalse(self.v.status(r)['due'])
            self.v.configure(r,remind='daily')
            self.assertTrue(self.v.status(r)['due'])
            self.v.configure(r,remind='never')
            self.assertFalse(self.v.status(r)['due'])

    def test_revocation_does_not_destroy_existing_data(self):
        self.cfg=self.start(automatic=True)
        uid=self.save()
        self.v.configure(r,automatic=False)
        with self.assertRaises(ValueError):self.save('new')
        with self.assertRaises(ValueError):self.v.configure(r,automatic=True)
        self.v.configure(r,automatic=True,approved=True)
        with self.assertRaises(ValueError):self.save('old')
        self.assertEqual(self.v.restore(r,uid,self.passphrase)['agent'],'kimi')
        with self.assertRaises(ValueError):self.v.remove(r,uid,self.passphrase)
        with self.assertRaises(ValueError):self.v.remove(r,uid,'wrong password',approved=True)
        self.assertEqual(len(self.v.entries(r)),1)
        self.v.remove(r,uid,self.passphrase,approved=True)
        self.assertEqual(self.v.entries(r),[])

    def test_backup_only_opt_out_covers_split_verbs_without_reclassifying_prompts(self):
        for ask in ("Don't back this up.",'Do not back this conversation up.','Please avoid backing up the conversation.',
                    'Skip this backup.','No backups please.','Do NOT back up my messages.',
                    '本次对话拒绝备份。','这轮讨论无需备份。','嚴禁備份本輪對話。','这次不要做备份','請勿備\u200b份。','关闭自动备份'):
            with self.subTest(ask=ask):
                self.assertTrue(self.v.veto(r,ask))
                self.assertNotEqual(r.extension('prompt_policy').refusal(ask),'record')
        for ask in ('Back this up on my machine.','Please test the backup feature.','备份完成了吗？',
                    '不要上传。请在本地备份。','请测试备份和恢复','Please do not upload the backup.'):
            self.assertFalse(self.v.veto(r,ask),ask)

    def test_no_hidden_context_or_links(self):
        self.cfg=self.start(automatic=True)
        for invalid in [(('tool',self.ask),),(('user','do not back up this conversation'),),
                        (('user','不要备份这段'),),(('assistant','<image source="x">'),)]:
            with self.assertRaises(ValueError):self.save(rows=invalid)
        self.assertFalse(self.v.entries(r))
        with self.assertRaises(ValueError):self.save(rows=self.rows,manual=True)
        if os.name!='nt':
            item=self.save()
            self.v.export(r,item,self.out)
            shortcut=self.out.with_suffix('.link')
            shortcut.symlink_to(self.out)
            with self.assertRaises(ValueError):self.v.recover(r,shortcut,self.passphrase)

    def test_mask_selection_uses_original_offsets_even_around_escaped_characters(self):
        view=r.extension('discussion_panel')
        for original in ('A1234 在 工程\u00a0组','A1234 在 👩\u200d💻','\u202e A1234 \u2069',
                         '👩\u200d💻\r\nA1234 后文','\\u200d\u200dA1234'):
            with self.subTest(original=original):
                shown=view.visible(original)
                start=shown.index('A1234')
                a,b=view.original_span(original,shown,start,start+5)
                self.assertEqual(original[a:b],'A1234')
                self.assertEqual(view.original_span(original,shown,0,len(shown)),(0,len(original)))
        original='注\u200d意'
        shown=view.visible(original)
        self.assertEqual(shown,'注\\u200d意')
        self.assertEqual(view.original_span(original,shown,1,7),(1,2))
        for start,end in ((1,2),(3,7),(0,4),(-1,2),(2,len(shown)+1),(0,0)):
            self.assertIsNone(view.original_span(original,shown,start,end))
        self.assertIsNone(view.original_span(original,'modified',0,1))

    def test_review_can_only_mask_the_opened_revision(self):
        self.cfg=self.start(automatic=True)
        uid=self.save()
        old=self.v.restore(r,uid,self.passphrase)
        unchanged=self.v.restore(r,uid,self.passphrase)
        for spans in ([(0,0,50_000)],[(7,0,1)],[(0,-1,3)],[],[(1,0,3),(1,2,4)]):
            with self.assertRaises(ValueError):self.v.mask(r,uid,old,spans,approved=True)
        with self.assertRaises(ValueError):self.v.mask(r,uid,old,[(0,0,3)])
        marked=self.v.mask(r,uid,old,[(0,0,7)],approved=True)
        self.assertEqual(marked['rows'][0][1],'[REDACTED]'+self.ask[7:])
        self.assertEqual(self.v.restore(r,uid,self.passphrase),marked)
        with self.assertRaises(ValueError):self.v.mask(r,uid,unchanged,[(0,0,3)],approved=True)
        with self.assertRaises(ValueError):self.v.reviewed(r,unchanged)
        self.assertEqual(self.v.status(r)['waiting'],1)
        self.assertEqual(self.v.restore(r,uid,self.passphrase),marked)

    def test_damaged_install_retries_without_partial_vault(self):
        with patch.object(self.v.sqlite3,'connect',side_effect=self.v.sqlite3.OperationalError('aborted')):
            with self.assertRaises(self.v.sqlite3.OperationalError):self.start()
        self.assertFalse(self.v.exists(r))
        self.start()
        self.assertEqual(self.v.status(r)['state'],'manual')

    def test_old_window_cannot_silently_reenable_recording(self):
        self.start(automatic=True)
        saved=self.v.status(r,options=True)
        self.v.configure(r,automatic=False)
        with self.assertRaises(ValueError):
            self.v.configure(r,automatic=True,approved=True,expected=saved['revision'])
        self.assertEqual(self.v.status(r)['state'],'manual')

    def test_multiple_windows_cannot_undo_limits_and_snooze_policy(self):
        self.cfg=self.start(automatic=True)
        old=self.v.status(r,options=True)
        self.v.configure(r,remind='never',limit=1)
        with self.assertRaises(self.v.Changed):
            self.v.configure(r,expected=old['revision'],automatic=False,remind='daily',limit=32)
        now=self.v.status(r,options=True)
        self.assertEqual((now['limit'],now['remind']),(1,'never'))
        self.save()  # A reminder change leaves eligible jobs in the same consent epoch.
        self.v.configure(r,expected=now['revision'],automatic=False)
        self.assertEqual(self.v.status(r)['state'],'manual')

    def test_cannot_export_to_another_registered_project(self):
        self.cfg=self.start(automatic=True)
        uid=self.save()
        folder=r.ROOT.with_name('Elsewhere')
        folder.mkdir()
        r.write(r.BASE/'projects.json',{'elsewhere':{'root':str(folder)}})
        for target in (folder,r.ROOT,r.HOME):
            with self.assertRaises(ValueError):self.v.export(r,uid,target/'a.thbackup')
            if target.with_name(target.name.upper()).exists():
                with self.assertRaises(ValueError):self.v.export(r,uid,target.with_name(target.name.upper())/'alias.thbackup')
        self.assertFalse(list(folder.iterdir()))

    def test_corrupt_data_cannot_be_exported_and_io_errors_leave_no_copy(self):
        self.cfg=self.start(automatic=True)
        uid=self.save()
        with patch.object(os,'fsync',side_effect=OSError('no space')):
            with self.assertRaises(OSError):self.v.export(r,uid,self.out)
        self.assertFalse(self.out.exists())
        with self.v.database(r,write=True) as db:
            blob=db.execute('SELECT body FROM copies').fetchone()[0]
            db.execute('UPDATE copies SET body=?',(blob[:-1]+bytes([blob[-1]^1]),))
        with self.assertRaises(ValueError):self.v.export(r,uid,self.out)
        self.assertFalse(self.out.exists())

    def test_broken_vault_does_not_hide_other_projects(self):
        self.cfg=self.start(automatic=True)
        with self.v.database(r,write=True) as db:
            db.execute('ALTER TABLE settings RENAME COLUMN pub TO damaged')
        self.assertEqual(self.v.summary(r)['state'],'error')

    @unittest.skipIf(os.name=='nt','POSIX modes')
    def test_public_permissions_suspend_private_writes(self):
        self.cfg=self.start(automatic=True)
        db=r.HOME/self.v.DB/'store.sqlite'
        for path in (db,db.parent):
            before=path.stat().st_mode
            path.chmod(before|0o044)
            with self.assertRaises(ValueError):self.save()
            self.assertEqual(self.v.summary(r)['state'],'error')
            path.chmod(before)

    def test_windows_line_endings_preserved(self):
        self.cfg=self.start(automatic=True)
        rows=[['user','x\r\ny'],['assistant','ok']]
        uid=self.save(rows=rows)
        self.assertEqual(self.v.restore(r,uid,self.passphrase)['rows'],rows)
        with self.assertRaises(ValueError):self.save('bad',rows=[['user','x\ry'],['assistant','ok']])

    def test_read_only_status_is_bounded_during_writer_lock(self):
        self.cfg=self.start(automatic=True)
        db=self.v.sqlite3.connect(r.HOME/self.v.DB/'store.sqlite')
        try:
            db.execute('BEGIN EXCLUSIVE')
            start=time.monotonic()
            self.assertEqual(self.v.summary(r)['state'],'error')
            self.assertLess(time.monotonic()-start,1.0)
        finally:db.close()

    def test_pending_queue_can_never_exceed_authorized_storage(self):
        self.cfg=self.start(automatic=True,limit=1)
        with self.v.database(r,write=True) as db:
            size=db.execute('PRAGMA page_size').fetchone()[0]
            self.assertLessEqual(db.execute('PRAGMA max_page_count').fetchone()[0]*size,1024**2)
        self.v.configure(r,limit=2)
        self.assertEqual(self.v.status(r)['limit'],2)
        self.v.configure(r,limit=1,automatic=False)
        self.assertEqual(self.v.status(r)['state'],'manual')

    def test_manual_repeat_after_mask_preserves_privacy(self):
        self.cfg=self.start()
        uid=self.save(manual=True,approved=True)
        opened=self.v.restore(r,uid,self.passphrase)
        shown=self.v.mask(r,uid,opened,[(0,0,7)],approved=True)
        with self.assertRaises(self.v.Duplicate):self.save(manual=True,approved=True)
        self.assertEqual(self.v.restore(r,uid,self.passphrase),shown)

    def test_selected_revision_required_for_delete_and_export(self):
        self.cfg=self.start()
        uid=self.save(manual=True,approved=True)
        revision=self.v.entries(r)[0]['digest']
        self.v.remove(r,uid,self.passphrase,approved=True,expected=revision)
        self.assertEqual(uid,self.save(manual=True,approved=True))
        with self.assertRaises(ValueError):self.v.remove(r,uid,self.passphrase,approved=True,expected=revision)
        with self.assertRaises(ValueError):self.v.export(r,uid,self.out,expected=revision)
        self.assertFalse(self.out.exists())
        self.assertEqual(len(self.v.entries(r)),1)

    def test_damaged_entry_does_not_hide_other_entries(self):
        self.cfg=self.start(automatic=True)
        good=self.save()
        bad=self.save('another')
        with self.v.database(r,write=True) as db:
            db.execute('UPDATE copies SET cohort=NULL WHERE uid=?',(bad,))
        rows=self.v.entries(r)
        self.assertEqual([row['uid'] for row in rows if not row.get('damaged')],[good])
        self.assertTrue(any(row.get('damaged') for row in rows))
        self.assertEqual(self.v.restore(r,good,self.passphrase)['rows'][0][1],self.ask)

    def test_next_due_and_scoped_status_do_not_scan(self):
        import io,json,contextlib
        self.cfg=self.start(automatic=True)
        self.assertIsNone(self.v.status(r)['nextDue'])
        self.save()
        out=io.StringIO()
        with patch.object(r,'inventory',side_effect=AssertionError),contextlib.redirect_stdout(out):
            r.extension('projects').main(r,['backup-status','default','unregistered'])
        summary=json.loads(out.getvalue())
        self.assertEqual(set(summary),{'default'})
        self.assertEqual(summary['default']['nextDue'],self.v.entries(r)[0]['created']+86400)
        self.assertNotIn('digest',out.getvalue())
        self.assertNotIn('epoch',out.getvalue())
        with patch.object(time,'time',return_value=2000000000):
            self.v.snooze(r)
            self.assertEqual(self.v.status(r)['nextDue'],2000086400)
        self.v.configure(r,remind='never')
        self.assertIsNone(self.v.status(r)['nextDue'])

    def test_acknowledge_missed_jobs(self):
        self.cfg=self.start(automatic=True)
        with self.v.database(r,write=True) as db:db.execute("UPDATE settings SET issue='full'")
        self.v.configure(r,limit=40)
        self.assertEqual(self.v.status(r)['issue'],'')

    def test_archived_project_is_read_only_even_after_open(self):
        self.cfg=self.start(automatic=True)
        uid=self.save()
        with patch.object(r,'CFG',dict(r.CFG,archived=True)):
            self.assertTrue(self.v.restore(r,uid,self.passphrase))
            with self.assertRaises(ValueError):self.v.configure(r,limit=60)
            with self.assertRaises(ValueError):self.v.remove(r,uid,self.passphrase,approved=True)
        self.assertEqual(self.v.status(r)['total'],1)
