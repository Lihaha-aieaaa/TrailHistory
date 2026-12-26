"""Interactive installer for the desktop archives. Runs from the extracted package."""
import hashlib,importlib.util,json,os,shutil,subprocess,sys,tempfile,time,urllib.request,webbrowser,zipfile
from pathlib import Path

SRC=Path(__file__).resolve().parent
HOME=Path.home()
STORE=HOME/'.local/share/trail-history'
TOOLS=HOME/'.local/share/trail-history-tools'
WIN=os.name=='nt'
MAC=sys.platform=='darwin'
PY=Path('python/python.exe' if WIN else 'python/bin/python3.13')
SCAN=Path('scanner/gitleaks.exe' if WIN else 'scanner/gitleaks')
VERSION=json.loads((SRC/'manifest.json').read_bytes())['version']
MINGIT='https://github.com/git-for-windows/git/releases/download/v2.56.1.windows.2/MinGit-2.56.1.2-64-bit.zip'
GIT_SHA='e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28'

def config():
    return json.loads((STORE/'settings.json').read_bytes())

def call(exe,*args):
    result=subprocess.run([exe,'-IB',*args],cwd=SRC,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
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

def choices(root):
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
        if name.startswith('.') or name.lower() in r.SKIP or r.BADNAME.search(name) or r.host.linked(path):continue
        if path.is_dir():
            if not name.lower().endswith(('.app','.bundle','.framework')):found.append((name,True))
        elif r.allowed(name) and path.is_file():found.append((name,False))
    return sorted(found)

def install(root,scope,flags):
    exe,scanner=provision()
    check_git()
    args=['install',root,'--scanner',scanner,*flags]
    args+=['--scope='+item for item in scope]
    call(exe,SRC/'setup.py',*args)
    if not MAC and '--autostart' not in flags:call(exe,STORE/'recorder.py','start')

def local_module(name):
    spec=importlib.util.spec_from_file_location('desktop_'+name,SRC/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

languages=local_module('languages')
dashboard=local_module('dashboard')
selection=local_module('scope')

def recommended(rows):
    common={'src','tests','lib','app','scripts','source'}
    return [i for i,(item,directory) in enumerate(rows)
            if item.lower() in common or not directory]

def scope_panel(window,row,tr):
    import tkinter as tk
    from tkinter import ttk
    panel=tk.Toplevel(window)
    panel.title(tr('范围与活动…'))
    panel.transient(window)
    body=ttk.Frame(panel,padding=18)
    body.pack(fill='both',expand=True)
    def label(text):
        ttk.Label(body,text=text,wraplength=480).pack(anchor='w',pady=3)
    label(row['root'])
    label(tr('私有同步' if row['sync'] else '仅本地')+'  ·  '+tr('已开启可选客户端读取' if row['sources'] else '已关闭可选客户端读取'))
    if row.get('hooks'):label(tr('项目客户端')+'  ·  '+', '.join(row['hooks']))
    label(tr('记录范围')+'  ·  '+tr('文件数')+' '+str(row['files']))
    choices=ttk.Frame(body)
    choices.pack(fill='both',expand=True,pady=5)
    listing=tk.Listbox(choices,width=55,height=7,exportselection=False)
    scroll=ttk.Scrollbar(choices,command=listing.yview)
    listing.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    listing.pack(side='left',fill='both',expand=True)
    for name,kind in sorted(row['scope'].items()):
        listing.insert('end',tr({'directory':'目录','file':'文件'}.get(kind,'类型未确认'))+'    '+name)
    if row['include_top']:label(tr('合规顶层文件也会自动纳入'))
    if row['updated']:
        label(tr('上次心跳')+'  '+time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(row['updated']))+
              '  ·  '+(row['mode'] or '—')+'  ·  '+(row['build'] or '—'))
    if row['counts']:
        for name,key in [('后台检查次数','inventories'),('源码读取次数','source_reads'),('读取字节数','source_bytes'),
                         ('源码扫描批次','source_scans'),('新增快照','snapshots')]:
            label(tr(name)+'   '+str(row['counts'].get(key,'—')))
    else:label(tr('暂无后台计数'))
    label(tr('计数仅包括本次后台进程，约每 10 秒写入一次。钩子、手动命令和报告扫描另计。'))

def cleanup_panel(window,run,tr,selected='default'):
    import tkinter as tk
    from tkinter import ttk,messagebox,simpledialog
    panel=tk.Toplevel(window)
    panel.title(tr('管理本地记录…'))
    panel.transient(window)
    panel.grab_set()
    body=ttk.Frame(panel,padding=20)
    body.pack(fill='both',expand=True)
    registry=STORE/'projects.json'
    projects=json.loads(registry.read_bytes()) if registry.exists() else {}
    chooser=ttk.Combobox(body,state='readonly',values=['default',*[k for k,v in projects.items() if not v.get('archived')]])
    chooser.pack(fill='x')
    chooser.set(selected)
    area=ttk.Frame(body)
    area.pack(fill='both',expand=True)
    def refresh(event=None,state=None):
        for widget in area.winfo_children():widget.destroy()
        args=(STORE/'recorder.py','--project',chooser.get(),'cleanup')
        if state is None:state=json.loads(run(*args))
        def label(text):
            ttk.Label(area,text=text,wraplength=450).pack(anchor='w',pady=5)
        label(state['project'])
        label(f"{state['steps']} {tr('步骤')}   ·   {state['archive_bytes']/1048576:.2f} MiB   ·   {tr('撤销副本')} {state['backup_bytes']/1048576:.2f} MiB")
        if not state['local']:
            label(tr('已同步或已归档的项目不能重置。'))
            return
        label(tr('保留最新留档源码作为起点，旧记录移到撤销副本。原项目、导出和草稿不动。产生新步骤后将无法直接撤销。'))
        def action(op,title,prompt):
            def confirm():
                text=state['project']+'\n\n'+tr(prompt)
                if op=='purge':
                    if simpledialog.askstring(tr(title),text,parent=panel)!='DELETE':return
                elif not messagebox.askyesno(tr(title),text,parent=panel,default='no'):return
                result=run(*args,op,'--confirm',state['head'] if op=='clear' else state['backup'])
                refresh(state=json.loads(result))
            ttk.Button(area,text=tr(title),command=confirm).pack(fill='x',pady=5)
        if state['backup']:
            if state['can_undo']:action('undo','撤销清空','恢复原时间线，不会改动项目文件。')
            action('purge','永久删除撤销副本','删除后无法撤销。请键入 DELETE 确认。')
        elif state['steps']:action('clear','清空时间线','保留最新留档源码作为起点，旧记录移到撤销副本。原项目、导出和草稿不动。产生新步骤后将无法直接撤销。')
    chooser.bind('<<ComboboxSelected>>',refresh)
    refresh()

def main():
    import tkinter as tk
    from tkinter import filedialog,messagebox,simpledialog,ttk
    window=tk.Tk()
    window.title('TrailHistory  ·  '+VERSION)
    window.geometry('725x760')
    pref=languages.preference()
    language=tk.StringVar(value=languages.NAMES[languages.read(pref)])
    def code():return next(k for k,v in languages.NAMES.items() if v==language.get())
    switch=ttk.Combobox(window,textvariable=language,values=list(languages.NAMES.values()),width=12,state='readonly')
    switch.pack(anchor='e',padx=20,pady=(8,0))
    def tr(text):
        return languages.translate(code(),text)
    def switch_language(event):
        languages.save(pref,code())
        if (STORE/'settings.json').exists():manage()
        else:
            for widget in frame.winfo_children():
                if hasattr(widget,'original'):widget.configure(text=tr(widget.original))
            if selected:update_count()
    switch.bind('<<ComboboxSelected>>',switch_language)
    window.minsize(625,650)
    frame=ttk.Frame(window,padding=(20,10))
    frame.pack(fill='both',expand=True)
    def show(text,size=11):
        label=ttk.Label(frame,text=tr(text),wraplength=575,font=('TkDefaultFont',size),justify='left')
        label.original=text
        label.pack(anchor='w',pady=5)
        return label
    def button(text,fn,parent=None):
        b=ttk.Button(parent or frame,text=tr(text),command=fn)
        b.original=text
        if parent is not None:b.pack(side='left',fill='x',expand=True,pady=3,padx=2)
        else:b.pack(fill='x',pady=3)
        return b
    current=tk.StringVar(value='default')
    def row_box():
        line=ttk.Frame(frame)
        line.pack(fill='x')
        return line
    def open_page():
        name=current.get()
        home=STORE if name=='default' else STORE/'projects'/name
        page=home/'latest.html'
        if not page.is_file():
            messagebox.showinfo('TrailHistory',tr('时间线正在生成，请稍后再打开。'))
            return
        webbrowser.open(page.as_uri()+('#lang='+code() if code()!='zh' else ''))
    def replay(mode='final'):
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
        result=subprocess.run([cfg['python'],'-IB',SRC/'replay.py',*args],
                              env=env,capture_output=True,cwd=STORE)
        if result.returncode:
            reason=result.stderr.decode('utf-8','replace').strip().splitlines()
            raise ValueError(tr(reason[-1]) if reason else tr('校验失败'))
        info=json.loads(result.stdout)
        text=tr('已核对 {steps} 步源码，未运行项目测试或验证运行环境。').format(**info)
        if mode!='verify':text+='\n\n'+str(args[-1])
        messagebox.showinfo(tr('源码校验通过' if mode=='verify' else '已逐步校验并还原源码'),text)
    updater=local_module('update')
    scheduled=False
    def manage(event=None):
        nonlocal scheduled
        for c in frame.winfo_children():c.destroy()
        cfg=config()
        show(tr('项目留档')+'  ·  v'+cfg['version'],17)
        def run(*args):
            return call(cfg['python'],*args)
        if (STORE/'uninstalled').exists():
            show('已卸载，原来的历史和配置仍保留在本机。')
            button('恢复原有安装',lambda:(run(SRC/'setup.py','restore'),manage()))
            return
        cli=STORE/'recorder.py'
        modern=updater.version(cfg['version'])>=updater.version('0.7.0-beta.5')
        def projects():
            return {row['name']:row for row in json.loads(run(cli,'projects','list','--json'))}
        managed=updater.version(cfg['version'])>=updater.version('0.8.0')
        if modern:
            rows=projects()
            if current.get() not in rows:current.set('default')
            row=rows[current.get()]
            state={'attention':'需要检查','archived':'已归档','running':'后台运行中','offline':'暂无近期心跳','paused':'已暂停'}
            if managed:
                def select(name):
                    current.set(name)
                    manage()
                def add():
                    folder=filedialog.askdirectory(parent=window,mustexist=True)
                    if not folder:return
                    root=Path(folder).resolve()
                    if any(root.is_relative_to(v['root']) or Path(v['root']).is_relative_to(root) for v in rows.values()):
                        raise ValueError(tr('项目目录不能重叠。'))
                    dashboard.add_panel(window,root,rows,choices,recommended,selection,run,cli,tr,select)
                dashboard.overview(frame,rows,current.get(),state,tr,select)
                line=row_box()
                button('添加项目…',add,line)
                button('刷新',manage,line)
                if row['name']!='default':
                    restore=row['state']=='archived'
                    def archive():
                        title=tr('恢复项目' if restore else '归档项目')
                        message=tr('恢复原有范围和项目钩子。原本暂停的项目仍会暂停。' if restore else '停止记录此项目并移除其项目钩子。保留历史和配置。')
                        if messagebox.askyesno(title,row['root']+'\\n\\n'+message,parent=window,default='no'):
                            run(cli,'projects','restore' if restore else 'archive',row['name'])
                            manage()
                    button('恢复项目' if restore else '归档项目',archive,line)
            else:
                line=row_box()
                picker=ttk.Combobox(line,state='readonly',values=list(rows),textvariable=current)
                picker.pack(side='left',fill='x',expand=True)
                picker.bind('<<ComboboxSelected>>',manage)
                button('刷新',manage,line)
                show(tr(state[row['state']])+'  ·  '+tr('文件数')+' '+str(row['files'])+'  ·  '+tr('私有同步' if row['sync'] else '仅本地'))
            show(row['root'],10)
            line=row_box()
            button('范围与活动…',lambda:scope_panel(window,row,tr),line)
            if managed and row['state']!='archived':
                button('GitHub Actions…',lambda:dashboard.actions_panel(window,row,run,cli,tr),line)
            if row['state']!='archived':
                paused=row['state']=='paused'
                def toggle():
                    run(cli,'--project',current.get(),'resume' if paused else 'pause')
                    manage()
                ttk.Button(line,text=tr('继续此项目' if paused else '暂停此项目'),command=toggle).pack(side='left',fill='x',expand=True,padx=(6,0))
        else:
            current.set('default')
            show(cfg['root'])
        pages=row_box()
        button('打开时间线',open_page,pages)
        if updater.version(cfg['version'])>=updater.version('0.9.0') and row['state']!='archived':
            button('原始会话…',lambda:dashboard.originals_panel(window,row,run,cli,tr),pages)
        def connect():
            if not (STORE/'connections.py').exists():
                messagebox.showinfo(tr('需要更新'),tr('请先点击「检查并安装更新」。'))
                return
            spec=importlib.util.spec_from_file_location('desktop_runtime',STORE/'recorder.py')
            r=importlib.util.module_from_spec(spec)
            sys.modules[spec.name]=r
            spec.loader.exec_module(r)
            def change(*args):
                restart=cfg['manual'] and not cfg.get('autostart') and updater.platform_host().stop_watcher(STORE,for_upgrade=True)
                try:
                    run(STORE/'setup.py','upgrade',*args)
                finally:
                    if restart:run(STORE/'recorder.py','start')
            r.extension('connections').open_panel(window,r,change,manage)
        if current.get()=='default':button('客户端、GitHub 与 CommonTraces…',connect,pages)
        def export():
            if not messagebox.askyesno(tr('导出独立报告'),tr('包含已留档的基线源码、补丁和事件。请先检查隐私与分享权限。')):return
            target=filedialog.askdirectory(parent=window,title=tr('选择本地导出目录'))
            if target:
                path=run(cli,'--project',current.get(),'report','--standalone','--out',target).strip().splitlines()[-1]
                messagebox.showinfo(tr('已导出'),str(Path(path).parent))
        exports=row_box()
        button('导出独立报告',export,exports)
        button('仅校验',lambda:replay('verify'),exports)
        button('按步骤还原…',lambda:replay('step'),exports)
        button('从独立报告还原源码',replay,exports)
        if (STORE/'cleanup.py').is_file() and (not modern or row['state']!='archived'):
            button('管理本地记录…',lambda:cleanup_panel(window,run,tr,current.get()))
        ttk.Separator(frame).pack(fill='x',pady=6)
        show('所有项目',10)
        if cfg['manual']:
            service=row_box()
            for action,label in [('start','启动后台留档'),('stop','停止后台留档')]:
                button(label,lambda op=action:(run(STORE/'recorder.py',op),manage()),service)
        newer=updater.version(VERSION)>updater.version(cfg['version'])
        def upgrade():
            if newer:
                title=tr('从当前安装包升级')
                text='v'+cfg['version']+'  →  v'+VERSION+'\\n\\n'+tr('保留本地历史、项目选择和配置。安装测试版后，自动更新将跟随测试版渠道。' if '-' in VERSION else '保留本地历史、项目选择和配置。')
                if not messagebox.askyesno(title,text,parent=window,default='no'):return
                run(SRC/'update.py','--from-package')
                messagebox.showinfo(tr('升级完成'),'TrailHistory v'+config()['version'])
            else:messagebox.showinfo('TrailHistory',run(STORE/'update.py')[-350:])
            manage()
        controls=row_box()
        button('从当前安装包升级' if newer else '检查并安装更新',upgrade,controls)
        def uninstall():
            if messagebox.askyesno(tr('卸载'),tr('停止留档并移除程序入口和本工具的钩子？历史与配置将保留。')):
                run(SRC/'setup.py','uninstall')
                manage()
        button('卸载并保留历史',uninstall,controls)
        if not newer and not scheduled and cfg.get('updates') and (STORE/'update.py').exists():
            scheduled=True
            subprocess.Popen([cfg['python'],'-IB',STORE/'update.py','--scheduled'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def error(typ,exc,tb):
        message=str(exc)
        if 'Busy: watch.lock' in message:
            message='后台仍在完成写入。请稍后重试。如果正在升级，请从同一安装包重试。'
        messagebox.showerror('TrailHistory',tr(message),parent=window)
    window.report_callback_exception=error
    if (STORE/'settings.json').exists():
        manage()
    else:
        show('选择一个项目开始留档',18)
        show('默认只在本机记录所选源码。按住或点击列表中的条目可调整范围。')
        selected=[]
        info=show('尚未选择文件夹')
        def update_count(event=None):
            if not selected:return
            root,rows,identity=selected
            count=len(listing.curselection())
            unit=tr('项已选')
            info.config(text=f'{root.name}  ·  {count}/{len(rows)} {unit}')
        def browse():
            folder=filedialog.askdirectory(parent=window,mustexist=True)
            if not folder:return
            selected.clear()
            listing.delete(0,'end')
            root=Path(folder).resolve()
            stat=root.stat()
            rows=choices(root)
            info.config(text=str(root))
            selected.extend([root,rows,[stat.st_dev,stat.st_ino]])
            for item,directory in rows:
                listing.insert('end','  '+item+('/' if directory else ''))
            for i in recommended(rows):listing.selection_set(i)
            update_count()
            if not rows:messagebox.showinfo(tr('范围'),tr('没有找到可记录的源码，请重新选择。'))
        button('选择项目文件夹…',browse)
        box=ttk.Frame(frame)
        box.pack(fill='both',expand=True,pady=6)
        listing=tk.Listbox(box,selectmode='multiple',exportselection=False,height=7,highlightthickness=0)
        listing.bind('<<ListboxSelect>>',update_count)
        scroll=ttk.Scrollbar(box,command=listing.yview)
        listing.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        listing.pack(side='left',fill='both',expand=True)
        flags={}
        for flag,text in [('autostart','登录桌面时启动留档'),('updates','允许自动更新（每天最多检查一次）'),('codex','接入 Codex，记录筛查后的提示词和工具事件'),('claude','接入 Claude Code，记录筛查后的提示词和工具事件'),
                          ('gemini','接入 Gemini CLI，记录筛查后的提示词和工具事件'),
                          ('antigravity','接入 Antigravity，记录筛查后的提示词和工具事件')]:
            if MAC and flag=='autostart':continue
            flags[flag]=tk.BooleanVar(value=flag=='autostart')
            control=ttk.Checkbutton(frame,text=tr(text),variable=flags[flag])
            control.original=text
            control.pack(anchor='w',pady=2)
        if MAC:show('安装后将随登录启动。')
        def begin():
            if not listing.curselection():raise ValueError(tr('请至少选择一个源码目录或文件'))
            root,rows,identity=selected
            scope=[rows[i][0] for i in listing.curselection()]
            opts=['--'+key for key,value in flags.items() if value.get()]
            opts+=['--selection-check',selection.selection_stamp(root,[rows[i] for i in listing.curselection()],identity)]
            if WIN and not shutil.which('git') and not (TOOLS/'MinGit/cmd/git.exe').exists():
                if not messagebox.askyesno(tr('需要 Git'),tr('下载并校验 Git for Windows 提供的 MinGit（约 53 MB）？仅安装在你的用户目录。')):return
            start.config(state='disabled',text=tr('正在检查源码并创建本地基线…'))
            window.update_idletasks()
            try:install(root,scope,opts)
            finally:start.config(state='normal',text=tr('安装并打开时间线'))
            if set(opts)&{'--codex','--claude','--gemini','--antigravity'}:messagebox.showinfo(tr('客户端接入'),tr('请在客户端审阅项目钩子，按提示授权并重新打开项目。'))
            manage()
            open_page()
        start=button('安装并打开时间线',begin)
    window.mainloop()
if __name__=='__main__':main()
