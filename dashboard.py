"""Desktop project controls. Only the CLI may change project state."""
import json,queue,re,threading

def theme(window,art):
    """Only Tk widgets are styled here. All actions still call the installed CLI."""
    import base64,tkinter as tk
    from tkinter import font,ttk
    skin=ttk.Style(window)
    fg=window.winfo_rgb(skin.lookup('TLabel','foreground') or 'black')
    bg=window.winfo_rgb(skin.lookup('TFrame','background') or 'white')
    dark=sum(fg)>sum(bg)
    if 'clam' in skin.theme_names():skin.theme_use('clam')
    page,paper,ink,quiet,line,active,hover,focus=(
        ('#171d2c','#20293b','#eef3fc','#a9b5cc','#354257','#274861','#30435a','#9eddd8') if dark else
        ('#eff3f8','#ffffff','#152540','#526480','#d9e2ed','#ddedf9','#e9f3fc','#116a68'))
    body=font.nametofont('TkDefaultFont')
    family=body.actual('family')
    size=abs(body.actual('size'))
    unit=max(10,min(13,size))
    face=(family,unit)
    # The Mac accessory shares the system defaults. Linux/Windows use the same spacing and contrast.
    skin.configure('.',font=face,background=page,foreground=ink,bordercolor=line,lightcolor=line,darkcolor=line,
                   selectforeground=ink,selectbackground=active,fieldbackground=paper,focuscolor=focus)
    skin.configure('TFrame',background=page)
    skin.configure('TLabel',background=page,foreground=ink)
    skin.configure('Paper.TFrame',background=paper)
    skin.configure('Rail.TFrame',background=page)
    skin.configure('Paper.TLabel',background=paper)
    skin.configure('Trail.TLabel',background=paper,foreground=ink,font=(family,unit+6,'bold'))
    skin.configure('Name.TLabel',background=paper,foreground=ink,font=(family,unit+5,'bold'))
    skin.configure('Meta.TLabel',background=paper,foreground=quiet,font=(family,unit-1))
    skin.configure('Small.TLabel',background=page,foreground=quiet,font=(family,unit-1))
    skin.configure('Status.TLabel',background=paper,foreground=focus,font=(family,unit,'bold'))
    skin.configure('TButton',padding=(10,8),relief='flat',borderwidth=1,background=paper,foreground=ink,
                   bordercolor=line,lightcolor=paper,darkcolor=paper)
    skin.map('TButton',background=[('active',hover),('pressed',active)],foreground=[('disabled',quiet)],
             bordercolor=[('focus',focus)],lightcolor=[('active',hover)],darkcolor=[('active',hover)])
    skin.configure('Primary.TButton',background='#2458ac',foreground='#ffffff',bordercolor='#2458ac',
                   lightcolor='#2458ac',darkcolor='#2458ac',font=(family,unit,'bold'),padding=(14,9))
    skin.map('Primary.TButton',**{key:[('disabled',quiet),('pressed','#153e84'),('active','#1a498e')]
            for key in ('background','lightcolor','darkcolor','bordercolor')})
    skin.configure('Quiet.TButton',background=page,bordercolor=page,lightcolor=page,darkcolor=page,foreground=quiet)
    skin.configure('Risk.TButton',foreground='#ffafa9' if dark else '#a63432')
    skin.configure('TCombobox',arrowsize=12,padding=6,borderwidth=1)
    skin.map('TCombobox',fieldbackground=[('readonly',paper)],foreground=[('readonly',ink)],
             selectforeground=[('readonly',ink)],selectbackground=[('readonly',paper)])
    skin.configure('TCheckbutton',padding=(4,3))
    skin.map('TCheckbutton',background=[('active',hover)])
    skin.configure('TNotebook',background=paper,tabmargins=(0,0,0,0),borderwidth=0)
    skin.configure('TNotebook.Tab',padding=(13,9),background=paper,foreground=quiet,borderwidth=0)
    skin.map('TNotebook.Tab',background=[('selected',active),('active',hover)],
             foreground=[('selected',ink)],lightcolor=[('selected',active)],darkcolor=[('selected',active)])
    skin.configure('Nav.Treeview',rowheight=39,fieldbackground=page,background=page,foreground=ink,
                   borderwidth=0,font=(family,unit,'bold'),relief='flat')
    skin.map('Nav.Treeview',background=[('selected',active)],foreground=[('selected',ink)])
    skin.layout('Nav.Treeview',[('Treeview.treearea',{'sticky':'nswe'})])
    skin.configure('Vertical.TScrollbar',arrowsize=10,width=10)
    window.configure(background=page)
    window.option_add('*Listbox.background',paper)
    window.option_add('*Listbox.foreground',ink)
    window.option_add('*Listbox.selectBackground',active)
    window.option_add('*Listbox.selectForeground',ink)
    window.option_add('*Listbox.font',face)
    window.trail_icons=[tk.PhotoImage(data=base64.b64encode(art.png(n))) for n in (32,48,128)]
    return paper

def overview(parent,rows,current,states,tr,select):
    """Show the registered projects without reading any source files or client logs."""
    from pathlib import Path
    from tkinter import ttk
    side=ttk.Frame(parent,style='Rail.TFrame',padding=(12,22,12,16),width=215)
    side.pack(side='left',fill='y')
    side.pack_propagate(False)
    ttk.Label(side,text=tr('项目')+'    '+str(len(rows)),style='Small.TLabel').pack(anchor='w',padx=9,pady=(0,10))
    controls=ttk.Frame(side)
    controls.pack(side='bottom',fill='x',pady=(5,0))
    tree=ttk.Treeview(side,show='tree',selectmode='browse',style='Nav.Treeview',height=5)
    tree.column('#0',width=158,minwidth=70,stretch=True)
    for name,row in sorted(rows.items(),key=lambda pair:pair[1]['state']=='archived'):
        title=Path(row['root']).name
        tree.insert('','end',iid=name,text=('  '+title) if row['state']!='archived' else '  '+title+'  ·  '+tr(states['archived']))
    if len(rows)>8:
        scroll=ttk.Scrollbar(side,command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
    tree.pack(fill='both',expand=True)
    tree.selection_set(current)
    tree.focus(current)
    tree.see(current)
    def change(_):
        selection=tree.selection()
        if selection and selection[0]!=current:select(selection[0])
    tree.bind('<<TreeviewSelect>>',change)
    body=ttk.Frame(parent,style='Paper.TFrame',padding=(24,20,24,12))
    body.pack(side='left',fill='both',expand=True)
    row=rows[current]
    name=Path(row['root']).name
    headline=ttk.Frame(body,style='Paper.TFrame')
    headline.pack(fill='x')
    ttk.Label(headline,text='●  '+tr(states[row['state']]),style='Status.TLabel').pack(side='right',padx=(10,0))
    ttk.Label(headline,text=name,style='Name.TLabel').pack(side='left',fill='x',expand=True)
    import time
    change=row.get('lastChange')
    meta=tr('文件数')+'  '+str(row['files'])+'    ·    '+tr('私有同步' if row['sync'] else '仅本地')
    if change:meta+='    ·    '+tr('最近留档')+'  '+time.strftime('%m-%d %H:%M',time.localtime(change))
    ttk.Label(body,text=meta,style='Meta.TLabel').pack(anchor='w',pady=(6,0))
    return controls,body

def sections(parent,tr,tab):
    from tkinter import ttk
    tabs=ttk.Notebook(parent)
    tabs.pack(fill='both',expand=True,pady=(4,0))
    panels=[]
    for text in ('项目与会话','导出与还原','设置'):
        box=ttk.Frame(tabs,style='Paper.TFrame',padding=(2,12,2,0))
        tabs.add(box,text=tr(text))
        panels.append(box)
    tabs.select(tab[0])
    def selected(_):
        if tabs.winfo_exists():tab[0]=tabs.index('current')
    tabs.bind('<<NotebookTabChanged>>',selected)
    return panels

def modal(parent,title):
    import tkinter as tk
    from tkinter import ttk
    win=tk.Toplevel(parent)
    win.title(title)
    win.transient(parent)
    win.grab_set()
    box=ttk.Frame(win,padding=18)
    box.pack(fill='both',expand=True)
    return win,box

def add_panel(parent,root,projects,choices,recommended,scope,run,cli,tr,select):
    import tkinter as tk
    from tkinter import ttk,messagebox
    stat=root.stat()
    rows=choices(root)
    if not rows:raise ValueError(tr('没有找到可记录的源码，请重新选择。'))
    win,box=modal(parent,tr('添加项目…'))
    ttk.Label(box,text=str(root),wraplength=480).pack(anchor='w',pady=4)
    ttk.Label(box,text=tr('项目短名（小写字母开头，最多 32 个字符）')).pack(anchor='w')
    name=ttk.Entry(box,width=42)
    name.pack(fill='x',pady=5)
    base=re.sub('[^a-z0-9_-]+','-',root.name.lower()).strip('-_')[:26]
    if not re.match('[a-z]',base):base='project'
    proposal=base
    number=1
    while proposal in projects:
        number+=1
        proposal=f'{base}-{number}'
    name.insert(0,proposal)
    ttk.Label(box,text=tr('仅记录所选内容。项目钩子需单独勾选，默认关闭。'),wraplength=500).pack(anchor='w',pady=4)
    area=ttk.Frame(box)
    area.pack(fill='both',expand=True)
    listing=tk.Listbox(area,selectmode='multiple',exportselection=False,height=9)
    scroll=ttk.Scrollbar(area,command=listing.yview)
    listing.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    listing.pack(side='left',fill='both',expand=True)
    for item,directory in rows:listing.insert('end',item+('/' if directory else ''))
    for i in recommended(rows):listing.selection_set(i)
    opts={}
    for key,client in [('codex','Codex'),('claude','Claude Code'),('gemini','Gemini CLI'),('antigravity','Antigravity')]:
        opts[key]=tk.BooleanVar()
        ttk.Checkbutton(box,text=tr('接入 '+client+'，记录筛查后的提示词和工具事件'),variable=opts[key]).pack(anchor='w')
    def submit():
        project=name.get().strip()
        if not re.fullmatch('[a-z][a-z0-9_-]{0,31}',project) or project in projects:
            raise ValueError(tr('请使用未占用的小写项目短名。'))
        picked=[rows[i] for i in listing.curselection()]
        if not picked:raise ValueError(tr('请至少选择一个源码目录或文件'))
        flags=[k for k,v in opts.items() if v.get()]
        detail=project+'\n'+str(root)+'\n\n'+tr('记录范围')+' · '+str(len(picked))+'\n'
        detail+=', '.join(n+('/' if directory else '') for n,directory in picked[:12])
        if len(picked)>12:detail+=' …'
        detail+='\n'+tr('项目钩子')+' · '+(', '.join(flags) or '—')+'\n'+tr('仅本地')
        if not messagebox.askyesno(tr('确认添加项目'),detail,parent=win,default='no'):return
        stamp=scope.selection_stamp(root,picked,[stat.st_dev,stat.st_ino])
        submit_button.configure(state='disabled')
        win.update_idletasks()
        try:
            run(cli,'projects','add',project,root,'--selection-check',stamp,*('--scope='+n for n,_ in picked),
                *('--'+key for key in flags))
        finally:submit_button.configure(state='normal')
        win.destroy()
        select(project)
        if flags:messagebox.showinfo(tr('客户端接入'),tr('请在客户端审阅项目钩子，按提示授权并重新打开项目。'))
    submit_button=ttk.Button(box,text=tr('确认添加项目'),command=submit)
    submit_button.pack(fill='x',pady=6)

def actions_panel(parent,row,run,cli,tr):
    import tkinter as tk
    from tkinter import ttk,messagebox
    name=row['name']
    def action(*args):return run(cli,'--project',name,'actions',*args)
    state=json.loads(action())
    win,box=modal(parent,tr('GitHub Actions…'))
    ttk.Label(box,text=name+'  ·  '+row['root'],wraplength=490).pack(anchor='w')
    ttk.Label(box,text=tr('输入开发仓库名。仅在确认后联网获取最近 100 次运行摘要，在本机比对源码树。不上传项目文件或留档。'),
              wraplength=490).pack(anchor='w',pady=8)
    repo=ttk.Entry(box,width=45)
    repo.insert(0,state.get('repo',''))
    ttk.Label(box,text='GitHub · OWNER/REPO').pack(anchor='w')
    repo.pack(fill='x',pady=4)
    status=tk.StringVar(value=tr('本机匹配数')+'  '+str(len(state.get('runs',[]))))
    ttk.Label(box,textvariable=status,wraplength=490).pack(anchor='w',pady=8)
    def forget():
        if not messagebox.askyesno(tr('清除匹配缓存'),tr('只清除此项目的 Actions 缓存，保留既有导出。'),parent=win,default='no'):return
        action('--forget')
        status.set(tr('本机匹配数')+'  0')
        repo.delete(0,'end')
    def refresh():
        value=repo.get().strip()
        if not value:raise ValueError('OWNER/REPO')
        if not messagebox.askyesno(tr('匹配运行记录'),name+'  →  github.com/'+value,parent=win,default='no'):return
        result=queue.Queue()
        def work():
            try:result.put(json.loads(action('--refresh',value)))
            except Exception as exc:result.put(str(exc))
        def poll():
            if not win.winfo_exists():return
            try:data=result.get_nowait()
            except queue.Empty:
                win.after(125,poll)
                return
            for control in (go,clear,repo):control.configure(state='normal')
            win.protocol('WM_DELETE_WINDOW',win.destroy)
            if isinstance(data,dict):status.set(tr('本机匹配数')+'  '+str(data['retained']))
            else:status.set(data)
        for control in (go,clear,repo):control.configure(state='disabled')
        win.protocol('WM_DELETE_WINDOW',lambda:status.set(tr('请等待当前操作完成。')))
        status.set(tr('正在核对…'))
        threading.Thread(target=work,daemon=True).start()
        win.after(125,poll)
    go=ttk.Button(box,text=tr('匹配运行记录'),command=refresh)
    go.pack(fill='x',pady=4)
    clear=ttk.Button(box,text=tr('清除匹配缓存'),command=forget)
    clear.pack(fill='x',pady=4)

def originals_panel(parent,row,run,cli,tr):
    """Do not look for any client files until the user selects and checks a round."""
    from tkinter import ttk
    def query(*args):return json.loads(run(cli,'--project',row['name'],*args,'--json'))
    tasks=query('tasks')['tasks']
    choices=[(f'T{i:02}   ·   {" / ".join(task["clients"])}   ·   {turn}',turn)
             for i,task in enumerate(tasks,1) if task['kind']!='imported' for turn in task['rounds']]
    win,box=modal(parent,tr('原始会话…'))
    ttk.Label(box,text=row['name'],wraplength=480).pack(anchor='w')
    ttk.Label(box,text=tr('仅核验所选轮次对应的本机文件或数据库索引。匹配后显示本机路径。不会上传或确定内容完整性。'),
              wraplength=480).pack(anchor='w',pady=10)
    picker=ttk.Combobox(box,state='readonly',width=48,values=[label for label,_ in choices])
    picker.pack(fill='x',pady=5)
    status=ttk.Label(box,wraplength=480)
    location=ttk.Entry(box,state='readonly')
    labels=dict(unknown='证据不足或格式不支持',matched='会话和项目匹配',file_only='仅文件身份匹配，会话内容未核对',
                missing='找不到登记的原文件',mismatch='会话或项目不匹配',disabled='此项目未启用该来源',busy='数据库正在写入，请稍后再试')
    def reset(*_):
        status.configure(text=tr('尚未核验' if choices else '此项目没有可选轮次'))
        location.configure(state='normal')
        location.delete(0,'end')
        location.configure(state='readonly')
    def check():
        reset()
        i=picker.current()
        if not 0<=i<len(choices):return
        turn=choices[i][1]
        info=query('originals',turn,'--verify','--show-path')
        if info['round']!=turn:raise ValueError('Unexpected round')
        status.configure(text=info['client']+'  ·  '+tr(labels[info['status']]))
        if info.get('path'):
            location.configure(state='normal')
            location.insert(0,info['path'])
            location.configure(state='readonly')
    go=ttk.Button(box,text=tr('核验本轮'),command=check)
    go.pack(anchor='w',pady=5)
    status.pack(anchor='w',pady=8)
    location.pack(fill='x',pady=5)
    if choices:picker.current(0)
    else:go.configure(state='disabled')
    reset()
    picker.bind('<<ComboboxSelected>>',reset)

def association_panel(parent,row,run,cli,tr):
    """Select one file, never enumerate client sessions or register a parent folder."""
    import tkinter as tk
    from tkinter import ttk,filedialog,messagebox
    from pathlib import Path
    def query(*args):return json.loads(run(cli,'--project',row['name'],'associations',*args))
    state=query()
    win,box=modal(parent,tr('跨目录关联…'))
    ttk.Label(box,text=row['name']+'  ·  '+row['root'],wraplength=480).pack(anchor='w')
    ttk.Label(box,text=tr('只比对选定 Codex 对话在项目改动前的工具输入和源码补丁。仅在本机显示候选，不导入提示词，不确认作者，不上传。'),
              wraplength=480).pack(anchor='w',pady=10)
    history=tk.BooleanVar(value=False)
    status=tk.StringVar()
    ttk.Label(box,textvariable=status,wraplength=480).pack(anchor='w',pady=6)
    previous=ttk.Checkbutton(box,text=tr('同时核对已有快照（最多 4096 条）'),variable=history)
    previous.pack(anchor='w',pady=4)
    def show(result):
        linked=result.get('linked')
        status.set(tr('已关联一个对话' if linked else '未选择对话')+'  ·  '+tr('核对 {checked} 条，候选 {candidates} 条，冲突 {conflicts} 条').format(**result))
        for control in (choose,previous):control.configure(state='disabled' if linked or 'codex' not in row['hooks'] or row['state']=='paused' else 'normal')
        clear.configure(state='normal' if linked or result.get('candidates') or result.get('conflicts') else 'disabled')
    def link():
        filename=filedialog.askopenfilename(parent=win,title=tr('选择一个 Codex 对话文件'),initialdir=str(Path.home()/'.codex/sessions'),
                                            filetypes=[('Codex JSONL','*.jsonl')])
        if not filename:return
        args=['--link',filename]
        if history.get():args.append('--history')
        results=queue.Queue()
        def work():
            try:results.put(query(*args))
            except Exception:results.put(None)
        def poll():
            if not win.winfo_exists():return
            try:result=results.get_nowait()
            except queue.Empty:return win.after(120,poll)
            win.protocol('WM_DELETE_WINDOW',win.destroy)
            show(result or query())
            if result is None:messagebox.showerror('TrailHistory',tr('无法核对。请检查选定对话、项目目录和来源设置。'),parent=win)
        for control in (previous,choose,clear):control.configure(state='disabled')
        win.protocol('WM_DELETE_WINDOW',lambda:status.set(tr('请等待当前操作完成。')))
        status.set(tr('正在核对…'))
        threading.Thread(target=work,daemon=True).start()
        win.after(120,poll)
    def forget():
        if messagebox.askyesno(tr('断开并清除候选'),tr('仅删除此项目的对话关联和候选索引。保留原始对话和 Git 历史。'),parent=win,default='no'):
            history.set(False)
            show(query('--forget'))
    choose=ttk.Button(box,text=tr('选择一个 Codex 对话文件'),command=link)
    choose.pack(fill='x',pady=4)
    clear=ttk.Button(box,text=tr('断开并清除候选'),command=forget)
    clear.pack(fill='x',pady=4)
    if 'codex' not in row['hooks'] or row['state']=='paused':
        ttk.Label(box,text=tr('关联前请先开启此项目的 Codex 接入并继续留档。'),wraplength=480).pack(anchor='w',pady=6)
    show(state)
