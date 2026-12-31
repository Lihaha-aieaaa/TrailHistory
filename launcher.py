"""Interactive installer for the desktop archives. Runs from the extracted package."""
import hashlib,importlib.util,json,os,shutil,stat,subprocess,sys,tempfile,time,urllib.request,webbrowser,zipfile
from pathlib import Path
from types import SimpleNamespace

SRC=Path(__file__).resolve().parent
HOME=Path.home()
STORE=HOME/'.local/share/trail-history'
TOOLS=HOME/'.local/share/trail-history-tools'
WIN=os.name=='nt'
MAC=sys.platform=='darwin'
PY=Path('python/python.exe' if WIN else 'python/bin/python3.13')
SCAN=Path('scanner/gitleaks.exe' if WIN else 'scanner/gitleaks')
PACKAGE=json.loads((SRC/'manifest.json').read_bytes())
VERSION=PACKAGE['version']
MINGIT='https://github.com/git-for-windows/git/releases/download/v2.56.1.windows.2/MinGit-2.56.1.2-64-bit.zip'
GIT_SHA='e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28'

def config():
    return json.loads((STORE/'settings.json').read_bytes())

def call(exe,*args,timeout=None):
    result=subprocess.run([exe,'-IB',*args],cwd=SRC,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
    if result.returncode:raise RuntimeError(result.stdout.decode('utf-8','replace')[-850:])
    return result.stdout.decode('utf-8','replace')

def provision():
    """Leave stable executable paths even when the downloaded folder is removed."""
    if not (SRC/PY).exists():
        return sys.executable,shutil.which('gitleaks') or 'gitleaks'
    if not TOOLS.exists():
        TOOLS.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TOOLS.parent) as temp:
            staged=Path(temp)/'tools'
            for name in ('python','scanner'):
                shutil.copytree(SRC/name,staged/name,symlinks=True)
            staged.rename(TOOLS)
    if not (TOOLS/PY).is_file() or not (TOOLS/SCAN).is_file():raise ValueError('工具目录不完整，请检查 '+str(TOOLS))
    return TOOLS/PY,TOOLS/SCAN

def check_git():
    if not WIN:
        if not shutil.which('git') or subprocess.run(['git','--version'],capture_output=True).returncode:raise RuntimeError('请先安装 Git，再重新打开安装器。')
        return
    git=TOOLS/'MinGit/cmd/git.exe'
    if not git.exists() and shutil.which('git'):return
    if not git.exists():
        TOOLS.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TOOLS) as tmp:
            path=Path(tmp)/'git.zip'
            with urllib.request.urlopen(MINGIT,timeout=90) as response,path.open('wb') as stream:
                shutil.copyfileobj(response,stream)
            if hashlib.sha256(path.read_bytes()).hexdigest()!=GIT_SHA:raise ValueError('MinGit 校验失败')
            with zipfile.ZipFile(path) as archive:archive.extractall(Path(tmp)/'git')
            (Path(tmp)/'git').rename(TOOLS/'MinGit')
    os.environ['PATH']=str(git.parent)+os.pathsep+os.environ['PATH']

def choices(root,optional=None):
    # Reuse the recorder's exact source policy. Only collect names, no file contents.
    spec=importlib.util.spec_from_file_location('preview',SRC/'recorder.py')
    r=importlib.util.module_from_spec(spec)
    r.project_config=dict(root=str(root),repo='',repo_id=None,gh='',scanner='',git='git',scope=[],include_top=True)
    spec.loader.exec_module(r)
    if root==HOME or root.parent==root or STORE.is_relative_to(root) or root.is_relative_to(STORE) or root.is_relative_to(TOOLS):
        raise ValueError('请选择具体的项目文件夹')
    # Preview only immediate children. Never enumerate an unselected directory.
    found=[]
    for path in root.iterdir():
        name=path.name
        if not r.scope.eligible(r,name):continue
        try:info=path.lstat()
        except FileNotFoundError:continue
        if r.host.linked_info(info):continue
        if stat.S_ISDIR(info.st_mode):found.append((name,True))
        elif stat.S_ISREG(info.st_mode):
            if r.allowed(name):found.append((name,False))
            elif optional is not None and (suffix:=path.suffix.lower()) in selection.OPTIONAL_SUFFIXES:
                optional[name]=suffix
    return sorted(found)

def install(root,scope,flags):
    exe,scanner=provision()
    check_git()
    args=['install',root,'--scanner',scanner,*flags]
    args+=['--scope='+item for item in scope]
    call(exe,SRC/'setup.py',*args)
    if not MAC and '--autostart' not in flags:
        try:call(exe,STORE/'recorder.py','start')
        except (OSError,RuntimeError):return False
    return True

def local_module(name):
    spec=importlib.util.spec_from_file_location('desktop_'+name,SRC/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

catalog=local_module('adapters')
languages=local_module('languages')
dashboard=local_module('dashboard')
updater=local_module('update')
selection=local_module('scope')

def recommended(rows):
    common={'src','tests','lib','app','scripts','source'}
    return [i for i,(item,directory) in enumerate(rows)
            if item.lower() in common or not directory]

def scope_panel(window,row,tr,*,edit=None):
    import tkinter as tk
    from tkinter import ttk
    panel=tk.Toplevel(window)
    panel.title(tr('范围与活动…'))
    panel.transient(window)
    body=dashboard.scroll_form(panel)
    def label(text):
        ttk.Label(body,text=text,wraplength=480).pack(anchor='w',pady=3)
    label(row['root'])
    scope_status=tr('私有同步' if row['sync'] else '仅本地')
    if 'optionalClients' in row:
        names=[catalog.CLIENTS[k].title if k in catalog.CLIENTS else k
               for k in row.get('hooks',[])+row['optionalClients']]
        label(scope_status+'  ·  '+tr('允许记录')+'    '+(', '.join(names) or tr('未启用')))
    else:
        label(scope_status+'  ·  '+tr('已开启可选客户端读取' if row['sources'] else '已关闭可选客户端读取'))
    if row.get('hooks'):
        seen=row.get('clientEvents',{})
        for hook in row['hooks']:
            when=seen.get(hook)
            name=catalog.CLIENTS[hook].title if hook in catalog.CLIENTS else hook
            label(name+'    '+(tr('最近事件')+'  '+time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(when))
                                       if when else tr('尚无事件')))
        if set(row['hooks'])-seen.keys():label(tr('请直接打开项目文件夹并检查客户端钩子授权。'))
    label(tr('记录范围')+'  ·  '+tr('文件数')+' '+str(row['files']))
    if row.get('extensions'):label(tr('更多文件类型')+'  ·  '+', '.join(row['extensions']))
    if 'promptRecording' in row:label(tr('提示词记录已开启' if row['promptRecording'] else '提示词记录已关闭'))
    choices=ttk.Frame(body)
    choices.pack(fill='both',expand=True,pady=5)
    listing=tk.Listbox(choices,width=55,height=7,exportselection=False)
    scroll=ttk.Scrollbar(choices,command=listing.yview)
    listing.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    listing.pack(side='left',fill='both',expand=True)
    for name,kind in sorted(row['scope'].items()):
        listing.insert('end',tr({'directory':'目录','file':'文件'}.get(kind,'类型未确认'))+'    '+name)
    for name in row.get('exclusions',[]):listing.insert('end',tr('已排除')+'    '+name)
    if row['include_top']:label(tr('合规顶层文件也会自动纳入'))
    if edit:edit(panel,body)
    if row['updated']:
        label(tr('上次后台响应')+'  '+time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(row['updated']))+
              '  ·  '+(row['mode'] or '—')+'  ·  '+(row['build'] or '—'))
    if row['counts']:
        counters=[]
        for name,key in [('后台检查次数','inventories'),('源码读取次数','source_reads'),('读取字节数','source_bytes'),
                         ('源码扫描批次','source_scans'),('新增快照','snapshots')]:
            counters.append(tr(name)+' '+str(row['counts'].get(key,'—')))
        label('   ·   '.join(counters))
    else:label(tr('暂无后台计数'))
    label(tr('计数仅包括本次后台进程，约每 10 秒写入一次。钩子、手动命令和报告扫描另计。'))

def desktop_runtime():
    spec=importlib.util.spec_from_file_location('desktop_runtime',STORE/'recorder.py')
    r=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=r
    spec.loader.exec_module(r)
    return r

def backups_panel(window,selected,language):
    runtime=desktop_runtime()
    target=runtime.extension('projects').bind(runtime,selected)
    return target.extension('vault_panel').open_panel(window,target,language)

def backup_action(info,tr):
    if info.get('state')=='error' or info.get('issue'):return tr('检查对话备份…'),'Risk.TButton'
    if info.get('due'):return tr('复核对话备份…'),'Share.TButton'
    return tr('对话备份…'),'TButton'

def watch_backups(control,project,tr):
    """Refresh just this button, never the project list or a client transcript."""
    vault=local_module('vault_store')
    folder=STORE if project=='default' else STORE/'projects'/project
    target=SimpleNamespace(HOME=folder,host=local_module('host'))
    def refresh():
        if not control.winfo_exists():return
        label,style=backup_action(vault.summary(target),tr)
        control.configure(text=label,style=style)
    def tick():
        nonlocal timer
        refresh()
        timer=control.after(60000,tick)
    timer=control.after(60000,tick)
    control.bind('<Destroy>',lambda event:control.after_cancel(timer),add='+')
    return refresh

def recovery_panel(window,language):
    # No settings, recorder, client adapter, project or Git installation required.
    local=SimpleNamespace(host=local_module('host'),extension=local_module)
    return local_module('vault_panel').open_panel(window,local,language,standalone=True)

def guard_panel(window,selected,language,changed):
    runtime=desktop_runtime()
    target=runtime.extension('projects').bind(runtime,selected)
    m=target.extension('file_guard').Manager(target,language)
    return local_module('file_guard_panel').open_panel(window,target.ROOT.name,target.ROOT,language,
        m.load,m.protect,m.save_copy,m.acknowledge,m.remove,changed,m.purge,m.restore,m.save_previous,m.revision)

def discussion_panel(window,selected,language,sha,jump):
    runtime=desktop_runtime()
    target=runtime.extension('projects').bind(runtime,selected)
    t=target.extension('version_view').tr(language)
    return target.extension('discussion_panel').open_panel(window,target.extension('projects').panel_title(target),t,
        lambda:target.extension('discussion').Discussion(target,sha),jump)

def traces_panel(window,selected):
    runtime=desktop_runtime()
    target=runtime.extension('projects').bind(runtime,selected)
    if not hasattr(target.extension('share'),'require_project'):
        raise ValueError('请在「设置」中点击「检查更新」。')
    return target.extension('connections').open_panel(window,target,None,None,traces_only=True)

def cleanup_panel(window,tr,selected='default',language='zh'):
    from tkinter import messagebox
    # An earlier installation only knows the old CLI reset. Never fall back to it.
    if not all((STORE/name).is_file() for name in ('owner_check.py','segments.py')):
        messagebox.showinfo(tr('需要更新'),tr('请在「设置」中点击「检查更新」。'),parent=window)
        return
    runtime=desktop_runtime()
    registry=runtime.extension('projects')
    projects=['default',*[k for k,v in registry.entries(runtime).items() if not v.get('archived')]]
    def preview(name):
        target=registry.bind(runtime,name)
        return target.extension('cleanup').preview(target)
    def apply(name,state,op,lo,hi,panel):
        target=registry.bind(runtime,name)
        return target.extension('cleanup').apply(target,state,op,lo,hi,panel,language)
    return local_module('removal_panel').open_panel(window,projects,selected,preview,apply,tr,
        runtime.extension('owner_check').backend(),labels=(catalog.names(),local_module('version_view').ACTIONS,language))

def main():
    import tkinter as tk
    from tkinter import filedialog,messagebox,simpledialog,ttk
    global STORE
    recovering=sys.argv[1:] in (['--recover'],['--recover','--check-panel'])
    panel=MAC and sys.argv[1:2]==['--mac-panel']
    if panel:
        name=sys.argv[2]
        if not name or name.startswith('.') or Path(name).name!=name:raise ValueError('Unexpected local store')
        STORE=HOME/'.local/share'/name
        if STORE.resolve()!=STORE:raise ValueError('Linked local store')
    elif not recovering and SRC.parent==HOME/'.local/share' and (SRC/'settings.json').is_file():STORE=SRC
    custom=STORE!=HOME/'.local/share/trail-history'
    if not recovering and custom and not (STORE/'settings.json').is_file():raise ValueError('No existing archive')
    window=tk.Tk()
    dashboard.theme(window,local_module('artwork'))
    if not MAC:window.iconphoto(True,*window.trail_icons)
    if panel or (MAC and recovering):
        # The native main window owns the Dock icon. This child only hosts the manager.
        import ctypes
        objc=ctypes.CDLL('/usr/lib/libobjc.A.dylib')
        ptr=ctypes.c_void_p
        for entry in (objc.objc_getClass,objc.sel_registerName):
            entry.argtypes=[ctypes.c_char_p];entry.restype=ptr
        send=ctypes.CFUNCTYPE(ptr,ptr,ptr)(('objc_msgSend',objc))
        app=send(objc.objc_getClass(b'NSApplication'),objc.sel_registerName(b'sharedApplication'))
        set_policy=ctypes.CFUNCTYPE(ctypes.c_bool,ptr,ptr,ctypes.c_long)(('objc_msgSend',objc))
        set_policy(app,objc.sel_registerName(b'setActivationPolicy:'),1)
        activate=ctypes.CFUNCTYPE(None,ptr,ptr,ctypes.c_bool)(('objc_msgSend',objc))
        if '--check-panel' not in sys.argv:
            window.after_idle(lambda:activate(app,objc.sel_registerName(b'activateIgnoringOtherApps:'),True))
    window.title('TrailHistory  ·  '+VERSION)
    window.geometry(f'{min(878,window.winfo_screenwidth()-40)}x{min(650,window.winfo_screenheight()-90)}')
    pref=languages.preference()
    language=tk.StringVar(value=languages.NAMES[languages.read(pref)])
    def code():return next(k for k,v in languages.NAMES.items() if v==language.get())
    def tr(text):
        return languages.translate(code(),text)
    def recover():return recovery_panel(window,code())
    def error(typ,exc,tb):
        message=str(exc)
        if 'Busy: watch.lock' in message:
            message='后台仍在完成写入。请稍后重试。如果正在升级，请从同一安装包重试。'
        messagebox.showerror('TrailHistory',tr(message),parent=window)
    window.report_callback_exception=error
    def pending():return os.path.lexists(STORE/'maintenance')
    if panel and not pending() and sys.argv[4:5]==['--discussion']:
        # Only step handles cross the native process boundary. Text stays inside the reader.
        window.withdraw()
        def reveal(sha):
            if len(sha)==40 and all(c in '0123456789abcdef' for c in sha):print(sha,flush=True)
            child.destroy()
        child=discussion_panel(window,sys.argv[3],code(),sys.argv[5],reveal)
        child.bind('<Destroy>',lambda e:window.after_idle(window.destroy) if e.widget is child else None,add='+')
        if sys.argv[6:]==['--check-panel']:
            def finish():
                if child.busy:window.after(40,finish)
                else:
                    if not child.winfo_viewable() or child.messages.size() or child.read_button.instate(['disabled']):
                        raise SystemExit('Invalid initial state')
                    child.destroy()
            window.after(100,finish)
        window.mainloop()
        return
    if recovering or (panel and not pending() and sys.argv[4:5] in (['--protected'],['--traces'],['--backups'])):
        # A shortcut may open a project panel, never choose files or send data.
        window.withdraw()
        shortcut='--recover' if recovering else sys.argv[4]
        if shortcut=='--protected':child=guard_panel(window,sys.argv[3],code(),window.destroy)
        else:
            if recovering:child=recover()
            elif shortcut=='--traces':child=traces_panel(window,sys.argv[3])
            else:child=backups_panel(window,sys.argv[3],code())
            child.bind('<Destroy>',lambda e:window.after_idle(window.destroy) if e.widget is child else None,add='+')
        if sys.argv[-1:]==['--check-panel']:
            window.update()
            if not child.winfo_viewable():raise ValueError('Missing project panel')
            if recovering and (not child.open_file.winfo_ismapped() or child.table.winfo_ismapped()):
                raise ValueError('Missing recovery controls')
            window.after(80,child.destroy if shortcut!='--protected' else window.destroy)
        window.mainloop()
        return
    top=ttk.Frame(window,style='Paper.TFrame',padding=(18,10))
    top.pack(fill='x')
    ttk.Label(top,image=window.trail_icons[1],style='Paper.TLabel').pack(side='left')
    ttk.Label(top,text='TrailHistory',style='Trail.TLabel').pack(side='left',padx=(8,12))
    ttk.Label(top,text='v'+VERSION+'  ·  build '+str(PACKAGE['build']),style='Meta.TLabel').pack(side='left')
    switch=ttk.Combobox(top,textvariable=language,values=list(languages.NAMES.values()),width=12,state='readonly')
    switch.pack(side='right',padx=6)
    def switch_language(event):
        languages.save(pref,code())
        if pending() or (STORE/'settings.json').exists():manage()
        else:
            def translate(parent):
                for widget in parent.winfo_children():
                    if hasattr(widget,'original'):widget.configure(text=tr(widget.original))
                    if isinstance(widget,ttk.Frame):translate(widget)
            translate(frame)
            if selected:update_count()
    switch.bind('<<ComboboxSelected>>',switch_language)
    window.minsize(756,560)
    frame=ttk.Frame(window,padding=(24,12))
    frame.pack(fill='both',expand=True)
    def show(text,size=11):
        label=ttk.Label(frame,text=tr(text),wraplength=575,font=('TkDefaultFont',size),justify='left')
        label.original=text
        label.pack(anchor='w',pady=5)
        return label
    def button(text,fn,parent=None):
        b=ttk.Button(parent or frame,text=tr(text),command=fn,style='Primary.TButton' if text=='安装并打开时间线' else 'TButton')
        b.original=text
        if parent is not None:b.pack(side='left',fill='x',expand=True,pady=3,padx=2)
        else:b.pack(fill='x',pady=3)
        return b
    current=tk.StringVar(value=sys.argv[3] if panel and len(sys.argv)>3 else 'default')
    timelines={}
    def open_page():
        name=current.get()
        if not (STORE/'version_view.py').is_file():
            messagebox.showinfo(tr('需要更新'),tr('请在「设置」中点击「检查更新」。'))
            return
        existing=timelines.get(name)
        if existing and existing.winfo_exists():
            existing.deiconify()
            existing.lift()
            existing.focus_set()
            existing.reload()
            return
        language=code()
        exe=config()['python']
        graph=local_module('agent_tree')
        home=STORE if name=='default' else STORE/'projects'/name
        def load(*args):
            if args==('pulse',):return dict(revision=graph.revision(home))
            if args[:1]==('model-note',):
                operation=['model-note']
                payload=json.dumps(args[1],ensure_ascii=False).encode()
            else:
                operation=['timeline','--lang',language,*args]
                payload=b''
            result=subprocess.run([exe,'-IB',STORE/'recorder.py','--project',name,*operation],
                input=payload,cwd=STORE,capture_output=True,check=True,timeout=55)
            return json.loads(result.stdout)
        timelines[name]=local_module('desktop_timeline').open_window(
            window,project_titles.get(name,name),language,load,lambda:open_report(name,language),graph,
            (lambda:guard_panel(timelines[name],name,language,manage)) if name in guard_projects else None,
            (lambda:traces_panel(timelines[name],name)) if name in trace_projects else None,
            lambda sha,jump:discussion_panel(timelines[name],name,language,sha,jump))
    guard_projects=set()
    trace_projects=set()
    project_titles={}
    def open_report(name,language):
        home=STORE if name=='default' else STORE/'projects'/name
        page=home/'latest.html'
        if not page.is_file():
            messagebox.showinfo('TrailHistory',tr('时间线正在生成，请稍后再打开。'))
            return
        webbrowser.open(page.as_uri()+('#lang='+language if language!='zh' else ''))
    def replay(control,mode):
        folder=filedialog.askdirectory(parent=window,title=tr('选择包含 timeline.json 的独立报告文件夹'))
        if not folder:return
        args=['--from-dir',folder,'--json']
        name='TrailHistory-restored'
        if mode=='step':
            step=simpledialog.askinteger(tr('按步骤还原…'),tr('输入时间线步骤号。0 代表基线。'),parent=window,minvalue=0)
            if step is None:return
            name='TrailHistory-step-'+str(step)
            args.extend(['--step',str(step)])
        if mode!='verify':
            target=filedialog.askdirectory(parent=window,title=tr('选择存放还原源码的上级目录'))
            if not target:return
            args.extend(['--out',Path(target)/name])
        # Use this installer's verifier even on an older installation. Never run the report's code.
        cfg=config()
        env=os.environ.copy()
        env['PATH']=str(Path(cfg.get('git') or 'git').parent)+os.pathsep+env['PATH']
        result=[]
        def work():
            result.append(subprocess.run([cfg['python'],'-IB',SRC/'replay.py',*args],
                                         env=env,capture_output=True,cwd=STORE))
        def done():
            process=result[0]
            if process.returncode:
                reason=process.stderr.decode('utf-8','replace').strip().splitlines()
                error=reason[-1] if reason else '校验失败'
                raise ValueError(tr('报告的留档信息不一致。' if error=='invalid capture metadata' else error))
            info=json.loads(process.stdout)
            text=tr('已核对 {steps} 步的留档源码，未运行项目测试或验证运行环境。').format(**info)
            if notes:=dashboard.capture_notes(info,tr):text+='\n\n'+notes
            if mode!='verify':text+='\n\n'+str(args[-1])
            messagebox.showinfo(tr('留档源码校验通过' if mode=='verify' else '已逐步校验并还原留档源码'),text)
        dashboard.run_setup(window,control,tr,work,done,progress='正在校验留档…')
    active_tab=[0]
    def manage(event=None,*,snapshot=None):
        for c in frame.winfo_children():c.destroy()
        frame.configure(padding=0)
        def run(*args,timeout=None):
            return call(cfg['python'],*args,timeout=timeout)
        def line(parent,pady=3):
            box=ttk.Frame(parent,style='Paper.TFrame')
            box.pack(fill='x',pady=pady)
            return box
        def note(parent,text):
            label=ttk.Label(parent,text=text,style='Meta.TLabel',justify='left',wraplength=470)
            label.pack(fill='x',pady=(6,8))
            label.bind('<Configure>',lambda e:label.configure(wraplength=max(230,e.width-4)) if e.width>1 and
                       abs(int(float(label.cget('wraplength')))-e.width)>6 else None)
        def action(parent,text,fn,style='TButton'):
            ctl=ttk.Button(parent,text=tr(text),command=fn,style=style,width=0)
            ctl.pack(side='left',fill='x',expand=True,padx=3,pady=2)
            return ctl
        def busy(control,work,done):
            dashboard.run_setup(window,control,tr,work,done,progress='正在处理…')
        def unavailable(message):
            show(message)
            button('刷新',manage)
            button('打开加密备份…',recover)
        damaged='安装状态异常，请保留原目录，用同版或更新的完整安装包检查。'
        if pending():
            if custom:
                return unavailable('自定义留档正在维护。请在维护结束后刷新。如果操作已中断，请沿用原来的安装方式恢复。')
            try:
                state=updater.check_repair(STORE,SRC,updater.platform_host())
                if not state: return manage()
                cfg=config()
                if not isinstance(cfg,dict) or not isinstance(cfg.get('python'),str) or not cfg['python']:
                    raise ValueError('Incomplete configuration')
            except (OSError,ValueError,KeyError,TypeError,RecursionError):
                return unavailable(damaged)
            label='修复中断的升级' if state['op']=='upgrade' else '继续完成安装'
            reason=('升级未完成。请使用同一版或更新的完整安装包修复，保留原有项目、设置和历史。'
                    if state['op']=='upgrade' else '安装或恢复未完成。继续使用原来的项目范围、客户端选择和设置完成注册。')
            show(reason,13)
            def repair():
                if not messagebox.askyesno(tr(label),tr(reason),parent=window,default='no'):return
                busy(control,lambda:run(SRC/'setup.py','repair'),manage)
            if SRC!=STORE:control=button(label,repair)
            else:show('请退出此窗口，从下载的完整安装包重新打开。')
            button('刷新',manage)
            button('打开加密备份…',recover)
            return
        try:
            cfg=config()
            if not isinstance(cfg,dict) or not all(isinstance(cfg.get(k),str) and cfg[k] for k in ('python','version','root')):
                return unavailable(damaged)
            installed=updater.version(cfg['version'])
            newer=updater.newer_bundle(STORE,SRC,cfg['version'])
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
            return unavailable(damaged)
        if not custom and (STORE/'uninstalled').exists():
            show('已卸载，原来的历史和配置仍保留在本机。')
            restore=button('恢复原有安装',lambda:busy(restore,lambda:run(SRC/'setup.py','restore'),manage))
            button('打开加密备份…',recover)
            return
        cli=STORE/'recorder.py'
        target=VERSION+('  ·  build '+str(PACKAGE['build']) if cfg['version']==VERSION and newer else '')
        def check_updates():
            dashboard.update_panel(window,STORE,updater,tr,manage,custom=custom)
        def upgrade():
            title=tr('从当前安装包升级')
            text='v'+cfg['version']+'  →  v'+target+'\n\n'+tr('安装会暂时停止留档，保留历史和设置。请在当前任务完成后再安装。')
            if not messagebox.askyesno(title,text,parent=window,default='no'):return
            def done():
                messagebox.showinfo(tr('升级完成'),'TrailHistory v'+config()['version'])
                manage()
            busy(update_button,lambda:run(SRC/'update.py','--from-package'),done)
        if newer and not custom:
            banner=ttk.Frame(frame,padding=(16,6))
            banner.pack(fill='x')
            ttk.Label(banner,text='v'+cfg['version']+'   →   v'+target).pack(side='left',padx=10)
            update_button=ttk.Button(banner,text=tr('从当前安装包升级'),command=upgrade,style='Primary.TButton')
            update_button.pack(side='right')
        modern=installed>=updater.version('0.7.0-beta.5')
        managed=installed>=updater.version('0.8.0')
        def read_projects():
            try:return {row['name']:row for row in json.loads(run(cli,'projects','list','--json'))}
            except (OSError,ValueError,KeyError,TypeError,RuntimeError):return {}
        if modern:
            rows=read_projects() if snapshot is None else snapshot
            if 'default' not in rows:return unavailable('无法读取本地记录。请刷新后重试。')
        else:
            rows={'default':dict(name='default',root=cfg['root'],state='legacy',files='—',sync=bool(cfg.get('repo')))}
        if current.get() not in rows:current.set('default')
        row=rows[current.get()]
        project_titles.clear()
        project_titles.update({k:v.get('displayTitle') or Path(v['root']).name for k,v in rows.items()})
        for key,view in timelines.items():
            if key in project_titles and view.winfo_exists():view.set_project_title(project_titles[key])
        guard_projects.clear()
        guard_projects.update(k for k,v in rows.items() if v.get('protection') and v['state']!='archived')
        trace_projects.clear()
        trace_projects.update(k for k,v in rows.items() if v.get('traceReview'))
        state={'legacy':'需要更新','attention':'需要检查','archived':'已归档','running':'后台运行中','offline':'后台未响应','paused':'已暂停'}
        def select(name):
            # Another window may have changed consent or archived this project.
            fresh={}
            def show_project():
                current.set(name)
                active_tab[0]=0
                manage(snapshot=fresh)
            busy(refresh_button,lambda:fresh.update(read_projects()),show_project)
        def add():
            folder=filedialog.askdirectory(parent=window,mustexist=True)
            if not folder:return
            root=Path(folder).resolve()
            if any(root.is_relative_to(v['root']) or Path(v['root']).is_relative_to(root) for v in rows.values()):
                raise ValueError(tr('项目目录不能重叠。'))
            dashboard.add_panel(window,root,rows,choices,recommended,selection,run,cli,tr,select,catalog)
        controls,body=dashboard.overview(frame,rows,current.get(),state,tr,select)
        if managed:ttk.Button(controls,text=tr('添加项目…'),command=add).pack(fill='x',pady=3)
        refresh_button=ttk.Button(controls,text=tr('刷新'),command=manage,style='Quiet.TButton')
        refresh_button.pack(fill='x',pady=3)
        primary=[(tr('打开时间线'),open_page,'Primary.TButton')]
        secondary=[]
        if row['name'] in trace_projects:
            primary.append((tr('上传轨迹…'),lambda:traces_panel(window,row['name']),'Share.TButton'))
        archived=row['state']=='archived'
        protection=row.get('protection')
        if protection and not archived:
            alert=protection['issue'] or protection['unread']>0
            def open_guard():return guard_panel(window,row['name'],code(),manage)
            secondary.append((tr('检查重点文件…' if alert else '重点文件保护…'),open_guard,'Risk.TButton' if alert else 'TButton'))
        if modern and not archived:
            paused=row['state']=='paused'
            def toggle():
                if not paused and protection and protection['watching']:
                    messagebox.showinfo('TrailHistory',tr('请先在重点文件保护中逐个验证并取消盯防。'),parent=window)
                    return
                busy(buttons[toggle],lambda:run(cli,'--project',row['name'],'resume' if paused else 'pause'),manage)
            secondary.append((tr('继续此项目' if paused else '暂停此项目'),toggle,'TButton'))
        backup=row.get('discussionBackup')
        if backup:
            def open_backups():
                child=backups_panel(window,row['name'],code())
                child.bind('<Destroy>',lambda e:refresh_backups() if e.widget is child else None,add='+')
            label,style=backup_action(backup,tr)
            primary.append((label,open_backups,style))
        buttons=dashboard.toolbar(body,primary,secondary)
        if backup:refresh_backups=watch_backups(buttons[open_backups],row['name'],tr)
        if row.get('rootUnavailable'):note(line(body),tr('原项目目录不可用。请将原目录移回，历史已保留。'))
        if row.get('captureBlocked') and not archived and (STORE/'privacy.py').is_file():
            warning=line(body)
            if row.get('isolated'):note(warning,tr('部分留档 · 已隔离 {count} 个文件').format(count=row['isolated']))
            else:note(warning,tr('源码留档被拦截。' if row.get('promptRecording') is False else '源码留档被拦截。提示词仍可能单独记录。'))
            action(warning,'查看拦截位置…',lambda:dashboard.privacy_panel(window,row,run,cli,tr))
        details,exports,settings=dashboard.sections(body,tr,active_tab)
        path=Path(row['root'])
        display='~/'+path.relative_to(HOME).as_posix() if path.is_relative_to(HOME) else str(path)
        if modern:
            def edit(panel,body):
                if managed and not archived and (STORE/'scope_update.py').is_file():
                    local_module('project_controls').selection(panel,body,row,run,cli,manage,dashboard,selection,tr,
                                                               local_module('version_view').tr(code()),local_module('projects').project_key)
            scope_actions=[(tr('范围与活动…'),lambda:scope_panel(window,row,tr,edit=edit))]
            if managed and not archived:
                scope_actions.append((tr('GitHub Actions…'),lambda:dashboard.actions_panel(window,row,run,cli,tr)))
            storage=None
            if 'storageBlocked' in row and row['state'] not in ('paused','archived'):
                folder=Path(cfg.get('home',STORE))
                if row['name']!='default':folder=folder/'projects'/row['name']
                if folder.is_relative_to(HOME):folder=Path('%USERPROFILE%' if WIN else '~')/folder.relative_to(HOME)
                storage=(tr('检查存储…'),lambda:dashboard.storage_panel(window,row['name'],folder,run,cli,tr,manage))
            dashboard.action_group(details,tr('项目留档'),scope_actions,info=display,shortcut=storage)
        else:dashboard.action_group(details,tr('项目留档'),[],info=display)
        if modern and not archived:
            seen=row.get('clientEvents',{})
            latest=max(seen,key=seen.get,default=None)
            label=next((spec.title+(' · '+tr(surface) if surface else '')
                        for key,spec in catalog.CLIENTS.items()
                        for ident,surface in catalog.surfaces(key) if ident==latest),latest)
            event=(label+'  '+time.strftime('%m-%d %H:%M',time.localtime(seen[latest]))
                   if latest else tr('尚无事件'))
            session=[]
            if installed>=updater.version('0.9.0'):
                session.append((tr('原始会话…'),lambda:dashboard.originals_panel(window,row,run,cli,tr)))
            if (STORE/'associations.py').is_file():
                session.append((tr('跨目录关联…'),lambda:dashboard.association_panel(window,row,run,cli,tr)))
            coverage=None
            if (STORE/'coverage_panel.py').is_file():
                def open_coverage():
                    runtime=desktop_runtime()
                    target=runtime.extension('projects').bind(runtime,row['name'])
                    return target.extension('coverage_panel').open_panel(window,target,code(),
                        lambda:dashboard.association_panel(window,row,run,cli,tr))
                coverage=(tr('记录健康与任务…'),open_coverage)
            dashboard.action_group(details,tr('会话来源'),session,shortcut=coverage,info=tr('最近事件')+'  '+event+
                ('  ·  '+tr('已关联一个对话') if row.get('associated') else ''))
        def connect():
            r=desktop_runtime()
            def change(*args):
                if updater.managed(STORE):
                    return run(STORE/'setup.py','upgrade','--manage-watcher',*args)
                restart=cfg.get('manual') and not cfg.get('autostart') and updater.platform_host().stop_watcher(STORE,for_upgrade=True)
                try:
                    run(STORE/'setup.py','upgrade',*args)
                finally:
                    if restart:run(STORE/'recorder.py','start')
            r.extension('connections').open_panel(window,r,change,manage)
        if not archived:
            clients=[]
            if 'optionalClients' in row:
                clients.append((tr('客户端权限…'),lambda:dashboard.clients_panel(window,row,run,cli,tr,manage,catalog)))
            if not custom and current.get()=='default' and (STORE/'connections.py').is_file():clients.append((tr('项目钩子与分享…'),connect))
            elif (STORE/'privacy_search.py').is_file():
                def review_only():
                    root=desktop_runtime()
                    target=root.extension('projects').bind(root,row['name'])
                    target.extension('connections').open_panel(window,target,None,None,review_only=True)
                clients.append((tr('本地隐私复核…'),review_only))
            verify=None
            if modern and (STORE/'client_check.py').is_file():
                verify=(tr('验证接入…'),lambda:dashboard.verify_clients(window,row,run,cli,tr))
            if clients or verify:dashboard.action_group(details,tr('客户端接入'),clients,shortcut=verify)
        def export():
            if not messagebox.askyesno(tr('导出独立报告'),tr('包含已留档的基线源码、补丁和事件。请先检查隐私与分享权限。')):return
            target=filedialog.askdirectory(parent=window,title=tr('选择本地导出目录'))
            if target:
                lines=[]
                def work():
                    lines.extend(run(cli,'--project',row['name'],'report','--standalone','--out',target).strip().splitlines())
                busy(export_button,work,lambda:report_ready(lines))
        def report_ready(lines):
            message=str(Path(lines[-1]).parent)
            if len(lines)>1 and local_module('replay').PARTIAL_WARNING in lines[:-1]:
                message=tr('报告仅含已留档的源码。部分文件可能缺失或保留旧版。')+'\n\n'+message
            messagebox.showinfo(tr('已导出'),message)
        note(exports,tr('报告含所选源码与补丁，请在分享前检查。还原会新建目录，不会覆盖项目。'))
        export_row=line(exports)
        export_button=action(export_row,'导出独立报告',export,'Primary.TButton')
        if modern and (STORE/'privacy.py').is_file():
            action(export_row,'任务导出预览…',lambda:dashboard.preview_panel(window,row,run,cli,tr))
        replay_row=line(exports)
        replay_buttons={}
        for mode,label in [('verify','仅校验'),('step','按步骤还原…'),('final','从独立报告还原源码')]:
            replay_buttons[mode]=action(replay_row,label,lambda m=mode:replay(replay_buttons[m],m))
        action(line(exports),'打开加密备份…',recover)
        caption=tr('项目')+'  ·  '+row['name']
        if not archived and 'promptRecording' in row:
            enable=not row['promptRecording']
            prompt_title=tr('开启提示词记录…' if enable else '关闭提示词记录…')
            def toggle_prompts():
                text=tr('从下一条提示词起生效。已有留档、工具事件和客户端的原始会话不受影响。')
                text+='\n\n'+tr(dashboard.PROMPT_NOTICE)
                if enable and row['sync']:text+='\n'+tr('本项目已开启私有同步，留档中的提示词也会同步。')
                if messagebox.askyesno(prompt_title,row['name']+'\n\n'+text,parent=window,default='no'):
                    busy(prompt_button,lambda:run(cli,'--project',row['name'],'prompts','--on' if enable else '--off'),manage)
            header=line(settings,0)
            prompt_button=ttk.Button(header,text=prompt_title,command=toggle_prompts,style='Inline.TButton',width=0)
            prompt_button.pack(side='right')
            ttk.Label(header,text=caption,style='Meta.TLabel').pack(side='left',fill='x',expand=True,pady=(6,8))
        else:note(settings,caption)
        project_actions=line(settings)
        if not archived and all((STORE/f).is_file() for f in ('cleanup.py','owner_check.py','segments.py')):
            action(project_actions,'管理本地记录…',lambda:cleanup_panel(window,tr,current.get(),code()))
        if managed and row['name']!='default':
            def archive():
                title=tr('恢复项目' if archived else '归档项目')
                message=tr('恢复原有范围和项目钩子。原本暂停的项目仍会暂停。' if archived else '停止记录此项目并移除其项目钩子。保留历史和配置。')
                if messagebox.askyesno(title,row['root']+'\n\n'+message,parent=window,default='no'):
                    busy(archive_button,lambda:run(cli,'projects','restore' if archived else 'archive',row['name']),manage)
            archive_button=action(project_actions,'恢复项目' if archived else '归档项目',archive)
        note(settings,tr('所有项目')+'  ·  TrailHistory '+cfg['version'])
        if custom:
            action(line(settings),'检查更新',check_updates)
            return
        if cfg.get('manual'):
            service=line(settings)
            service_buttons={}
            for op,title in [('start','启动后台留档'),('stop','停止后台留档')]:
                service_buttons[op]=action(service,title,lambda op=op:busy(service_buttons[op],lambda:run(cli,op),manage))
        def uninstall():
            if messagebox.askyesno(tr('卸载'),tr('停止留档并移除程序入口和本工具的钩子？历史与配置将保留。'),parent=window,default='no'):
                busy(uninstall_button,lambda:run(SRC/'setup.py','uninstall'),manage)
        app_controls=line(settings)
        if not newer:action(app_controls,'检查更新',check_updates)
        uninstall_button=action(app_controls,'卸载并保留历史',uninstall,'Risk.TButton')
    if pending() or (STORE/'settings.json').exists():
        manage()
    else:
        show('选择一个项目开始留档',17)
        show('默认只在本机记录所选源码。按住或点击列表中的条目可调整范围。')
        selected=[]
        info=show('尚未选择文件夹')
        def update_count(event=None):
            start.configure(state='normal' if selected and listing.curselection() else 'disabled')
            if not selected:return
            root=selected[0]
            count=len(listing.curselection())
            unit=tr('项已选')
            text=f'{count}/{len(picker.rows)} {unit}' if picker.rows or not picker.optional else tr('请在「更多文件类型」中选择后缀。')
            info.config(text=f'{root.name}  ·  {text}')
        def browse():
            folder=filedialog.askdirectory(parent=window,mustexist=True)
            if not folder:return
            previous=selected[:]
            selected.clear()
            update_count()
            optional={}
            try:
                root=Path(folder).resolve(strict=True)
                stat=root.stat()
                rows=choices(root,optional)
            except (OSError,ValueError,RuntimeError):
                for flag in (*clients.values(),*picker.types.values()):flag.set(False)
                picker.load([],{},recommended)
                info.configure(text=tr('尚未选择文件夹'))
                raise ValueError(tr('项目或所选范围已改变，请重新选择。')) from None
            selected[:]=[root,[stat.st_dev,stat.st_ino]]
            example.place_forget()
            if previous==selected:
                picker.base,picker.optional=rows,optional
                picker.refresh()
            else:
                if previous:
                    for flag in (*clients.values(),*picker.types.values()):flag.set(False)
                picker.load(rows,optional,recommended)
            if not rows and not optional:messagebox.showinfo(tr('范围'),tr('没有找到可记录的源码，请重新选择。'))
        pick_bar=ttk.Frame(frame)
        pick_bar.pack(fill='x')
        button('选择项目文件夹…',browse,pick_bar)
        button('打开加密备份…',recover,pick_bar)
        box=ttk.Frame(frame)
        box.pack(fill='both',expand=True,pady=6)
        listing=tk.Listbox(box,selectmode='multiple',exportselection=False,height=7,highlightthickness=0)
        listing.bind('<<ListboxSelect>>',update_count)
        scroll=ttk.Scrollbar(box,command=listing.yview)
        listing.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        listing.pack(side='left',fill='both',expand=True)
        sample='示例时间线    V00  项目起点    →    V01  修改 app.py    →    V02  测试通过'
        example=ttk.Label(box,text=tr(sample),style='Small.TLabel')
        example.original=sample
        example.place(relx=.5,rely=.5,anchor='center')
        flags={}
        # Reserve room for confirmation and opt-ins before the scrollable list expands.
        options=ttk.Frame(frame)
        options.pack(fill='x',side='bottom',before=box,pady=(2,4))
        picker=dashboard.CapturePicker(options,listing,tr,selection,update_count)
        def option(parent,flag,text,**layout):
            flags[flag]=tk.BooleanVar(value=flag=='autostart')
            control=ttk.Checkbutton(parent,text=tr(text),variable=flags[flag])
            control.original=text
            control.pack(**layout)
        login=ttk.Frame(options)
        login.pack(fill='x')
        if MAC:
            info_login=ttk.Label(login,text=tr('安装后将随登录启动。'),style='Small.TLabel')
            info_login.original='安装后将随登录启动。'
            info_login.pack(side='left',padx=(5,12))
        else:option(login,'autostart','登录桌面时启动留档',side='left',padx=(0,12))
        clients=dashboard.client_choices(options,tr,catalog)
        flags.update(clients)
        def begin():
            if not listing.curselection():raise ValueError(tr('请至少选择一个源码目录或文件'))
            root,identity=selected
            picked=picker.picked()
            scope=[item for item,_ in picked]
            opts=['--'+key for key,value in flags.items() if value.get()]+picker.args()
            opts+=['--selection-check',selection.selection_stamp(root,picked,identity)]
            if WIN and not shutil.which('git') and not (TOOLS/'MinGit/cmd/git.exe').exists():
                if not messagebox.askyesno(tr('需要 Git'),tr('下载并校验 Git for Windows 提供的 MinGit（约 53 MB）？仅安装在你的用户目录。')):return
            enabled=[key for key,value in clients.items() if value.get()]
            def work():
                nonlocal started
                started=install(root,scope,opts)
            def done():
                dashboard.client_notice(enabled,tr,catalog)
                manage()
                if started is False:
                    messagebox.showwarning('TrailHistory',tr('安装已完成，后台未能启动。请在「设置」中点「启动后台留档」。'),parent=window)
                else:open_page()
            started=None
            dashboard.run_setup(window,start,tr,work,done)
        start=button('安装并打开时间线',begin)
        start.pack_configure(side='bottom',before=options)
        update_count()
    if panel and sys.argv[-1:]==['--check-panel']:
        window.update_idletasks()
        if not window.winfo_children():raise ValueError('Empty panel')
        window.after(100,window.destroy)
    window.mainloop()
if __name__=='__main__':main()
