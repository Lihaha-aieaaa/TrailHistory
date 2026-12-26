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
    for item in scope:args+=['--scope',item]
    call(exe,SRC/'setup.py',*args)
    if not MAC and '--autostart' not in flags:call(exe,STORE/'recorder.py','start')

EN={
    '范围与活动…':'Scope and activity…',
    '暂停此项目':'Pause this project',
    '继续此项目':'Resume this project',
    '记录范围':'Recorded scope',
    '文件':'File',
    '目录':'Folder',
    '类型未确认':'Unknown type',
    '合规顶层文件也会自动纳入':'Other eligible top-level files are included',
    '仅本地':'Local only',
    '私有同步':'Private sync',
    '已开启可选客户端读取':'Optional session readers enabled',
    '已关闭可选客户端读取':'Optional session readers disabled',
    '后台运行中':'Running',
    '暂无近期心跳':'No recent heartbeat',
    '已暂停':'Paused',
    '需要检查':'Needs attention',
    '已归档':'Archived',
    '文件数':'Files',
    '上次心跳':'Last heartbeat',
    '后台检查次数':'Inventory checks',
    '源码读取次数':'Source reads',
    '读取字节数':'Bytes read',
    '源码扫描批次':'Source scans',
    '新增快照':'Snapshots',
    '计数仅包括本次后台进程，约每 10 秒写入一次。钩子、手动命令和报告扫描另计。':'Totals from this watcher run, saved about every 10 seconds. Hook processes, manual commands and report scans are excluded.',
    '暂无后台计数':'No watcher counts yet',
    '从当前安装包升级':'Upgrade from this package',
    '保留本地历史、项目选择和配置。安装测试版后，自动更新将跟随测试版渠道。':'Keep history, selected projects and settings. Installing a beta switches automatic updates to the beta channel.',
    '升级完成':'Upgrade complete',
    '所有项目':'All projects',
    '刷新':'Refresh',
    '时间线正在生成，请稍后再打开。':'The timeline is being generated. Please try again shortly.',

    '选择一个项目开始留档':'Choose a project',
    '默认只在本机记录所选源码。按住或点击列表中的条目可调整范围。':'Source history stays local by default. Select files and folders to include.',
    '尚未选择文件夹':'No folder selected',
    '选择项目文件夹…':'Choose project folder…',
    '登录桌面时启动留档':'Start recording at sign-in',
    '允许自动更新（每天最多检查一次）':'Check for updates daily',
    '安装后将随登录启动。':'Recording will start at sign-in.',
    '安装并打开时间线':'Install and open timeline',
    '正在检查源码并创建本地基线…':'Checking files and creating a local baseline…',
    '项目留档':'Project history',
    '打开时间线':'Open timeline',
    '客户端、GitHub 与 CommonTraces…':'Clients, GitHub and CommonTraces…',
    '导出独立报告':'Export standalone report',
    '从独立报告还原源码':'Restore source from a standalone report',
    '启动后台留档':'Start recording',
    '停止后台留档':'Stop recording',
    '检查并安装更新':'Check for updates',
    '卸载并保留历史':'Uninstall and keep history',
    '恢复原有安装':'Restore installation',
    '已卸载，原来的历史和配置仍保留在本机。':'Uninstalled. Local history and settings have been kept.',
    '管理本地记录…':'Manage local history…',
    '清空时间线':'Reset timeline',
    '撤销清空':'Undo reset',
    '永久删除撤销副本':'Permanently delete undo copy',
    '已同步或已归档的项目不能重置。':'Reset is disabled for synced or archived projects.',
    '保留最新留档源码作为起点，旧记录移到撤销副本。原项目、导出和草稿不动。产生新步骤后将无法直接撤销。':'Keep the last recorded source as a baseline. Move history to one undo copy. Files, exports and drafts stay untouched. New steps prevent undo.',
    '恢复原时间线，不会改动项目文件。':'Restore the previous timeline. Project files stay untouched.',
    '删除后无法撤销。请键入 DELETE 确认。':'This cannot be undone. Type DELETE to confirm.',
}
for client in ('Codex','Claude Code','Gemini CLI','Antigravity'):
    EN['接入 '+client+'，记录筛查后的提示词和工具事件']='Connect '+client+' and record filtered prompts and tool events'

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
        label(f"{state['steps']} steps   ·   {state['archive_bytes']/1048576:.2f} MiB   ·   Undo {state['backup_bytes']/1048576:.2f} MiB")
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
    from tkinter import filedialog,messagebox,ttk
    window=tk.Tk()
    window.title('TrailHistory  ·  '+VERSION)
    window.geometry('610x740')
    pref=HOME/'.local/share/trail-history-language'
    language=tk.StringVar(value='English' if pref.is_file() and pref.read_bytes()==b'en' else '简体中文')
    switch=ttk.Combobox(window,textvariable=language,values=['简体中文','English'],width=12,state='readonly')
    switch.pack(anchor='e',padx=20,pady=(8,0))
    def tr(text):
        return EN.get(text,text) if language.get()=='English' else text
    def switch_language(event):
        pref.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=pref.parent,delete=False) as tmp:
            tmp.write(b'en' if language.get()=='English' else b'zh')
        os.replace(tmp.name,pref)
        if (STORE/'settings.json').exists():manage()
        else:
            for widget in frame.winfo_children():
                if hasattr(widget,'original'):widget.configure(text=tr(widget.original))
            if selected:update_count()
    switch.bind('<<ComboboxSelected>>',switch_language)
    window.minsize(530,590)
    frame=ttk.Frame(window,padding=(20,10))
    frame.pack(fill='both',expand=True)
    def show(text,size=11):
        label=ttk.Label(frame,text=tr(text),wraplength=495,font=('TkDefaultFont',size),justify='left')
        label.original=text
        label.pack(anchor='w',pady=5)
        return label
    def button(text,fn):
        b=ttk.Button(frame,text=tr(text),command=fn)
        b.original=text
        b.pack(fill='x',pady=3)
        return b
    current=tk.StringVar(value='default')
    def open_page():
        name=current.get()
        home=STORE if name=='default' else STORE/'projects'/name
        page=home/'latest.html'
        if not page.is_file():
            messagebox.showinfo('TrailHistory',tr('时间线正在生成，请稍后再打开。'))
            return
        webbrowser.open(page.as_uri())
    def replay():
        folder=filedialog.askdirectory(parent=window,title='选择包含 timeline.json 的独立报告文件夹')
        if not folder:return
        target=filedialog.askdirectory(parent=window,title='选择存放还原源码的上级目录')
        if not target:return
        # Use our installed verifier, never run code from the selected report.
        cfg=config()
        env=os.environ.copy()
        env['PATH']=str(Path(cfg.get('git') or 'git').parent)+os.pathsep+env['PATH']
        dest=Path(target)/'TrailHistory-restored'
        result=subprocess.run([cfg['python'],'-IB',STORE/'replay.py','--from-dir',folder,'--out',dest],
                              env=env,capture_output=True,cwd=STORE)
        if result.returncode:raise ValueError(result.stderr.decode('utf-8','replace')[-500:])
        messagebox.showinfo('已逐步校验并还原源码',str(dest))
    spec=importlib.util.spec_from_file_location('package_update',SRC/'update.py')
    updater=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(updater)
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
        if modern:
            rows=projects()
            if current.get() not in rows:current.set('default')
            row=rows[current.get()]
            line=ttk.Frame(frame)
            line.pack(fill='x',pady=4)
            picker=ttk.Combobox(line,state='readonly',values=list(rows),textvariable=current)
            picker.pack(side='left',fill='x',expand=True)
            picker.bind('<<ComboboxSelected>>',manage)
            ttk.Button(line,text=tr('刷新'),command=manage).pack(side='right',padx=(6,0))
            state={'attention':'需要检查','archived':'已归档','running':'后台运行中','offline':'暂无近期心跳','paused':'已暂停'}
            show(tr(state[row['state']])+'  ·  '+tr('文件数')+' '+str(row['files'])+'  ·  '+tr('私有同步' if row['sync'] else '仅本地'))
            show(row['root'],10)
            line=ttk.Frame(frame)
            line.pack(fill='x',pady=4)
            ttk.Button(line,text=tr('范围与活动…'),command=lambda:scope_panel(window,projects()[current.get()],tr)).pack(side='left',fill='x',expand=True)
            if row['state']!='archived':
                paused=row['state']=='paused'
                def toggle():
                    run(cli,'--project',current.get(),'resume' if paused else 'pause')
                    manage()
                ttk.Button(line,text=tr('继续此项目' if paused else '暂停此项目'),command=toggle).pack(side='left',fill='x',expand=True,padx=(6,0))
        else:
            current.set('default')
            show(cfg['root'])
        button('打开时间线',open_page)
        def connect():
            if not (STORE/'connections.py').exists():
                messagebox.showinfo('需要更新','请先点击「检查并安装更新」。')
                return
            spec=importlib.util.spec_from_file_location('desktop_runtime',STORE/'recorder.py')
            r=importlib.util.module_from_spec(spec)
            sys.modules[spec.name]=r
            spec.loader.exec_module(r)
            def change(*args):
                restart=cfg['manual'] and not cfg.get('autostart') and r.host.running(STORE)
                if restart:run(STORE/'recorder.py','stop')
                try:
                    run(STORE/'setup.py','upgrade',*args)
                finally:
                    if restart:run(STORE/'recorder.py','start')
            r.extension('connections').open_panel(window,r,change,manage)
        if current.get()=='default':button('客户端、GitHub 与 CommonTraces…',connect)
        def export():
            if not messagebox.askyesno('导出独立报告','包含已留档的基线源码、补丁和事件。请先检查隐私与分享权限。'):return
            target=filedialog.askdirectory(parent=window,title='选择本地导出目录')
            if target:
                path=run(cli,'--project',current.get(),'report','--standalone','--out',target).strip().splitlines()[-1]
                messagebox.showinfo('已导出',str(Path(path).parent))
        button('导出独立报告',export)
        button('从独立报告还原源码',replay)
        if (STORE/'cleanup.py').is_file() and (not modern or row['state']!='archived'):
            button('管理本地记录…',lambda:cleanup_panel(window,run,tr,current.get()))
        ttk.Separator(frame).pack(fill='x',pady=6)
        show('所有项目',10)
        if cfg['manual']:
            for action,label in [('start','启动后台留档'),('stop','停止后台留档')]:
                button(label,lambda op=action:(run(STORE/'recorder.py',op),manage()))
        newer=updater.version(VERSION)>updater.version(cfg['version'])
        def upgrade():
            if newer:
                title=tr('从当前安装包升级')
                text='v'+cfg['version']+'  →  v'+VERSION+'\\n\\n'+tr('保留本地历史、项目选择和配置。安装测试版后，自动更新将跟随测试版渠道。')
                if not messagebox.askyesno(title,text,parent=window,default='no'):return
                run(SRC/'update.py','--from-package')
                messagebox.showinfo(tr('升级完成'),'TrailHistory v'+config()['version'])
            else:messagebox.showinfo('TrailHistory',run(STORE/'update.py')[-350:])
            manage()
        button('从当前安装包升级' if newer else '检查并安装更新',upgrade)
        def uninstall():
            if messagebox.askyesno('卸载','停止留档并移除程序入口和本工具的钩子？历史与配置将保留。'):
                run(SRC/'setup.py','uninstall')
                manage()
        button('卸载并保留历史',uninstall)
        if not newer and not scheduled and cfg.get('updates') and (STORE/'update.py').exists():
            scheduled=True
            subprocess.Popen([cfg['python'],'-IB',STORE/'update.py','--scheduled'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def error(typ,exc,tb):
        messagebox.showerror('TrailHistory',str(exc),parent=window)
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
            root,rows=selected
            count=len(listing.curselection())
            unit='items selected' if language.get()=='English' else '项已选'
            info.config(text=f'{root.name}  ·  {count}/{len(rows)} {unit}')
        def browse():
            folder=filedialog.askdirectory(parent=window,mustexist=True)
            if not folder:return
            selected.clear()
            listing.delete(0,'end')
            root=Path(folder).resolve()
            rows=choices(root)
            info.config(text=str(root))
            selected.extend([root,rows])
            for item,directory in rows:
                listing.insert('end','  '+item+('/' if directory else ''))
            for i in recommended(rows):listing.selection_set(i)
            update_count()
            if not rows:messagebox.showinfo('范围','没有找到可记录的源码，请重新选择。')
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
            if not listing.curselection():raise ValueError('请至少选择一个源码目录或文件')
            root,rows=selected
            scope=[rows[i][0] for i in listing.curselection()]
            opts=['--'+key for key,value in flags.items() if value.get()]
            if WIN and not shutil.which('git') and not (TOOLS/'MinGit/cmd/git.exe').exists():
                if not messagebox.askyesno('需要 Git','下载并校验 Git for Windows 提供的 MinGit（约 53 MB）？仅安装在你的用户目录。'):return
            start.config(state='disabled',text=tr('正在检查源码并创建本地基线…'))
            window.update_idletasks()
            try:install(root,scope,opts)
            finally:start.config(state='normal',text=tr('安装并打开时间线'))
            if set(opts)&{'--codex','--claude','--gemini','--antigravity'}:messagebox.showinfo('客户端接入','请在客户端审阅项目钩子，按提示授权并重新打开项目。')
            manage()
            open_page()
        start=button('安装并打开时间线',begin)
    window.mainloop()
if __name__=='__main__':main()
