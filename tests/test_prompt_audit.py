"""Only synthetic prompt commits in an empty local repository."""
import contextlib,io,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r

def run(*args):
    out=io.StringIO()
    with contextlib.redirect_stdout(out):
        r.command(['privacy',*args])
    return out.getvalue()

def audit(*args):
    return json.loads(run('--prompts','--json',*args))

class PromptAudit(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home=patch.object(r,'HOME',Path(folder.name).resolve())
        home.start()
        self.addCleanup(home.stop)
        r.execute([r.GIT,'init','--bare','--template=','-b','main',str(r.HOME/'history.git')])
        self.tree=r.git('mktree',stdin=b'')
        self.head=None
        self.commit('baseline-only','[baseline local] initial')

    def commit(self,body,title='[codex abcdef0123] prompt model-fixture'):
        parents=('-p',self.head) if self.head else ()
        self.head=r.git('commit-tree',self.tree,*parents,stdin=(title+'\n\n'+body+'\n').encode())
        r.git('update-ref','refs/heads/main',self.head)
        return self.head

    def test_only_selected_prompt_bodies_and_no_writes(self):
        self.commit('outside-before')
        sha=self.commit('Do not share this. Check src/marker.py on session-fixture.')
        self.commit('not-a-prompt','[codex abcdef0123] test')
        self.commit('outside-after')
        def snapshot():
            return {p:(p.stat().st_mtime_ns,p.read_bytes()) for p in r.HOME.rglob('*') if p.is_file()}
        before=snapshot()
        execute=r.execute
        reads=[]
        def observe(cmd,**kwargs):
            self.assertEqual(cmd[0],r.GIT)
            self.assertIn('log',cmd)
            self.assertIn('--no-show-signature',cmd)
            value=execute(cmd,**kwargs)
            reads.append(value)
            return value
        bounds=('--from-step','2','--to-step','3')
        with patch.object(r,'execute',observe),patch.multiple(r,inventory=None,read_selected=None,
                relationship=None,open_rollout=None,scan=None,read=None,write=None):
            result=audit(*bounds)
            self.assertEqual(len(reads),2)
            human=run('--prompts',*bounds)
        self.assertEqual(snapshot(),before)
        self.assertIn('session-fixture',''.join(reads))
        for text in ('outside-before','outside-after','not-a-prompt','baseline-only'):
            self.assertNotIn(text,''.join(reads))
        for text in ('Do not share','src/','marker.py','model-fixture','session-fixture','abcdef0123',
                     'codex',sha,str(r.HOME)):
            self.assertNotIn(text,json.dumps(result,ensure_ascii=False)+human)
        self.assertIn('#2',human)
        self.assertEqual(result['basis'],'archive_prompts')
        self.assertTrue(result['read_only'])
        for key in ('external_scan','session_reviewed','sharing_verified'):self.assertFalse(result[key])
        self.assertEqual(result['items'],[dict(step=2,flags=['share_refused'],advice='keep_local')])
        self.assertEqual(result['non_prompt_steps'],[3])

    def test_legacy_classifications_are_not_approval(self):
        cases=[('請勿記錄這段話',['record_refused']),
               ('never upload this',['share_refused']),
               ('check https://example.invalid/?q=sample',['mask_required']),
               ('contact demo'+'@example.invalid',['high_risk']),
               ('do not share my passcode',['share_refused','high_risk']),
               ('check the token counter',['no_match']),
               ('',['unavailable']),('x'*8001,['unavailable']),('<environment_context>',['unavailable'])]
        for text,_ in cases:self.commit(text)
        result=audit('--from-step','1','--to-step',str(len(cases)))
        self.assertEqual([x['flags'] for x in result['items']],[flags for _,flags in cases])
        self.assertTrue(all(set(x)=={'step','flags','advice'} for x in result['items']))
        self.assertEqual(result['items'][0]['advice'],'review_retention')
        self.assertFalse(result['sharing_verified'])

    def test_no_backtracking_or_guessing(self):
        self.commit('keep this local','[codex abcdef0123] prompt scope=local_only')
        self.commit('unrelated','[codex abcdef0123] edit')
        self.assertEqual(audit('--step','1')['items'][0]['flags'],['share_refused'])
        with patch.object(r,'git',wraps=r.git) as git:
            report=audit('--step','2')
            self.assertEqual(git.call_count,1)
        self.assertEqual(report['items'],[])
        self.assertEqual(report['non_prompt_steps'],[2])
        with self.assertRaises(ValueError):audit('--step','3')

    def test_invalid_or_missing_scope_reads_nothing(self):
        for args in [(),('--step','0'),('--from-step','1'),('--to-step','3'),
                     ('--from-step','2','--to-step','1'),('--from-step','1','--to-step','51'),
                     ('--step','1','--from-step','1','--to-step','2'),('--step','1','--pick','F1'),
                     ('--step','1','--kind','filename'),('--plan',),('--review','fixture'),
                     ('--task','fixture'),('--locate',)]:
            with self.subTest(args=args),patch.object(r,'git',side_effect=AssertionError),self.assertRaises(ValueError):
                audit(*args)
        with self.assertRaises(ValueError):run('--from-step','1','--to-step','2')

    def test_errors_hide_raw_diagnostics_and_default_does_not_audit(self):
        with patch.object(r,'git',side_effect=RuntimeError('raw fixture diagnostic')):
            with self.assertRaises(ValueError) as caught:audit('--step','1')
            self.assertNotIn('raw fixture',str(caught.exception))
        with patch.object(r,'git',side_effect=AssertionError):
            self.assertEqual(json.loads(run('--json'))['basis'],'capture_status')
