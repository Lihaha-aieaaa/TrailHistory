"""An explicit, bounded check of a single registered session. Synthetic homes only."""
from contextlib import closing,redirect_stdout
from unittest.mock import patch
from pathlib import Path
import hashlib,io,json,os,sqlite3,unittest
import adapters,originals,recorder as r,test_recorder

class Originals(unittest.TestCase):
    def setUp(self):
        c=test_recorder.Pilot();c.setUp()
        self.addCleanup(c.doCleanups)
        self.home=r.ROOT.parent/'simulated';self.home.mkdir()
        # The Pilot fixture separates storage from the test source directory.
        # Use a real primary store for the bridge's on-disk permission recheck.
        for p in (patch.object(r,'BASE',r.HOME),patch.object(Path,'home',return_value=self.home),
                  patch.object(r,'SESSIONS',self.home/'.codex/sessions'),
                  patch.object(r,'CFG',dict(r.CFG,root=str(r.ROOT),gemini=True,claude=True))):
            p.start();self.addCleanup(p.stop)
        r.write(r.BASE/'settings.json',r.CFG)
        self.sid='abcd1234-1111-2222-3333-123456789abc'
        self.turn='f'*10
        self.codex=r.SESSIONS/('rollout-log-'+self.sid+'.jsonl')
        self.claude=self.home/'.claude/projects/project'/(self.sid+'.jsonl')
        self.gemini=self.home/'.gemini/tmp/project/chats/session-2026-01-01T00-00-abcd1234.jsonl'
        self.link=dict(agent='codex',session=self.sid,round=self.turn,rollout=self.codex.name)
    def store(self,path,*rows):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(''.join(json.dumps(v)+'\n' for v in rows),encoding='utf-8')
    def run_cli(self,link,*flags):
        (r.HOME/'links').mkdir(exist_ok=True)
        r.write(r.HOME/'links'/(self.turn+'.json'),link)
        out=io.StringIO()
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError),\
             patch.object(Path,'glob',side_effect=AssertionError),patch.object(r.extension('share'),'cli',side_effect=AssertionError),\
             redirect_stdout(out):
            r.command(['originals',self.turn,'--json',*flags])
        if '--show-path' not in flags:
            for word in (self.sid,'private reply',str(self.home),'rollout-','.jsonl'):
                self.assertNotIn(word,out.getvalue())
        return json.loads(out.getvalue())

    def no_original_read(self):
        # Scope is rechecked under the reader barrier. Any other open is forbidden.
        original=r.host.open_source
        def only_policy(path,*args,**kwargs):
            self.assertEqual(path,r.BASE/'settings.json')
            return original(path,*args,**kwargs)
        return patch.object(r.host,'open_source',side_effect=only_policy)

    def test_explicit_probe_only(self):
        meta=dict(type='session_meta',payload=dict(id=self.sid,cwd=str(r.ROOT)))
        self.store(self.codex,meta,dict(text='private reply'))
        with patch.object(r.host,'open_source',side_effect=AssertionError):
            self.assertEqual(self.run_cli(self.link)['status'],'indexed')
        with patch.object(r.host,'open_source',wraps=r.host.open_source) as read,\
             patch.object(r.host,'regular_file',wraps=r.host.regular_file) as stats:
            self.assertEqual(self.run_cli(self.link,'--verify')['status'],'matched')
            self.assertEqual([c.args[0] for c in read.call_args_list],[r.BASE/'settings.json',self.codex])
            self.assertEqual([c.args[0] for c in stats.call_args_list],[r.BASE/'settings.json',self.codex,self.codex])
        with patch.object(r.host,'regular_file',wraps=r.host.regular_file) as stats:
            with r.open_rollout(self.codex,self.sid) as stream:self.assertTrue(stream.readline())
            self.assertEqual(stats.call_count,1)
        info=self.run_cli(self.link,'--verify','--show-path')
        self.assertEqual(info['path'],str(self.codex))
        for payload in (dict(id='other',cwd=str(r.ROOT)),dict(id=self.sid,cwd=str(self.home)),dict(id=self.sid,cwd=str(r.ROOT/'excluded'))):
            self.store(self.codex,dict(meta,payload=payload))
            self.assertNotIn('path',self.run_cli(self.link,'--verify','--show-path'))
        self.store(self.codex,dict(type='message',payload=meta['payload']))
        self.assertNotEqual(self.run_cli(self.link,'--verify')['status'],'matched')
        self.codex.unlink()
        self.assertEqual(self.run_cli(self.link,'--verify')['status'],'missing')
    def test_untrusted_path_or_stale_index(self):
        other=self.home/self.codex.name
        self.store(other,dict(type='session_meta',payload=dict(id=self.sid,cwd=str(r.ROOT))))
        r.SESSIONS.mkdir(parents=True)
        with self.no_original_read():
            for rel in ('../../'+other.name,str(other),'../../pass.jsonl','x\\..\\'+self.codex.name,'x:'+self.codex.name,
                        '../sessions/'+self.codex.name,'bad-name.jsonl'):
                row=self.run_cli(self.link|dict(rollout=rel),'--verify','--show-path')
                self.assertNotIn('path',row)
                self.assertNotEqual(row['status'],'matched')
            os.link(other,self.codex)
            self.assertNotIn('path',self.run_cli(self.link,'--verify','--show-path'))
            self.codex.unlink()
            if os.name!='nt':
                self.codex.symlink_to(other)
                self.assertNotIn('path',self.run_cli(self.link,'--verify','--show-path'))
            for marker in (dict(retrospective=True),dict(round='1'*10),dict(agent='antigravity'),dict(session='bad/sid')):
                self.assertNotEqual(self.run_cli(self.link|marker,'--verify')['status'],'matched')
    def test_claude_gemini_header_checks_and_reply_flag(self):
        for agent,path,before,end,key in [('claude',self.claude,'UserPromptSubmit','Stop','last_assistant_message'),
                                           ('gemini',self.gemini,'BeforeAgent','AfterAgent','prompt_response')]:
            target=str(r.ROOT/'pair-lab')
            if agent=='gemini':
                self.store(path,dict(projectHash=hashlib.sha256(target.encode()).hexdigest(),sessionId=self.sid))
            else:self.store(path,dict(type='entry'),dict(sessionId=self.sid,cwd=target))
            hook=dict(hook_event_name=before,cwd=target,session_id=self.sid,prompt_id='test',
                      prompt='Try the test',transcript_path=str(path))
            start=adapters.hook(agent,hook,{})
            start['turn_id']=agent
            r.record(agent,start)
            turn=r.event(agent,start)[1]
            for val in ('   ',{},None,'private reply'):
                data=adapters.hook(agent,dict(hook,hook_event_name=end,**{key:val}),{})
                data['turn_id']=agent
                self.assertNotIn('private reply',json.dumps(data))
                r.record(agent,data)
                link=r.relationship(turn)
                self.assertEqual(link.get('reply_observed',False),val=='private reply')
            self.assertNotIn(str(self.home),json.dumps(link))
            self.assertEqual(originals.verify(r,link)['status'],'matched')
            self.store(path,dict(sessionId='other',cwd=target))
            self.assertNotEqual(originals.verify(r,link)['status'],'matched')
            self.store(path,dict(sessionId=self.sid,cwd=str(self.home),projectHash='different'))
            self.assertNotEqual(originals.verify(r,link)['status'],'matched')
    def test_bounded_claude_metadata(self):
        self.store(self.claude,*([dict(type='meta')]*70),dict(sessionId=self.sid,cwd=str(r.ROOT)))
        ref=originals.reference(r,'claude',dict(session_id=self.sid,transcript_path=str(self.claude),cwd=str(r.ROOT)))
        link=dict(agent='claude',session=self.sid,round=self.turn,**ref)
        self.assertEqual(self.run_cli(link,'--verify')['status'],'unknown')
    def test_kimi_uses_existing_inode_only_when_reader_enabled(self):
        file=self.home/'.kimi-code/sessions/by-project'/self.sid/'agents/main/wire.jsonl'
        self.store(file,dict(text='private reply'))
        ref=dict(kind='kimi-cli',relative=file.relative_to(self.home/'.kimi-code').as_posix(),
                 identity=[file.stat().st_dev,file.stat().st_ino])
        row=dict(agent='kimi',session=self.sid,round=self.turn,original=ref)
        with self.no_original_read():
            self.assertEqual(self.run_cli(row,'--verify')['status'],'disabled')
            (r.HOME/'sources.enabled').touch()
            self.assertEqual(self.run_cli(row,'--verify')['status'],'file_only')
            ref['identity']=[0,0]
            self.assertNotIn('path',self.run_cli(row,'--verify','--show-path'))
    def test_deepseek_v4_checks_only_the_selected_file_without_reading_it(self):
        cwd=r.ROOT/'pair-lab'/'示例 📁'
        cwd.mkdir()
        data=dict(cwd=str(cwd),session_id='session-'+self.sid,turn_id=1,hook_event_name='UserPromptSubmit',
                  prompt='Check the fixture',transcript_path=str(self.home/'untrusted.jsonl'))
        with patch.object(r.extension('originals'),'roots',side_effect=AssertionError):
            r.record('deepseek',data)
        link=r.relationship(r.event('deepseek',data)[1])
        self.assertEqual(link.get('original'),dict(kind='deepseek',cwd='pair-lab/示例 📁'))
        self.assertNotIn(str(r.ROOT),json.dumps(link))
        self.turn=link['round']
        file=self.home/'.dsh/sessions'/originals.deepseek_project_key(str(cwd))/link['session']/'session.v4.jsonl.zstd'
        self.store(file,dict(text='private reply'))
        with patch.object(r.host,'regular_file',side_effect=AssertionError):
            self.assertEqual(self.run_cli(link)['status'],'indexed')
            with patch.dict(r.CFG,deepseek=False):
                self.assertEqual(self.run_cli(link,'--verify','--show-path')['status'],'disabled')
        with patch.object(Path,'iterdir',side_effect=AssertionError),\
             patch.object(r.host,'open_source',wraps=r.host.open_source) as opened:
            self.assertEqual(self.run_cli(link,'--verify')['status'],'file_only')
            self.assertEqual(self.run_cli(link,'--verify','--show-path')['path'],str(file))
            self.assertTrue(all(call.args[0]==r.BASE/'settings.json' for call in opened.call_args_list))
        file.write_bytes(b'')
        self.assertNotIn('path',self.run_cli(link,'--verify','--show-path'))
        file.unlink()
        self.assertEqual(self.run_cli(link,'--verify')['status'],'missing')
    def test_deepseek_v4_project_key_matches_harness_utf16_escaping(self):
        self.assertEqual(originals.deepseek_project_key('C:\\work\\A ~名😀'), '--C-work-A~0020~007E~540D~D83D~DE00--')
        self.assertEqual(originals.deepseek_project_key('/'+'a'*254),'--'+'a'*251+'--')
    def test_deepseek_v4_rejects_untrusted_pointers_and_linked_files(self):
        row=dict(agent='deepseek',session=self.sid,round=self.turn)
        self.assertEqual(self.run_cli(row,'--verify')['status'],'unknown')
        data=dict(cwd=str(r.ROOT),session_id=self.sid)
        for cwd in (str(self.home),str(r.ROOT/'..'/'game'),'relative'):
            self.assertEqual(originals.reference(r,'deepseek',dict(data,cwd=cwd)),{})
        ref=originals.reference(r,'deepseek',data)
        self.assertEqual(ref,dict(original=dict(kind='deepseek',cwd='.')))
        file=self.home/'.dsh/sessions'/originals.deepseek_project_key(str(r.ROOT))/self.sid/'session.v4.jsonl.zstd'
        self.store(file,dict(text='private reply'))
        for bad in ('../game',str(r.ROOT),'pair-lab/../','pair-lab\\.','excluded','',None):
            forged=dict(row,original=dict(kind='deepseek',cwd=bad))
            self.assertNotIn('path',self.run_cli(forged,'--verify','--show-path'))
        for attack in (dict(kind='deepseek',cwd='.',relative=str(file)),dict(kind='kimi-cli',cwd='.')):
            self.assertNotIn('path',self.run_cli(dict(row,original=attack),'--verify','--show-path'))
        other=self.home/'other'
        file.rename(other)
        os.link(other,file)
        self.assertNotIn('path',self.run_cli(row|ref,'--verify','--show-path'))
        if os.name!='nt':
            file.unlink()
            file.symlink_to(other)
            self.assertNotIn('path',self.run_cli(row|ref,'--verify','--show-path'))
    def test_indexed_sqlite_lookup_for_zcode_and_deepseek(self):
        (r.HOME/'sources.enabled').touch()
        for agent,rel,table,sid,cwd in [('zcode','.zcode/cli/db/db.sqlite','session','id','directory'),
                                          ('deepseek','.dsh/sessions/.segments/sessions.sqlite','sessions','session_id','cwd')]:
            path=self.home/rel
            path.parent.mkdir(parents=True)
            if agent=='deepseek':
                marker=path.with_name(hashlib.sha256(self.sid.encode()).hexdigest()+'.json')
                self.store(marker,dict(id=self.sid,database=str(path)))
            row=dict(agent=agent,session=self.sid,round=self.turn)
            with closing(sqlite3.connect(path)) as db:
                db.execute(f'CREATE TABLE {table} ({sid} TEXT PRIMARY KEY, {cwd} TEXT)')
                db.executemany(f'INSERT INTO {table} VALUES (?,?)',[(self.sid,str(r.ROOT)),('unrelated',str(self.home))])
                db.commit()
                names=set(path.parent.iterdir())
                self.assertEqual(self.run_cli(row,'--verify')['status'],'matched')
                if agent=='deepseek':
                    row['original']=dict(kind='deepseek',cwd='.')
                    stale=path.parent.parent/originals.deepseek_project_key(str(r.ROOT))/self.sid/'session.v4.jsonl.zstd'
                    self.store(stale,dict(text='old generation'))
                    self.assertEqual(self.run_cli(row,'--verify','--show-path')['path'],str(path))
                self.assertEqual(names,set(path.parent.iterdir()))
                db.execute(f'UPDATE {table} SET {cwd}=?',(str(r.ROOT.parent),));db.commit()
                self.assertNotIn('path',self.run_cli(row,'--verify','--show-path'))
            if agent=='deepseek':
                self.store(marker,dict(id=self.sid,database=str(self.home/'another.sqlite')))
                with patch.object(sqlite3,'connect',side_effect=AssertionError):
                    self.assertEqual(self.run_cli(row,'--verify','--show-path')['status'],'mismatch')
                self.store(marker,dict(id=self.sid,database=str(path)))
                path.unlink()
                self.assertEqual(self.run_cli(row,'--verify','--show-path')['status'],'missing')

    def test_no_duplicate_read_when_tool_already_supplies_exit(self):
        data=dict(session_id=self.sid,turn_id='abc',tool_use_id='run',transcript_path=str(self.codex),
                  tool_name='Bash',tool_input={'command':'node --test'},tool_response={'exit_code':1})
        with patch.object(r.extension('events'),'command_status',side_effect=AssertionError):
            self.assertEqual(r.event('codex',data)[3],'node --test exit=1')
    def test_no_hardlink_or_unmatched_project_for_live_fallback(self):
        other=self.home/'different.jsonl'
        item=dict(type='CommandExecution',id='first',exit_code=7)
        meta=dict(type='session_meta',payload=dict(id=self.sid,source='exec',cwd=str(self.home)))
        self.store(other,meta,dict(payload=dict(type='item_completed',turn_id='turn',item=item)))
        self.codex.parent.mkdir(parents=True)
        os.link(other,self.codex)
        data=dict(session_id=self.sid,turn_id='turn',tool_use_id='first',transcript_path=str(self.codex),
                  tool_name='Bash',tool_input={'command':'node --test'},tool_response='ok')
        self.assertIsNone(r.command_status(data))
        self.assertEqual(r.origin(self.codex),('unknown',''))
        self.codex.unlink()
        self.store(self.codex,meta)
        self.assertEqual(r.origin(self.codex),('unknown',''))

    def test_reject_reused_gemini_hash_from_a_different_project(self):
        target=str(self.home)
        project=hashlib.sha256(target.encode()).hexdigest()
        self.store(self.gemini,dict(projectHash=project,sessionId=self.sid))
        original=dict(kind='gemini',relative=self.gemini.relative_to(self.home/'.gemini/tmp').as_posix(),project=project)
        link=dict(agent='gemini',session=self.sid,round=self.turn,original=original)
        self.assertNotIn('path',self.run_cli(link,'--verify','--show-path'))
