"""Integration of the read-only timeline with synthetic, isolated project histories."""
import contextlib,io,json,unittest
from unittest.mock import patch
import recorder as r,test_recorder

class Timeline(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.src=r.ROOT/'model.js'
        self.baseline=case.base

    def call(self,*args):
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            r.command(['timeline',*args])
        return json.loads(out.getvalue())

    def change(self,n):
        self.src.write_text(f'let x = {n};')
        return r.snapshot('filesystem','local','change')

    def test_initial_return_and_reuse_without_reading_sources(self):
        self.change(2)
        self.change(3)
        self.change(2)
        self.change(4)
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git:
            data=self.call('archive')
            self.assertEqual(git.call_count,1)
        rows=data['rows']
        self.assertEqual([v['label'] for v in rows],['V04','V03','V02','V01','V00'])
        self.assertEqual([v['state'] for v in rows],['current','restored','reverted','continued','continued'])
        self.assertIn('V01',rows[1]['detail'])
        self.assertIn('V03',rows[2]['detail'])
        self.assertEqual(rows[2]['lane'],1)
        self.assertIn('model.js',rows[0]['title'])
        self.assertEqual(rows[-1]['id'],self.baseline)
        self.assertFalse(rows[-1]['steps'])
        self.change(1)
        self.assertIn('V00',self.call('archive','--lang','en')['rows'][0]['detail'])

    def test_group_steps_without_prompt_or_full_session(self):
        data=dict(session_id='only-local-id',turn_id='one',cwd=str(r.ROOT))
        r.record('codex',dict(data,hook_event_name='UserPromptSubmit',prompt='a local instruction'))
        self.src.write_text('new')
        r.record('codex',dict(data,tool_name='apply_patch'))
        r.record('codex',dict(data,tool_name='Bash',tool_input={'command':'node --test'},tool_response={'exit_code':1}))
        rows=self.call('archive','--lang','en')['rows']
        self.assertNotIn('only-local-id',str(rows))
        self.assertNotIn('a local instruction',str(rows))
        self.assertEqual(len(rows),3)
        self.assertNotIn('Restore',rows[1]['title'])
        self.assertEqual(rows[0]['group'],rows[1]['group'])
        self.assertEqual(rows[0]['group'],'T01')
        steps=rows[1]['steps']+rows[0]['steps']
        self.assertEqual([s['n'] for s in steps],[1,2,3])
        self.assertEqual(steps[-1]['tone'],'bad')
        self.assertIn('exit=1',steps[-1]['result'])
        self.assertEqual(steps[0]['source'],'Codex')

    def test_client_modes_and_multiple_matches(self):
        v=r.extension('version_view')
        t=v.tr('en')
        names=r.extension('adapters').names()
        self.assertEqual(v.client('kimi','kimi-cli',None,t,names),'Kimi CLI')
        self.assertEqual(v.client('kimi','kimi-app',None,t,names),'Kimi Desktop')
        self.assertEqual(v.client('kimi','unknown',None,t,names),'Kimi')
        self.assertEqual(v.client('codex','desktop/IDE',None,t,names),'Codex Desktop/IDE')
        self.assertEqual(v.client('zcode','app-cli',None,t,names),'ZCode')
        self.change(2)
        self.change(1)
        tree=r.git('rev-parse','main^{tree}')
        sample=dict(rows=[dict(id=self.baseline,state='head',tree=tree,parents=[],files=[],time=1)])
        with patch.object(r.extension('branch_graph'),'graph',return_value=sample):
            row=v.branches(r,t,'')['rows'][0]
        self.assertIn('V00',row['detail'])
        self.assertIn('V02',row['detail'])

    def test_compare_and_patch_only_exact_allowed_changes(self):
        rev=self.change(2)
        file=r.ROOT/'pair-lab/地 图[1].py'
        file.write_text('first\n')
        end=r.snapshot('filesystem','local','change')
        args=['--id',end,'--source','archive']
        self.assertIn('+first',self.call('patch',*args,'--file','pair-lab/地 图[1].py')['text'])
        self.assertEqual(self.call('compare',*args,'--base',rev)['files'],['A\tpair-lab/地 图[1].py'])
        self.assertEqual(len(self.call('compare',*args,'--base',self.baseline)['files']),2)
        self.assertEqual(self.call('compare',*args,'--base',end)['files'],[])
        diff=self.call('patch',*args,'--base',self.baseline,'--file','model.js')['text']
        self.assertIn('-let x = 1;',diff)
        self.assertIn('+let x = 2;',diff)
        self.assertNotIn('first',diff)
        for name in ['.env','../model.js','*.js','pair-lab','model.js','--cached']:
            self.assertFalse(self.call('patch',*args,'--file='+name)['text'])
        with patch.object(r,'allowed',return_value=False):
            self.assertEqual(self.call('compare',*args,'--base',self.baseline)['files'],[])
            self.assertFalse(self.call('patch',*args,'--file','pair-lab/地 图[1].py')['text'])
            self.assertNotIn('model.js',str(self.call('archive')))

    def test_unreachable_unknown_shas_and_missing_project_git(self):
        self.assertFalse(self.call('git')['available'])
        sha=self.change(2)
        r.git('update-ref','refs/heads/main',self.baseline)
        for key in (sha,'main','HEAD^1','0'*40):
            result=self.call('patch','--source','archive','--id',key,'--file','model.js')
            self.assertFalse(result['text'])
            self.assertTrue(result['notice'])
        result=self.call('patch','--source','git','--id',sha,'--file','model.js')
        self.assertFalse(result['text'])
        self.assertTrue(result['notice'])
