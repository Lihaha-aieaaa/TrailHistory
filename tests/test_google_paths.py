"""Native Google hooks use one structured location and no tool contents."""
import io,json,tempfile,unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
import adapters,associations,recorder as r

class GooglePaths(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name).resolve()
        cfg=patch.multiple(r,ROOT=base/'game',HOME=base/'store')
        cfg.start();self.addCleanup(cfg.stop)
        self.file=r.ROOT/'pair-lab/maker.gd'
        self.file.parent.mkdir(parents=True)
        self.ag=dict(cwd=str(r.ROOT),workspacePaths=[str(r.ROOT)],conversationId='sample',hookEventName='PostToolUse')

    def tool(self,name,args,**kw):
        return adapters.hook('antigravity',self.ag|dict(toolCall=dict(name=name,args=args))|kw,{})

    def test_native_and_legacy_edits_have_one_target(self):
        for name,key in [('write_file','Path'),('edit_file','Path'),('write_to_file','TargetFile'),
                         ('replace_file_content','TargetFile'),('multi_replace_file_content','TargetFile')]:
            with self.subTest(name=name):
                event=self.tool(name,{key:self.file.name,'Content':'omit','Target':'omit','Replacement':'omit'},
                                cwd=str(self.file.parent),result='omit',transcriptPath='omit')
                self.assertEqual(event['tool_input'],dict(file_path=self.file.name))
                self.assertNotIn('omit',json.dumps(event))
                self.assertTrue(r.scope.accepts(r,event))
                self.assertEqual(associations.target(event),(self.file,'file'))
                self.assertEqual(r.event('antigravity',event)[2:],('edit',''))
        legacy=dict(self.ag,toolCall=dict(name='write_to_file',args=dict(TargetFile=str(self.file))))
        del legacy['workspacePaths']
        self.assertEqual(associations.target(adapters.hook('antigravity',legacy,{})),(self.file,'file'))

    def test_missing_bad_and_conflicting_locations(self):
        for args in (None,[],{},dict(Content='sample'),dict(Path=''),dict(Path=' '),dict(Path=None),dict(Path=[]),
                     dict(Path='x\0.py'),dict(Path='../other.py'),dict(Path='pair-lab/a.py',TargetFile='pair-lab/b.py'),
                     dict(Path=str(self.file),file_path='other/a.py'),dict(Path=str(self.file),path=False),
                     dict(Path=str(self.file),Cwd='other')):
            with self.subTest(args=args),self.assertRaises(ValueError):self.tool('edit_file',args)
        with self.assertRaises(ValueError):self.tool('run_command',dict(Cwd='pair-lab',workdir='other'))
        same=self.tool('write_file',dict(Path=str(self.file),TargetFile='pair-lab/maker.gd'))
        self.assertEqual(associations.target(same),(self.file,'file'))

    def test_workspace_and_tool_must_agree(self):
        for paths in (None,[],[None],[''],['.'],[{}],str(r.ROOT),[str(r.ROOT)]*2,[str(r.ROOT/'other')],
                      [str(r.ROOT/'..')]):
            with self.subTest(paths=paths),self.assertRaises(ValueError):
                self.tool('write_file',dict(Path=str(self.file)),workspacePaths=paths)
        for name,args in [('edit_file',dict(Path=str(r.ROOT/'model.js'))),('run_command',dict(Cwd=str(r.ROOT)))]:
            with self.subTest(name=name),self.assertRaises(ValueError):
                self.tool(name,args,cwd=str(self.file.parent),workspacePaths=[str(self.file.parent)])
        start=self.ag|dict(hookEventName='PreInvocation',lastUserInput='sample')
        outside=adapters.hook('antigravity',start|dict(workspacePaths=[str(r.ROOT.parent)]),{})
        self.assertIsNone(adapters.google_round(r,'antigravity',outside))
        nested=adapters.hook('antigravity',start|dict(cwd=str(self.file.parent)),{})
        self.assertEqual(adapters.google_round(r,'antigravity',nested)['cwd'],str(self.file.parent))

    def test_explicit_scope_and_command_boundaries(self):
        for args in [dict(Path='other/skip.py'),dict(Path='pair-lab/.env'),dict(Path='pair-lab/private/a.py')]:
            self.assertFalse(r.scope.accepts(r,self.tool('write_file',args)))
        command=dict(CommandLine='pytest -k something',Cwd='other')
        self.assertFalse(r.scope.accepts(r,self.tool('run_command',command)))
        event=self.tool('run_command',dict(CommandLine='echo '+str(self.file)))
        self.assertIsNone(associations.target(event))
        self.assertEqual(r.event('antigravity',event)[2:],('shell',''))
        event=self.tool('run_command',dict(CommandLine='pytest',Cwd='pair-lab'),result='Command exited with code 2.\nomit')
        self.assertEqual(associations.target(event),(self.file.parent,'directory'))
        self.assertEqual(r.event('antigravity',event)[2:],('test','pytest exit=2'))
        self.assertNotIn('omit',json.dumps(event))

    def test_gemini_native_locations(self):
        data=dict(cwd=str(r.ROOT),session_id='sample',hook_event_name='AfterTool')
        for name in ('write_file','replace'):
            args=dict(file_path=str(self.file),content='omit',old_string='omit')
            event=adapters.hook('gemini',data|dict(tool_name=name,tool_input=args),{})
            self.assertEqual(associations.target(event),(self.file,'file'))
            self.assertEqual(r.event('gemini',event)[2:],('edit',''))
            self.assertNotIn('omit',json.dumps(event))
        shell=data|dict(tool_name='run_shell_command',tool_input=dict(command='pytest',dir_path='other'))
        self.assertFalse(r.scope.accepts(r,adapters.hook('gemini',shell,{})))

    def test_root_conversation_cannot_prove_a_direct_parent(self):
        r.HOME.mkdir()
        self.file.write_text('before')
        r.snapshot('baseline','local','initial')
        for sid in ('root','middle','leaf'):
            raw=self.ag|dict(hookEventName='PreInvocation',conversationId=sid,rootConversationId='root',
                             lastUserInput='root request' if sid=='root' else 'private delegation')
            event=adapters.google_round(r,'antigravity',adapters.hook('antigravity',raw,{}))
            r.record('antigravity',event)
            key=r.event('antigravity',event)[1]
            link=r.relationship(key)
            if sid=='root':
                self.assertEqual(link['edge'],'root')
            else:
                self.assertEqual((link['mode'],link['edge']),('subagent','unresolved'))
                self.assertFalse(link['parent_round'] or link['parent'])
                self.assertEqual(link['trace'],key)
        self.assertNotIn('private delegation',r.git('log','--format=%B','main'))

    def test_dispatch_suppresses_outside_activity_and_captures_the_scoped_edit(self):
        r.HOME.mkdir()
        self.file.write_text('before')
        r.snapshot('baseline','local','initial')
        def send(**values):
            buf=io.TextIOWrapper(io.BytesIO(json.dumps(self.ag|values).encode()))
            with buf,patch('sys.stdin',buf),redirect_stdout(io.StringIO()) as out:
                r.extension('projects').dispatch(r,['antigravity'])
            self.assertEqual(out.getvalue().strip(),'{}')
        with patch.dict(r.CFG,antigravity=True):
            send(hookEventName='PreInvocation',lastUserInput='Inspect sample')
            self.file.write_text('updated')
            before=r.head()
            with patch.object(r,'inventory',side_effect=AssertionError) as inventory:
                for args in (dict(Path='other/a.py'),dict(Path=str(self.file),TargetFile='other/b.py'),dict(Path=None)):
                    send(toolCall=dict(name='write_file',args=args))
                inventory.assert_not_called()
            self.assertEqual(r.head(),before)
            send(cwd=str(self.file.parent),toolCall=dict(name='edit_file',args=dict(Path=self.file.name,Target='omit')),
                 result='omit')
            self.assertNotEqual(r.head(),before)
            title=r.git('log','-1','--format=%B')
            self.assertIn('] edit pair-lab/maker.gd',title)
            self.assertNotIn('omit',title)
