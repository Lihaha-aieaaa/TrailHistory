"""Version evidence must not turn a tool envelope into a verified test run."""
import json,unittest
from unittest.mock import patch
import adapters,events,recorder as r,report,test_recorder,versions

class Signals(unittest.TestCase):
    def event(self,cmd,code=0):
        return r.event('codex',dict(tool_name='Bash',tool_input={'command':cmd},
             tool_response={'exit_code':code,'output':'outside marker'}))[2:]

    def test_commands_are_not_mentions(self):
        for text in ('echo pytest','cat test_suite.py','codex exec "pytest"','git log --grep="node --test"',
                     'python -c "print(\'pytest\')"','echo "pytest || true"'):
            self.assertEqual(self.event(text),('shell',''),text)

    def test_portable_command_labels(self):
        for cmd,label in [('python -m unittest discover -v','unittest'),
                          (r'& "C:\Program Files\Python\python.exe" -IB -m pytest -q','pytest'),
                          ('py -3 -m pytest','pytest'),('node.exe --test tests/foo.js','node --test'),
                          ('pnpm.cmd run test','package test'),('cargo test --lib','cargo test'),
                          ('go test ./...','go test'),('dotnet test Demo.csproj','dotnet test'),
                          ('python3 -IB test_suite.py','test_suite.py')]:
            self.assertEqual(self.event(cmd),('test',label+' exit=0'),cmd)

    def test_wrappers_and_untrusted_output(self):
        for cmd in ('pytest || true','node --test; echo done','npm test | tee log','pytest && node --test',
                    'echo hi && python -m pytest','node --test\nexit 0'):
            action,detail=self.event(cmd)
            self.assertEqual(action,'test',cmd)
            self.assertIn('scope=compound',detail)
            self.assertNotIn('outside marker',detail)
        self.assertEqual(self.event('pytest --name outside-marker'),('test','pytest exit=0'))

    def test_result_payload_precedence(self):
        self.assertEqual(self.event('pytest','0'),('test','pytest exit=0'))
        self.assertEqual(self.event('pytest',False),('test','pytest exit=?'))
        self.assertEqual(self.event('pytest','0 extra'),('test','pytest exit=?'))
        self.assertEqual(self.event('pytest','９'),('test','pytest exit=?'))
    def test_conflicting_exit_fields_are_not_a_pass(self):
        for name,client in [('codex',{}),('claude',dict(prompt_id='turn')),
                            ('gemini',dict(tool_name='run_shell_command',hook_event_name='AfterTool'))]:
            for result in (dict(exit_code=0,exitCode=1),dict(exit_code=1,exitCode=0),dict(exit_code=False,exitCode=0)):
                with self.subTest(name=name,result=result):
                    raw=dict(hook_event_name='PostToolUse',session_id='sid',tool_name='Bash',tool_input={'command':'pytest'},
                             tool_response=result)
                    data=adapters.hook(name,raw|client,{})
                    action,details=r.event(name,data)[2:]
                    self.assertEqual(action,'test')
                    self.assertIn('exit=?',details)
    def test_json_in_ordinary_output_is_not_a_status_envelope(self):
        for block in ({'text':'{"exit_code":0}'},{'type':'text','text':'{"exit_code":0,"chunk_id":"a"}'},
                      {'type':'input_text','text':'{"exit_code":0}'},
                      {'type':'input_text','text':'{"chunk_id":"a","exit_code":1,"exit_code":0}'}):
            data=dict(tool_name='Bash',tool_input={'command':'pytest'},tool_response=[block])
            with self.subTest(block=block):
                self.assertEqual(r.event('codex',data)[3],'pytest exit=?')
    def test_interrupted_tool_does_not_prove_success(self):
        raw=dict(tool_name='Bash',tool_input={'command':'pytest'},
                 tool_response={'exit_code':0,'tool_error':True})
        action,text=r.event('claude',raw)[2:]
        self.assertEqual((action,text),('test','pytest exit=0 tool_error=1'))
        e={'source':'claude','files':[]}
        report.result_fields(r,events,e,text,None)
        self.assertEqual(versions.test_event(e,1)['result'],'tool_error')

class Evidence(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.c=case

    def history(self):return report.history(r)
    def analyzed(self):
        return versions.analyze(self.history(),r.extension('adapters').CLIENTS)

    def test_verification_only_uses_existing_tree_and_does_not_rewrite_inventory(self):
        tree=r.git('rev-parse','main^{tree}')
        with patch.object(r,'inventory',wraps=r.inventory) as inv,patch.object(r,'scan',side_effect=AssertionError),\
             patch.object(r,'git',wraps=r.git) as git,patch.object(r,'write',wraps=r.write) as writes:
            for metadata_only in (True,False):
                r.snapshot('codex','local','test','pytest exit=0',metadata_only=metadata_only)
            self.assertEqual(inv.call_count,1)
            self.assertEqual([c.args[0] for c in git.call_args_list],['commit-tree','update-ref']*2)
            self.assertFalse(any(c.args[0].name=='files.json' for c in writes.call_args_list))
        self.assertEqual([e['tree'] for e in self.history()],[tree,tree])
        self.c.f.write_text('new')
        r.snapshot('codex','local','test','pytest exit=1')
        self.assertNotEqual(r.git('rev-parse','main^{tree}'),tree)
        self.assertEqual(r.inventory(),r.read(r.HOME/'files.json'))

    def test_redacted_summary_and_version_binding(self):
        self.c.f.write_text('a')
        r.snapshot('codex','local','edit')
        r.snapshot('deepseek','local','test','node --test exit=0 tests=14')
        self.c.f.write_text('b')
        r.snapshot('codex','local','test','pytest exit=7')
        data=self.analyzed()
        self.assertEqual(data['format'],'trailhistory.versions/3')
        first,second=data['versions']
        test=first['tests'][0]
        self.assertEqual((test['command'],test['exit_code'],test['step'],test['evidence']),('node --test',0,2,'observed'))
        self.assertEqual(second['tests'][0]['evidence'],'concurrent_change')
        self.assertEqual(second['tests'][0]['exit_code'],7)
        self.assertEqual(data['summary']['changes_without_result'],1)

    def test_no_prompt_bodies_read_in_normal_analysis(self):
        r.record('codex',dict(cwd=str(r.ROOT),session_id='localperson',turn_id='one',
            hook_event_name='UserPromptSubmit',prompt='content must stay out'))
        r.snapshot('codex','local','test','pytest exit=0')
        with patch.object(r,'inventory',side_effect=AssertionError('working tree accessed')), \
             patch.object(r,'git',wraps=r.git) as git:
            data=self.analyzed()
        self.assertEqual(git.call_count,1)
        self.assertNotIn('%b',' '.join(git.call_args.args))
        self.assertNotIn('content must stay out',json.dumps(data))

    def test_old_result_fallback_is_batched_and_whitelisted(self):
        for n in (1,2):
            base=r.head()
            body=f'[codex local] test paths\n\nnode --test outside-marker exit={n}\nignore me\n'
            result=r.git('commit-tree',base+'^{tree}','-p',base,stdin=body.encode())
            r.git('update-ref','refs/heads/main',result,base)
        with patch.object(r,'git',wraps=r.git) as git:rows=self.history()
        self.assertEqual([e['result'] for e in rows],['node --test exit=1','node --test exit=2'])
        self.assertEqual(git.call_count,2)
        self.assertIn('--no-walk',git.call_args.args)
        self.assertNotIn('outside-marker',json.dumps(rows))

    def test_unknown_and_compound_do_not_claim_success(self):
        self.c.f.write_text('a')
        r.snapshot('filesystem','local','change')
        for result in ('node --test exit=0 scope=compound','pytest exit=?','pytest exit=? tool_error=1',
                       'pytest exit=1 exit=0'):
            r.snapshot('codex','local','test',result)
        data=self.analyzed()
        self.assertEqual([t['result'] for t in data['versions'][0]['tests']],['unknown','unknown','tool_error','unknown'])
        self.assertEqual(data['versions'][0]['tests'][0]['exit_code'],0)
        self.assertEqual(data['summary']['changes_without_result'],1)

    def test_deferred_reader_cannot_prove_version(self):
        self.c.f.write_text('changed')
        r.snapshot('filesystem','local','change')
        r.record('kimi',dict(cwd=str(r.ROOT),session_id='reader',turn_id=2,tool_name='Bash',
                 checks=['pytest'],tool_response={'exit_code':0}),metadata_only=True)
        data=self.analyzed()
        self.assertEqual(data['versions'][0]['tests'][0]['evidence'],'delayed')
        self.assertEqual(data['summary']['changes_without_result'],1)
