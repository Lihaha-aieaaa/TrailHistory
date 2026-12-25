"""Interactive installer for the desktop archives. Runs from the extracted package."""
import hashlib,importlib.util,json,os,shutil,subprocess,sys,tempfile,urllib.request,webbrowser,zipfile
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
    found={}
    for folder,dirs,files in os.walk(root,followlinks=False):
        parent=Path(folder)
        dirs[:]=[d for d in dirs if not d.startswith('.') and d.lower() not in r.SKIP and not d.lower().endswith(('.app','.bundle','.framework')) and not r.host.linked(parent/d)]
        if parent==root:r.SCOPE.update(dirs)
        for name in files:
            p=parent/name
            rel=p.relative_to(root)
            if r.allowed(rel.as_posix()) and not r.host.linked(p):
                top=rel.parts[0]
                found[top]=found.get(top,0)+1
    return sorted(found.items())

def install(root,scope,flags):
    exe,scanner=provision()
    check_git()
    args=['install',root,'--scanner',scanner,*flags]
    for item in scope:args+=['--scope',item]
    call(exe,SRC/'setup.py',*args)
    if not MAC and '--autostart' not in flags:call(exe,STORE/'recorder.py','start')

def main():
    import tkinter as tk
    from tkinter import filedialog,messagebox,ttk
    window=tk.Tk()
    window.title('TrailHistory  ·  '+VERSION)
    window.geometry('590x650')
    window.minsize(530,590)
    frame=ttk.Frame(window,padding=24)
    frame.pack(fill='both',expand=True)
    def show(text,size=11):
        label=ttk.Label(frame,text=text,wraplength=495,font=('TkDefaultFont',size),justify='left')
        label.pack(anchor='w',pady=5)
        return label
    def button(text,fn):
        b=ttk.Button(frame,text=text,command=fn)
        b.pack(fill='x',pady=4)
        return b
    def open_page():
        webbrowser.open((STORE/'latest.html').as_uri())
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
    def manage():
        for c in frame.winfo_children():c.destroy()
        cfg=config()
        show('项目留档  ·  v'+cfg['version'],17)
        show(cfg['root'])
        def run(*args):
            return call(cfg['python'],*args)
        if (STORE/'uninstalled').exists():
            show('已卸载，原来的历史和配置仍保留在本机。')
            button('恢复原有安装',lambda:(run(SRC/'setup.py','restore'),manage()))
            return
        show(run(STORE/'recorder.py','clients').splitlines()[0])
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
        button('客户端、GitHub 与 CommonTraces…',connect)
        def export():
            if not messagebox.askyesno('导出独立报告','包含已留档的基线源码、补丁和事件。请先检查隐私与分享权限。'):return
            target=filedialog.askdirectory(parent=window,title='选择本地导出目录')
            if target:
                path=run(STORE/'recorder.py','report','--standalone','--out',target).strip().splitlines()[-1]
                messagebox.showinfo('已导出',str(Path(path).parent))
        button('导出独立报告',export)
        button('从独立报告还原源码',replay)
        if cfg['manual']:
            for action,label in [('start','启动后台留档'),('stop','停止后台留档')]:
                button(label,lambda op=action:(run(STORE/'recorder.py',op),manage()))
        def upgrade():
            if (STORE/'update.py').exists():
                messagebox.showinfo('更新',run(STORE/'update.py')[-350:])
            else:
                restart=cfg['manual'] and '运行中' in run(STORE/'recorder.py','clients')
                if restart:run(STORE/'recorder.py','stop')
                try:run(SRC/'setup.py','upgrade')
                finally:
                    if restart:run(STORE/'recorder.py','start')
            manage()
        button('检查并安装更新',upgrade)
        def uninstall():
            if messagebox.askyesno('卸载','停止留档并移除程序入口和本工具的钩子？历史与配置将保留。'):
                run(SRC/'setup.py','uninstall')
                manage()
        button('卸载并保留历史',uninstall)
        if cfg.get('updates') and (STORE/'update.py').exists() and not (STORE/'uninstalled').exists():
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
        def browse():
            folder=filedialog.askdirectory(parent=window,mustexist=True)
            if not folder:return
            selected.clear()
            listing.delete(0,'end')
            root=Path(folder).resolve()
            rows=choices(root)
            info.config(text=str(root))
            selected.extend([root,rows])
            for i,(item,count) in enumerate(rows):
                listing.insert('end',f'  {item}    ·    {count} 个文件')
                if item.lower() in ('src','tests','lib','app','scripts','source','package-lock.json') or len(rows)==1:listing.selection_set(i)
            if not rows:messagebox.showinfo('范围','没有找到可记录的源码，请重新选择。')
        button('选择项目文件夹…',browse)
        box=ttk.Frame(frame)
        box.pack(fill='both',expand=True,pady=6)
        listing=tk.Listbox(box,selectmode='multiple',exportselection=False,height=7,highlightthickness=0)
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
            ttk.Checkbutton(frame,text=text,variable=flags[flag]).pack(anchor='w',pady=2)
        if MAC:show('安装后将随登录启动。')
        def begin():
            if not listing.curselection():raise ValueError('请至少选择一个源码目录或文件')
            root,rows=selected
            scope=[rows[i][0] for i in listing.curselection()]
            opts=['--'+key for key,value in flags.items() if value.get()]
            if WIN and not shutil.which('git') and not (TOOLS/'MinGit/cmd/git.exe').exists():
                if not messagebox.askyesno('需要 Git','下载并校验 Git for Windows 提供的 MinGit（约 53 MB）？仅安装在你的用户目录。'):return
            start.config(state='disabled',text='正在检查源码并创建本地基线…')
            window.update_idletasks()
            try:install(root,scope,opts)
            finally:start.config(state='normal',text='安装并打开时间线')
            if set(opts)&{'--codex','--claude','--gemini','--antigravity'}:messagebox.showinfo('客户端接入','请在客户端审阅项目钩子，按提示授权并重新打开项目。')
            manage()
            open_page()
        start=button('安装并打开时间线',begin)
    window.mainloop()
if __name__=='__main__':main()
