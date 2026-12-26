"""Desktop project controls. Only the CLI may change project state."""
import json,queue,re,threading

def overview(parent,rows,current,states,tr,select):
    from tkinter import ttk
    box=ttk.Frame(parent)
    box.pack(fill='x',pady=4)
    columns=[('project','项目',135),('state','状态',150),('files','文件数',65),
             ('clients','项目钩子',155),('sync','同步',90)]
    tree=ttk.Treeview(box,columns=[k for k,_,_ in columns],show='headings',selectmode='browse',height=min(5,max(2,len(rows))))
    for k,title,width in columns:
        tree.heading(k,text=tr(title),anchor='w')
        tree.column(k,width=width,minwidth=48,anchor='w')
    for name,row in rows.items():
        tree.insert('','end',iid=name,values=(name,tr(states[row['state']]),row['files'],
                    ' · '.join(row.get('hooks',[])) or '—',tr('私有同步' if row['sync'] else '仅本地')))
    scroll=ttk.Scrollbar(box,command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    tree.pack(side='left',fill='x',expand=True)
    tree.selection_set(current)
    tree.focus(current)
    tree.see(current)
    def change(_):
        selection=tree.selection()
        if selection and selection[0]!=current:select(selection[0])
    tree.bind('<<TreeviewSelect>>',change)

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
