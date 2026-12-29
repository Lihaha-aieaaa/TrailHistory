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

    def settings(self,version='0.7.0-beta.4',build=1):
        (self.path/'settings.json').write_text(json.dumps(dict(version=version,updates=True)))
        (self.path/'manifest.json').write_text(json.dumps(dict(version=version,build=build)))

    def test_scheduled_requests_are_inert_even_if_legacy_preference_is_true(self):
        self.settings()
        with patch.object(update,'fetch',return_value=b'[]') as fetch,patch.object(update,'install') as apply:
            self.assertIsNone(update.check(self.path,scheduled=True))
            fetch.assert_not_called()
            apply.assert_not_called()
            self.assertFalse((self.path/'update-check.txt').exists())

    def test_manual_check_is_read_only_and_does_not_download_or_stop_anything(self):
        self.settings()
        before={p.name:p.read_bytes() for p in self.path.iterdir()}
        with patch.object(update,'fetch',return_value=json.dumps([self.release]).encode()) as fetch,patch.object(update,'install') as apply:
            item=update.check(self.path)
            self.assertEqual(item.target,self.version)
            fetch.assert_called_once_with('https://api.github.com/repos/'+update.REPO+'/releases?per_page=20')
            apply.assert_not_called()
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.path.iterdir()})

    def test_manual_retry_after_offline_check_and_obsolete_timestamp(self):
        self.settings()
        outside=self.path/'unrelated'
        outside.write_bytes(b'sample')
        stamp=self.path/'update-check.txt'
        stamp.symlink_to(outside)
        with patch.object(update,'fetch',side_effect=[OSError('offline'),b'[]']) as fetch:
            with self.assertRaises(OSError):update.check(self.path)
            self.assertIsNone(update.check(self.path))
            self.assertEqual(fetch.call_count,2)
        self.assertTrue(stamp.is_symlink())
        self.assertEqual(outside.read_bytes(),b'sample')

    def test_release_build_suffix_and_current_channel(self):
        current='1.0.0-rc.6'
        def release(tag):
            entry=dict(self.release['assets'][0],browser_download_url=f'https://github.com/{update.REPO}/releases/download/{tag}/{update.ASSET}')
            return dict(self.release,tag_name=tag,assets=[entry],prerelease=True)
        self.settings(current,4)
        rows=[release('v'+current+suffix) for suffix in ('','.build.4','.build.5','.build.12','.build.09','.build.0','.build.-1','.build.13/other')]
        with patch.object(update,'fetch',return_value=json.dumps(rows).encode()):
            item=update.check(self.path)
            self.assertEqual(item.build,12)
            self.assertEqual(item.target,current)
            self.assertEqual(item.page,'https://github.com/'+update.REPO+'/releases/tag/v'+current+'.build.12')
            with self.assertRaises(ValueError):update.install_checked(self.path,item)
        self.assertIsNone(update.candidate(rows,current,12))
        self.assertIsNone(update.candidate(rows,'1.0.0',1))
        self.assertEqual(update.candidate([*rows,release('v1.0.0')],current,4).target,'1.0.0')

    def test_confirmed_install_pins_offer_and_rereads_local_state(self):
        self.settings()
        data=json.dumps([self.release]).encode()
        with patch.object(update,'fetch',return_value=data):
            offer=update.check(self.path)
        with patch.object(update,'fetch',return_value=b'changed') as fetch,patch.object(update,'install') as apply:
            for invalid in (offer._replace(url='https://example.org/other'),offer._replace(target='0.7.0-beta.3')):
                with self.assertRaises(ValueError):update.install_checked(self.path,invalid)
            for marker in ('uninstalled','maintenance'):
                path=self.path/marker
                path.touch()
                with self.assertRaises(ValueError):update.install_checked(self.path,offer)
                path.unlink()
            self.settings('0.7.0-beta.4',2)
            with self.assertRaises(ValueError):update.install_checked(self.path,offer)
            fetch.assert_not_called()
            self.settings()
            with self.assertRaisesRegex(ValueError,'digest'):update.install_checked(self.path,offer)
            fetch.assert_called_once_with(offer.url)
            apply.assert_not_called()

    def test_login_never_runs_an_updater(self):
        import login
        (self.path/'settings.json').write_text(json.dumps(dict(updates=True,autostart=True,python='python')))
        with patch.object(login,'__file__',str(self.path/'login.py')),patch.object(login.subprocess,'run') as run:
            login.main()
        self.assertEqual(run.call_count,1)
        self.assertEqual(run.call_args.args[0][-1],'start')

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

    def test_next_release_supports_rc6_without_another_version_list_edit(self):
        for current in ('1.0.0-rc.1','1.0.0-rc.6','1.0.0-rc.11','1.0.0'):
            self.assertTrue(update.migratable(current,'1.0.0'),current)
        for current in (None,'-rc.6','1.0.0-rc.0','v1.0.0-rc.6','1.0.0-rc.01','1.0.0-rc.7','1.0.0','0.7.0-beta.7','0.1.0','2.0.0'):
            self.assertFalse(update.migratable(current,'1.0.0-rc.6'),current)

    def test_a_temporary_stop_interrupted_before_replacement_is_durable(self):
        host=update.platform_host()
        intent=self.path/'maintenance'
        def remember(restart):
            intent.write_text('restart' if restart else 'stopped')
            raise InterruptedError('before worker stop')
        with patch.object(host,'running',return_value=True):
            with self.assertRaises(InterruptedError):
                host.stop_watcher(self.path,for_upgrade=True,before_stop=remember)
        self.assertEqual(intent.read_text(),'restart')
        self.assertFalse((self.path/'stop.request').exists())
