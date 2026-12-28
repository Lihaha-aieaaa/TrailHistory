import hashlib,io,json,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
import update

class Updates(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name).resolve()
        self.version='0.7.0-beta.5'
        self.release=dict(tag_name='v'+self.version,draft=False,prerelease=False,
            assets=[dict(name=update.ASSET,size=42,digest='sha256:'+'a'*64,
               browser_download_url=f'https://github.com/{update.REPO}/releases/download/v{self.version}/{update.ASSET}')])
    def test_stable_channel_even_when_mislabeled(self):
        self.assertIsNone(update.candidate([self.release],'0.6.1'))
        self.assertIsNone(update.candidate([self.release],'0.7.0'))
        self.assertIsNone(update.candidate([self.release],self.version))
        self.assertEqual(update.candidate([self.release],'0.7.0-beta.4')[1],self.version)

    def test_incomplete_release_does_not_mask_a_valid_update(self):
        current='0.7.0-beta.4'
        later='0.7.0-beta.6'
        sample=self.release['assets'][0]
        entry=dict(sample,browser_download_url=sample['browser_download_url'].replace(self.version,later))
        newer=dict(self.release,tag_name='v'+later,assets=[entry])
        baseline=update.candidate([self.release],current)
        for bad in (None,{},dict(newer,tag_name=None),dict(newer,draft=None),dict(newer,prerelease=None),
                    dict(newer,assets=None),dict(newer,assets=[None]),dict(newer,assets=[dict(entry,size=True)]),
                    dict(newer,assets=[dict(entry,digest=None)]),dict(newer,assets=[dict(entry,digest='sha256:abcd')])):
            with self.subTest(bad=bad):
                self.assertEqual(update.candidate([bad,self.release],current),baseline)
        self.assertEqual(update.candidate([dict(newer,assets=[{},entry])],current)[1],later)

    def test_rc_is_newer_than_beta_and_older_than_final(self):
        names=['1.0.0-beta.15','1.0.0-rc.1','1.0.0-rc.11','1.0.0']
        order=list(map(update.version,names))
        self.assertTrue(all(a<b for a,b in zip(order,order[1:])))
        self.assertFalse(update.version('1.0.0-rc'))
        def row(name):
            asset=self.release['assets'][0]
            return dict(self.release,tag_name='v'+name,assets=[dict(asset,
                browser_download_url=asset['browser_download_url'].replace(self.version,name))])
        candidates=list(map(row,names[1:-1]))
        self.assertIsNone(update.candidate(candidates,'0.9.0'))
        self.assertEqual(update.candidate(candidates,names[0])[1],names[2])
        self.assertEqual(update.candidate(candidates,names[1])[1],names[2])
        self.assertEqual(update.candidate([row(names[-1])],names[2])[1],names[-1])
    def test_never_stage_local_state_from_update(self):
        raw=io.BytesIO()
        with zipfile.ZipFile(raw,'w') as z:
            z.writestr('manifest.json',json.dumps(dict(version=self.version,runtime=['settings.json'])))
            for name in ('settings.json','setup.py','LICENSE'):z.writestr(name,'x')
        data=raw.getvalue()
        with self.assertRaises(ValueError):update.unpack(data,'sha256:'+hashlib.sha256(data).hexdigest(),self.version,self.path)
        self.assertFalse((self.path/'settings.json').exists())

    def test_failed_scheduled_check_is_rate_limited_but_manual_retry_works(self):
        (self.path/'settings.json').write_text(json.dumps(dict(version=self.version,updates=True)))
        host=update.platform_host()
        with patch.object(update,'fetch',side_effect=[OSError('offline'),b'[]']) as fetch:
            with self.assertRaises(OSError):update.apply_newer(self.path,True,host)
            update.apply_newer(self.path,True,host)
            self.assertEqual(fetch.call_count,1)
            update.apply_newer(self.path,False,host)
            self.assertEqual(fetch.call_count,2)

    def test_update_check_never_touches_a_linked_timestamp(self):
        (self.path/'settings.json').write_text(json.dumps(dict(version=self.version,updates=True)))
        outside=self.path/'unrelated'
        outside.write_bytes(b'sample')
        stamp=self.path/'update-check.txt'
        stamp.symlink_to(outside)
        with patch.object(update,'fetch',return_value=b'[]') as fetch:
            with self.assertRaises(ValueError):update.apply_newer(self.path,False,update.platform_host())
            fetch.assert_not_called()
        self.assertTrue(stamp.is_symlink())
        self.assertEqual(outside.read_bytes(),b'sample')
    def test_offline_downgrade_and_reinstall(self):
        (self.path/'settings.json').write_text(json.dumps(dict(version=self.version,manual=True)))
        with patch.object(update.subprocess,'run') as run:
            for version in (self.version,'0.7.0-beta.4','invalid'):
                (self.path/'manifest.json').write_text(json.dumps(dict(version=version)))
                with self.assertRaises(ValueError):update.bundled(self.path,self.path)
            run.assert_not_called()

    def test_upgrade_only_newer_explicit_build_of_same_candidate(self):
        new=self.path/'new'
        new.mkdir()
        for current,tag,number,want in [('1.0.0-rc.5','1.0.0-rc.5',2,True),
                                        ('1.0.0-rc.5','1.0.0-rc.5',1,False),
                                        ('1.0.0-rc.5','1.0.0-rc.5','3',False),
                                        ('1.0.0','1.0.0',2,False),('1.0.0','1.0.0-rc.5',3,False)]:
            (self.path/'manifest.json').write_text(json.dumps(dict(version=current)))
            (new/'manifest.json').write_text(json.dumps(dict(version=tag,build=number)))
            self.assertEqual(update.newer_bundle(self.path,new,current),want)
            if tag==current:self.assertFalse(update.newer_bundle(new,self.path,tag))

    def test_new_installer_stops_legacy_watch_without_old_lock_code(self):
        from unittest.mock import Mock
        host=Mock()
        base=self.path/'installed'
        for active in (True,False):
            host.stop_watcher.return_value=active
            with patch.object(update.subprocess,'run') as run:
                update.install(base,self.path,dict(manual=True,python='python'),host)
                host.stop_watcher.assert_called_once_with(base,for_upgrade=True)
                calls=[entry.args[0][-1] for entry in run.call_args_list]
                self.assertEqual(calls,['upgrade','start'] if active else ['upgrade'])
            host.reset_mock()

    def test_restore_running_watcher_after_failed_upgrade(self):
        from unittest.mock import Mock
        host=Mock()
        host.stop_watcher.return_value=True
        with patch.object(update.subprocess,'run',side_effect=[RuntimeError('failed upgrade'),None]) as run:
            with self.assertRaisesRegex(RuntimeError,'failed upgrade'):
                update.install(self.path,self.path,dict(manual=True,python='python'),host)
        self.assertEqual([entry.args[0][-1] for entry in run.call_args_list],['upgrade','start'])

    def test_busy_upgrade_retries_restart_only_for_temporary_stop(self):
        host=update.platform_host()
        cfg=dict(manual=True,python='python')
        for explicit in (False,True):
            with self.subTest(explicit=explicit),patch.object(update.subprocess,'run') as run:
                with host.locked(self.path/'watch.lock'):
                    # Real file contention, fake elapsed time. No installer may run yet.
                    with patch.object(host.time,'monotonic',side_effect=range(0,10000,1000)):
                        with self.assertRaises(TimeoutError):update.install(self.path,self.path,cfg,host)
                run.assert_not_called()
                self.assertTrue((self.path/'stop.request').exists())
                if explicit:host.stop_watcher(self.path)
                update.install(self.path,self.path,cfg,host)
                calls=[call.args[0][-1] for call in run.call_args_list]
                self.assertEqual(calls,['upgrade'] if explicit else ['upgrade','start'])
                self.assertFalse((self.path/'stop.request').exists())

    def test_upgrade_respects_prior_stop_and_rejects_link(self):
        host=update.platform_host()
        stop=self.path/'stop.request'
        stop.touch()
        with patch.object(host,'running',return_value=True):
            self.assertFalse(host.stop_watcher(self.path,for_upgrade=True))
        target=self.path/'unrelated'
        target.write_bytes(b'private')
        stop.symlink_to(target)
        with self.assertRaises(ValueError):host.stop_watcher(self.path,for_upgrade=True)
        self.assertEqual(target.read_bytes(),b'private')
        self.assertTrue(stop.is_symlink())
