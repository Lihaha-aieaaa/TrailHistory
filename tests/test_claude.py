"""Synthetic Claude Code events. Run from a temporary installation with no model login."""
import contextlib,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,adapters,hooks,report

class Claude(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name).resolve()
        root=base/'sample space'
        store=base/'store'
        root.mkdir();store.mkdir()
        (root/'demo.py').write_text('x = 1')
        cfg=dict(root=str(root),scope=['demo.py'],python=sys.executable,claude=True)
        ctx=patch.multiple(r,ROOT=root,HOME=store,CFG=cfg,SCOPE={'demo.py'},REPO='')
        ctx.start();self.addCleanup(ctx.stop)
        r.snapshot('baseline','local','initial')
    def send(self,name,pid='one',env=None,**kw):
        data=adapters.hook('claude',dict(cwd=str(r.ROOT),hook_event_name=name,
            session_id='abc',prompt_id=pid,**kw),env or {})
        r.record('claude',data)
        self.assertFalse((r.HOME/'capture.issue').exists())
        return r.event('claude',data)[1]
    def log(self):return r.git('log','--format=%B','main')
    def test_results_and_omissions(self):
        a=self.send('UserPromptSubmit',prompt='Check the sample')
        tool=dict(tool_name='Bash',tool_input={'command':'node --test'})
        self.assertEqual(a,self.send('PostToolUse',**tool,tool_response={'stdout':'# pass 2\nExit code 9\nprivate-output'}))
        self.send('PostToolUseFailure',**tool,error='Exit code 1\nprivate-output')
        self.send('PostToolUseFailure',**tool,error='interrupted\nExit code 0')
        self.send('PostToolUseFailure',**tool,tool_response={'exitCode':0})
        self.send('PostToolUse',**tool,tool_response={'exitCode':1,'interrupted':True})
        self.send('Stop',last_assistant_message='private-output')
        self.send('UserPromptSubmit','two',prompt='<task-notification>private-output</task-notification>')
        self.send('UserPromptSubmit','three',prompt='不要留档 private-output')
        self.assertNotIn('private-output',self.log())
        self.assertTrue(r.relationship(a)['closed'])
        self.assertEqual([e['result'].split(' · ')[0] for e in report.history(r) if 'result' in e],
            ['node --test exit=? tool_error=0 pass=2','node --test exit=1','node --test exit=? tool_error=1',
             'node --test exit=0 tool_error=1','node --test exit=1 tool_error=1'])
    def test_late_agent(self):
        a=self.send('UserPromptSubmit',prompt='first sample')
        b=self.send('UserPromptSubmit','two',prompt='second sample')
        sub=self.send('SubagentStart',agent_id='agent-1',prompt='private-output')
        self.assertNotEqual(a,sub)
        self.assertNotEqual(b,sub)
        self.assertEqual(r.relationship(sub)['parent_round'],a)
        self.assertEqual(self.send('SubagentStop',agent_id='agent-1',last_assistant_message='private-output',
                                   transcript_path='private-transcript'),sub)
        self.assertTrue(r.relationship(sub)['closed'])
        self.assertTrue(r.relationship(sub)['reply_observed'])
        self.assertNotIn('private-',str(r.relationship(sub)))
        self.assertFalse(r.relationship(a).get('reply_observed'))
        for text in ('',None,'  ',['not text']):
            raw=dict(session_id='abc',prompt_id='one',agent_id='agent-1',hook_event_name='SubagentStop',
                     last_assistant_message=text,transcript_path='private-transcript')
            event=adapters.hook('claude',raw,{})
            for field in ('transcript_path','last_assistant_message','_reply_observed'):self.assertNotIn(field,event)
        self.assertNotIn('private-output',self.log())
    def test_inherited_ids(self):
        for label,env in [('codex',dict(CODEX_THREAD_ID='up',CODEX_TOOL_CALL_ID='exec-123456789')),
                          ('deepseek',dict(DSH_SESSION_ID='up',DSH_TRAIL_CALL='exec-123456789'))]:
            payload=dict(cwd=str(r.ROOT),session_id='up',turn_id=label,hook_event_name='UserPromptSubmit',prompt='start sample')
            r.record(label,payload)
            r.record(label,payload|dict(hook_event_name='PostToolUse',tool_name='Bash',tool_use_id='exec-123456789'))
            task=self.send('UserPromptSubmit',label,env,prompt='delegated')
            self.assertEqual(r.relationship(task)['parent_agent'],label)
        row=self.send('UserPromptSubmit','ambiguous',dict(env,CODEX_THREAD_ID='up',CODEX_TOOL_CALL_ID='exec-123456789'),prompt='direct task')
        self.assertFalse(r.relationship(row)['parent_round'])
    def test_lifecycle(self):
        self.assertFalse(adapters.enabled('claude',{}))
        cfg=dict(r.CFG,codex=True)
        file=r.ROOT/'.claude/settings.local.json'
        file.parent.mkdir()
        existing={'permissions':{'allow':['Read']},'hooks':{'Stop':[{'hooks':[]}]}}
        file.write_text(json.dumps(existing))
        with contextlib.ExitStack() as tx:
            hooks.update(cfg,r.BASE/'recorder.py',tx)
            self.assertIn('SubagentStart',r.read(file)['hooks'])
            hooks.update(cfg,r.BASE/'recorder.py',tx,True)
            self.assertEqual(r.read(file),existing)
            tx.pop_all()
        file.write_text('{bad')
        with self.assertRaises(ValueError),contextlib.ExitStack() as tx:hooks.update(cfg,r.BASE/'recorder.py',tx)
        self.assertFalse((r.ROOT/'.codex/hooks.json').exists())
        self.assertEqual(file.read_text(),'{bad')
