"""Coverage belongs to each snapshot, even when two consecutive trees are identical."""
import contextlib,io,json,subprocess,sys,unittest
from types import SimpleNamespace
from unittest.mock import patch
import dashboard,languages,quality,recorder as r,replay,report,test_recorder

class CaptureExport(unittest.TestCase):
    def setUp(self):
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.tree=r.git('rev-parse',case.base+'^{tree}')
        case.f.write_bytes(b'selected\n')
        r.snapshot('codex','local','edit')
        self.changed=r.git('rev-parse','main^{tree}')
        self.parent=None
        (r.HOME/'links').mkdir()

    def record(self,group=None,*,partial=False,tree=None,action='edit'):
        if group:
            turn=r.fingerprint(group)
            r.write(r.HOME/'links'/(turn+'.json'),dict(agent='codex',round=turn,group=group,session=group))
            title=f'[codex {turn}] {action}'
        else:title='[baseline local] initial'
        if partial:title+=' | capture=partial'
        args=['commit-tree',tree or self.tree]
        if self.parent:args.extend(['-p',self.parent])
        self.parent=r.git(*args,stdin=(title+'\n').encode())
        r.git('update-ref','refs/heads/main',self.parent)
        return self.parent

    def preview(self,group):
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(report,'diff',side_effect=AssertionError),\
             patch.object(r,'scan',side_effect=AssertionError),patch.object(r,'git',wraps=r.git) as git:
            data=report.preview(r,group)
            self.assertEqual(git.call_count,1)
            self.assertTrue(data['standalone_possible'])
            return data

    def test_quarantined_changes_replay_only_the_last_archived_content(self):
        old=r.ROOT/'model.js'
        original=old.read_bytes()
        old.write_bytes(b'\xff')
        (r.ROOT/'pair-lab/incomplete.js').write_bytes(b'\xff')
        (r.ROOT/'pair-lab/maker.gd').write_bytes(b'permitted\n')
        r.snapshot('filesystem','local','change')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'read_selected',side_effect=AssertionError):
            out=report.build(r,None,r.HOME/'reports',standalone=True)
        receipt=replay.receipt(out,r.HOME/'restored')
        self.assertEqual(receipt['selected_capture'],'partial')
        self.assertEqual((r.HOME/'restored/model.js').read_bytes(),original)
        self.assertEqual((r.HOME/'restored/pair-lab/maker.gd').read_bytes(),b'permitted\n')
        self.assertFalse((r.HOME/'restored/pair-lab/incomplete.js').exists())
        self.assertFalse(any(b'incomplete.js' in path.read_bytes() for path in out.iterdir()))

    def test_local_report_before_first_edit_warns_about_a_partial_baseline(self):
        self.record(partial=True)
        report.build(r,None,r.HOME,auto=True)
        page=(r.HOME/'latest.html').read_text(encoding='utf-8').split('<script')[0]
        self.assertIn('基线仅部分留档',page)
        self.assertIn('尚无记录',page)
        view=r.extension('version_view')
        row,=view.archive(r,view.tr('en'))['rows']
        self.assertFalse(row['quality'])
        self.assertTrue(row['title'].startswith('Partial snapshot'))
        self.assertIn('Initial snapshot',row['title'])
        self.assertIn('absent or out of date',row['detail'])

    def test_unassigned_versions_show_partial_capture_before_long_mixed_language_titles(self):
        view=r.extension('version_view')
        raw=[]
        partial={0,1,7,18,33,40}
        for n in range(41):
            subject='[filesystem local] change' if n else '[baseline local] retained'
            if n in partial:subject+=' | capture=partial'
            parent=f'{n:040x}' if n else ''
            raw.append(f'\x1e{n+1:040x} {parent}\t{100+n:040x}\t{10+n}\t{subject}\x1d\0')
            if n:
                name=('界面组件_RenderScene' if n%2 else 'GameLoop_玩家移动')*3+f'_{n}.js'
                raw.append(f':100644 100644 {200+n:040x} {201+n:040x} M\0pair-lab/{name}\0')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError),\
             patch.object(r.extension('quality'),'panels',return_value={}),patch.object(r,'git',return_value=''.join(raw)) as git:
            for language,warning in [('en','Partial snapshot'),('zh','部分快照'),('zh-Hant','部分快照')]:
                data=view.archive(r,view.tr(language))
                self.assertEqual(len(data['rows']),41)
                for n,row in enumerate(reversed(data['rows'])):
                    self.assertFalse(row['quality'])
                    self.assertEqual(row['title'].startswith(warning),n in partial)
                    if n:
                        self.assertIn(f'_{n}.js',row['title'])
                        self.assertEqual(warning in row['steps'][0]['info'],n in partial)
                    if language=='en' and n-1 in partial and n not in partial:
                        self.assertIn('previous snapshot was partial',row['detail'])
            self.assertEqual(git.call_count,3)

    def test_complete_selection_after_a_partial_revision_can_stand_alone(self):
        self.record(partial=True)
        self.record('other')
        self.record('selected',tree=self.changed)
        preview=self.preview('selected')
        self.assertEqual((preview['capture'],preview['base_capture'],preview['partial_steps']),('complete','complete',[]))
        out=report.build(r,'selected',r.HOME/'reports',standalone=True)
        self.assertEqual(replay.receipt(out)['capture'],'complete')
        self.assertNotIn('基线仅部分留档',(out/'index.html').read_text(encoding='utf-8').split('<script')[0])

    def test_hidden_partial_step_keeps_the_warning_but_not_the_task(self):
        self.record()
        self.record('one')
        self.record('unrelated',partial=True)
        self.record('unrelated')
        self.record('one',tree=self.changed)
        preview=report.preview(r,'one')
        self.assertEqual((preview['hidden'],preview['partial_steps']),([2,3],[2]))
        self.assertFalse(preview['standalone_possible'])
        self.assertNotIn('unrelated',str(preview))
        out=report.build(r,'one',r.HOME/'reports')
        obj=r.read(out/'timeline.json')
        self.assertEqual((obj['capture'],obj['partial_steps']),('partial',[2]))
        self.assertFalse(obj['complete_range'])
        self.assertNotIn('unrelated',str(obj))
        report.build(r,'one',r.HOME,auto=True)
        for path in (out/'index.html',r.HOME/'latest.html'):
            page=path.read_text(encoding='utf-8').split('<script')[0]
            self.assertIn('部分快照 #2',page)
            self.assertIn('隐藏步骤 2',page)
            self.assertIn('无法完整重放',page)
        with self.assertRaisesRegex(ValueError,'contiguous'):
            report.build(r,'one',r.HOME/'reports',standalone=True)

    def test_initial_partial_baseline_is_visible_before_and_after_export(self):
        self.record(partial=True)
        self.record('one',tree=self.changed,action='edit | capture=partial extra')
        baseline,event=report.history(r,timeline=True)
        self.assertEqual((baseline['capture'],event['parent_capture'],event['capture']),('partial','partial','complete'))
        preview=self.preview('one')
        self.assertEqual((preview['capture'],preview['base_capture'],preview['partial_steps']),('partial','partial',[]))
        for standalone in (False,True):
            out=report.build(r,None,r.HOME/'reports',standalone=standalone)
            obj=r.read(out/'timeline.json')
            self.assertTrue(obj['complete_range'])
            self.assertEqual((obj['capture'],obj['base_capture'],obj['partial_steps']),('partial','partial',[]))
            self.assertIn('partial_capture',r.read(out/'quality.json')['tasks'][0]['evidence']['gaps'])
            page=(out/'index.html').read_text(encoding='utf-8').split('<script')[0]
            self.assertIn('基线仅部分留档',page)
            self.assertNotIn('完整受监控基线',page)
        self.assertEqual(r.read(out/'environment.json')['base_capture'],'partial')
        self.assertEqual(replay.receipt(out,step=0)['selected_capture'],'partial')
        receipt=replay.receipt(out,step=1)
        self.assertEqual((receipt['capture'],receipt['selected_capture']),('partial','complete'))
        self.assertTrue(receipt['source_verified'])

    def test_selected_task_uses_real_predecessor_and_local_package_numbers(self):
        self.record()
        previous=self.record('other',partial=True)
        self.record('selected',tree=self.changed)
        self.record('selected',tree=self.changed,partial=True,action='test pytest exit=1')
        preview=self.preview('selected')
        self.assertEqual((preview['base_capture'],preview['partial_steps']),('partial',[3]))
        for _ in range(2): # creation and verified reuse
            log=io.StringIO()
            with contextlib.redirect_stderr(log),contextlib.redirect_stdout(log):
                out=report.build(r,'selected',r.HOME/'reports',standalone=True)
            self.assertEqual(log.getvalue().splitlines(),[replay.PARTIAL_WARNING,str(out/'index.html')])
        obj=r.read(out/'timeline.json')
        self.assertEqual((obj['base'],obj['base_capture'],obj['partial_steps']),(previous,'partial',[2]))
        self.assertEqual(obj['steps'][-1]['result'],'pytest exit=1')
        self.assertTrue(obj['complete_range'])
        view=r.extension('version_view')
        latest=view.archive(r,view.tr('en'))['rows'][0]
        self.assertTrue(latest['title'].startswith('Partial capture'))
        self.assertEqual(['Partial snapshot' in s['info'] for s in latest['steps']],[False,True])
        r.ROOT.rename(r.ROOT.with_name('offline'))
        (r.HOME/'history.git').rename(r.HOME/'offline.git')
        dest=r.HOME/'restored'
        result=replay.receipt(out,dest)
        self.assertEqual((dest/'pair-lab/maker.gd').read_bytes(),b'selected\n')
        self.assertEqual((result['capture'],result['base_capture'],result['partial_steps'],result['selected_capture']),
                         ('partial','partial',[2],'partial'))
        self.assertEqual(replay.receipt(out,step=1)['selected_capture'],'complete')
        proc=subprocess.run([sys.executable,'-IB',out/'replay.py'],capture_output=True,check=True,timeout=30)
        self.assertIn(b'Baseline: partial',proc.stdout)
        self.assertIn(b'Partial steps: #2',proc.stdout)

    def test_partial_retained_start_is_both_baseline_and_first_step(self):
        self.record()
        start=self.record('one',partial=True)
        self.record('one',tree=self.changed)
        (r.HOME/'history.git/shallow').write_text(start+'\n')
        preview=self.preview('one')
        self.assertEqual((preview['base_capture'],preview['partial_steps']),('partial',[1]))
        out=report.build(r,'one',r.HOME/'reports',standalone=True)
        self.assertTrue(r.read(out/'timeline.json')['retained_start'])
        for step,expected in enumerate(('partial','partial','complete')):
            result=replay.receipt(out,step=step)
            self.assertTrue(result['inventory_verified'])
            self.assertEqual((result['base_capture'],result['selected_capture']),('partial',expected))

    def test_legacy_coverage_is_unknown_and_conflicting_marks_block_restore(self):
        self.record()
        self.record('one',partial=True)
        self.record('one',tree=self.changed)
        out=report.build(r,'one',r.HOME/'reports',standalone=True)
        obj=r.read(out/'timeline.json')
        env=r.read(out/'environment.json')
        def save():
            hashes=r.read(out/'SHA256.json')
            for name,content in [('timeline.json',obj),('environment.json',env)]:
                r.write(out/name,content)
                hashes[name]=replay.digest(out/name)
            r.write(out/'SHA256.json',hashes)
        dest=r.HOME/'restore'
        for data,key,value in ((obj,'capture','complete'),(env,'partial_steps',[]),
                               (obj['steps'][1],'parent_capture','complete'),(obj['steps'][0],'capture','other')):
            old=data[key]
            data[key]=value
            save()
            with self.assertRaisesRegex(ValueError,'capture'):replay.receipt(out,dest)
            self.assertFalse(dest.exists())
            data[key]=old
        for data in (obj,env,*obj['steps']):
            for key in ('capture','parent_capture','base_capture','partial_steps'):data.pop(key,None)
        save()
        result=replay.receipt(out,dest)
        self.assertEqual((result['capture'],result['base_capture'],result['selected_capture']),('unknown',)*3)
        self.assertTrue(result['source_verified'])

class CoverageNotices(unittest.TestCase):
    def test_task_panel_distinguishes_a_partial_start_from_a_missing_range(self):
        t=lambda zh,en,tw:en
        rows=[dict(parent='first',parent_capture='partial',capture='complete')]
        text=quality.replay_text(rows,False,True,t)
        self.assertIn('Partial baseline',text)
        self.assertIn('Replay covers archived files only',text)
        self.assertNotIn('Snapshots complete',text)
        rows.insert(0,dict(parent='initial',parent_capture='complete',capture='complete'))
        text=quality.replay_text(rows,True,True,t)
        self.assertIn('Interleaved steps',text)
        self.assertIn('partial snapshot',text)
        self.assertNotIn('Snapshots complete',text)

    def test_desktop_preview_renders_the_range_separately_from_capture(self):
        class Widget:
            def __init__(self,*args,**kwargs):pass
            def configure(self,*,text):notes.append(text)
            def current(self,*args):return 0
            def pack(self,**kwargs):pass
            def bind(self,*args):pass
        def run(*args):
            if 'tasks' in args:return json.dumps(dict(tasks=[dict(id='one',clients=['codex'],steps=[2,3])]))
            return json.dumps(dict(steps=[2,3],hidden=[],omitted=[],standalone_possible=possible,
                                   capture='partial',base_capture='partial',partial_steps=[3]))
        tk=SimpleNamespace(ttk=SimpleNamespace(Label=Widget,Button=Widget,Combobox=Widget))
        with patch.dict(sys.modules,tkinter=tk),patch.object(dashboard,'modal',return_value=(SimpleNamespace(destroy=lambda:None),None)):
            for possible,expected in ((True,'仅可重放已留档的源码'),(False,'无法独立重放')):
                notes=[]
                dashboard.preview_panel(None,dict(name='example'),run,None,str)
                for value in ('基线仅部分留档','部分快照  #3',expected):self.assertIn(value,notes[-1])

    def test_preview_and_replay_use_localized_bounded_step_lists(self):
        info=dict(capture='partial',base_capture='partial',partial_steps=list(range(1,55)))
        for code,base,selected,unknown in (('en','Partial baseline','Restored a partial snapshot','unknown'),
                                          ('zh','基线仅部分留档','还原的是部分快照','未知'),
                                          ('zh-Hant','基準僅部分留檔','還原的是部分快照','未知')):
            tr=lambda text:languages.translate(code,text)
            preview=dashboard.capture_notes(info,tr)
            self.assertIn(base,preview)
            self.assertIn('#1',preview)
            self.assertNotIn('#54',preview)
            self.assertNotIn(selected,preview)
            note=dashboard.capture_notes(dict(info,materialized=True,selected_capture='partial'),tr)
            self.assertIn(selected,note)
            restored=dashboard.capture_notes(dict(info,materialized=True,selected_capture='complete'),tr)
            self.assertNotIn(selected,restored)
            self.assertIn(tr('还原的快照在留档范围内完整。'),restored)
            self.assertIn(unknown,dashboard.capture_notes(dict(capture='unknown'),tr))
            self.assertFalse(dashboard.capture_notes(dict(capture='complete'),tr))
