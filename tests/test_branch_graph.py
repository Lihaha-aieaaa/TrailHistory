"""Local synthetic Git object stores, with no user repositories or Git settings."""
import hashlib,json,os,subprocess,tempfile,unittest,zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import branch_graph as graph,host

class BranchGraph(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name).resolve()/'sample project'
        self.repo=root/'.git'
        self.heads=self.repo/'refs/heads'
        self.heads.mkdir(parents=True)
        (self.repo/'objects/info').mkdir(parents=True)
        (self.repo/'HEAD').write_bytes(b'ref: refs/heads/main\n')
        info=root.stat()
        self.r=SimpleNamespace(ROOT=root,GIT=host.git_exe(),host=host,CFG=dict(identity=[info.st_dev,info.st_ino]),
            allowed=lambda name:name.endswith('.py') and 'excluded' not in name)
        self.clock=1700000000
        self.digest=hashlib.sha1

    def store(self,kind,data):
        raw=kind+b' '+str(len(data)).encode()+b'\0'+data
        sha=self.digest(raw).hexdigest()
        file=self.repo/'objects'/sha[:2]/sha[2:]
        file.parent.mkdir(exist_ok=True)
        if not file.exists():file.write_bytes(zlib.compress(raw))
        return sha

    def tree(self,files):
        raw=b''
        for name,data in sorted(files.items()):
            if isinstance(data,dict):mode,key=b'40000',self.tree(data)
            else:
                mode=b'100644'
                if isinstance(data,tuple):mode,data=data
                key=self.store(b'blob',data.encode())
            raw+=mode+b' '+name.encode()+b'\0'+bytes.fromhex(key)
        return self.store(b'tree',raw)

    def commit(self,files,*parents):
        self.clock+=1
        tree=self.tree(files)
        data='tree '+tree+'\n'+''.join('parent '+sha+'\n' for sha in parents)
        sig=f'not-for-display <fixture@localhost> {self.clock} +0000\n'
        return self.store(b'commit',(data+'author '+sig+'committer '+sig+'\nundisclosed message\n').encode())

    def branch(self,name,sha):
        path=self.heads/name
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_bytes((sha+'\n').encode())

    def test_empty_missing_and_unsafe_roots(self):
        empty=graph.graph(self.r)
        self.assertTrue(empty['available'])
        self.assertEqual(empty['rows'],[])
        other=self.r.ROOT/'subproject'
        other.mkdir()
        self.r.ROOT=other
        self.r.CFG={}
        self.assertFalse(graph.graph(self.r)['available'])
        (other/'.git').write_text('gitdir: ../.git')
        self.assertFalse(graph.graph(self.r)['available'])
        self.r.ROOT=self.repo.parent
        self.r.CFG={'identity':[0,0]}
        self.assertFalse(graph.graph(self.r)['available'])

    def test_octopus_merge_and_separate_branch(self):
        root=self.commit({'first.py':'root'})
        main=self.commit({'first.py':'main'},root)
        left=self.commit({'left.py':'left'},root)
        right=self.commit({'right.py':'right'},root)
        side=self.commit({'side.py':'side'},main)
        merge=self.commit({'first.py':'main','left.py':'left','right.py':'right'},main,left,right)
        for branch,tip in [('main',merge),('topic/left',left),('also-left',left),('unmerged',side)]:
            self.branch(branch,tip)
        result=graph.graph(self.r)
        self.assertTrue(result['available'])
        self.assertEqual((result['head'],result['current']),(merge,'main'))
        self.assertEqual(result['refs'],['also-left','main','topic/left','unmerged'])
        rows=result['rows']
        self.assertEqual([r['id'] for r in rows],[merge,side,right,left,main,root])
        self.assertEqual([r['state'] for r in rows],['head','side','merged','merged','mainline','mainline'])
        self.assertEqual(rows[0]['parents'],[main,left,right])
        self.assertEqual(rows[0]['files'],['A\tleft.py','A\tright.py'])
        self.assertEqual(rows[3]['refs'],['also-left','topic/left'])
        self.assertEqual(len(rows[0]['lines']),3)
        self.assertEqual(len(rows[1]['lines']),4)
        self.assertEqual(rows[-1]['lines'],[])
        self.assertTrue(all(r['lane']==0 for r in rows if r['state'] in ('head','mainline')))
        self.assertIn(b'+left',graph.diff(self.r,merge,['left.py']))
        with self.assertRaises(ValueError):graph.diff(self.r,merge,['first.py'])
        for i,row in enumerate(rows):
            for parent in row['parents']:
                lanes={row['lane']}
                for child in rows[i:]:
                    if child['id']==parent:
                        self.assertIn(child['lane'],lanes)
                        break
                    lanes={end for start,end,_ in child['lines'] if start in lanes}
                else:self.fail('missing parent')
        selection=graph.graph(self.r,ref='topic/left')
        self.assertEqual([r['id'] for r in selection['rows']],[left,root])
        self.assertEqual([r['state'] for r in selection['rows']],['unknown','unknown'])
        short=graph.graph(self.r,'main',1)
        self.assertTrue(short['truncated'])
        self.assertTrue(short['rows'][0]['boundary'])

    def test_newer_side_branch_cannot_take_the_main_lane(self):
        base=self.commit({'f.py':'initial'})
        middle=self.commit({'f.py':'middle'},base)
        main=self.commit({'f.py':'main'},middle)
        side=self.commit({'f.py':'side'},base)
        self.branch('main',main)
        self.branch('side',side)
        rows=graph.graph(self.r)['rows']
        self.assertEqual([r['lane'] for r in rows],[1,0,0,0])
        self.assertEqual([r['state'] for r in rows],['side','head','mainline','mainline'])
        self.assertIn([1,0,1],rows[2]['lines'])
        self.assertEqual(graph.graph(self.r,limit=1)['rows'][0]['state'],'unknown')
        self.assertEqual(graph.graph(self.r,limit=2)['rows'][0]['state'],'side')

    def test_compare_two_tips_lists_only_net_selected_changes(self):
        root=self.commit({'a.py':'base'})
        first=self.commit({'a.py':'first','old.py':'old','same.py':'same','excluded.py':'no'},root)
        second=self.commit({'a.py':'second','new.py':'new','same.py':'same','misc.txt':'no'},root)
        self.branch('main',second)
        self.branch('side',first)
        with patch.object(subprocess,'Popen',wraps=subprocess.Popen) as calls:
            pair=graph.compare(self.r,second,first)
            self.assertEqual(calls.call_count,2)
        self.assertEqual(pair,dict(files=['M\ta.py','A\tnew.py','D\told.py'],files_truncated=False))
        self.assertEqual(graph.compare(self.r,first,first)['files'],[])
        data=graph.diff(self.r,second,['a.py'],base=first)
        self.assertIn(b'-first',data)
        self.assertIn(b'+second',data)
        with self.assertRaises(ValueError):graph.compare(self.r,second,first,ref='main')
        with self.assertRaises(ValueError):graph.compare(self.r,second,None)
        with self.assertRaises(ValueError):graph.diff(self.r,second,['a.py'],base=first,ref='main')

    def test_local_versions_annotate_only_selected_reachable_history(self):
        root=self.commit({'a.py':'start'})
        tip=self.commit({'a.py':'done'},root)
        hidden=self.commit({'private.py':'not reachable'})
        self.branch('main',tip)
        tags=self.repo/'refs/tags'
        tags.mkdir()
        tag=self.store(b'tag',f'object {tip}\ntype commit\ntag v2.1.1-rc.2\n\nundisclosed\n'.encode())
        (tags/'v2.1.1-rc.2').write_text(tag)
        (tags/'v2.1.1').write_text(hidden)
        (tags/'unrelated').write_text(tip)
        (self.repo/'packed-refs').write_text(f'{root} refs/tags/v2.1.0\n')
        with patch.object(subprocess,'Popen',wraps=subprocess.Popen) as calls:
            data=graph.graph(self.r)
        self.assertEqual(calls.call_count,1)
        self.assertEqual(data['refs'],['main'])
        self.assertEqual([row['id'] for row in data['rows']],[tip,root])
        self.assertIn('v2.1.1-rc.2',data['rows'][0]['refs'])
        self.assertEqual(data['rows'][1]['refs'],['v2.1.0'])
        self.assertNotIn('undisclosed',str(data))
        self.assertNotIn('unrelated',str(data))
        with self.assertRaises(ValueError):graph.diff(self.r,hidden,['private.py'])

    def test_detached_and_packed_only_local_refs(self):
        root=self.commit({'model.py':'original'})
        tip=self.commit({'model.py':'new'},root)
        hidden=self.commit({'other.py':'unrelated'})
        (self.repo/'HEAD').write_bytes(tip.encode()+b'\n')
        (self.repo/'packed-refs').write_text(f'{root} refs/heads/packed\n{hidden} refs/remotes/origin/topic\n'
                                         f'{hidden} refs/tags/hidden\n{hidden} refs/heads/shadowed\n')
        self.branch('shadowed',root)
        result=graph.graph(self.r)
        self.assertEqual((result['current'],result['head']),('',tip))
        self.assertEqual(result['refs'],['packed','shadowed'])
        self.assertEqual([r['id'] for r in result['rows']],[tip,root])
        for value in ('HEAD','--all','refs/heads/packed','origin/topic',root,None):
            with self.subTest(ref=value),self.assertRaises(ValueError):graph.graph(self.r,value)
        for lim in (True,0,1001,1.5):
            with self.assertRaises(ValueError):graph.graph(self.r,limit=lim)
        with self.assertRaises(ValueError):graph.diff(self.r,hidden,['other.py'])

    def test_config_worktree_environment_and_unselected_data_are_ignored(self):
        root=self.commit({'file.py':'initial','excluded.py':'unknown','data.txt':'unknown'})
        head=self.commit({'file.py':'updated','excluded.py':'unknown2','data.txt':'unknown2'},root)
        self.branch('main',head)
        (self.repo/'config').write_text('invalid project [config')
        (self.r.ROOT/'file.py').write_text('working file contents')
        with patch.dict(os.environ,GIT_DIR='missing',GIT_EXTERNAL_DIFF='never-run',GIT_CONFIG_COUNT='invalid',
                        GIT_ALTERNATE_OBJECT_DIRECTORIES='invalid',GIT_OBJECT_DIRECTORY='invalid'):
            result=graph.graph(self.r)
            self.assertEqual([r['files'] for r in result['rows']],[['M\tfile.py'],['A\tfile.py']])
            for text in ('not-for-display','undisclosed','updated','unknown2','excluded.py','data.txt','working file contents'):
                self.assertNotIn(text,json.dumps(result))
            data=graph.diff(self.r,head,['file.py'])
            self.assertIn(b'-initial',data)
            self.assertIn(b'+updated',data)
            self.assertNotIn(b'working file contents',data)
            self.assertNotIn(b'unknown2',data)
            self.assertIn(b'+initial',graph.diff(self.r,root,['file.py']))
            self.assertEqual(graph.diff(self.r,head,['file.py'],base=root),data)
        with patch.object(graph,'DIFF_LIMIT',12),self.assertRaises(ValueError):graph.diff(self.r,head,['file.py'])

    def test_literal_files_only(self):
        root=self.commit({'*.py':'literal','other.py':'nothing','excluded.py':'never','link.py':(b'120000','target'),
                          'folder.py':{'excluded.py':'hidden'}})
        self.branch('main',root)
        self.assertNotIn('A\tlink.py',graph.graph(self.r)['rows'][0]['files'])
        self.assertNotIn(b'nothing',graph.diff(self.r,root,['*.py']))
        for paths in ([],['excluded.py'],['../file.py'],[':!.py'],['folder.py'],['link.py'],['missing.py']):
            with self.subTest(paths=paths),self.assertRaises(ValueError):graph.diff(self.r,root,paths)
        with self.assertRaises(ValueError):graph.diff(self.r,'HEAD',['other.py'])

    def test_graph_and_comparison_need_no_blobs(self):
        root=self.commit({'input.py':'one'})
        second=self.commit({'input.py':'two'},root)
        self.branch('main',second)
        for content in (b'one',b'two'):
            sha=self.store(b'blob',content)
            (self.repo/'objects'/sha[:2]/sha[2:]).unlink()
        with patch.object(subprocess,'Popen',wraps=subprocess.Popen) as calls:
            self.assertEqual(graph.graph(self.r)['rows'][0]['files'],['M\tinput.py'])
            self.assertEqual(graph.compare(self.r,second,root)['files'],['M\tinput.py'])
            with self.assertRaises(ValueError):graph.diff(self.r,second,['input.py'])
        for call in calls.call_args_list:
            env=call.kwargs['env']
            self.assertEqual(env['GIT_NO_LAZY_FETCH'],'1')
            self.assertEqual(env['GIT_ALLOW_PROTOCOL'],'')
            self.assertEqual(env['GIT_NO_REPLACE_OBJECTS'],'1')
            self.assertNotEqual(call.kwargs['cwd'],self.r.ROOT)

    def test_shallow_stops_without_false_additions(self):
        base=self.commit({'a.py':'before'})
        tip=self.commit({'a.py':'after'},base)
        self.branch('main',tip)
        (self.repo/'shallow').write_bytes((tip+'\n').encode())
        result=graph.graph(self.r)
        self.assertTrue(result['truncated'])
        self.assertEqual(len(result['rows']),1)
        self.assertTrue(result['rows'][0]['boundary'])
        self.assertEqual(result['rows'][0]['files'],[])
        with self.assertRaises(ValueError):graph.diff(self.r,tip,['a.py'])

    def test_linked_or_shared_store_never_invokes_git(self):
        root=self.commit({'file.py':'original'})
        self.branch('main',root)
        with patch.object(subprocess,'Popen',side_effect=AssertionError):
            for name in ('commondir','gitdir','objects/info/alternates','objects/info/http-alternates'):
                pointer=self.repo/name
                pointer.write_text('outside')
                self.assertFalse(graph.graph(self.r)['available'])
                pointer.unlink()
            if os.name!='nt':
                for name in ('objects/pack','objects/ab/forbidden','refs/heads/topic'):
                    target=self.repo/name
                    target.parent.mkdir(parents=True,exist_ok=True)
                    target.symlink_to(self.r.ROOT/'outside')
                    self.assertFalse(graph.graph(self.r)['available'])
                    target.unlink()

    def test_recent_history_is_batched_and_paths_capped(self):
        root=self.commit({f'step{i}.py':'x' for i in range(graph.FILES+1)})
        self.branch('single',root)
        one=graph.graph(self.r)['rows'][0]
        self.assertTrue(one['files_truncated'])
        self.assertEqual(len(one['files']),graph.FILES)
        tip=root
        for _ in range(320):tip=self.commit({'a.py':'sample'},tip)
        self.branch('main',tip)
        with patch.object(subprocess,'Popen',wraps=subprocess.Popen) as calls:
            result=graph.graph(self.r)
            self.assertEqual(calls.call_count,1)
        self.assertEqual(len(result['rows']),300)
        self.assertTrue(result['truncated'])
        self.assertTrue(result['rows'][-1]['boundary'])
        pair=graph.compare(self.r,tip,root)
        self.assertTrue(pair['files_truncated'])
        self.assertEqual(len(pair['files']),graph.FILES)

    def test_sha256(self):
        self.digest=hashlib.sha256
        root=self.commit({'file.py':'initial'})
        self.branch('main',root)
        self.assertEqual(graph.graph(self.r)['rows'][0]['id'],root)
        self.assertIn(b'+initial',graph.diff(self.r,root,['file.py']))
