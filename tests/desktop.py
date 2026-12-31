"""Exercise the extracted installer's actual Tk controls in a synthetic home."""
import contextlib,json,os,subprocess,sys,tempfile,time,shutil,importlib.util
from pathlib import Path

def load(name,src):
    spec=importlib.util.spec_from_file_location(name,src/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def check_backup_reminders(app,root):
    """Advance the toolbar timer without waiting a day or invoking the recorder."""
    import secrets
    from types import SimpleNamespace
    from unittest.mock import Mock,patch
    store=root/'reminder fixture'
    project=store/'projects/second'
    project.mkdir(parents=True)
    target=SimpleNamespace(HOME=project,host=app.local_module('host'),extension=app.local_module)
    vault=target.extension('vault_store')
    control=Mock()
    with patch.object(app,'STORE',store),patch.object(app,'call',side_effect=AssertionError),\
         patch.object(app,'desktop_runtime',side_effect=AssertionError):
        refresh=app.watch_backups(control,'second',lambda key:key)
        assert control.after.call_args.args[0]==60000
        with patch.object(time,'time',return_value=100000):
            vault.create(target,secrets.token_hex(20),approved=True,automatic=True)
            vault.seal(target,vault.settings(target)['epoch'],'kimi','synthetic','1',
                       [('user','Review this test'),('assistant','Done')])
            refresh()
            assert control.configure.call_args.kwargs['text']=='对话备份…'
        with patch.object(time,'time',return_value=200000):
            control.after.call_args.args[1]()
            assert control.configure.call_args.kwargs['text']=='复核对话备份…'
            vault.snooze(target)
            refresh()
            assert control.configure.call_args.kwargs['text']=='对话备份…'
        assert control.after.call_count==2
        control.bind.call_args.args[1](SimpleNamespace(widget=control))
        control.after_cancel.assert_called_once_with(control.after.return_value)
        assert not (store/'discussion-backups').exists()

def check_updates(app,window,walk):
    """Drive the real controls. A check can be closed while only metadata is in flight."""
    from tkinter import ttk,messagebox
    import threading
    from unittest.mock import patch
    ui=app.updater
    current=app.config()['version']
    build=app.PACKAGE['build']
    base=app.STORE
    settings=(base/'settings.json').read_bytes()
    old=(base/'last.json').read_bytes()
    def buttons(root):
        return {w.cget('text'):w for w in walk(root) if isinstance(w,ttk.Button)}
    def press(root,text):
        buttons(root)[text].invoke()
    def wait(condition):
        until=time.monotonic()+8
        while not condition() and time.monotonic()<until:
            window.update()
            time.sleep(.015)
        assert condition()
    def open_check():
        press(window,'检查更新')
        window.update()
        return window.grab_current()
    def labels(view):
        return ' '.join(w.cget('text') for w in walk(view) if isinstance(w,ttk.Label))
    waiting=threading.Event()
    release=threading.Event()
    def delay(*args):
        waiting.set()
        release.wait(5)
        return b'[]'
    with patch.object(ui,'fetch',side_effect=delay) as network,patch.object(ui,'install_checked') as installer:
        view=open_check()
        wait(waiting.is_set)
        assert '安装更新' not in buttons(view)
        press(view,'关闭')
        assert not view.winfo_exists()
        release.set()
        installer.assert_not_called()
        network.assert_called_once()
    with patch.object(ui,'fetch',side_effect=[OSError('private-fixture'),b'[]']):
        for phrase in ('无法检查更新','没有发现更高的兼容版本'):
            view=open_check()
            wait(lambda:phrase in labels(view))
            assert 'private-fixture' not in labels(view) and '安装更新' not in buttons(view)
            press(view,'关闭')
    release=ui.Offer(current,'1.0.0',build,None,'https://github.com/'+ui.REPO+'/releases/download/v1.0.0/'+ui.ASSET,'sha256:'+'f'*64)
    numbered=release._replace(target=current,build=build+1)
    with patch.object(ui,'check',return_value=numbered),patch.object(app.webbrowser,'open') as web,patch.object(ui,'install_checked') as installer:
        view=open_check()
        wait(lambda:'稍后' in buttons(view))
        assert '安装更新' not in buttons(view) and 'build '+str(build+1) in labels(view)
        web.assert_not_called()
        press(view,'查看更新说明')
        web.assert_called_once_with(numbered.page)
        press(view,'稍后')
        installer.assert_not_called()
    with patch.object(ui,'check',return_value=release),patch.object(ui,'install_checked') as installer,\
             patch.object(messagebox,'askyesno',side_effect=[False,True]) as confirm,patch.object(messagebox,'showinfo'):
        view=open_check()
        wait(lambda:'安装更新' in buttons(view))
        assert 'v1.0.0' in labels(view) and current in labels(view)
        press(view,'安装更新')
        assert confirm.call_args.kwargs['default']=='no'
        installer.assert_not_called()
        accept=buttons(view)['安装更新']
        accept.invoke()
        assert accept.instate(['disabled'])
        accept.invoke()
        wait(lambda:not view.winfo_exists())
        installer.assert_called_once_with(base,release)
        assert confirm.call_count==2
    assert settings==(base/'settings.json').read_bytes() and old==(base/'last.json').read_bytes()
    print('Manual updates, dismissible checks, offline retry, release notes, cancel and single confirmation OK')

def check_storage(app,window,rows,walk,language='en'):
    """Use the real manager and a delayed, project-scoped storage response."""
    import threading
    from tkinter import ttk
    from unittest.mock import patch
    def tr(key):return app.languages.translate(language,key)
    def button(parent,key):
        return next(w for w in walk(parent) if isinstance(w,ttk.Button) and w.cget('text')==tr(key))
    def labels(parent):
        return [w.cget('text') for w in walk(parent) if isinstance(w,ttk.Label)]
    def update():
        button(window,'刷新').invoke()
        window.update()
    def wait_ready():
        until=time.monotonic()+5
        while again.instate(['disabled']) and time.monotonic()<until:
            window.update()
            time.sleep(.01)
        window.update()
        assert not again.instate(['disabled'])
    project=next(p for p in rows if p['name']=='second')
    release=threading.Event()
    calls=[]
    def simulate(exe,cli,*args,timeout=None):
        assert cli==app.STORE/'recorder.py'
        if args==('projects','list','--json'):
            assert timeout is None
            return json.dumps(rows)
        calls.append(args)
        assert args==('--project','second','storage','--json') and timeout==55
        if len(calls)==1:assert release.wait(4)
        if len(calls)==3:raise subprocess.TimeoutExpired('private-marker',timeout)
        blocked=len(calls)==1
        project.update(storageBlocked=blocked,state='attention' if blocked else 'running')
        return json.dumps(dict(usedBytes=(72 if blocked else 48)*1048576,limitMiB=64,storageBlocked=blocked))
    with patch.object(app,'call',simulate):
        for state in ('paused','archived','running'):
            project.update(state=state,storageBlocked=True)
            if state=='running':project.pop('storageBlocked') # Earlier recorder.
            update()
            assert all(w.cget('text')!=tr('检查存储…') for w in walk(window) if isinstance(w,ttk.Button))
        project.update(storageBlocked=False)
        update()
        assert not calls
        start=button(window,'检查存储…')
        assert start.winfo_ismapped() and start.winfo_width()>=start.winfo_reqwidth()-2
        start.invoke()
        panel=window.grab_current()
        again=button(panel,'正在核对…')
        folder=Path('%USERPROFILE%' if app.WIN else '~')/app.STORE.relative_to(app.HOME)/'projects/second'
        assert tr('留档目录')+'  ·  '+str(folder) in labels(panel)
        assert again.instate(['disabled'])
        again.invoke()
        window.after_idle(release.set)
        wait_ready()
        assert len(calls)==1 and '●  '+tr(app.dashboard.STORAGE_PAUSED) in labels(window)
        assert any('72.00 MiB' in t and '64 MiB' in t and tr('重新核对') in t for t in labels(panel))
        again.invoke()
        wait_ready()
        assert len(calls)==2 and '●  '+tr('后台运行中') in labels(window)
        assert any('48.00 MiB' in t and tr('本地存储未达上限。') in t for t in labels(panel))
        again.invoke()
        wait_ready()
        assert len(calls)==3 and tr('无法检查存储。请稍后重试。') in labels(panel)
        assert not any('private-marker' in t for t in labels(panel))
        button(panel,'关闭').invoke()
    update()

def check_optional_clients(app,window):
    """Exercise opt-in and legacy views without opening a real client or writing settings."""
    import tkinter as tk
    from tkinter import ttk
    def widgets(parent,kind):
        for child in parent.winfo_children():
            if isinstance(child,kind):yield child
            yield from widgets(child,kind)
    def button(panel,title):
        return next(w for w in widgets(panel,ttk.Button) if w.cget('text')==title)
    calls=[]
    cli=app.STORE/'recorder.py'
    row=dict(name='second',sync=False,root='example',state='running',sources=True,
             optionalClients=['kimi','deepseek'],clientEvents={'kimi-cli':1700000000,'deepseek':1700000001})
    # Register a temporary two-surface adapter. Both UI paths must discover it.
    from unittest.mock import patch
    example=app.catalog.Adapter('cli','reader',title='Example',surfaces=(('example-lab','Lab'),('other-entry','CLI')))
    with patch.dict(app.catalog.CLIENTS,example=example):
        sample=tk.Frame(window)
        flags=app.dashboard.client_choices(sample,lambda key:key,app.catalog)
        assert {'example','opencode'}<=set(flags) and 'deepseek' not in flags and not any(flag.get() for flag in flags.values())
        sample.destroy()
        view=app.dashboard.clients_panel(window,row,lambda *args:calls.append(args),cli,lambda key:key,lambda:None,app.catalog)
        assert any(w.cget('text')=='Example' for w in widgets(view,ttk.Checkbutton))
        assert any('Lab  未启用' in w.cget('text') and 'CLI  未启用' in w.cget('text') for w in widgets(view,ttk.Label))
        view.destroy()
        assert not calls
    for language in ('zh','en','zh-Hant'):
        calls.clear()
        def tr(key):return app.languages.translate(language,key)
        grid=tk.Frame(window)
        choices=app.dashboard.client_choices(grid,tr,app.catalog)
        assert not choices['opencode'].get()
        assert sum(w.cget('text')=='OpenCode' for w in widgets(grid,ttk.Checkbutton))==1
        assert all(int(w.grid_info()['column'])<3 for w in widgets(grid,ttk.Checkbutton))
        grid.destroy()
        def inspect(command,*args):
            assert command==cli and args[:2]==('--project','second')
            if args[2:]==('privacy','--locate','--json'):
                return json.dumps(dict(state='blocked',pending=3,checked=2,truncated=False,findings=[
                    dict(kind='email',file='src/tasks.py',line=7),dict(kind='home',file='',line=9),
                    dict(kind='url_userinfo',file='src/tasks.py',line=10)]))
            if args[2:]==('tasks','--json'):
                return json.dumps(dict(tasks=[dict(id='round-0123456789',steps=[1,3],clients=['codex'])]))
            assert args[2:]==('report','--task','round-0123456789','--preview')
            return json.dumps(dict(steps=[1,3],hidden=[2],omitted=[3],standalone_possible=False))
        panel=app.dashboard.privacy_panel(window,row,inspect,cli,tr)
        text=next(widgets(panel,tk.Text)).get('1.0','end-1c')
        assert 'src/tasks.py   #7\n' in text and tr('名称已隐藏')+'   #9' in text,text
        assert tr('网址中疑似含登录信息')+'    src/tasks.py   #10' in text,text
        panel.destroy()
        panel=app.dashboard.preview_panel(window,row,inspect,cli,tr)
        detail=next(w.cget('text') for w in widgets(panel,ttk.Label) if '#1' in w.cget('text'))
        assert tr('隐藏步骤')+'  #2' in detail and tr('省略补丁')+'  #3' in detail and len(detail.splitlines())==7,detail
        panel.destroy()
        panel=app.dashboard.clients_panel(window,row,lambda *args:calls.append(args),cli,tr,lambda:None,app.catalog)
        window.update_idletasks()
        assert panel.winfo_reqwidth()<window.winfo_screenwidth() and panel.winfo_reqheight()<window.winfo_screenheight()
        checks=list(widgets(panel,ttk.Checkbutton))
        assert [w.instate(['selected']) for w in checks]==[True,False,True]
        assert not calls
        assert not list(widgets(panel,tk.Text))
        assert [w.cget('text') for w in widgets(panel,ttk.Button)]==[tr('保存更改'),tr('取消')]
        assert checks[-1].cget('text')=='DeepSeek Harness · '+tr('仅可停用')
        stamps=' '.join(w.cget('text') for w in widgets(panel,ttk.Label))
        assert tr('桌面') in stamps and tr('尚无事件') in stamps and tr('未启用') in stamps
        assert button(panel,tr('保存更改')).instate(['disabled'])
        for check in checks:check.invoke()
        button(panel,tr('保存更改')).invoke()
        assert calls==[(cli,'--project','second','clients','--disable','kimi','--enable','zcode','--disable','deepseek')]
        def simulate(*args):
            assert args==(cli,'--project','second','clients','--check')
            start=1700000000
            turn=invoked[0]
            invoked[0]+=1
            def receipt(stamp):
                return dict(setup='index',received=start-5+turn*10,occurred=stamp,issue=False,mode='',action='test')
            return json.dumps(dict(state='running',at=start+turn*10,
                                   clients={'kimi-cli':receipt(start-5),'other-entry':dict(receipt(start+1),title='Example',surface='Lab'),
                                      'deepseek':dict(receipt(start-5+turn*10),setup='bridge',surface='CLI',title='DeepSeek Harness')}))
        invoked=[0]
        view=app.dashboard.verify_clients(window,row,simulate,cli,tr)
        def count_events():
            window.update_idletasks()
            return [w.cget('text') for w in widgets(view,ttk.Label) if w.cget('text').startswith('●')]
        assert not count_events() and invoked==[1]
        assert 'Example · Lab' in [w.cget('text') for w in widgets(view,ttk.Label)]
        assert 'DeepSeek Harness · CLI' in [w.cget('text') for w in widgets(view,ttk.Label)]
        assert tr('曾收到桥接事件') in [w.cget('text') for w in widgets(view,ttk.Label)]
        button(view,tr('重新核对')).invoke()
        assert count_events()==['●  '+tr('测试事件')]*2 and invoked==[2]
        assert tr('本次已收到') in [w.cget('text') for w in widgets(view,ttk.Label)]
        view.destroy()
        old={k:v for k,v in row.items() if k!='optionalClients'}
        legacy=app.dashboard.clients_panel(window,old,None,cli,tr,lambda:None,app.catalog)
        assert not list(widgets(legacy,ttk.Checkbutton))
        legacy.destroy()
        legacy=tk.Frame(window)
        assert not set(app.dashboard.client_choices(legacy,tr,app.catalog,False))&{'kimi','zcode','deepseek'}
        legacy.destroy()

def test(src,root):
    import tkinter as tk
    from tkinter import ttk,messagebox,filedialog
    required=load('check_packages',Path(__file__).resolve().parent).project_files()|{'python','scanner','vault-libs-1'}
    if sys.platform!='darwin':required.add('TrailHistory.cmd' if os.name=='nt' else 'TrailHistory.sh')
    actual={p.name for p in src.iterdir()}
    assert actual==required,dict(missing=required-actual,unexpected=actual-required)
    for item in src.rglob('*'):
        assert item.name not in {'history.git','settings.json','links','undo-clear','trace.cleaned.jsonl','latest.html',
                                 'projects.json','sources.json','reconstruction.json','.env','timeline.json'},item.name
    app=load('launcher',src)
    check_backup_reminders(app,root)
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    assert app.HOME==root/'demo account'
    project=root/'sample 目录'
    (project/'src').mkdir(parents=True)
    (project/'private').mkdir()
    (project/'private/hidden.py').write_bytes(b'omit')
    (project/'src/demo.py').write_bytes(b'n=1\n')
    (project/'src/guide.md').write_bytes(b'Example')
    (project/'notes.md').write_bytes(b'Unselected')
    (project/'main.py').write_bytes(b'x=1')
    (project/'extras').mkdir()
    (project/'extras/tool.py').write_bytes(b'x=1')
    menu=[]
    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)
    def drive(window):
        from unittest.mock import patch
        window.attributes('-alpha',0)
        # Preserve the original exception in headless runs; Tk otherwise reports only a TclError.
        def report_failure(kind,exc,trace):
            import traceback
            traceback.print_exception(kind,exc,trace)
            raise exc
        window.report_callback_exception=report_failure
        def wait_closed(widget):
            until=time.monotonic()+60
            while widget.winfo_exists() and time.monotonic()<until:
                window.update()
                time.sleep(.015)
            assert not widget.winfo_exists()
        def wait_action(widget):
            until=time.monotonic()+60
            while widget.winfo_exists() and widget.instate(['disabled']) and time.monotonic()<until:
                window.update()
                time.sleep(.015)
            assert not widget.winfo_exists() or not widget.instate(['disabled'])
        def accessible(parent):
            for control in walk(parent):
                if isinstance(control,(ttk.Button,ttk.Checkbutton,tk.Listbox)):
                    assert control.winfo_ismapped(),str(control)
                    if isinstance(control,tk.Listbox):
                        assert control.winfo_height()>=36,control.winfo_height()
                    else:
                        assert control.winfo_height()>=control.winfo_reqheight()-2,control.cget('text')
                        assert control.winfo_width()>=control.winfo_reqwidth()-4,(
                            control.cget('text'),control.winfo_width(),control.winfo_reqwidth(),control.master.winfo_geometry())
        assert not any('自动更新' in w.cget('text') for w in walk(window) if isinstance(w,ttk.Checkbutton))
        window.geometry('756x560')
        def mapped(widget):
            # This test replaces mainloop. Win32 also needs its native map events dispatched.
            until=time.monotonic()+3
            while not widget.winfo_ismapped() and time.monotonic()<until:
                window.update()
                if not widget.winfo_ismapped():time.sleep(.01)
            assert widget.winfo_ismapped(),(str(widget),widget.winfo_geometry(),widget.master.winfo_geometry(),window.winfo_geometry())
        window.update()
        def check_recovery():
            with patch.object(app,'desktop_runtime',side_effect=AssertionError):
                btn=next(w for w in walk(window) if isinstance(w,ttk.Button) and w.cget('text')=='打开加密备份…')
                mapped(btn)
                btn.invoke()
                window.update()
                panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
                mapped(panel.open_file)
                assert not panel.table.winfo_ismapped()
                panel.destroy()
                window.update()
        check_recovery()
        assert not app.STORE.exists()
        check_optional_clients(app,window)
        switch=next(child for child in walk(window) if isinstance(child,ttk.Combobox))
        for lang,title in [('English','Install and open timeline'),('繁體中文','安裝並開啟時間軸'),('简体中文','安装并打开时间线')]:
            switch.set(lang)
            switch.event_generate('<<ComboboxSelected>>')
            window.update()
            assert any(isinstance(w,ttk.Button) and w.cget('text')==title for w in walk(window))
            accessible(window)
            clients=[w for w in walk(window) if isinstance(w,ttk.Checkbutton) and
                     any(c in w.cget('text') for c in ('Kimi Code','ZCode','DeepSeek Harness'))]
            assert len(clients)==2 and not any(c.instate(['selected']) for c in clients)
        assert next(w for w in walk(window) if isinstance(w,ttk.Button) and w.cget('text')=='安装并打开时间线').instate(['disabled'])
        for item in walk(window):
            if isinstance(item,ttk.Button) and item.cget('text')=='安装并打开时间线':
                start=item
            if isinstance(item,ttk.Button) and '选择项目文件夹' in item.cget('text'):item.invoke()
        def select_type(parent,suffix):
            button=next(w for w in walk(parent) if isinstance(w,ttk.Menubutton) and w.cget('text')=='更多文件类型')
            menu=button.nametowidget(str(button.cget('menu')))
            menu.invoke(suffix)
        def prompt_choice(parent):
            return next(w for w in walk(parent) if isinstance(w,ttk.Checkbutton) and w.cget('text')=='记录筛查后的提示词')
        assert prompt_choice(window).instate(['selected'])
        select_type(window,'.md')
        first=root/'first'
        (first/'src').mkdir(parents=True)
        (first/'notes.md').write_text('other')
        picker=next(w for w in walk(window) if isinstance(w,ttk.Button) and '选择项目文件夹' in w.cget('text'))
        codex=next(w for w in walk(window) if isinstance(w,ttk.Checkbutton) and 'Codex' in w.cget('text'))
        codex.invoke()
        prompt_choice(window).invoke()
        filedialog.askdirectory=lambda **kw:str(first)
        picker.invoke()
        assert not codex.instate(['selected']) and not prompt_choice(window).instate(['selected'])
        listing=next(w for w in walk(window) if isinstance(w,tk.Listbox))
        assert 'notes.md' not in listing.get(0,'end')
        listing.selection_clear(0,'end')
        listing.event_generate('<<ListboxSelect>>')
        window.update()
        assert start.instate(['disabled'])
        picker.invoke()
        assert not listing.curselection()
        filedialog.askdirectory=lambda **kw:str(project)
        picker.invoke()
        prompt_choice(window).invoke()
        select_type(window,'.md')
        ticks=[]
        start.invoke()
        assert start.instate(['disabled'])
        window.after_idle(lambda:ticks.append(True))
        start.invoke()
        wait_closed(start)
        assert ticks
        assert app.config()['extensions']==['.md']
        assert not (app.STORE/'prompts.disabled').exists()
        recorded=json.loads((app.STORE/'files.json').read_bytes())
        assert 'src/guide.md' in recorded and 'notes.md' not in recorded
        def check_timeline(lang,expected):
            child=next(w for w in window.winfo_children() if isinstance(w,tk.Toplevel))
            end=time.monotonic()+20
            while child.busy and time.monotonic()<end:
                window.update()
                time.sleep(0.015)
            assert child.rows and child.lang==lang and not menu,menu
            if lang=='en':
                title=child.project.cget('text')
                assert title.startswith('[') and title.endswith('] '+other.name) and title in child.title()
            assert child.rows[-1]['label']=='V00'
            child.report.invoke()
            assert menu.pop()==expected
            child.destroy()
        check_timeline('zh',(app.STORE/'latest.html').as_uri())
        if not app.MAC:
            startup=load('startup',src)
            shortcut,menu_data=startup.entry(app.HOME,app.config()['python'],app.STORE,desktop=True)
            if app.WIN:
                shortcut=shortcut.with_suffix('.lnk')
                menu_data=shortcut.read_bytes()
                assert menu_data.startswith(b'L\0\0\0') and 'launcher.py'.encode('utf-16-le') in menu_data
                assert (app.STORE/'TrailHistory.ico').read_bytes().startswith(b'\0\0\1\0')
            else:
                assert shortcut.read_bytes()==menu_data and b'launcher.py' in menu_data
                assert ('Icon='+str(app.STORE/'TrailHistory.png')).encode() in menu_data
                assert (app.STORE/'TrailHistory.png').read_bytes().startswith(b'\x89PNG')
            assert b'login.py' not in menu_data and (app.STORE/'launcher.py').is_file()
            assert window.trail_icons[0].width()==32
        # A new login does not inherit the installer's temporary MinGit PATH.
        if os.name=='nt':os.environ['PATH']=os.environ['SYSTEMROOT']+'\\System32'
        (project/'src/demo.py').write_bytes(b'n=2\r\n')
        app.call(app.config()['python'],app.STORE/'recorder.py','--project','default','capture')
        dest=root/'export'
        dest.mkdir()
        filedialog.askdirectory=lambda **kwargs:str(dest)
        messagebox.showinfo=lambda *args:None
        def section(index):
            notebook=next(w for w in walk(window) if isinstance(w,ttk.Notebook))
            notebook.select(index)
            window.update()
            assert notebook.index('current')==index
            accessible(notebook.nametowidget(notebook.select()))
        for index in (0,1,2):section(index)
        section(0)
        def control(label):
            return next(w for w in walk(window) if isinstance(w,ttk.Button) and w.cget('text')==label)
        control('记录健康与任务…').invoke()
        window.update()
        health=next(w for w in walk(window) if isinstance(w,tk.Toplevel) and hasattr(w,'book'))
        until=time.monotonic()+12
        while health.busy and time.monotonic()<until:
            window.update()
            time.sleep(.02)
        assert not health.busy
        assert len(health.book.tabs())==4
        assert health.book.tab(3,'text')=='公开协作'
        assert control('核对全部编号（含草稿）') and control('导出新清单…')
        assert len([w for w in walk(health) if isinstance(w,ttk.Treeview)])==3
        health.book.select(1)
        window.update()
        assert not (app.STORE/'bound-archive.json').exists()
        assert not (app.STORE/'discussion-backups').exists()
        health.destroy()
        window.update()
        def left(label):
            return control(label).winfo_rootx()
        # These three groups have the same two column edges. At compact widths
        # controls retain their full text, including the second primary action.
        for pair in [('范围与活动…','原始会话…','客户端权限…'),
                     ('GitHub Actions…','跨目录关联…','项目钩子与分享…')]:
            assert len({left(label) for label in pair})==1,pair
        for title in ('打开时间线','上传轨迹…','对话备份…','重点文件保护…','暂停此项目'):
            w=control(title)
            assert w.winfo_ismapped() and w.winfo_width()>=w.winfo_reqwidth()-2,title
        skin=ttk.Style(window)
        assert skin.lookup('TButton','background')!=skin.lookup('Paper.TFrame','background')
        assert skin.lookup('TButton','relief')!='flat'
        assert skin.lookup('Manager.TNotebook.Tab','padding',('selected',))==skin.lookup('Manager.TNotebook.Tab','padding')
        window.geometry('878x650')
        section(1)
        for item in walk(window):
            if isinstance(item,ttk.Button) and item.cget('text')=='导出独立报告':
                item.invoke()
                wait_action(item)
                break
        report=next(dest.glob('*-source'))
        prompts=iter([report,root])
        filedialog.askdirectory=lambda **kwargs:str(next(prompts))
        for item in walk(window):
            if isinstance(item,ttk.Button) and item.cget('text')=='从独立报告还原源码':
                item.invoke()
                wait_action(item)
                break
        assert (root/'TrailHistory-restored/src/demo.py').read_bytes()==b'n=2\r\n'
        def press(label):
            key=next(child for child in walk(window) if isinstance(child,ttk.Button) and child.cget('text')==label)
            key.invoke()
            return key
        legacy=dict(app.config(),version='0.6.0')
        legacy.pop('manual',None)
        with patch.object(app,'config',return_value=legacy):
            press('刷新')
            window.update()
            assert control('从当前安装包升级').winfo_ismapped()
            section(1)
            check_recovery()
        for failure in (patch.object(app,'config',side_effect=ValueError('invalid settings')),
                        patch.object(app,'call',return_value='[]'),
                        patch.object(app,'call',side_effect=RuntimeError('unavailable recorder'))):
            with failure:
                press('刷新')
                window.update()
                check_recovery()
        press('刷新')
        window.update()
        section(1)
        from tkinter import simpledialog
        infos=[]
        messagebox.showinfo=lambda *args:infos.append(args)
        prompts=iter([report,report,report,root])
        wait_action(press('仅校验'))
        assert '未运行项目测试' in infos[-1][1]
        simpledialog.askinteger=lambda *args,**kwargs:None
        wait_action(press('按步骤还原…'))
        assert not (root/'TrailHistory-step-0').exists()
        simpledialog.askinteger=lambda *args,**kwargs:0
        wait_action(press('按步骤还原…'))
        assert (root/'TrailHistory-step-0/src/demo.py').read_bytes()==b'n=1\n'
        assert (root/'TrailHistory-restored/src/demo.py').read_bytes()==b'n=2\r\n'
        messagebox.showinfo=lambda *args:None
        section(2)
        runtime=app.desktop_runtime()
        auth=runtime.extension('owner_check')
        # Real desktop actions and copies in the disposable installation.
        # Replace only owner interaction and the system file chooser.
        guarded=project/'src/important.dat'
        guarded.write_bytes(b'original')
        with patch.object(app,'desktop_runtime',return_value=runtime),patch.object(auth,'verify',return_value=True) as verify, \
             patch.object(filedialog,'askopenfilename',return_value=str(guarded)):
            press('重点文件保护…')
            window.update()
            panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
            def click(name):
                next(w for w in walk(panel) if w.winfo_name()==name).invoke()
                window.update()
            click('add')
            click('confirm')
            guarded.write_bytes(b'edited')
            click('refresh')
            click('restore')
            click('consent')
            verify.return_value=False
            click('confirm')
            assert guarded.read_bytes()==b'edited'
            verify.return_value=True
            click('restore')
            click('consent')
            click('confirm')
            assert guarded.read_bytes()==b'original'
            with patch.object(filedialog,'asksaveasfilename',return_value=str(root/'previous.dat')):
                click('previous')
                assert (root/'previous.dat').read_bytes()==b'edited'
            click('stop')
            click('confirm')
            assert not runtime.extension('file_guard').summary(app.STORE)['watching']
            click('purge')
            click('consent')
            click('confirm')
            assert [c.args[0] for c in verify.call_args_list]==['guard-add','guard-restore','guard-restore','guard-stop','guard-purge']
            assert guarded.read_bytes()==b'original' and not list((app.STORE/'file-guard').glob('*.bin'))
            click('close')
        before=json.loads((app.STORE/'last.json').read_bytes())['head']
        # The login worker takes push.lock to build the changed revision's
        # report. Wait for that specific page before exercising an idle store.
        if not app.MAC:
            page=app.STORE/'latest.html'
            deadline=time.monotonic()+40
            while before.encode() not in page.read_bytes():
                if time.monotonic()>=deadline:raise TimeoutError('Waiting for the captured revision report')
                time.sleep(.2)
        # A simulated owner for this temporary home only. Never open a real OS prompt.
        with patch.object(app,'desktop_runtime',return_value=runtime),patch.object(auth,'backend',return_value='fixture'), \
             patch.object(auth,'verify',side_effect=[False,True,True]) as verify:
            press('管理本地记录…')
            panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
            def field(name):
                return next(w for w in walk(panel) if w.winfo_name()==name)
            for attempt,expected in enumerate(('验证未通过或已取消','项目正忙','操作完成'),1):
                field('all').invoke()
                field('review').invoke()
                assert field('confirm').instate(['disabled'])
                assert not field('typed').get() and not field('ack').instate(['selected'])
                field('ack').invoke()
                for digit in field('challenge').cget('text'):field('typed').insert('end',digit)
                # Real contention must reject a verified request. A fresh
                # review and a new owner check are required after release.
                with runtime.lock('push.lock') if attempt==2 else contextlib.nullcontext():
                    field('confirm').invoke()
                window.update()
                notice=field('notice').cget('text')
                assert notice.startswith(expected) and verify.call_count==attempt,(attempt,notice,verify.call_count)
                assert not (app.STORE/'undo-clear').exists() and not (app.STORE/'reset.json').exists()
                if attempt<3:assert runtime.head()==before
            assert runtime.extension('cleanup').preview(runtime)['steps']==0
            assert (project/'src/demo.py').read_bytes()==b'n=2\r\n'
            print('Owner cancellation, busy refusal and fresh confirmation OK')
            panel.destroy()
        other=root/'other project'
        other.mkdir()
        (other/'second.js').write_bytes(b'let y=42')
        (other/'Main.java').write_bytes(b'class Main {}')
        (other/'extras').mkdir()
        (other/'extras/hidden.js').write_bytes(b'omitted')
        before=(app.STORE/'last.json').read_bytes()
        filedialog.askdirectory=lambda **kw:str(other)
        press('添加项目…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        prompt_toggle=prompt_choice(panel)
        assert prompt_toggle.instate(['selected'])
        prompt_toggle.invoke()
        assert any(w.cget('text')==app.dashboard.PROMPT_NOTICE and w.winfo_manager()
                   for w in walk(panel) if isinstance(w,ttk.Label))
        selectors=[w for w in walk(panel) if isinstance(w,ttk.Checkbutton) and w is not prompt_toggle]
        assert len(selectors)==len(app.catalog.hooks())+len(app.catalog.readers())
        assert all('DeepSeek' not in w.cget('text') and not w.instate(['selected']) for w in selectors)
        listing=next(w for w in walk(panel) if isinstance(w,tk.Listbox))
        assert listing.curselection()==(1,)
        select_type(panel,'.java')
        assert [listing.get(i) for i in listing.curselection()]==['second.js']
        listing.selection_set(listing.get(0,'end').index('Main.java'))
        field=next(w for w in walk(panel) if isinstance(w,ttk.Entry))
        field.delete(0,'end')
        field.insert(0,'second')
        messagebox.askyesno=lambda *a,**kw:False
        press('确认添加项目')
        assert not (app.STORE/'projects/second').exists()
        messagebox.askyesno=lambda *a,**kw:True
        old_picker=next(w for w in walk(window) if isinstance(w,ttk.Treeview))
        press('确认添加项目')
        wait_closed(panel)
        wait_closed(old_picker)
        window.update()
        assert not panel.winfo_exists()
        other_home=app.STORE/'projects/second'
        assert set(json.loads((other_home/'files.json').read_bytes()))=={'second.js','Main.java'}
        assert (other_home/'prompts.disabled').is_file() and not (app.STORE/'prompts.disabled').exists()
        assert not (other_home/'sources.enabled').exists() and not (other/'.codex/hooks.json').exists()
        assert (app.STORE/'last.json').read_bytes()==before
        window.geometry('756x560')
        for locale in ('zh','zh-Hant','en'):
            switch.set(app.languages.NAMES[locale])
            switch.event_generate('<<ComboboxSelected>>')
            window.update()
            section(1)
            backup=control(app.languages.translate(locale,'对话备份…'))
            assert backup.winfo_ismapped() and backup.winfo_width()>=backup.winfo_reqwidth()-2
            recover=control(app.languages.translate(locale,'打开加密备份…'))
            assert recover.winfo_rooty()>control(app.languages.translate(locale,'从独立报告还原源码')).winfo_rooty()
        window.geometry('878x650')
        section(0)
        def select(name):
            picker=next(w for w in walk(window) if isinstance(w,ttk.Treeview))
            if picker.selection()==(name,):return
            picker.selection_set(name)
            wait_closed(picker)
            window.update()
        select('second')
        check_storage(app,window,json.loads(app.call(app.config()['python'],app.STORE/'recorder.py','projects','list','--json')),walk)
        press('Client permissions…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        options=[w for w in walk(panel) if isinstance(w,ttk.Checkbutton)]
        assert len(options)==2 and not any(w.instate(['selected']) for w in options)
        assert all('DeepSeek' not in w.cget('text') for w in options)
        next(w for w in options if w.cget('text')=='ZCode').invoke()
        press('Save changes')
        window.update()
        state=json.loads((app.STORE/'projects.json').read_bytes())['second']
        assert not state.get('deepseek')
        assert set(json.loads((other_home/'sources.enabled').read_bytes()))=={'zcode'}
        # Simulate an existing bridge grant through the supported CLI, never a desktop opt-in.
        app.call(app.config()['python'],app.STORE/'recorder.py','--project','second','clients','--disable','zcode','--enable','deepseek')
        press('Refresh')
        assert json.loads((app.STORE/'projects.json').read_bytes())['second']['deepseek']
        assert not app.config().get('deepseek') and not (other_home/'sources.enabled').exists()
        press('Verify clients…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        assert any(w.cget('text')=='Awaiting bridge event' for w in walk(panel) if isinstance(w,ttk.Label))
        press('Check again')
        panel.destroy()
        press('Client permissions…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        enabled=next(w for w in walk(panel) if isinstance(w,ttk.Checkbutton) and w.cget('text')=='DeepSeek Harness · Disable only')
        assert enabled.instate(['selected'])
        enabled.invoke()
        press('Save changes')
        window.update()
        assert not json.loads((app.STORE/'projects.json').read_bytes())['second']['deepseek']
        press('Scope and activity…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        displayed=next(w for w in walk(panel) if isinstance(w,tk.Listbox)).get(0,'end')
        assert any('second.js' in item for item in displayed) and not any('main.py' in item for item in displayed)
        panel.geometry('570x370')
        window.update()
        mode,value=[w for w in walk(panel) if isinstance(w,ttk.Combobox)]
        for index,expected in [(1,'second.js'),(3,'.md')]:
            mode.current(index)
            mode.event_generate('<<ComboboxSelected>>')
            window.update()
            assert expected in value.cget('values') and 'main.py' not in value.cget('values')
        assert any(isinstance(w,ttk.Scrollbar) and w.winfo_ismapped() and w.master is panel for w in walk(panel))
        panel.destroy()
        table=next(w for w in walk(window) if isinstance(w,ttk.Treeview))
        assert set(table.get_children())=={'second','default'}
        assert table.selection()==('second',)
        press('Cross-folder links…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        ids=next(w for w in walk(panel) if isinstance(w,ttk.Checkbutton) and w.cget('text')=='Also check model IDs by turn')
        assert not ids.instate(['selected'])
        assert next(w for w in walk(panel) if isinstance(w,ttk.Button) and w.cget('text')=='Apply model settings').instate(['disabled'])
        assert not (other_home/'association.json').exists()
        panel.destroy()
        press('Session sources…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        probe=next(w for w in walk(panel) if isinstance(w,ttk.Button) and w.cget('text')=='Check this round')
        assert probe.instate(['disabled'])
        panel.destroy()
        # A task from the selected project, with no raw client log or real model.
        def simulate(*args):
            if args[-2:]==('tasks','--json'):
                return json.dumps(dict(tasks=[dict(kind='session',id='session-'+'d'*16,clients=['codex'],rounds=['f'*10])]))
            assert args[1:]==('--project','second','originals','f'*10,'--verify','--show-path','--json'),args
            return json.dumps(dict(status='missing',client='codex',round='f'*10))
        app.dashboard.originals_panel(window,dict(name='second'),simulate,app.STORE/'recorder.py',
                                      lambda text:app.languages.translate('en',text))
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        press('Check this round')
        assert any(isinstance(w,ttk.Label) and 'file is missing' in w.cget('text') for w in walk(panel))
        panel.destroy()
        press('GitHub Actions…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        field=next(w for w in walk(panel) if isinstance(w,ttk.Entry))
        field.insert(0,'sample/demo')
        messagebox.askyesno=lambda *a,**kw:False
        press('Match workflow runs')
        assert not (other_home/'actions.json').exists()
        panel.destroy()
        section(2)
        with patch.object(messagebox,'askyesno',return_value=False) as consent:
            press('Turn on prompt recording…')
        assert consent.call_args.args[0]=='Turn on prompt recording…'
        assert app.languages.translate('en',app.dashboard.PROMPT_NOTICE) in consent.call_args.args[1]
        assert (other_home/'prompts.disabled').is_file()
        messagebox.askyesno=lambda *a,**kw:True
        wait_closed(press('Turn on prompt recording…'))
        assert not (other_home/'prompts.disabled').exists() and (other_home/'prompts.since').is_file()
        wait_closed(press('Turn off prompt recording…'))
        assert (other_home/'prompts.disabled').is_file() and not (app.STORE/'prompts.disabled').exists()
        messagebox.askyesno=lambda *a,**kw:False
        press('Archive project')
        assert not (other_home/'paused').exists()
        messagebox.askyesno=lambda *a,**kw:True
        wait_closed(press('Archive project'))
        assert (other_home/'paused').exists() and not (app.STORE/'paused').exists()
        assert not any(isinstance(w,ttk.Button) and w.cget('text')=='Pause this project' for w in walk(window))
        wait_closed(press('Restore project'))
        assert not (other_home/'paused').exists() and (app.STORE/'last.json').read_bytes()==before
        wait_closed(press('Pause this project'))
        assert (app.STORE/'projects/second/paused').exists() and not (app.STORE/'paused').exists()
        wait_closed(press('Resume this project'))
        press('Open timeline')
        check_timeline('en',(app.STORE/'projects/second/latest.html').as_uri()+'#lang=en')
        assert app.languages.read(app.HOME/'.local/share/trail-history-language')=='en'
        section(2)
        press('Manage local history…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        assert next(w for w in walk(panel) if isinstance(w,ttk.Combobox)).get()=='second'
        panel.destroy()
        select('default')
        select('second')
        press('Upload traces…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        assert 'CommonTraces' in panel.title() and '] '+other.name in panel.title()
        assert any(w.cget('text')==app.languages.translate('en',app.dashboard.PROMPT_NOTICE)
                   for w in walk(panel) if isinstance(w,ttk.Label))
        labels={w.cget('text') for w in walk(panel) if isinstance(w,ttk.Button)}
        assert all(app.languages.translate('en',key) in labels for key in
            ('打开 CommonTraces 投稿页 ↗','选择会话，清洗与复核…','登录或检查 CommonTraces 账号'))
        first=next(w for w in walk(panel) if isinstance(w,ttk.Button))
        assert first.cget('text')==app.languages.translate('en','选择会话，清洗与复核…')
        assert first.cget('style')=='Primary.TButton'
        assert not any('repository' in label or 'GitHub' in label for label in labels)
        assert not (app.STORE/'projects/second/share').exists()
        panel.destroy()
        press('Local privacy review…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        assert {w.cget('text') for w in walk(panel) if isinstance(w,ttk.Button) and w.winfo_manager()}=={
            app.languages.translate('en',key) for key in ('选择会话，清洗与复核…','打开已有复核副本…')}
        panel.destroy()
        select('default')
        press('Hooks and sharing…')
        panel=next(w for w in walk(window) if isinstance(w,tk.Toplevel))
        assert any(isinstance(w,ttk.Button) and w.cget('text')=='Create private repository and enable automatic sync'
                   for w in walk(panel))
        panel.destroy()
        switch.set('简体中文')
        switch.event_generate('<<ComboboxSelected>>')
        window.update()
        press('项目钩子与分享…')
        runtime=sys.modules['desktop_runtime']
        remote=runtime.extension('remote')
        share=runtime.extension('share')
        # Wait on a connection panel action, not on unrelated selection-dependent controls.
        busy=next(w for w in walk(window) if isinstance(w,ttk.Button) and w.cget('text')=='打开已有复核副本…')
        def tick():
            until=time.time()+20
            while time.time()<until:
                window.update()
                if not busy.winfo_exists() or not busy.instate(['disabled']):return
                time.sleep(.05)
            raise TimeoutError('UI still busy')
        remote.executable=lambda:'gh'
        remote.login=lambda gh,note:'fixture'
        press('登录或检查 GitHub 账号')
        tick()
        share.executable=lambda:['commontraces']
        import threading
        release=threading.Event()
        def delayed(op):
            assert op=='folders' and release.wait(3)
            return {'include':[],'exclude':[]}
        with patch.object(share,'cli',delayed),patch.object(messagebox,'askyesno',return_value=False) as cancel:
            window.after(20,release.set)
            press('检查清洗工具与项目允许范围')
            tick()
            cancel.assert_called_once()
        share.cli=lambda op:dict(logged_in=True,name='fixture')
        press('登录或检查 CommonTraces 账号')
        tick()
        assert any(isinstance(w,ttk.Label) and 'fixture' in str(w.cget('text')) for w in walk(window))
        # Exercise the actual review controls against a synthetic, local-only trace.
        from unittest.mock import patch
        folder=runtime.HOME/'share'/'0123456789-sample'
        folder.mkdir(parents=True)
        cleaned=folder/'trace.cleaned.jsonl'
        reviewed=folder/'trace.review.json'
        sample_body=''.join(json.dumps(v)+'\n' for v in (
            dict(type='session'),dict(message=dict(role='user',content='change demo.py')),
            dict(message=dict(role='assistant',content='exit=1'))))
        cleaned.write_bytes(sample_body.encode())
        reviewed.write_text(json.dumps(dict(unsure=[dict(line=2,label='PERSON',text='private-marker')])))
        def receipt_for_view():
            runtime.write(folder/'checks.json',dict(hashes=['0'*64,share.digest(cleaned),share.digest(reviewed)],
                                                     generation=share.generation(runtime)))
        receipt_for_view()
        fake_link=dict(time=12345,agent='claude',mode='cli',session='fixture',round='0123456789')
        coverage=dict(permitted=True,sessions=[dict(round=fake_link['round'],selected_round_steps=[2],
                      other_round_steps=[1,3],checks=1,changes=1,changed_after_check=True,edits_after_check=[3],
                      related=[dict(agent='codex',round='a'*10,relation='child')],
                      check_steps=[dict(step=2,exit_code=0,result='passed',evidence='observed')])])
        summary=dict(user=1,assistant=1,pairs=1,unmatched=0,masked=1,aliases=1,unsure_count=1,unsure=[2],gap_lines=[3],
                     reply_after_tools=False,reply_after_request=True,blocked=[],
                     reviewed_sha256=share.digest(cleaned),report_sha256=share.digest(reviewed))
        def mask(r,link,path,terms,*,index,shown,preview_hash):
            assert path==folder and terms==['demo.py'] and shown==(share.digest(cleaned),share.digest(reviewed))
            assert preview_hash==share.preview_mask(r,folder,cleaned.read_text(),terms,shown=shown)['digest']
            cleaned.write_bytes(share.preview_mask(r,folder,cleaned.read_text(),terms,shown=shown)['body'].encode())
            receipt_for_view()
            return dict(summary,reviewed_sha256=share.digest(cleaned))
        jobs=runtime.extension('redactions')
        search=runtime.extension('privacy_search')
        local=jobs.empty()
        requests=[]
        def start(r,turn):
            requests.append(turn)
            local['job']=dict(round=turn,phase='cleaning',size=334*1024**2,started=int(time.time())-901,automatic=False)
        def complete():
            local['job']=None
            local['results']=[dict(round=fake_link['round'],state='blocked' if expected['blocked'] else 'ready',
                                  time=int(time.time()),folder=folder.name,automatic=False)]
        def preview(r,name,*,recheck=False,allow_blocked=False):
            assert not recheck and name==folder.name and allow_blocked
            index=search.Index()
            index.add('change demo.py',2,'user')
            scope=coverage['sessions'][0]
            return fake_link,folder,expected,index,scope,search.archive_for_review(r,fake_events,scope)
        def begin():
            press('选择会话，清洗与复核…')
            tick()
            listing=next(w for w in walk(window) if isinstance(w,tk.Listbox) and isinstance(w.master,tk.Toplevel))
            assert 'Claude Code' in listing.get(0)
            submit=next(w for w in walk(listing.master) if isinstance(w,ttk.Button) and w.cget('text')=='仅在本机清洗，不上传')
            assert submit.instate(['disabled']) and not listing.curselection()
            assert not int(listing.cget('exportselection'))
            before=len(requests)
            submit.invoke()
            assert len(requests)==before
            listing.selection_set(0)
            listing.event_generate('<<ListboxSelect>>')
            window.update()
            assert not submit.instate(['disabled'])
            assert any(isinstance(w,ttk.Label) and '#1 #3' in w.cget('text') for w in walk(listing.master))
            submit.invoke()
            window.update()
            assert len(requests)==before+1
            assert any(isinstance(w,ttk.Label) and '334.0 MiB' in w.cget('text') and '15:' in w.cget('text') for w in walk(window))
        def open_review():
            complete()
            until=time.time()+8
            while time.time()<until:
                window.update()
                if any(isinstance(w,ttk.Button) and w.winfo_ismapped() and w.cget('text')=='查看清洗结果' for w in walk(window)):break
                time.sleep(.03)
            assert not any(isinstance(w,tk.Toplevel) and '本地复核' in w.title() for w in walk(window))
            press('查看清洗结果')
            tick()
            return next(w for w in walk(window) if isinstance(w,tk.Toplevel) and '本地复核' in w.title())
        fake_events=[dict(files=[]),dict(files=[]),dict(files=['M\tsrc/demo.py'],commit='1'*40,
                     round=fake_link['round'],source='claude',action='edit')]
        with patch.multiple(search,history=lambda _:fake_events,open_review=preview), \
             patch.multiple(jobs,start=start,status=lambda _:local), \
             patch.multiple(share,closed_sessions=lambda r,skipped:[fake_link],plan=lambda *a:coverage,
                            redact_local=mask,draft=lambda *a:failure('unexpected send')):
            expected=dict(summary)
            def none_open(r,skipped):
                skipped.update(codex={'open':1})
                return []
            with patch.object(share,'closed_sessions',none_open),patch.object(messagebox,'showinfo') as skipped:
                press('选择会话，清洗与复核…')
                tick()
                assert '会话尚未结束' in skipped.call_args.args[1] and not requests
            begin()
            # Native close while a job has run longer than the old 900 s limit.
            pane=busy.winfo_toplevel()
            pane.tk.call(pane.protocol('WM_DELETE_WINDOW'))
            window.update()
            assert not pane.winfo_exists() and window.grab_current() is None
            # Reopen with the same isolated service fixture, not a new unpatched CLI.
            with patch.object(app,'desktop_runtime',return_value=runtime):
                press('项目钩子与分享…')
            busy=next(w for w in walk(window) if isinstance(w,ttk.Button) and w.cget('text')=='打开已有复核副本…')
            assert len(requests)==1
            assert next(w for w in walk(window) if isinstance(w,ttk.Button) and
                        w.cget('text')=='选择会话，清洗与复核…').instate(['disabled'])
            assert any(isinstance(w,ttk.Label) and '334.0 MiB' in w.cget('text') for w in walk(window))
            page=open_review()
            assert 'Claude Code' in page.title()
            assert any(isinstance(w,ttk.Label) and '子代理轮次' in w.cget('text') for w in walk(page))
            tabs=next(w for w in walk(page) if isinstance(w,ttk.Notebook))
            assert tabs.index('current')==0 and tabs.index('end')==6
            assert [tabs.tab(i,'text') for i in range(6)]==['会话详情','检查结果','清洗原文','复核报告','额外遮盖','私有草稿']
            assert not any('private-marker' in w.get('1.0','end') for w in walk(page) if isinstance(w,tk.Text))
            # Only synthetic selections. Exercise the actual composition and confirmation controls.
            tabs.select(5)
            window.update()
            draft=tabs.nametowidget(tabs.tabs()[5])
            notes=next(w for w in walk(draft) if isinstance(w,tk.Text))
            notes.insert('1.0','Delivered.\nVerified.')
            title=next(w for w in walk(draft) if type(w) is ttk.Entry)
            title.insert(0,'Synthetic work')
            outcome=next(w for w in walk(draft) if isinstance(w,ttk.Combobox))
            outcome.current(1)
            page.geometry('730x496')
            window.update()
            for w in walk(draft):
                if isinstance(w,(ttk.Button,ttk.Entry)):
                    assert w.winfo_ismapped() and w.winfo_height()>=w.winfo_reqheight()-2,str(w)
            assert notes.winfo_height()>=20
            page.geometry('980x700')
            window.update()
            archive=runtime.extension('draft_models')
            item=archive.Choice('Claude Code / CLI / main / Orion-7 (user, step)',('1'*40,),'a'*24)
            prepared=[]
            def check(r,link,view,meta,*,shown,model_notes,tr):
                assert link==fake_link and view==folder and meta['notes']=='Delivered. Verified.'
                prepared.append(model_notes)
                return 'Preview\n'+archive.compose(meta['notes'],model_notes)+'\nDRAFT 123456 > ',lambda _:failure('unexpected send')
            def select_model():
                press('选择型号说明…')
                tick()
                dialog=window.grab_current()
                assert page.title() in dialog.title()
                listing=next(w for w in walk(dialog) if isinstance(w,tk.Listbox))
                assert listing.get(0)==item.text and not listing.curselection()
                listing.selection_set(0)
                listing.event_generate('<<ListboxSelect>>')
                window.update()
                assert item.text in next(w for w in walk(dialog) if isinstance(w,tk.Text)).get('1.0','end')
            with patch.object(archive,'options',return_value=(item,)),patch.object(share,'prepare_draft',check):
                select_model()
                window.grab_current().event_generate('<Escape>')
                window.update()
                if window.grab_current()!=page:
                    dialog=window.grab_current()
                    dialog.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
                assert window.grab_current()==page
                select_model()
                press('应用选择')
                window.update()
                assert notes.get('1.0','end-1c')=='Delivered.\nVerified.'
                press('我已复核，确认发送私有草稿…')
                host=busy.winfo_toplevel()
                host.tk.call(host.protocol('WM_DELETE_WINDOW'))
                assert host.winfo_exists() and page.winfo_exists()
                tick()
                dialog=window.grab_current()
                assert page.title() in dialog.title()
                text=next(w for w in walk(dialog) if isinstance(w,tk.Text))
                assert text.cget('state')=='disabled' and item.text in text.get('1.0','end')
                assert prepared==[(item,)]
                target=next(w for w in walk(dialog) if isinstance(w,ttk.Button) and w.cget('text')=='发送私有草稿')
                assert target.instate(['disabled'])
                dialog.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
                assert window.grab_current()==page
            tabs.select(3)
            window.update()
            press('显示本机报告')
            assert any('private-marker' in w.get('1.0','end') for w in walk(page) if isinstance(w,tk.Text))
            press('收起本机报告')
            assert not any('private-marker' in w.get('1.0','end') for w in walk(page) if isinstance(w,tk.Text))
            press('显示本机报告')
            tabs.select(1)
            window.update()
            tabs.select(3)
            window.update()
            assert not any('private-marker' in w.get('1.0','end') for w in walk(page) if isinstance(w,tk.Text))
            assert any(isinstance(w,ttk.Label) and '#2 exit=0' in w.cget('text') and '未见复测' in w.cget('text') for w in walk(page))
            picker=next(w for w in walk(page) if isinstance(w,ttk.Combobox) and '待核对   #2' in str(w.cget('values')))
            table=next(w for w in walk(page) if isinstance(w,ttk.Treeview))
            for index,line in enumerate((2,3)):
                tabs.select(1)
                picker.current(index)
                picker.event_generate('<<ComboboxSelected>>')
                window.update()
                assert tabs.index('current')==0 and table.selection()==(str(line),)
                press('清洗原文')
                assert tabs.index('current')==2
                text=next(w for w in walk(page) if isinstance(w,tk.Text) and w.tag_ranges('target'))
                assert str(text.tag_ranges('target')[0])==f'{line}.0'
            tabs.select(4)
            window.update()
            listing=next(w for w in walk(page) if isinstance(w,tk.Listbox))
            assert 'F1' in listing.get(0) and 'demo.py' in listing.get(0)
            clipboard=[]
            page.clipboard_clear=clipboard.clear
            page.clipboard_append=clipboard.append
            press('复制复核代号')
            assert clipboard==[folder.name]
            # No clipboard handoff on preview, changed rows or a cancelled background check.
            def select_batch():
                press('选几行给模型…')
                window.update()
                dialog=next(w for w in walk(page) if isinstance(w,tk.Toplevel) and w.title()=='只授权选中的清洗副本行')
                field=next(w for w in walk(dialog) if isinstance(w,ttk.Entry))
                approve=next(w for w in walk(dialog) if isinstance(w,ttk.Checkbutton))
                copy=next(w for w in walk(dialog) if isinstance(w,ttk.Button) and w.cget('text')=='同意并复制本批次')
                assert copy.instate(['disabled']) and approve.instate(['disabled','!selected'])
                field.insert(0,'2')
                press('仅预览')
                window.update()
                assert approve.instate(['!disabled','!selected']) and copy.instate(['disabled'])
                approve.invoke()
                assert copy.instate(['!disabled'])
                field.insert('end',',3')
                assert copy.instate(['disabled']) and approve.instate(['disabled','!selected'])
                field.delete(0,'end')
                field.insert(0,'2')
                press('仅预览')
                approve.invoke()
                assert clipboard==[folder.name]
                return dialog,copy
            dialog,copy=select_batch()
            import threading
            entered,gate,finished=(threading.Event() for _ in range(3))
            def delayed_approval(*args,**kwargs):
                entered.set()
                try:return gate.wait(5)
                finally:finished.set()
            with patch.object(share,'authorize_batch',side_effect=delayed_approval):
                copy.invoke()
                assert entered.wait(5)
                field=next(w for w in walk(dialog) if isinstance(w,ttk.Entry))
                var=str(field.cget('textvariable'))
                def callbacks():
                    return dialog.tk.call('trace','info','variable',var)
                assert callbacks()
                dialog.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
                assert not callbacks()
                gate.set()
                assert finished.wait(5)
                window.after(85)
                window.update()
            assert clipboard==[folder.name] and window.grab_current()==page
            dialog,copy=select_batch()
            def revoked():
                assert threading.current_thread() is threading.main_thread()
                raise ValueError('permission changed')
            with patch.object(share,'authorize_batch',return_value=revoked):
                copy.invoke()
                field=next(w for w in walk(dialog) if isinstance(w,ttk.Entry))
                until=time.time()+5
                while field.instate(['disabled']) and time.time()<until:
                    window.update()
                    time.sleep(.025)
                assert field.instate(['!disabled']) and copy.instate(['disabled'])
                assert next(w for w in walk(dialog) if isinstance(w,ttk.Button) and w.cget('text')=='仅预览').instate(['!disabled'])
                dialog.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
            assert clipboard==[folder.name] and window.grab_current()==page
            dialog,copy=select_batch()
            with patch.object(share,'authorize_batch',return_value=lambda:True) as permission:
                copy.invoke()
                until=time.time()+5
                while dialog.winfo_exists() and time.time()<until:
                    window.update()
                    time.sleep(.025)
                assert not dialog.winfo_exists() and permission.call_args.kwargs['consent'] is True
            batch=json.loads(clipboard[0].splitlines()[-2])
            assert batch['items']==[dict(line=2,role='user',text='change demo.py')]
            assert 'private-marker' not in clipboard[0] and 'exit=1' not in clipboard[0]
            plan=runtime.extension('review_batch').locate(batch,[dict(line=2,term='demo.py')])
            with patch.object(simpledialog,'askstring',return_value=json.dumps(plan)):
                press('导入模型建议')
                window.update()
            suggestions=next(w for w in walk(page) if isinstance(w,tk.Toplevel) and w.title()=='核对模型建议')
            assert next(w for w in walk(suggestions) if isinstance(w,ttk.Button) and w.cget('text')=='预览所选遮盖').instate(['disabled'])
            suggestions.tk.call(suggestions.protocol('WM_DELETE_WINDOW'))
            window.update()
            assert cleaned.read_text()==sample_body and window.grab_current()==page
            press('复制给模型的复核摘要')
            assert 'demo.py' not in clipboard[0] and folder.name not in clipboard[0]
            assert 'F1' in clipboard[0] and '不要' in clipboard[0]
            packet=json.loads(clipboard[0].splitlines()[-2])
            assert json.loads(clipboard[0].splitlines()[-1])==dict(review=packet['review'],mask=[])
            answer=json.dumps(dict(review=packet['review'],mask=['F1']))
            with patch.object(simpledialog,'askstring',return_value=answer):
                press('导入模型建议')
                window.update()
            suggestions=next(w for w in walk(page) if isinstance(w,tk.Toplevel) and w.title()=='核对模型建议')
            choices_table=next(w for w in walk(suggestions) if isinstance(w,ttk.Treeview))
            pre=next(w for w in walk(suggestions) if isinstance(w,ttk.Button) and w.cget('text')=='预览所选遮盖')
            assert pre.instate(['disabled'])
            x,y,_,_=choices_table.bbox('F1','#1')
            choices_table.event_generate('<Button-1>',x=x+5,y=y+5)
            window.update()
            assert pre.instate(['!disabled'])
            pre.invoke()
            tick()
            preview_window=next((w for w in walk(page) if isinstance(w,tk.Toplevel) and w.title()=='本机遮盖预览'),None)
            assert preview_window and preview_window.winfo_viewable(),[w.title() for w in walk(page) if isinstance(w,tk.Toplevel)]
            assert any(isinstance(w,ttk.Label) and '不会一起遮盖' in w.cget('text') for w in walk(preview_window))
            preview_window.tk.call(preview_window.protocol('WM_DELETE_WINDOW'))
            window.update()
            assert cleaned.read_text()==sample_body and window.grab_current()==page
            show_line=next(w for w in walk(page) if isinstance(w,ttk.Button) and w.cget('text')=='查看首次出现的行')
            assert show_line.instate(['disabled'])
            listing.selection_set(0)
            listing.event_generate('<<ListboxSelect>>')
            window.update()
            assert any(isinstance(w,ttk.Label) and '同名候选步骤  #3' in w.cget('text') for w in walk(page))
            assert not show_line.instate(['disabled'])
            press('查看首次出现的行')
            window.update()
            assert tabs.index('current')==0 and table.selection()==('2',)
            tabs.select(4)
            window.update()
            accept=messagebox.askyesno
            messagebox.askyesno=lambda *args,**kw:True
            press('仅替换清洗副本…')
            tick()
            assert cleaned.read_text()==sample_body
            with patch.object(share,'redact_local',side_effect=OSError),patch.object(messagebox,'showerror') as failed:
                press('确认仅替换本机副本')
                tick()
                assert failed.called and window.grab_current()==page and title.get()=='Synthetic work'
                assert cleaned.read_text()==sample_body
            press('仅替换清洗副本…')
            tick()
            with patch.object(archive,'options',return_value=(item,)):
                press('确认仅替换本机副本')
                tick()
            messagebox.askyesno=accept
            assert '[TH_LOCAL_1]' in cleaned.read_text()
            summary.update(reviewed_sha256=share.digest(cleaned))
            page=next(w for w in walk(window) if isinstance(w,tk.Toplevel) and '本地复核' in w.title())
            tabs=next(w for w in walk(page) if isinstance(w,ttk.Notebook))
            draft=tabs.nametowidget(tabs.tabs()[5])
            assert next(w for w in walk(draft) if type(w) is ttk.Entry).get()=='Synthetic work'
            assert next(w for w in walk(draft) if isinstance(w,ttk.Combobox)).get()=='partly'
            assert next(w for w in walk(draft) if isinstance(w,tk.Text)).get('1.0','end-1c')=='Delivered.\nVerified.'
            assert any(isinstance(w,ttk.Label) and '附加 1 项' in w.cget('text') for w in walk(draft))
            page.destroy()
            search=runtime.extension('privacy_search')
            sample=(fake_link,folder,summary,search.Index(),coverage['sessions'][0],search.Index())
            def select_copy(label,recheck=False):
                press(label)
                tick()
                dialog=window.grab_current()
                combo=next(w for w in walk(dialog) if isinstance(w,ttk.Combobox))
                assert combo.get()==folder.name
                go=next(w for w in walk(dialog) if isinstance(w,ttk.Button) and '所选副本' in w.cget('text'))
                assert go.cget('text')==('核对所选副本' if recheck else '查看所选副本')
                combo.set('not-in-this-project')
                assert go.instate(['disabled'])
                combo.current(0)
                go.invoke()
                tick()
            with patch.object(search,'open_review',return_value=sample) as opened,\
                    patch.object(share,'prepare',side_effect=AssertionError('must reuse copy')):
                for label,recheck in [('打开已有复核副本…',False),('复核外部脱敏…',True)]:
                    select_copy(label,recheck)
                    opened.assert_called_once_with(runtime,folder.name,recheck=recheck,allow_blocked=not recheck)
                    opened.reset_mock()
                    page=next(w for w in walk(window) if isinstance(w,tk.Toplevel) and '本地复核' in w.title())
                    page.destroy()
            with patch.object(runtime.extension('publication'),'read',return_value={folder.name:{'status':'detached'}}),\
                    patch.object(search,'open_review',return_value=sample):
                select_copy('打开已有复核副本…')
                page=window.grab_current()
                assert any(isinstance(w,ttk.Label) and '不能重复投稿' in w.cget('text') for w in walk(page))
                assert not any(isinstance(w,ttk.Button) and '私有草稿' in w.cget('text') for w in walk(page))
                page.destroy()
            expected=dict(summary,blocked=[2])
            (folder/'checks.json').unlink()
            runtime.write(folder/'blocked.json',dict(hashes=[share.digest(cleaned),share.digest(reviewed)],
                                                     generation=share.generation(runtime),summary=expected))
            share.display_copy(runtime,folder,True)
            begin()
            page=open_review()
            assert not any(isinstance(w,ttk.Button) and '私有草稿' in w.cget('text') for w in walk(page))
            page.destroy()
        print('Review UI, line navigation, extra masking, blocked-send path and preview OK')
        # Closing the connection panel discarded its account. Exercise that
        # boundary, then sign in on this panel before testing the two refusals.
        with patch.object(simpledialog,'askstring',return_value='demo') as name,\
             patch.object(messagebox,'askyesno',return_value=False) as consent,\
             patch.object(remote,'create') as create:
            press('创建私有仓库并开启自动同步')
            name.assert_not_called()
            assert any(isinstance(w,ttk.Label) and '请先点击上方 GitHub 登录按钮' in str(w.cget('text')) for w in walk(window))
            press('登录或检查 GitHub 账号')
            tick()
            press('创建私有仓库并开启自动同步')
            name.assert_called_once()
            consent.assert_called_once()
            create.assert_not_called()
            assert not app.config()['repo']
        simpledialog.askstring=lambda *a,**kw:'demo'
        messagebox.askyesno=lambda *a,**kw:True
        with patch.object(runtime.scope,'has_local_only_prompts',return_value=True) as restricted,\
             patch.object(remote,'create') as create,patch.object(messagebox,'showerror') as rejected:
            press('创建私有仓库并开启自动同步')
            tick()
            restricted.assert_called_once_with(runtime)
            create.assert_not_called()
            rejected.assert_called_once()
            assert '仅限本机保存' in rejected.call_args.args[1]
            assert not app.config()['repo']
        with patch.object(runtime.scope,'has_local_only_prompts',return_value=False),\
             patch.object(remote,'create',return_value=123),patch.object(app.updater,'managed',return_value=True),\
             patch.object(app,'call',side_effect=RuntimeError('private-marker')),patch.object(messagebox,'showerror') as failed:
            press('创建私有仓库并开启自动同步')
            tick()
            error=failed.call_args.args[1]
            assert '不要重复建库' in error and 'fixture/demo' in error and 'private-marker' not in error
        for name in ('gemini','opencode'):
            title=app.catalog.CLIENTS[name].title
            choice=next(w for w in walk(window) if isinstance(w,ttk.Checkbutton) and w.cget('text')==title)
            assert not choice.instate(['selected'])
            choice.invoke()
        press('接入勾选的客户端')
        tick()
        hook=project/'.gemini/settings.json'
        plugin=project/'.opencode/plugins/trailhistory.js'
        assert app.config()['gemini'] and hook.is_file()
        assert app.config()['opencode'] and plugin.is_file()
        # Re-enter through the actual buttons, including an explicitly paused project.
        wait_closed(press('暂停此项目'))
        saved={p:p.read_bytes() for p in [hook,plugin,app.STORE/'settings.json',app.STORE/'projects.json',
                                          app.STORE/'last.json',other_home/'last.json']}
        assert (app.STORE/'paused').is_file()
        section(2)
        check_updates(app,window,walk)
        wait_closed(press('卸载并保留历史'))
        if not app.MAC:assert not shortcut.exists()
        assert (app.STORE/'uninstalled').is_file() and not hook.exists() and not plugin.exists()
        window.update()
        check_recovery()
        assert (app.STORE/'uninstalled').is_file()
        wait_closed(press('恢复原有安装'))
        if not app.MAC:assert shortcut.is_file() and (app.WIN or shortcut.read_bytes()==menu_data)
        assert not (app.STORE/'uninstalled').exists() and (app.STORE/'paused').is_file()
        assert not (other_home/'paused').exists()
        for path,data in saved.items():assert path.read_bytes()==data,path.name
        wait_closed(press('继续此项目'))
        assert not (app.STORE/'paused').exists()
        print('Desktop uninstall, scoped hooks, both histories, paused restore and explicit resume OK')
        window.destroy()
    tk.Tk.mainloop=drive
    app.webbrowser.open=lambda url:menu.append(url)
    filedialog.askdirectory=lambda **kwargs:str(project)
    messagebox.askyesno=lambda *args,**kw:True
    def failure(*args,**kwargs):raise AssertionError(ascii(args))
    messagebox.showerror=failure
    if os.name=='nt':
        os.environ['PATH']=os.environ['SYSTEMROOT']+'\\System32'
    if app.MAC:
        # Never register a test launchd job in the real user's GUI domain.
        install=app.install
        app.install=lambda root,scope,flags:install(root,scope,[*flags,'--no-start'])
    try:
        app.main()
        cfg=app.config()
        assert cfg['scope']==['main.py','src'] and (app.MAC or cfg['autostart']) and not cfg['codex'] and not cfg['claude']
        assert Path(cfg['python']).is_relative_to(app.TOOLS)
        assert Path(cfg['scanner']).is_relative_to(app.TOOLS)
        update=load('update',src)
        package=Path(os.environ['TEST_UPDATE']).read_bytes()
        import hashlib
        tag='v'+app.VERSION
        url='https://github.com/'+update.REPO+'/releases/download/'+tag+'/'+update.ASSET
        digest='sha256:'+hashlib.sha256(package).hexdigest()
        records=[dict(tag_name=tag,draft=False,prerelease=True,assets=[dict(name=update.ASSET,
              browser_download_url=url,size=len(package),digest=digest)])]
        assert not update.candidate(records,'0.6.1')
        assert not update.candidate(records,app.VERSION)
        try:update.unpack(package+b'x',digest,app.VERSION,root)
        except ValueError:pass
        else:raise AssertionError('tamper accepted')
        before=(app.STORE/'last.json').read_bytes()
        (app.STORE/'settings.json').write_text(json.dumps(dict(cfg,version='0.7.0-beta.3',updates=True)))
        (app.STORE/'manifest.json').write_text(json.dumps(dict(app.PACKAGE,version='0.7.0-beta.3',build=1)))
        update.fetch=lambda u:package if u==url else json.dumps(records).encode()
        offer=update.check(app.STORE)
        assert app.config()['version']=='0.7.0-beta.3' and app.config()['updates']
        update.install_checked(app.STORE,offer)
        assert app.config()==cfg and before==(app.STORE/'last.json').read_bytes()
        print('Desktop controls, bundled tools, upgrade and digest checks OK')
    finally:
        # A failed assertion must not leave a detached worker holding the
        # disposable account's locks when TemporaryDirectory is removed.
        if (app.STORE/'run').is_file() and not (app.STORE/'uninstalled').exists():
            app.call(app.config()['python'],src/'setup.py','uninstall')

if __name__=='__main__':
    if len(sys.argv)>2:test(Path(sys.argv[1]),Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            home=root/'demo account'
            home.mkdir()
            src=Path(sys.argv[1]).resolve()
            env=dict(os.environ,HOME=str(home),USERPROFILE=str(home),APPDATA=str(home/'AppData/Roaming'),
                     LOCALAPPDATA=str(home/'AppData/Local'),XDG_CACHE_HOME=str(home/'.cache'),
                     XDG_CONFIG_HOME=str(home/'.config'),XDG_DATA_HOME=str(home/'.local/share'),TEMP=str(root),TMP=str(root),TMPDIR=str(root),
                     TEST_UPDATE=str(next(p/'TrailHistory-update.zip' for p in src.parents if (p/'TrailHistory-update.zip').is_file())))
            exe=src/('python/python.exe' if os.name=='nt' else 'python/bin/python3.13')
            subprocess.run([exe,'-IB',Path(__file__).resolve(),src,root],env=env,timeout=160,check=True)
