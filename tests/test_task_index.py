"""Exercise the local grouping projection only on synthetic, disposable records."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import recorder as r,task_index as index
from test_activity import step
import test_recorder

def numbered(rows):
    for i,e in enumerate(rows,1):e['commit']=f'{i:040x}'
    return rows

def watcher(**overrides):
    return step(1,'filesystem',round='local',action='change',files=['M\tapp.py'],**overrides)

class Projection(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        fixture=patch.multiple(r,BASE=Path(root.name).resolve(),HOME=Path(root.name).resolve())
        fixture.start()
        self.addCleanup(fixture.stop)

    def test_concurrent_sessions_nested_calls_interrupt_and_retry(self):
        rows=numbered([step(1,'deepseek',action='prompt'),step(2,'deepseek',session='9'*10),
              step(3,edge='call',confidence='confirmed',parent_round='1'*10,call_id='b'*16),
              step(4,edge='native',confidence='confirmed',parent_round='3'*10),
              step(5,'deepseek',action='test',result='pytest exit=3'),
              step(6,'deepseek',action='test',result='pytest exit=0'),
              step(7,'deepseek',edge='command',confidence='inferred',candidate_parent_round='1'*10)])
        links={'1'*10:dict(agent='deepseek',session='private-session',attempts=[
            dict(key='a'*16,started=100,finished=102,target='codex',state='failed',exit_code=1),
            dict(key='b'*16,started=110,target='codex',state='ok',exit_code=0,retry='a'*16)]),
            '3'*10:dict(agent='codex',session='child',confidence='confirmed',parent_round='1'*10,call_id='b'*16,closed=True),
            '4'*10:dict(agent='codex',session='grandchild',interrupted=True)}
        for row in rows:
            if row['round'] in links:row['session']=r.fingerprint(links[row['round']]['session'])
            elif row['source']=='deepseek' and row['session']=='7'*10:row['session']=rows[0]['session']
        with patch.object(r,'relationship',side_effect=AssertionError),patch.object(r,'git',side_effect=AssertionError):
            view=index.collect(r,rows,{},links=links)
        self.assertEqual([v['steps'] for v in view['tasks']],[[1,3,4,5,6],[2],[7]])
        self.assertEqual(view['uncertain'],[7])
        self.assertEqual(view['checks'],{5:'failed',6:'passed'})
        self.assertEqual(view['agents']['4'*10]['state'],'interrupted')
        self.assertEqual(view['agents']['3'*10]['state'],'closed')
        self.assertEqual(view['agents']['4'*10]['parent'],'A03')
        self.assertEqual(view['agents']['1'*10]['attempts'][1]['retry_of'],'A01 · 1')
        self.assertEqual(view['tasks'][0]['outcome'],'unverified')
        self.assertNotIn('private-session',json.dumps(view))
        self.assertNotIn('b'*16,json.dumps(view))

    def test_conflicting_parent_invalidates_children_and_stale_receipts(self):
        rows=numbered([step(1),step(1,session='8'*10),step(2,edge='native',confidence='confirmed',
                       parent_round='1'*10),step(3,session='4'*10)])
        links={'3'*10:dict(agent='codex',session='other-session',closed=True)}
        view=index.collect(r,rows,{},links=links)
        self.assertEqual(view['conflicts'],[1,2,3])
        self.assertEqual(view['formal'],[4])
        self.assertEqual(view['agents']['3'*10]['state'],'unknown')
        self.assertNotIn('1'*10,view['agents'])

    def test_matching_turn_only_no_author_no_cross_session_or_time_join(self):
        hint=dict(bound=True,client='codex',session='a'*12,evidence='patch')
        rows=numbered([watcher(candidate_session=hint),watcher(candidate_session=hint),
            watcher(candidate_session=dict(hint,bound=False)),watcher(candidate_conflict=True),
            watcher(candidate_files={'app.py':hint,'two':dict(hint,session='b'*12)}),
            watcher(candidate_session=dict(hint,evidence='file')),watcher(),watcher(candidate_session=hint),
            watcher(candidate_session=hint,unconfirmed=True),step(1,'background',action='suggestion')])
        rows[1]['files'].append('M\ttwo')
        matches={e['commit']:'a'*12 for e in rows}
        matches[rows[7]['commit']]='b'*12
        before=json.dumps(rows)
        view=index.collect(r,rows,matches)
        self.assertEqual(view['inferred'],[1,2,8])
        self.assertEqual(view['partial'],[2])
        self.assertEqual(view['formal'],[])
        self.assertEqual(view['hidden'],[9])
        self.assertEqual(view['conflicts'],[4,5])
        self.assertEqual(view['unassigned'],[3,4,5,6,7])
        self.assertEqual([t['steps'] for t in view['tasks']],[[1,2],[8]])
        self.assertFalse(index.collect(r,rows,{})['tasks'])
        self.assertNotIn('app.py',json.dumps(view))
        self.assertEqual(before,json.dumps(rows))
        self.assertFalse((r.HOME/index.FILE).exists())

class Corrections(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        cfg=patch.multiple(r,BASE=r.HOME,CFG=dict(r.CFG,root=str(r.ROOT),repo=''),REPO='')
        cfg.start();self.addCleanup(cfg.stop)
        r.write(r.HOME/'settings.json',r.CFG)
        for value in ('first','second','third'):
            case.f.write_text(value)
            r.snapshot('filesystem','local','change')
        self.events=r.extension('report').history(r)
        self.path=r.HOME/index.FILE
        self.before=r.head()
    def view(self):return index.collect(r,self.events,{})
    def change(self,steps,**kw):
        index.edit(r,self.events,self.view(),steps,**kw)
        return self.view()

    def test_merge_split_exclude_rename_restore_and_undo_do_not_edit_archive(self):
        first=self.change([1,3],name='History',outcome='paused')
        second=self.change([1,2,3],name='Timeline',outcome='partial')
        self.assertEqual(second['tasks'][0]['name'],'Timeline')
        self.assertEqual(second['manual'],[1,2,3])
        with self.assertRaisesRegex(ValueError,'changed'):index.edit(r,self.events,first,[2])
        third=self.change([1],name='Split',outcome='reverted')
        self.assertEqual([v['steps'] for v in third['tasks']],[[1],[2,3]])
        self.assertEqual(third['tasks'][1]['outcome'],'unverified')
        self.assertEqual(self.change([3],outcome='exclude')['unassigned'],[3])
        self.assertEqual(self.change([2],outcome='restore')['manual'],[1,3])
        for _ in range(3):restored=self.change([],outcome='undo')
        self.assertEqual(restored['tasks'],second['tasks'])
        self.assertEqual(self.change([],outcome='undo')['tasks'],first['tasks'])
        self.assertFalse(self.change([],outcome='undo')['tasks'])
        self.assertEqual(self.before,r.head())
        self.assertEqual(self.events,r.extension('report').history(r))

    def test_invalid_labels_privacy_archive_scope_and_damaged_index(self):
        for bad in ('bad\nname','../path','do not record this','x'*65,'token'+'=example'):
            with self.assertRaises(ValueError):self.change([1],name=bad)
        self.assertFalse(self.path.exists())
        with self.assertRaises(ValueError):self.change([0])
        self.change([1,2],name='History')
        data=self.path.read_bytes()
        with patch.object(r,'ROOT',r.ROOT.parent):
            self.assertIsNone(self.view()['revision'])
            with self.assertRaises(ValueError):self.change([1])
        with patch.object(r,'head',return_value='a'*40):
            with self.assertRaises(ValueError):self.change([2])
        with patch.object(r,'write',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):self.change([1],outcome='restore')
        self.assertEqual(self.path.read_bytes(),data)
        self.path.write_bytes(b'{')
        self.assertIsNone(self.view()['revision'])
        with self.assertRaises(ValueError):self.change([2])
        self.assertEqual(self.path.read_bytes(),b'{')

    def test_retention_remaps_exact_commits_and_undo_never_revives_removed_steps(self):
        self.change([1,2],name='Shared',outcome='success')
        self.change([1],name='Removed')
        stage=r.HOME/'stage'
        stage.mkdir()
        index.retain(r,stage,{self.events[1]['commit']:'a'*40})
        data=r.read(stage/index.FILE)
        self.assertNotIn('Removed',str(data))
        self.assertEqual(data['edits'][0]['commits'],['a'*40])
        self.assertEqual(data['edits'][0]['outcome'],'unverified')
