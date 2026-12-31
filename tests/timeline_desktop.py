"""Drive the app's Tk timeline on a synthetic project. No browser, Git or client data."""
import importlib.util,os,subprocess,sys,threading,time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,call,patch
# Use the actual shipped Tk and Python even when the build host lacks tkinter.
if __name__=='__main__' and len(sys.argv)==2:
    src=Path(sys.argv[1]).resolve()
    python=src/('python/python.exe' if os.name=='nt' else 'python/bin/python3.13')
    if python.exists() and not python.samefile(sys.executable):
        raise SystemExit(subprocess.call([python,'-IB',Path(__file__).resolve(),src,'--bundled'],timeout=60))
import tkinter as tk
from tkinter import ttk

def load(src,name):
    spec=importlib.util.spec_from_file_location(name,src/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def fixture(n):
    return dict(id=f'{n:040x}',short=f'{n:07x}',label=f'V{n:02}',title=f'Edit file{n}.py',
                summary='2 files',group='T01',state='current' if n==1500 else 'continued',state_text='Continue',
                time='12-26 15:20',lane=0,lines=[[0,0,0]] if n>1 else [],boundary=False,
                refs=[],parents=[f'{n-1:040x}'] if n>1 else [],files=[f'M\tfile{n}.py','A\t目录/例子.py'],
                files_truncated=False,steps=[dict(n=n,source='Codex',action='Test',info='Author unconfirmed',
                result='pytest exit=1',tone='bad',id=f'{n:040x}')],detail='Details',hints={'目录/例子.py':'Possible session'})

def agents(key,graph,language='en'):
    index={'zh':0,'en':1,'zh-Hant':2}[language]
    def node(n,parent,title,state,status,steps):
        role=graph.EDGES[state][index]
        activity=graph.STATUS[status][index]
        intervals=[[18,21],[25,44],[3033,3033]] if steps else []
        return dict(fixture(n),id=f'agent-{n}',label=f'A{n:02}',title=title,
                    summary='#18–21  #25–44  #3033 · 3 checks' if steps else 'Call evidence only',
                    group='T02',state=state,status=status,parent=f'agent-{parent}' if parent else None,
                    role_text=role,status_text=activity,state_text=role+' · '+activity,tags=state+' '+status,
                    intervals=intervals,parents=[],files=[],steps=steps,hints={},
                    detail=f'Parent A0{parent} · local evidence' if parent else 'Root · see #3033')
    steps=[dict(fixture(n)['steps'][0],version='V17',tags='验证 check') for n in range(18,45) if not 22<=n<=24]
    steps[3].update(action='编辑',tags='edit',time='2026-11-18 22:35')
    steps.append(dict(steps[0],source='Kimi',id=key,n=3033,context='Prompt & note'))
    return graph.layout([node(1,None,'Codex · model A','root','recent',[]),
                         dict(node(2,1,'DeepSeek · model B','native','ended',steps),tags='子代理 已结束 finished cross-model'),
                         node(3,2,'Pending','spawned','dispatched',[]),
                         node(4,None,'DeepSeek · model B','candidate','unknown',[])])

def test_search(desktop,key):
    rows=agents(key,desktop)
    rows[1].update(summary='验证 编辑 other',detail='#22 private')
    index=list(map(desktop.agent_index,rows))
    for query in ('22:35–23:00 编辑','22:30-01:00 edit','2026-11-18 22:35 #21','22:35 #21','#20–26 DeepSeek 编辑','#20-#26  dEepSeeK   EDIT','#21 v17 T02'):
        assert desktop.agent_matches(index,query)=={1:f'{21:040x}'}
    assert desktop.agent_matches(index,'子代理 已结束')=={1:None}
    assert desktop.agent_matches(index,'#25 验证')=={1:f'{25:040x}'}
    assert desktop.agent_matches(index,'candidate')=={3:None}
    for query in ('22:36-00:05 edit','22:35-22:38 check','22:35-22:35 #25','2026-11-18 #25','22:69-22:70','#22-24','#25 编辑','#21 check','验证 编辑','#20-26 #25 edit','other','private','#'+'9'*5000):
        assert not desktop.agent_matches(index,query),query

def exercise_discussion(src,root,wait,locale):
    module=load(src,'discussion_panel')
    sha=f'{411:040x}'
    model=SimpleNamespace(number=411,time=1702000000,kind='parent',saved=False,sha=sha)
    items=[SimpleNamespace(time=model.time+i,text=text,steps=(),role=role,phase='')
           for i,(role,text) in enumerate([('user','为什么要这样改？'),('assistant','A local reply')])]
    data=SimpleNamespace(rows=tuple(items),steps={},skipped=0)
    model.preview=Mock(return_value=data)
    def save(*args,**kw):model.saved=True
    def forget():model.saved=False
    model.pin=Mock(side_effect=save)
    model.forget=Mock(side_effect=forget)
    jump=Mock()
    t=load(src,'version_view').tr(locale)
    win=module.open_panel(root,'Example',t,lambda:model,jump)
    win.attributes('-alpha',0)
    win.geometry('820x550')
    wait(win)
    assert not model.preview.called
    assert win.read_button.instate(['disabled']) and win.remove_button.instate(['disabled'])
    win.cross_check.invoke()
    win.read_button.invoke()
    wait(win)
    assert model.preview.call_args.kwargs['cross'] is True
    assert win.messages.size()==2 and win.body.get('1.0','end').strip()=='为什么要这样改？'
    assert win.body.cget('state')=='disabled' and win.jump_button.instate(['disabled'])
    for button in (win.save_button,win.read_button,win.remove_button):
        assert button.winfo_ismapped() and button.winfo_rootx()+button.winfo_width()<=win.winfo_rootx()+win.winfo_width()
    win.messages.selection_set(0,1)
    win.messages.event_generate('<<ListboxSelect>>')
    root.update()
    with patch('tkinter.messagebox.askyesno',return_value=False):
        win.save_button.invoke()
        assert not model.pin.called
    with patch('tkinter.messagebox.askyesno',return_value=True):
        win.save_button.invoke()
        wait(win)
        assert model.pin.call_args.args==(data,0,1)
        assert win.saved_button.instate(['!disabled'])
        win.saved_button.invoke()
        wait(win)
        assert model.preview.call_args.kwargs['saved'] is True
        win.remove_button.invoke()
        wait(win)
        assert model.forget.called and not win.body.get('1.0','end').strip()
    assert not jump.called
    win.destroy()
    model.kind='round'
    model.number=412
    items[1].steps=(411,412)
    data.steps={411:sha,412:f'{412:040x}'}
    win=module.open_panel(root,'Example',t,lambda:model,jump)
    win.attributes('-alpha',0)
    wait(win)
    win.read_button.invoke()
    wait(win)
    win.messages.selection_clear(0,'end')
    win.messages.selection_set(1)
    win.messages.event_generate('<<ListboxSelect>>')
    root.update()
    assert win.body.get('1.0','end').strip()=='A local reply'
    assert win.step_choice.get()=='#412' and '#412' in win.messages.get(1)
    win.step_choice.current(0)
    assert win.step_choice.get()=='#411'
    win.step_choice.current(1)
    win.jump_button.invoke()
    jump.assert_called_once_with(data.steps[412])
    model.number=411
    if win.winfo_exists():win.destroy()
    for key,title in [('claude','Claude Code'),('gemini','Gemini CLI')]:
        model.client,model.title=key,title
        items[0].steps=() if key=='gemini' else (411,)
        items[1].steps=items[0].steps
        model.preview.reset_mock()
        win=module.open_panel(root,'Example',t,lambda:model,jump)
        win.attributes('-alpha',0)
        win.geometry('680x490')
        wait(win)
        assert title in win.heading.cget('text') and not model.preview.called
        assert not win.radius.winfo_ismapped() and not win.cross_check.winfo_ismapped()
        assert win.read_button.winfo_ismapped() and not win.earlier.winfo_ismapped()
        win.read_button.invoke()
        wait(win)
        assert win.messages.size()==2 and module.stamp(model.time,'%H:%M') not in win.messages.get(0)
        assert bool(win.jump_button.winfo_ismapped())==(key!='gemini')
        assert 'Codex' not in win.heading.cget('text')
        assert win.save_button.winfo_rootx()+win.save_button.winfo_width()<=win.winfo_rootx()+win.winfo_width()
        win.destroy()
    model.client,model.title='codex','Codex'
    blocked=threading.Event()
    def read(**kw):
        blocked.wait(3)
        return data
    model.preview.side_effect=read
    win=module.open_panel(root,'Example',t,lambda:model,jump)
    win.attributes('-alpha',0)
    wait(win)
    win.read_button.invoke()
    assert win.busy
    win.destroy()
    blocked.set()
    root.update()

def test(src):
    desktop=load(src,'desktop_timeline')
    root=tk.Tk()
    root.withdraw()
    load(src,'dashboard').theme(root,load(src,'artwork'))
    errors=[]
    root.report_callback_exception=lambda *exc:errors.append(exc[1])
    calls=[]
    guide='  Generic collaboration prompt\nNo project content.\n'
    private='Local-only prompt #782329\n@@ local note\n+private text\n-ordinary line\n'
    ok=dict(text=guide,notice='',truncated=False)
    local=dict(text=private,notice='',truncated=False)
    key=f'{3033:040x}'
    graph=load(src,'agent_tree')
    test_search(graph,key)
    def tree():return agents(key,graph,language)
    replies={}
    def loader(*args):
        assert threading.current_thread() is not threading.main_thread()
        calls.append(args)
        if args[0] in ('guide','context'):
            result=replies[args[0]]
            if isinstance(result,Exception):raise result
            return result
        if args[0]=='patch':
            return dict(text='--- a/file\n+++ b/file\n@@ -1 +1 @@\n-old\n+new\n',notice='',truncated=False)
        if args[0]=='compare':
            return dict(files=['D\told.py'],files_truncated=False,notice='Compare files')
        if args==('agents',):
            if gate:=replies.get('gate'):
                gate[0].set()
                assert gate[1].wait(5)
            return dict(rows=replies['agents'],refs=[],current=replies['stats'],available=True,truncated=False,
                        revision=replies['revision'],expires=replies.get('expires',0))
        if args==('pulse',):return dict(revision=replies['revision'])
        rows=[fixture(i) for i in range(1500,0,-1)] if args[0]=='archive' else []
        if args==('git','--ref=-topic'):
            rows=[dict(fixture(1),files=['M\t--name.py'])]
            rows[0]['steps'][0]['context']='Not a recording'
        elif rows:
            rows[0].update(lines=[[0,0,0],[0,1,1]],refs=['main'])
            rows[0]['quality']=['T01','T02']
            rows[0]['steps'][0]['discussion']='round'
            rows[1].update(lane=1,lines=[[0,0,0],[1,0,1]],refs=['fix-branch'])
            rows[1]['steps'][0].update(context='',info='Prompt from #17')
            steps=rows[1500-17]['steps']
            person=dict(id='agent-2',title='DeepSeek · model B',role='child',role_text='Native subagent',
                        work='Edited #21',evidence='Different reported models')
            rows[1500-17]['participants']=[person,dict(person,id='',role='candidate',role_text='Candidate',
                                                      work='Checked #3033',evidence='Unconfirmed')]
            # The assembler now owns source deduplication for both desktops.
            rows[1500-17].update(detail='Earlier tree restored',rollup='2 checks')
            rows[1500-18]['participants']=[dict(person,id='expired-id')]
            steps[0].update(context='查看提示词',source=person['title'])
            steps.append(dict(steps[0],n=3033,id=replies['step'],source='Kimi',context='提示词与改动说明'))
        panels={key:dict(title=key,sections=[dict(title='Evidence',text='Details for '+key)])
                for key in ('T01','T02')}
        return dict(rows=rows,refs=['main','fix-branch','-topic'],current='main',available=True,truncated=False,
                    quality=panels if args[0]=='archive' else {})
    def wait(view,until=lambda:True):
        deadline=time.monotonic()+8
        while True:
            root.update()
            if errors:raise errors[0]
            if not view.busy and until():return
            if time.monotonic()>deadline:raise TimeoutError(calls[-1])
            time.sleep(.01)
    def check_toolbar(view):
        buttons=[*view.modes.values(),view.protect_button,view.traces_button,
                 view.guide_button,view.refresh,view.report]
        for b in buttons:
            x=b.winfo_rootx()-view.winfo_rootx()
            assert b.winfo_ismapped() and b.winfo_width()>=b.winfo_reqwidth(),(
                view.lang,b.cget('text'),b.winfo_width(),b.winfo_reqwidth(),view.geometry())
            assert 0<=x and x+b.winfo_width()<=view.winfo_width()
        assert view.project.winfo_width()>40 and view.graph.winfo_height()>100
    try:
        for language in ('zh','en','zh-Hant'):
            calls.clear()
            if language=='zh-Hant':
                style=ttk.Style(root)
                style.configure('TFrame',background='#171d2c')
                style.configure('Paper.TFrame',background='#20293b')
                style.configure('TLabel',foreground='#eef3fc')
                style.configure('Meta.TLabel',foreground='#a9b5cc')
            replies.update(guide=ok,context=local,agents=tree(),step=key,revision='',stats='1 active · 1 finished')
            protect,traces,discuss=Mock(),Mock(),Mock()
            view=desktop.open_window(root,'Example project',language,loader,lambda:calls.append(('report',)),graph,protect,traces,discuss)
            clipboard=Mock()
            view.clipboard_clear=clipboard.clear
            view.clipboard_append=clipboard.append
            view.attributes('-alpha',0)
            view.geometry('770x530')
            wait(view)
            assert calls==[('archive',)],calls
            check_toolbar(view)
            assert len(view.discussion_buttons)==1 and not discuss.called
            view.discussion_buttons[0].invoke()
            assert discuss.call_args.args[0]==f'{1500:040x}'
            jump=discuss.call_args.args[1]
            view.query.set('nothing matches this filter')
            jump(f'{1499:040x}')
            wait(view)
            assert view.selected==1 and not view.query.get()
            view.select(0)
            assert calls==[('archive',),('archive',)]
            # Make the action row overflow even on systems with narrow default fonts.
            actions=[view.protect_button,view.traces_button,view.guide_button,view.refresh,view.report]
            for b in actions:b.configure(padding=(32,7))
            for width in (1190,770):
                view.geometry(f'{width}x530')
                root.update()
                check_toolbar(view)
            for b in actions:b.configure(padding='')
            root.update()
            check_toolbar(view)
            protection=view.protect_button
            assert protection.winfo_ismapped() and protection.cget('text')==view.tr('重点文件保护…')
            assert protection.winfo_width()>=protection.winfo_reqwidth()
            protection.invoke()
            protect.assert_called_once_with()
            upload=view.traces_button
            assert upload.winfo_ismapped() and upload.cget('text')==view.tr('上传轨迹…')
            assert upload.winfo_width()>=upload.winfo_reqwidth()
            traces.assert_not_called()
            upload.invoke()
            traces.assert_called_once_with()
            assert len(view.rows)==1500 and view.selected==0
            assert not view.context_buttons and not clipboard.mock_calls
            quality,=view.quality_buttons
            assert view.tr('会话诊断') in quality.cget('text')
            quality.invoke()
            root.update()
            assert view.context.get('1.0','end').strip().endswith('Details for T01')
            assert view.quality_choice.winfo_ismapped() and not view.changes.winfo_ismapped()
            view.quality_choice.current(1)
            view.quality_choice.event_generate('<<ComboboxSelected>>')
            root.update()
            assert view.context.get('1.0','end').strip().endswith('Details for T02')
            assert 'Details for T01' not in view.context.get('1.0','end')
            assert view.context['state']=='disabled' and view.context.tag_ranges('section')
            view.back.invoke()
            root.update()
            assert not view.context.get('1.0','end-1c') and not view.quality_choice.winfo_ismapped()
            assert calls==[('archive',),('archive',)] and len(traces.mock_calls)==1 and not clipboard.mock_calls
            assert view.guide_button.winfo_width()>=view.guide_button.winfo_reqwidth()
            assert view.agents_button.winfo_width()>=view.agents_button.winfo_reqwidth()
            assert view.project.winfo_width()>40
            assert 2<=len(view.graph.find_withtag('node'))<35
            assert len(view.graph.find_withtag('edge'))>2
            view.graph.event_generate('<Button-1>',x=18,y=int(view.height*1.5))
            root.update()
            assert view.selected==1
            assert not view.quality_buttons
            assert not view.context_buttons and not view.participant_buttons
            assert 'pytest exit=1' in view.info.get('1.0','end')
            for keypress in ('#17','#3033'):
                view.query.set(keypress)
                root.update()
                assert view.matches==[1500-17] and view.selected==1500-17
            view.query.set('file17.py')
            root.update()
            assert view.rows[view.selected]['label']=='V17'
            assert view.graph.yview()[0]>.9
            assert calls==[('archive',),('archive',)]
            assert len(view.context_buttons)==2
            height=view.info.winfo_height()
            view.context_buttons[1].invoke()
            wait(view)
            assert calls[-1]==('context','--id',key)
            assert view.context.get('1.0','end-1c')==private
            assert view.context.winfo_height()>height and not view.changes.winfo_ismapped()
            assert view.context['state']=='disabled' and view.context['wrap']=='word'
            assert not any(view.context.tag_ranges(tag) for tag in ('plus','minus','hunk'))
            assert not any('782329' in item for item in view.index)
            assert not clipboard.mock_calls and '782329' not in view.status.get()
            view.guide_button.invoke()
            wait(view)
            assert calls[-1]==('guide',) and clipboard.mock_calls==[call.clear(),call.append(guide)]
            assert view.status.get()==view.tr('已复制协作提示词')
            clipboard.reset_mock()
            for failure in (dict(ok,text='  '),dict(ok,notice='warning'),dict(ok,truncated=True),ValueError('secret')):
                replies['guide']=failure
                view.guide_button.invoke()
                wait(view)
                assert not clipboard.mock_calls and view.status.get()==view.tr('复制失败，请重试。')
            replies['guide']=ok
            clipboard.clear.side_effect=tk.TclError('clipboard locked')
            view.guide_button.invoke()
            wait(view)
            assert view.status.get()==view.tr('复制失败，请重试。') and not clipboard.append.called
            clipboard.clear.side_effect=None
            clipboard.reset_mock()
            view.back.invoke()
            assert not view.context.get('1.0','end-1c')
            replies['context']=dict(local,text='',notice='Not retained.')
            view.context_buttons[1].invoke()
            wait(view)
            assert view.context.get('1.0','end').strip()=='Not retained.'
            view.back.invoke()
            replies['context']=dict(local,notice='Only on this device',truncated=True)
            view.context_buttons[0].invoke()
            wait(view)
            assert calls[-1]==('context','--id',f'{17:040x}')
            body=view.context.get('1.0','end-1c')
            assert private in body and 'Only on this device' in body and view.tr('仅显示部分内容') in body
            view.refresh.invoke()
            assert not view.context.get('1.0','end-1c')
            wait(view)
            assert len(view.context_buttons)==2 and not view.context.get('1.0','end-1c')
            replies['context']=ValueError('private diagnostics')
            view.context_buttons[1].invoke()
            wait(view)
            assert view.tr('加载失败，请刷新重试。') in view.context.get('1.0','end')
            assert 'private diagnostics' not in view.context.get('1.0','end')
            view.back.invoke()
            view.context_buttons[1].invoke()
            view.reload()
            wait(view)
            assert not view.context.get('1.0','end-1c') and view.status.get()==view.note
            replies['context']=local
            # Discard a late response even if the user returned to the exact same row.
            view.context_buttons[1].invoke()
            view.select(1482)
            view.select(1483)
            wait(view)
            assert not view.context.get('1.0','end-1c')
            view.context_buttons[0].invoke()
            view.back.invoke()
            wait(view)
            assert not view.context.get('1.0','end-1c')
            view.context_buttons[0].invoke()
            wait(view)
            view.query.set('unmatched-9999')
            root.update()
            assert not view.context.get('1.0','end-1c') and not view.context_buttons
            assert view.selected is None and view.patch_button.instate(['disabled'])
            view.query.set('file17.py')
            view.patch_button.invoke()
            wait(view)
            assert calls[-1]==('patch','--source','archive','--id',f'{17:040x}','--file','file17.py'),calls
            assert view.diff.tag_ranges('plus') and view.diff.tag_ranges('minus')
            view.back.invoke()
            assert not view.diff.get('1.0','end-1c')
            view.pin.invoke()
            view.select(1482)
            assert view.compare_button.instate(['!disabled'])
            view.compare_button.invoke()
            wait(view)
            assert calls[-1]==('compare','--source','archive','--id',f'{18:040x}','--base',f'{17:040x}')
            assert view.files.get(0).endswith('old.py')
            view.patch_button.invoke()
            wait(view)
            assert calls[-1][-4:]==('--file','old.py','--base',f'{17:040x}')
            view.back.invoke()
            view.pin.invoke()
            assert view.files.get(0).endswith('file18.py')
            view.select(1483)
            view.refresh.invoke()
            wait(view)
            assert view.selected==1483 and view.query.get()=='file17.py'
            view.query.set('')
            view.git_button.invoke()
            wait(view)
            assert calls[-1]==('git',) and not view.rows and view.selected is None
            assert view.patch_button.instate(['disabled'])
            view.branch.current(2)
            view.branch.event_generate('<<ComboboxSelected>>')
            wait(view)
            assert calls[-1]==('git','--ref','fix-branch')
            view.branch.current(3)
            view.branch.event_generate('<<ComboboxSelected>>')
            wait(view)
            assert calls[-1]==('git','--ref=-topic')
            assert not view.context_buttons and not view.participant_buttons
            assert view.graph.find_withtag('node') and not view.graph.find_withtag('agent')
            view.patch_button.invoke()
            wait(view)
            assert calls[-1][-2:]==('--file=--name.py','--ref=-topic')
            # The collaboration tree is requested on its own, never as a Git ref or an eager scan.
            start=len(calls)
            view.agents_button.invoke()
            wait(view)
            assert view.mode=='agents' and not view.branch.winfo_ismapped()
            assert replies['stats'] in view.count.get() and view.search_hint.winfo_ismapped() and view.timer is None
            assert not view.graph.find_withtag('edge') and not view.graph.find_withtag('node')
            assert len(view.graph.find_withtag('agent'))==4 and len(view.graph.find_withtag('disclosure'))==2
            assert len(view.graph.find_withtag('identity'))==4 and len(view.graph.find_withtag('interval'))==3
            assert [view.graph.itemcget(i,'text') for i in view.graph.find_withtag('activity-label')]==[row['status_text'] for row in view.rows]
            canvas=view.graph
            tiles=canvas.find_withtag('identity')
            assert len({canvas.itemcget(tile,'fill') for tile in tiles})>=3
            assert [canvas.bbox(tile)[0] for tile in tiles]==[canvas.bbox(tiles[0])[0]+depth*view.pitch for depth in (0,1,2,0)]
            for title,badge in zip(canvas.find_withtag('agent-title'),canvas.find_withtag('activity'),strict=True):
                assert canvas.bbox(title)[2]<canvas.bbox(badge)[0] and canvas.bbox(badge)[2]<=canvas.winfo_width()
            if language=='zh-Hant':assert view.paper=='#20293b' and view.colors[0]=='#85b5ff'
            assert view.selected==0 and 'Root' in view.info.get('1.0','end') and not view.version_buttons
            assert not view.changes.winfo_ismapped()
            assert protection.winfo_ismapped() and protection.winfo_width()>=protection.winfo_reqwidth()
            for button in (view.pin,view.compare_button,view.patch_button):
                assert button.instate(['disabled'])
                button.invoke()
            # A folded outline affects presentation only. Search temporarily opens the match path.
            view.graph.event_generate('<Button-1>',x=21,y=int(view.height/2))
            root.update()
            assert view.visible==[0,3] and view.collapsed=={'agent-1'}
            view.move(1)
            assert view.selected==3
            view.query.set('dispatched')
            assert view.selected==2 and view.visible==[0,1,2,3] and view.revealed=={'agent-1','agent-2'}
            view.toggle(0)
            assert view.selected==2 and view.visible==[0,1,2,3]
            view.query.set('')
            assert view.visible==[0,3] and view.selected==0 and not view.revealed
            def direction(symbol):view.tree_key(SimpleNamespace(keysym=symbol))
            direction('Right')
            direction('Right')
            direction('Right')
            assert view.selected==2
            view.toggle(1)
            assert view.selected==1 and view.visible==[0,1,3]
            direction('Left')
            assert view.selected==0
            direction('space')
            assert view.visible==[0,3] and view.collapsed=={'agent-1','agent-2'}
            view.query.set('cross-model')
            assert view.selected==1 and view.visible==[0,1,3]
            view.query.set('V17')
            assert view.matches==[1]
            view.query.set('#22–24')
            assert view.matches==[] and view.visible==[0,3] and len(view.rows)==4
            view.query.set('#20–26 DeepSeek 编辑')
            assert view.matches==[1] and view.match_steps[1]==f'{21:040x}'
            view.query.set('#3033')
            root.update()
            assert view.matches==[1] and view.selected==1 and view.info.yview()[0]>.5
            assert view.version_buttons[-1].winfo_ismapped()
            assert len(view.version_buttons)==25 and len(view.context_buttons)==1
            assert calls[start:]==[('agents',)]
            view.context_buttons[0].invoke()
            wait(view)
            assert calls[-1]==('context','--id',key) and view.context.get('1.0','end-1c')==private
            view.back.invoke()
            root.update()
            assert not view.changes.winfo_ismapped() and not view.context.get('1.0','end-1c')
            # The step is part of V17, whose representative commit is different.
            view.version_buttons[-1].invoke()
            wait(view)
            assert view.mode=='archive' and calls[-1]==('archive',)
            assert view.selected==1483 and view.changes.winfo_ismapped() and not view.version_buttons
            assert view.context_buttons[-1].winfo_ismapped()
            body=view.info.get('1.0','end')
            assert all(word in body for word in (view.tr('参与者与分工'),'Edited #21','Checked #3033','Different reported models','Unconfirmed'))
            assert 'Earlier tree restored' in body and '2 checks' in body and '\nDeepSeek · model B\n' not in body
            assert len(view.participant_buttons)==1 and view.files.get(0).endswith('file17.py')
            view.participant_buttons[0].invoke()
            wait(view)
            assert view.mode=='agents' and view.selected==1 and view.rows[1]['id']=='agent-2'
            assert view.visible==[0,1,3] and view.collapsed=={'agent-2'} and not view.participant_buttons
            view.refresh.invoke()
            wait(view)
            assert view.visible==[0,1,3] and view.selected==1
            view.query.set('#3033')
            # The same step number, version label and SHA prefix can refer to a new record.
            replies['step']=key[:-1]+'f'
            view.version_buttons[-1].invoke()
            wait(view)
            assert view.mode=='archive' and view.selected is None and not view.context_buttons
            assert view.status.get()==view.tr('未找到对应版本，请刷新协作树。')
            assert view.patch_button.instate(['disabled'])
            view.select(1482)
            view.participant_buttons[0].invoke()
            wait(view)
            assert view.mode=='agents' and view.selected is None and not view.version_buttons
            assert view.status.get()==view.tr('未找到对应的协作记录。')
            replies['agents']=[]
            view.agents_button.invoke()
            wait(view)
            assert not view.rows and view.selected is None and not view.changes.winfo_ismapped()
            assert view.empty==view.tr('暂无协作记录。')
            if language=='en':
                # Drive the real callbacks without stealing focus or waiting four seconds per assertion.
                view.focus_displayof=Mock(return_value=view.graph)
                view.after=Mock(wraps=view.after)
                def tick():
                    assert view.timer and view.after.call_args.args==(4000,view.pulse)
                    view.after_cancel(view.timer)
                    view.pulse()
                    if view.watching():wait(view,lambda:view.after.call_args.args==(4000,view.pulse))
                replies.update(agents=tree(),revision='1'*16,step=key)
                view.refresh.invoke()
                wait(view)
                assert view.selected==0
                before=len(calls)
                tick()
                assert calls[before:]==[('pulse',)]
                view.focus_displayof.return_value=None
                tick()
                assert view.timer is None and calls[before:]==[('pulse',)]
                view.focus_displayof.return_value=view.graph
                view.watch()
                view.toggle(1)
                replies.update(agents=[dict(tree()[0],id='new'),*tree()],revision='2'*16,stats='2 active')
                tick()
                assert calls[before:]==[('pulse',),('pulse',),('agents',)]
                assert view.selected==1 and view.rows[1]['id']=='agent-1' and '2 active' in view.count.get()
                assert view.visible==[0,1,2,4] and view.collapsed=={'agent-2'}
                replies['expires']=time.time()-1
                view.refresh.invoke()
                wait(view)
                replies.update(stats='2 unknown',expires=0)
                tick()
                assert calls[-2:]==[('pulse',),('agents',)] and '2 unknown' in view.count.get()
                view.query.set('#3033')
                root.update()
                assert view.selected==2 and view.info.yview()[0]>.5
                replies.update(agents=tree(),revision='3'*16)
                replies['agents'][1]['detail']='Updated evidence'
                tick()
                assert view.selected==1 and view.query.get()=='#3033' and view.info.yview()[0]>.5
                assert view.info.tag_ranges('target') and 'Updated evidence' in view.info.get('1.0','end')
                view.context_buttons[0].invoke()
                assert view.busy and not view.watching()
                wait(view)
                assert not view.watching() and view.timer is None
                view.back.invoke()
                replies.update(agents=[dict(tree()[1],id='replaced',parent=None,lane=0)],revision='4'*16)
                tick()
                assert view.selected is None and not view.context_buttons and not view.version_buttons
                assert view.status.get()==view.tr('所选节点已不在协作树中。')
                view.query.set('#3033')
                # An in-flight tree reload cannot block a foreground jump or replace its result.
                ready,release=threading.Event(),threading.Event()
                replies.update(gate=(ready,release),revision='5'*16)
                view.after_cancel(view.timer)
                view.pulse()
                wait(view,ready.is_set)
                assert not view.busy and view.version_buttons[-1].instate(['!disabled'])
                view.open_version()
                release.set()
                wait(view)
                replies.pop('gate')
                assert view.mode=='archive' and view.selected==1483 and view.timer is None
            view.report.invoke()
            assert calls[-1]==('report',)
            view.guide_button.invoke()
            view.destroy()
            root.update()
            assert not clipboard.mock_calls
        def exercise_labels(language):
            saved=['']
            requests=[]
            def load_labels(*args):
                if args[0]=='model-note':
                    _,request=args
                    assert request['id']==fixture(1)['steps'][0]['id'] and request['previous']==saved[0]
                    if request['value']=='星河-3':assert request['custom']
                    if request['value']=='invalid':return dict(status='invalid')
                    requests.append(request)
                    saved[0]=request['value']
                    return dict(status='saved')
                row=fixture(1)
                row['steps'][0].update(model_note=dict(value=saved[0],choices=['gpt-5.4'],reported=False,
                    can_turn=True,can_session=True,count=3,session=bool(requests and requests[-1]['session'])))
                return dict(rows=[row],refs=[],available=True,current='',truncated=False)
            view=desktop.open_window(root,'Labels',language,load_labels,lambda:None,graph)
            view.attributes('-alpha',0)
            wait(view)
            def open_dialog():
                assert len(view.model_buttons)==1
                view.model_buttons[0].invoke()
                dialog=next(item for item in view.winfo_children() if isinstance(item,tk.Toplevel))
                dialog.attributes('-alpha',0)
                body=dialog.winfo_children()[0]
                field=next(item for item in body.winfo_children() if isinstance(item,ttk.Combobox))
                commands={button.cget('text'):button for button in body.winfo_children()[-1].winfo_children()}
                return field,lambda name:commands[view.tr(name)].invoke()
            field,press=open_dialog()
            press('取消')
            assert not saved[0]
            field,press=open_dialog()
            field.set('invalid')
            press('保存到本机')
            wait(view)
            assert not saved[0] and field.winfo_exists()
            field.current(0)
            custom,turn,session=[item for item in field.master.winfo_children() if isinstance(item,ttk.Checkbutton)]
            assert not session.instate(['selected'])
            turn.invoke()
            session.invoke()
            assert not turn.instate(['selected']) and session.instate(['selected'])
            press('保存到本机')
            wait(view)
            assert saved[0]=='gpt-5.4' and requests[-1]['session'] and not requests[-1]['turn']
            field,press=open_dialog()
            assert field.get()==saved[0]
            press('撤回补填')
            wait(view)
            assert not saved[0] and requests[-1]['was_session'] and not requests[-1]['session']
            field,press=open_dialog()
            [item for item in field.master.winfo_children() if isinstance(item,ttk.Checkbutton)][-1].invoke()
            press('保留未知')
            wait(view)
            assert saved[0]=='unknown' and not requests[-1]['session']
            field,press=open_dialog()
            assert not field.get()
            next(item for item in field.master.winfo_children() if isinstance(item,ttk.Checkbutton)).invoke()
            field.set('星河-3')
            press('保存到本机')
            wait(view)
            assert saved[0]=='星河-3'
            view.destroy()
        for locale in ('zh','en','zh-Hant'):
            exercise_labels(locale)
            exercise_discussion(src,root,wait,locale)
        def unavailable(*args):
            raise RuntimeError('internal diagnostics')
        failed=desktop.open_window(root,'Empty','en',unavailable,lambda:None,graph)
        failed.attributes('-alpha',0)
        wait(failed)
        assert failed.refresh.instate(['!disabled']) and 'internal diagnostics' not in failed.status.get()
        failed.refresh.invoke()
        failed.destroy()
        root.update()
        assert not errors,errors
    finally:root.destroy()

if __name__=='__main__':
    test(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parents[1])
    print('Tk timeline, branches, collaboration tree, search and on-demand patches passed')
