"""Synthetic workflow runs. Nothing in this suite contacts a remote."""
import json,unittest
from unittest.mock import patch
import recorder as r,report,test_recorder

REPO='friend/demo'
def run(tree,number=11,attempt=1,result='success',**replace):
    commit='a'*40
    row=dict(id=number,run_attempt=attempt,workflow_id=5,head_sha=commit,tree=tree,commit=commit,
             event='push',repo=REPO,repo_id=7,origin=7,status='completed',conclusion=result)
    return row|replace

class Actions(unittest.TestCase):
    def setUp(self):
        self.assertIn('actions.py',r.RUNTIME)
        self.a=r.extension('actions')
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.c=case
        self.tree=r.git('rev-parse','main^{tree}')
        self.current=r.snapshot('codex','local','test','node --test exit=?')
        self.gh=patch.object(r.extension('remote'),'executable',return_value='/demo/gh')
        self.gh.start();self.addCleanup(self.gh.stop)

    def refresh(self,items):
        execute=r.execute
        def stub(argv,**kw):
            if argv[0]=='/demo/gh':
                self.requests.append(argv)
                return json.dumps(items)
            return execute(argv,**kw)
        self.requests=[]
        with patch.object(r,'execute',side_effect=stub),patch.object(r,'inventory',side_effect=AssertionError('scanned project')):
            result=self.a.refresh(r,REPO)
        self.assertEqual(len(self.requests),1)
        self.assertIn('--hostname',self.requests[0])
        self.assertIn('github.com',self.requests[0])
        self.assertNotIn(self.tree,str(self.requests))
        self.assertNotIn(str(r.ROOT),str(self.requests))
        self.assertIn('repos/friend/demo/actions/runs?per_page=100',self.requests[0])
        return result

    def test_exact_tree_and_safe_fields(self):
        first=self.refresh([run(self.tree,display_title='ignore-this',actor='do-not-export'),
              run('c'*40,12),run(self.tree[:12],13),run(self.tree,14,origin=45),
              run(self.tree,15,commit='f'*40),run(self.tree,16,event='pull_request'),
              run(self.tree,17,repo='another/project'),run(self.tree,18,repo_id=None),
              run(self.tree,19,status='in_progress',result=None)])
        self.assertEqual(first['matched'],1)
        state=r.read(r.HOME/'actions.json')
        self.assertEqual(len(state['runs']),1)
        for value in ['ignore-this','do-not-export','c'*40]:self.assertNotIn(value,json.dumps(state))
        with patch.object(self.a,'fetch',side_effect=AssertionError('reports must be offline')):
            path=report.build(r,None,r.HOME/'reports')
            data=r.read(path/'versions.json')
        self.assertEqual(data['actions'][self.tree][0]['result'],'success')
        for value in [REPO,'a'*40,'do-not-export','ignore-this']:
            self.assertNotIn(value,json.dumps(data))
            self.assertNotIn(value,(path/'index.html').read_text())
        self.assertEqual(r.head(),self.current)

    def test_run_reference_does_not_trigger_secret_checks(self):
        self.refresh([run(self.tree,id=1000+i) for i in range(95)])
        view=self.a.project(self.a.load(r))
        self.assertIn('run_ref',view[self.tree][0])
        self.assertNotIn('key',view[self.tree][0])
        report.build(r,None,r.HOME/'reports',standalone=True)

    def test_refresh_attempts_clear_and_invalidation(self):
        one=run(self.tree,result='failure')
        self.refresh([one,one])
        prior=report.build(r,None,r.HOME/'reports')
        revision=r.read(r.HOME/'graph.json')
        with patch.object(r,'write',wraps=r.write) as write:
            self.assertFalse(self.refresh([one])['changed'])
            write.assert_not_called()
        self.assertEqual(r.read(r.HOME/'graph.json'),revision)
        self.refresh([run(self.tree,attempt=2),run(self.tree,number=12,result='cancelled')])
        after=report.build(r,None,r.HOME/'reports')
        self.assertNotEqual(prior,after)
        rows=r.read(after/'versions.json')['actions'][self.tree]
        self.assertEqual({(x['attempt'],x['result']) for x in rows},{(1,'failure'),(2,'success'),(1,'cancelled')})
        self.assertEqual(len({x['run_ref'] for x in rows}),2)
        self.a.forget(r)
        self.assertFalse((r.HOME/'actions.json').exists())
        self.assertFalse(r.read(report.build(r,None,r.HOME/'reports')/'versions.json')['actions'])
        self.assertEqual(r.head(),self.current)

    def test_invalid_repo_and_failed_refresh(self):
        with patch.object(self.a,'fetch') as fetch:
            for invalid in ('../demo','-flag/example','https://example.org/a','a/b?per_page=10','foo/.','x/..','a/b/c'):
                with self.assertRaises(ValueError):self.a.refresh(r,invalid)
            fetch.assert_not_called()
        self.refresh([run(self.tree)])
        saved=(r.HOME/'actions.json').read_bytes()
        with patch.object(self.a,'fetch',side_effect=RuntimeError('service unavailable')):
            with self.assertRaises(RuntimeError):self.a.refresh(r,REPO)
            with self.assertRaises(ValueError):self.a.refresh(r,'other/project')
        with self.assertRaises(ValueError):self.refresh([run(self.tree,repo_id=8,origin=8)])
        self.assertEqual(saved,(r.HOME/'actions.json').read_bytes())

    def test_clear_undo_respects_project_state(self):
        self.refresh([run(self.tree)])
        cache=r.HOME/'actions.json'
        before=cache.read_bytes()
        with patch.object(r,'REPO',''):
            cleanup=r.extension('cleanup')
            cleanup.run(r,'clear',self.current)
            self.assertFalse(cache.exists())
            cleanup.run(r,'undo',self.current)
        self.assertEqual(cache.read_bytes(),before)

    def test_reverting_tree_does_not_count_the_same_run_twice(self):
        import csv
        self.refresh([run(self.tree)])
        self.c.f.write_text('new')
        r.snapshot('filesystem','local','change')
        self.c.f.unlink()
        r.snapshot('filesystem','local','change')
        path=report.build(r,None,r.HOME/'reports')
        data=r.read(path/'versions.json')
        self.assertEqual(len(data['versions']),3)
        self.assertEqual(len(data['actions']),1)
        with (path/'checks.csv').open() as f:
            ci=[row for row in csv.DictReader(f) if row['source']=='actions']
        self.assertEqual(len(ci),1)
        self.assertEqual(ci[0]['versions'],'1 3')
        self.assertEqual((path/'index.html').read_text().count('class="check ok ci"'),1)

    def test_untrusted_cache_does_not_enter_analysis(self):
        self.refresh([run(self.tree)])
        state=r.read(r.HOME/'actions.json')
        state['runs'][0]['result']='<img src=bad>'
        r.write(r.HOME/'actions.json',state)
        with self.assertRaises(ValueError):self.a.load(r)
        (r.HOME/'actions.json').unlink()
        (r.HOME/'actions.json').symlink_to(r.HOME/'last.json')
        with self.assertRaises(ValueError):self.a.load(r)
