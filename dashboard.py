"""Desktop project controls. Only the CLI may change project state."""
import json,queue,re,threading,time

CLIENT_CONSENT='可选接入 · 记录所选客户端的工具事件。提示词按项目设置记录。'
CLIENT_NOTE='Kimi 和 ZCode 仅从启用后读取本项目事件。'
PROMPT_NOTICE='关闭提示词记录会暂停本项目的会话清洗和草稿发送。重新开启后，关闭期间收到的会话不会自动恢复为可分享。'
STORAGE_PAUSED='本地存储达上限 · 源码留档暂停'

def capture_rows(base,optional,extensions):
    """Filter the initial top-level preview without probing the filesystem again."""
    if not extensions:return base
    return sorted(base+[(name,False) for name,suffix in optional.items() if suffix in extensions])

def capture_args(prompts,extensions):
    return ([] if prompts else ['--no-prompts'])+['--extension='+ext for ext in extensions]

class CapturePicker:
    """Shared by the installer and Add Project. Never auto-select an optional file."""
    def __init__(self,parent,listing,tr,scope,changed=None,enabled=True):
        import tkinter as tk
        from tkinter import ttk
        self.listing=listing
        self.changed=changed
        self.rows=[]
        self.base=[]
        self.optional={}
        self.prompts=tk.BooleanVar(parent,value=True)
        self.types={}
        if not enabled:return
        box=ttk.Frame(parent)
        box.pack(fill='x',pady=(2,3))
        bar=ttk.Frame(box)
        bar.pack(fill='x')
        notice=ttk.Label(box,text=tr(PROMPT_NOTICE),style='Small.TLabel',wraplength=540)
        notice.original=PROMPT_NOTICE
        def explain():
            if self.prompts.get():notice.pack_forget()
            else:notice.pack(anchor='w',padx=4,pady=(2,0))
        check=ttk.Checkbutton(bar,text=tr('记录筛查后的提示词'),variable=self.prompts,command=explain)
        check.original='记录筛查后的提示词'
        check.pack(side='left',padx=(0,10))
        button=ttk.Menubutton(bar,text=tr('更多文件类型'))
        button.original='更多文件类型'
        button.pack(side='left')
        menu=tk.Menu(button,tearoff=False)
        button.configure(menu=menu)
        self.summary=ttk.Label(bar,style='Small.TLabel')
        self.summary.pack(side='left',padx=5)
        for suffix in scope.OPTIONAL_SUFFIXES:
            flag=tk.BooleanVar(bar,value=False)
            self.types[suffix]=flag
            menu.add_checkbutton(label=suffix,variable=flag,command=self.refresh)
    def extensions(self):
        return [suffix for suffix,flag in self.types.items() if flag.get()]
    def picked(self):
        return [self.rows[i] for i in self.listing.curselection()]
    def load(self,base,optional,recommended):
        self.base,self.optional=base,optional
        self.refresh([base[i] for i in recommended(base)])
    def refresh(self,selected=None):
        picked=set(self.picked() if selected is None else selected)
        extensions=self.extensions()
        if self.types:self.summary.configure(text='  '.join(extensions))
        self.rows=capture_rows(self.base,self.optional,extensions)
        self.listing.delete(0,'end')
        for i,(name,folder) in enumerate(self.rows):
            self.listing.insert('end',name+('/' if folder else ''))
            if (name,folder) in picked:self.listing.selection_set(i)
        if self.changed:self.changed()
    def args(self):
        return capture_args(self.prompts.get(),self.extensions())

def client_choices(parent,tr,catalog,optional=True):
    """One opt-in layout for first install and subsequent projects."""
    import tkinter as tk
    from tkinter import ttk
    flags={}
    def note(key):
        item=ttk.Label(parent,text=tr(key),style='Small.TLabel',wraplength=600)
        item.original=key
        item.pack(anchor='w',padx=4,pady=(3,1))
    note(CLIENT_CONSENT)
    for clients in (catalog.hooks(),catalog.readers() if optional else ()):
        if not clients:continue
        bar=ttk.Frame(parent)
        bar.pack(fill='x')
        for pos,key in enumerate(clients):
            spec=catalog.CLIENTS[key]
            title=spec.option or spec.title
            flags[key]=tk.BooleanVar(bar,value=False)
            widget=ttk.Checkbutton(bar,text=tr(title),variable=flags[key])
            widget.original=title
            widget.grid(row=pos//3,column=pos%3,sticky='w',padx=(0,8))
    if optional:note(CLIENT_NOTE)
    return flags

def client_notice(selected,tr,catalog):
    from tkinter import messagebox
    if set(selected).intersection(catalog.hooks()):
        messagebox.showinfo(tr('客户端接入'),tr('请在客户端审阅项目钩子，按提示授权并重新打开项目。'))

def clients_panel(parent,row,run,cli,tr,refresh,catalog):
    """Read only the project status supplied by the manager, never client profiles."""
    import tkinter as tk
    from tkinter import ttk
    win,box=modal(parent,tr('项目客户端'))
    def note(text):
        ttk.Label(box,text=text,style='Small.TLabel',wraplength=520,justify='left').pack(anchor='w',pady=4)
    ttk.Label(box,text=row['name']+'   ·   '+tr('私有同步' if row['sync'] else '仅本地')).pack(anchor='w',pady=(0,4))
    if 'optionalClients' not in row:
        if 'sources' in row:note(tr('已开启可选客户端读取' if row['sources'] else '已关闭可选客户端读取'))
        note(tr('请先升级 TrailHistory，然后再分别选择客户端。'))
        ttk.Button(box,text=tr('关闭'),command=win.destroy).pack(anchor='e')
        return win
    enabled=set(row['optionalClients'])
    seen=row.get('clientEvents',{})
    if 'hooks' in row:
        names=[catalog.CLIENTS[k].title if k in catalog.CLIENTS else k for k in row['hooks']]
        note(tr('项目钩子（此处只读）')+'  ·  '+(', '.join(names) or tr('未启用')))
    note(tr('下方开关只管理可选客户端。最近事件仅表示曾收到数据。'))
    if 'promptRecording' in row:note(tr('提示词记录已开启' if row['promptRecording'] else '提示词记录已关闭'))
    if row.get('promptRecording') is False:note(tr(PROMPT_NOTICE))
    if row['sync']:note(tr('本项目已开启私有同步，留档中的提示词也会同步。'))
    note(tr(CLIENT_NOTE))
    opts={}
    def event(key,label):
        if key not in enabled:return tr('未启用')
        when=seen.get(label)
        return time.strftime('%m-%d %H:%M',time.localtime(when)) if when else tr('尚无事件')
    def changes():
        return [arg for k,v in opts.items() if v.get()!=(k in enabled)
                for arg in ('--enable' if v.get() else '--disable',k)]
    def update():
        submit.configure(state='normal' if changes() else 'disabled')
    table=ttk.Frame(box,style='Paper.TFrame',padding=(8,8))
    table.pack(fill='x',pady=(6,8))
    table.columnconfigure(0,weight=1)
    # Bridge setup is CLI-only. Existing grants must remain visible and revocable.
    visible=[key for key in catalog.optional() if not catalog.CLIENTS[key].bridge or key in enabled]
    for i,key in enumerate(visible):
        spec=catalog.CLIENTS[key]
        title=spec.option or spec.title
        opts[key]=tk.BooleanVar(table,value=key in enabled)
        caption=tr(title)+(' · '+tr('仅可停用') if spec.bridge else '')
        ttk.Checkbutton(table,text=caption,variable=opts[key],command=update).grid(row=i,column=0,sticky='ew',pady=2)
        text='\n'.join(tr(surface or '最近事件')+'  '+event(key,label)
                       for label,surface in catalog.surfaces(key))
        ttk.Label(table,text=text,style='Meta.TLabel').grid(row=i,column=1,sticky='w',padx=(12,4))
    def save():
        args=changes()
        if not args:return
        submit.configure(state='disabled')
        try:run(cli,'--project',row['name'],'clients',*args)
        except Exception:
            update()
            raise
        win.destroy()
        refresh()
    bar=ttk.Frame(box)
    bar.pack(fill='x',pady=(5,0))
    submit=ttk.Button(bar,text=tr('保存更改'),style='Primary.TButton',state='disabled',width=0,command=save)
    submit.pack(side='right')
    ttk.Button(bar,text=tr('取消'),width=0,command=win.destroy).pack(side='right',padx=6)
    return win

def verify_clients(parent,row,run,cli,tr):
    """Compare two explicit, local status checks. Never start or poll a client."""
    from tkinter import ttk
    def query():return json.loads(run(cli,'--project',row['name'],'clients','--check'))
    initial=query()
    win,box=modal(parent,tr('验证接入…'))
    header=ttk.Frame(box)
    header.pack(fill='x')
    ttk.Label(header,text=row['name']).pack(side='left')
    health=ttk.Label(header,style='Small.TLabel')
    health.pack(side='right')
    def note(key):
        ttk.Label(box,text=tr(key),style='Small.TLabel',wraplength=610,justify='left').pack(anchor='w',pady=6)
    note('保持此窗口打开，在目标客户端直接打开这个项目，照常完成一次任务，再点「重新核对」。只检查已启用的入口。')
    if row['sync']:note('本项目已开启私有同步，留档中的提示词也会同步。')
    table=ttk.Frame(box,style='Paper.TFrame',padding=(10,8))
    table.pack(fill='x',pady=(6,5))
    states=dict(configured='钩子已写入',missing='缺少钩子文件',changed='钩子不匹配',index='发现本地索引',
                invalid='无法安全核对',**{'no-index':'未找到默认索引'},bridge='等待桥接事件')
    actions=dict(start='轮次开始',stop='轮次结束',test='测试事件',edit='编辑事件',shell='命令事件',activity='工具事件',tool='工具事件')
    def refresh(result):
        for child in table.winfo_children():child.destroy()
        status=dict(running='后台运行中',offline='后台未响应',paused='已暂停',attention='需要检查')
        health.configure(text=tr(status[result['state']]))
        def cell(i,j,label,style='Paper.TLabel'):
            ttk.Label(table,text=label,style=style).grid(row=i,column=j,sticky='w',padx=(5,14),pady=5)
        for j,key in enumerate(('客户端','本机配置','最近事件','本次核对')):
            cell(0,j,tr(key),'Meta.TLabel')
            table.columnconfigure(j,weight=1)
        if not result['clients']:cell(1,0,tr('未启用'))
        for i,(key,data) in enumerate(result['clients'].items(),1):
            name=data.get('title') or key
            surface=data.get('surface')
            if surface:name+=' · '+tr(surface)
            elif data['mode'] in ('cli','desktop/IDE'):
                name+=' · '+('CLI' if data['mode']=='cli' else tr('桌面')+'/IDE')
            cell(i,0,name)
            ts=data['received']
            fresh=bool(ts and ts>initial['at'] and (data['occurred'] or 0)>initial['at']
                       and not data['issue'] and data['action'] in actions)
            setup=states.get(data['setup'],'无法安全核对')
            if data['setup']=='bridge' and ts:setup='本次已收到' if fresh else '曾收到桥接事件'
            cell(i,1,tr('读取异常' if data['issue'] else setup),'Meta.TLabel')
            event=time.strftime('%m-%d %H:%M:%S',time.localtime(ts)) if ts else tr('尚无事件')
            cell(i,2,event,'Meta.TLabel')
            cell(i,3,('●  '+tr(actions[data['action']]) if fresh else tr('待新事件')),
                 'Status.TLabel' if fresh else 'Meta.TLabel')
    refresh(initial)
    note('只确认本项目收到了哪种事件。索引存在、旧记录和文件改动都不能证明客户端已接通。ZCode 与 DeepSeek 的桌面和 CLI 可能共用入口。')
    note('没有新事件时，先检查项目钩子授权、DeepSeek 配置和后台状态。Kimi 与 ZCode 的本地读取可能延迟。')
    bar=ttk.Frame(box)
    bar.pack(fill='x',pady=(6,0))
    ttk.Label(bar,text=tr('开始核对')+'   '+time.strftime('%H:%M:%S',time.localtime(initial['at'])),style='Small.TLabel').pack(side='left')
    ttk.Button(bar,text=tr('重新核对'),style='Primary.TButton',command=lambda:refresh(query())).pack(side='right')
    ttk.Button(bar,text=tr('关闭'),command=win.destroy).pack(side='right',padx=6)
    return win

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
        ('#151c2a','#20293b','#f8faff','#c6d2e7','#647693','#2c5275','#425776','#99e8df') if dark else
        ('#eff3f8','#ffffff','#13233e','#40526c','#7488a4','#d5e9ff','#dfedfc','#085e60'))
    control='#303e55' if dark else '#f2f6fb'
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
    skin.configure('Meta.TLabel',background=paper,foreground=quiet,font=face)
    skin.configure('Group.TLabel',background=paper,foreground=ink,font=(family,unit+1,'bold'))
    skin.configure('Small.TLabel',background=page,foreground=quiet,font=(family,unit-1))
    skin.configure('Section.TLabel',background=page,foreground=ink,font=(family,unit+3,'bold'))
    skin.configure('Status.TLabel',background=paper,foreground=focus,font=(family,unit,'bold'))
    skin.configure('Warning.Status.TLabel',foreground='#ffca79' if dark else '#894500')
    skin.configure('Inactive.Status.TLabel',foreground=quiet)
    skin.configure('TButton',padding=(10,7),relief='raised',borderwidth=1,background=control,foreground=ink,
                   bordercolor=line,lightcolor=control,darkcolor=control)
    skin.map('TButton',background=[('pressed',active),('active',hover)],foreground=[('disabled',quiet)],
             bordercolor=[('focus',focus)],lightcolor=[('active',hover)],darkcolor=[('active',hover)])
    skin.configure('Primary.TButton',background='#2458ac',foreground='#ffffff',bordercolor='#2458ac',
                   lightcolor='#2458ac',darkcolor='#2458ac',font=(family,unit,'bold'),padding=(14,9))
    skin.map('Primary.TButton',**{key:[('disabled',control),('pressed','#153e84'),('active','#1a498e')]
            for key in ('background','lightcolor','darkcolor','bordercolor')})
    skin.configure('Quiet.TButton',background=page,bordercolor=page,lightcolor=page,darkcolor=page,foreground=quiet)
    skin.configure('Risk.TButton',foreground='#ffafa9' if dark else '#a63432')
    skin.configure('Share.TButton',foreground='#b0daff' if dark else '#154f99',font=(family,unit,'bold'))
    skin.configure('Inline.TButton',padding=(8,3),background=paper,foreground='#afd9ff' if dark else '#154f99',
                   bordercolor=paper,lightcolor=paper,darkcolor=paper,font=(family,unit,'bold'))
    # Clam has its own light backgrounds for read-only and disabled fields.
    skin.configure('TEntry',insertcolor=ink)
    skin.map('TEntry',fieldbackground=[('disabled',paper),('readonly',paper)],
             foreground=[('disabled',quiet),('readonly',ink)])
    skin.configure('TCombobox',arrowcolor=ink,arrowsize=12,padding=6,borderwidth=1,insertcolor=ink)
    skin.map('TCombobox',fieldbackground=[('disabled',paper),('readonly',paper)],
             foreground=[('disabled',quiet),('readonly',ink)],background=[('pressed',active),('active',hover)],
             arrowcolor=[('disabled',quiet)],
             selectforeground=[('readonly',ink)],selectbackground=[('readonly',paper)])
    skin.configure('TCheckbutton',padding=(4,3))
    skin.map('TCheckbutton',background=[('active',hover)])
    skin.configure('TNotebook',background=paper,tabmargins=(0,0,0,0),borderwidth=0)
    skin.configure('TNotebook.Tab',padding=(13,9),background=paper,foreground=quiet,borderwidth=0)
    skin.map('TNotebook.Tab',background=[('selected',active),('active',hover)],
             foreground=[('selected',ink)],lightcolor=[('selected',active)],darkcolor=[('selected',active)])
    # Clam's default selected-tab padding overrides the base padding and
    # shifts the label down. Keep all three hit targets the same height.
    skin.layout('Manager.TNotebook',[('Notebook.client',{'sticky':'nswe'})])
    skin.configure('Manager.TNotebook',background=paper,bordercolor=paper,lightcolor=paper,darkcolor=paper)
    skin.configure('Manager.TNotebook.Tab',padding=(14,8),font=(family,unit,'bold'),
                   background=control,foreground=quiet,bordercolor=paper,lightcolor=control,darkcolor=control)
    skin.map('Manager.TNotebook.Tab',padding=[('selected',(14,8))],expand=[('selected',(0,0,0,0))],
             foreground=[('selected','#ffffff'),('active',ink)],
             **{key:[('selected','#2458ac'),('active',hover)] for key in ('background','lightcolor','darkcolor')})
    # Clam sets a separate white row background even when the empty field is dark.
    # Set both halves of every state together, including an unfocused selection.
    selection='#3173ce' if dark else '#2458ac'
    skin.configure('Treeview',background=paper,fieldbackground=paper,stripedbackground=paper,foreground=ink)
    skin.map('Treeview',background=[('disabled',paper),('selected',selection),('background',selection)],
             foreground=[('disabled',quiet),('selected','#ffffff'),('background','#ffffff')])
    skin.configure('Nav.Treeview',rowheight=39,fieldbackground=page,background=page,foreground=ink,
                   borderwidth=0,font=(family,unit,'bold'),relief='flat')
    skin.map('Nav.Treeview',background=[('selected',active)],foreground=[('selected',ink)])
    skin.layout('Nav.Treeview',[('Treeview.treearea',{'sticky':'nswe'})])
    skin.configure('Vertical.TScrollbar',arrowsize=10,width=10)
    window.configure(background=page)
    for option,color in (('background',paper),('foreground',ink),('insertBackground',ink),
                         ('selectBackground',selection),('selectForeground','#ffffff'),
                         ('inactiveSelectBackground',selection)):
        window.option_add('*Text.'+option,color)
    window.option_add('*Listbox.background',paper)
    window.option_add('*Listbox.foreground',ink)
    window.option_add('*Listbox.selectBackground',selection)
    window.option_add('*Listbox.selectForeground','#ffffff')
    window.option_add('*Listbox.font',face)
    window.trail_icons=[tk.PhotoImage(data=base64.b64encode(art.png(n))) for n in (32,48,128)]
    return paper

def project_status(row,states):
    if row['state']=='attention' and row.get('storageBlocked'):
        protection=row.get('protection') or {}
        if protection.get('issue') or protection.get('unread'):return '请检查文件保护'
        if row.get('rootUnavailable'):return '原项目目录不可用'
        return STORAGE_PAUSED
    return states[row['state']]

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
        title=row.get('displayTitle') or Path(row['root']).name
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
        if tree.instate(['disabled']):
            if tree.selection()!=(current,):tree.selection_set(current)
            return
        selection=tree.selection()
        if selection and selection[0]!=current:select(selection[0])
    tree.bind('<<TreeviewSelect>>',change)
    body=ttk.Frame(parent,style='Paper.TFrame',padding=(20,16,20,10))
    body.pack(side='left',fill='both',expand=True)
    row=rows[current]
    name=row.get('displayTitle') or Path(row['root']).name
    headline=ttk.Frame(body,style='Paper.TFrame')
    headline.pack(fill='x')
    state=row['state']
    style=('Status.TLabel' if state=='running' else
           'Inactive.Status.TLabel' if state in ('paused','archived') else 'Warning.Status.TLabel')
    ttk.Label(headline,text='●  '+tr(project_status(row,states)),style=style,wraplength=370).pack(side='right',padx=(10,0))
    ttk.Label(headline,text=name,style='Name.TLabel').pack(side='left',fill='x',expand=True)
    change=row.get('lastChange')
    meta=tr('文件数')+'  '+str(row['files'])+'    ·    '+tr('私有同步' if row['sync'] else '仅本地')
    if row.get('promptRecording') is False:meta+='    ·    '+tr('提示词记录已关闭')
    if change and (not row.get('captureBlocked') or row.get('isolated')):meta+='    ·    '+tr('最近留档')+'  '+time.strftime('%m-%d %H:%M',time.localtime(change))
    ttk.Label(body,text=meta,style='Meta.TLabel').pack(anchor='w',pady=(6,0))
    return controls,body

def toolbar(parent,primary,secondary):
    """Use content-sized actions, with a separate right group for recording controls."""
    from tkinter import ttk
    bar=ttk.Frame(parent,style='Paper.TFrame')
    bar.pack(fill='x',pady=(13,14))
    groups=[]
    controls={}
    for group in (primary,secondary):
        if not group:continue
        box=ttk.Frame(bar,style='Paper.TFrame')
        for i,(title,fn,style) in enumerate(group):
            controls[fn]=ttk.Button(box,text=title,command=fn,style=style,width=0)
            controls[fn].pack(side='left',padx=(7 if i else 0,0),fill='y')
        groups.append(box)
    groups[0].grid(row=0,column=0,sticky='nsw')
    bar.columnconfigure(0,weight=1)
    if len(groups)>1:
        groups[1].grid(row=0,column=1,sticky='nse')
        def arrange(event):
            small=event.width<sum(g.winfo_reqwidth() for g in groups)+16
            groups[1].grid_configure(row=int(small),column=int(not small),sticky='nsw' if small else 'nse',pady=(6 if small else 0,0))
        bar.bind('<Configure>',arrange)
    return controls

def action_group(parent,title,items,*,info='',shortcut=None):
    """One caption, optional project metadata, and a stable pair of columns."""
    from tkinter import ttk
    # Share the grid, even when the title or one button is considerably wider.
    row=parent.grid_size()[1]
    parent.columnconfigure((0,1),weight=1,uniform='actions')
    header=ttk.Frame(parent,style='Paper.TFrame')
    header.grid(column=0,row=row,columnspan=2,sticky='ew',pady=(0,5))
    ttk.Label(header,text=title,style='Group.TLabel').pack(side='left')
    if shortcut:
        text,fn=shortcut
        ttk.Button(header,text=text,command=fn,style='Inline.TButton',width=0).pack(side='right')
    if info:ttk.Label(header,text=info,style='Meta.TLabel',anchor='e').pack(side='right',padx=(10,1))
    for i,(text,fn) in enumerate(items):
        ttk.Button(parent,text=text,command=fn,width=0).grid(row=row+1,column=i,sticky='ew',padx=(5*i,5*(1-i)),pady=(0,10))

def sections(parent,tr,tab):
    from tkinter import ttk
    tabs=ttk.Notebook(parent,style='Manager.TNotebook')
    tabs.pack(fill='both',expand=True)
    panels=[]
    for text in ('项目与会话','导出与还原','设置'):
        box=ttk.Frame(tabs,style='Paper.TFrame',padding=(0,14,0,0))
        tabs.add(box,text=tr(text))
        panels.append(box)
    tabs.select(tab[0])
    def selected(_):
        if tabs.winfo_exists():tab[0]=tabs.index('current')
    tabs.bind('<<NotebookTabChanged>>',selected)
    return panels

def scroll_form(parent,padding=12):
    """Keep long forms reachable at large font sizes and on short displays."""
    import tkinter as tk
    from tkinter import ttk
    style=ttk.Style(parent)
    canvas=tk.Canvas(parent,highlightthickness=0,borderwidth=0,width=1,height=1,
                     background=style.lookup('TFrame','background'),yscrollincrement=1)
    bar=ttk.Scrollbar(parent,command=canvas.yview)
    canvas.configure(yscrollcommand=bar.set)
    canvas.pack(fill='both',expand=True)
    body=ttk.Frame(canvas,padding=padding)
    item=canvas.create_window(0,0,anchor='nw',window=body)
    def fit(event):
        width=body.winfo_reqwidth()
        height=body.winfo_reqheight()
        canvas.configure(width=min(width,parent.winfo_screenwidth()-60),
                         height=min(height,parent.winfo_screenheight()-140))
        visible=canvas.winfo_height()
        # Let Tk propagate height changes (e.g. a cleaning job adds a progress row).
        canvas.itemconfigure(item,width=canvas.winfo_width())
        canvas.configure(scrollregion=(0,0,canvas.winfo_width(),height))
        if height>visible:
            if not bar.winfo_manager():bar.pack(side='right',fill='y',before=canvas)
        elif bar.winfo_manager():bar.pack_forget()
    def scroll(event):
        if not bar.winfo_ismapped() or not str(event.widget).startswith(str(body)) or isinstance(event.widget,str):return
        if event.widget.winfo_class() in ('Text','Listbox','Treeview','TCombobox'):return
        if event.type==tk.EventType.FocusIn:
            top=event.widget.winfo_rooty()-canvas.winfo_rooty()
            bottom=top+event.widget.winfo_height()-canvas.winfo_height()
            distance=min(top,0) or max(0,bottom)
        else:distance=-44 if event.num==4 or event.delta>0 else 44
        if distance:canvas.yview_scroll(distance,'units')
    body.bind('<Configure>',fit)
    canvas.bind('<Configure>',fit)
    for key in ('<MouseWheel>','<Button-4>','<Button-5>','<FocusIn>'):
        parent.winfo_toplevel().bind(key,scroll,add='+')
    return body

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

def update_panel(parent,base,updater,tr,refresh,*,custom=False):
    """An optional, dismissible lookup. Only a separate click can start installation."""
    import webbrowser
    from tkinter import ttk,messagebox
    cfg,build=updater.installed(base)
    current=cfg['version']
    win,box=modal(parent,tr('检查更新'))
    ttk.Label(box,text=tr('当前版本')+'   v'+current+'  ·  build '+str(build)).pack(anchor='w')
    status=ttk.Label(box,text=tr('正在查询 GitHub 发布列表…'),wraplength=440,justify='left')
    status.pack(fill='x',pady=(12,6))
    hint=ttk.Label(box,text=tr('仅检查版本，不会下载或安装更新。'),style='Small.TLabel',wraplength=440,justify='left')
    hint.pack(fill='x',pady=(0,16))
    controls=ttk.Frame(box)
    controls.pack(fill='x')
    close=ttk.Button(controls,text=tr('关闭'),command=win.destroy)
    close.pack(side='right')
    close.focus_set()
    results=queue.SimpleQueue()
    def check():
        try:results.put(updater.check(base))
        except Exception:results.put(False)
    def show_result():
        try:item=results.get_nowait()
        except queue.Empty:return win.after(80,show_result)
        if item is False:
            status.configure(text=tr('无法检查更新，请稍后重试。'))
            return
        if item is None:
            status.configure(text=tr('没有发现更高的兼容版本。'))
            return
        title='v'+item.target+('  ·  build '+str(item.build) if item.build else '')
        status.configure(text=tr('可用版本')+'   '+title)
        close.configure(text=tr('稍后'))
        ttk.Button(controls,text=tr('查看更新说明'),command=lambda:webbrowser.open(item.page)).pack(side='left',padx=(0,8))
        if custom or item.build is not None:
            hint.configure(text=tr('此版本需手动更新。请打开发布页，选择适合你的完整安装包。'))
            return
        warning=tr('安装会暂时停止留档，保留历史和设置。请在当前任务完成后再安装。')
        hint.configure(text=warning)
        def apply():
            if not messagebox.askyesno(tr('安装更新'),title+'\n\n'+warning,parent=win,default='no'):return
            def done():
                win.destroy()
                messagebox.showinfo(tr('升级完成'),'TrailHistory '+title,parent=parent)
                refresh()
            def install():
                try:updater.install_checked(base,item)
                except Exception:raise RuntimeError(tr('更新未完成。请重新检查版本，或用完整安装包检查安装状态。')) from None
            run_setup(win,install_button,tr,install,done,progress='正在安装更新…')
        install_button=ttk.Button(controls,text=tr('安装更新'),command=apply)
        install_button.pack(side='left',padx=(0,8))
    threading.Thread(target=check,daemon=True).start()
    win.after(80,show_result)
    return win

def storage_summary(info,tr):
    used=f"{info['usedBytes']/1048576:.2f}"
    limit=info['limitMiB']
    if limit is None:return tr('已用 {used} MiB · 未设本地上限').format(used=used)
    total=tr('已用 {used} MiB · 本地上限 {limit} MiB').format(used=used,limit=limit)
    if not info['storageBlocked']:return total+'\n\n'+tr('本地存储未达上限。')
    return total+'\n\n'+tr(STORAGE_PAUSED)+'\n'+tr('请将已核对的导出文件移出留档目录，再点「重新核对」。仍可将独立报告导出到留档目录外。')

def storage_panel(parent,name,archive,run,cli,tr,refresh):
    """Only an explicit check measures this archive. Never compact or prune here."""
    import subprocess
    from tkinter import ttk
    win,box=modal(parent,tr('检查存储…'))
    ttk.Label(box,text=tr('项目')+'  ·  '+name,wraplength=460).pack(anchor='w')
    ttk.Label(box,text=tr('留档目录')+'  ·  '+str(archive),wraplength=460,style='Small.TLabel').pack(anchor='w',pady=(4,0))
    summary=ttk.Label(box,wraplength=460,justify='left')
    summary.pack(fill='x',pady=12)
    ttk.Label(box,text=tr('检查只更新用量和存储状态，不会删除或压缩文件。'),style='Small.TLabel',
              wraplength=460).pack(anchor='w',pady=(0,12))
    def check():
        info=None
        def work():
            nonlocal info
            try:info=json.loads(run(cli,'--project',name,'storage','--json',timeout=55))
            except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired):pass
        def done():
            if info is None:
                summary.configure(text=tr('无法检查存储。请稍后重试。'))
                return
            summary.configure(text=storage_summary(info,tr))
            refresh()
        summary.configure(text=tr('正在核对…'))
        run_setup(win,again,tr,work,done,progress='正在核对…')
    again=ttk.Button(box,text=tr('重新核对'),command=check)
    again.pack(side='right')
    ttk.Button(box,text=tr('关闭'),command=win.destroy).pack(side='right',padx=8)
    check()
    return win

def privacy_panel(parent,row,run,cli,tr):
    """The overview has no filenames. Only this explicit action requests a location."""
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText
    result=json.loads(run(cli,'--project',row['name'],'privacy','--locate','--json'))
    win,box=modal(parent,tr('查看拦截位置…'))
    states={'clear':'拦截已解除。','changed':'待保存的文件已变化，请刷新项目。','paused':'项目已暂停，未读取源码。',
            'blocked':'本次变动未入档','scanner':'外部扫描器已拦截，未保存匹配内容或位置。','unavailable':'无法安全核对'}
    kinds={'home':'本机路径','email':'电子邮件地址','url_userinfo':'网址中疑似含登录信息',
           'phone':'电话号码','secret':'疑似凭据','binary':'编码或二进制数据',
           'personal':'个人资料','account':'本机账户名','filename':'文件名含敏感内容','scanner':'Gitleaks'}
    isolated=result.get('isolated',row.get('isolated',0))
    text=tr(states[result['state']])
    if isolated and result['state']=='blocked':
        text=tr('部分留档 · 已隔离 {count} 个文件').format(count=isolated)
    ttk.Label(box,text=text,wraplength=500).pack(anchor='w')
    if isolated and result['state'] in ('blocked','scanner'):
        ttk.Label(box,text=tr('已隔离文件的新内容未入档，历史版本仍保留。'),wraplength=500).pack(anchor='w',pady=4)
    if result['state']=='blocked':
        stats=tr('待保存 {pending} 个文件，已核对 {checked} 个新增或修改的文件。').format(**result)
        ttk.Label(box,text=stats,style='Small.TLabel',wraplength=500).pack(anchor='w',pady=5)
        table=ScrolledText(box,width=62,height=10,wrap='char',exportselection=False)
        for item in result['findings']:
            position=(item['file'] or tr('名称已隐藏'))+('   #'+str(item['line']) if item['line'] else '')
            table.insert('end',tr(kinds[item['kind']])+'    '+position+'\n')
        if result['truncated']:table.insert('end',tr('只显示前 100 处。'))
        if not result['findings']:table.insert('end',tr('无法安全核对'))
        table.configure(state='disabled')
        table.pack(fill='both',expand=True,pady=6)
    ttk.Label(box,text=tr('只在本机显示位置。请用相对路径或环境变量替代敏感值。保存后后台会按原规则重试。'),
              wraplength=500,style='Small.TLabel').pack(anchor='w',pady=5)
    ttk.Button(box,text=tr('关闭'),command=win.destroy).pack(anchor='e')
    return win

def step_numbers(ids):
    sample=', '.join('#'+str(n) for n in ids[:12])
    return '  '+sample+(' …' if len(ids)>12 else '') if ids else '  —'

def capture_notes(data,tr):
    """Preview numbers are archive positions. Verification numbers are local to the report."""
    if data.get('capture')=='unknown':return tr('这个报告的留档完整性未知。')
    if data.get('capture')!='partial':return ''
    notes=[]
    if data.get('base_capture')=='partial':notes.append(tr('基线仅部分留档'))
    if data.get('partial_steps'):notes.append(tr('部分快照')+step_numbers(data['partial_steps']))
    notes.append(tr('部分文件可能缺失或保留旧版。'))
    if data.get('materialized'):
        if data.get('selected_capture')=='partial':notes.append(tr('还原的是部分快照。'))
        elif data.get('selected_capture')=='complete':notes.append(tr('还原的快照在留档范围内完整。'))
    return '\n'.join(notes)

def preview_panel(parent,row,run,cli,tr):
    """No file writes. Show project step numbers rather than leaking context across tasks."""
    from tkinter import ttk
    tasks=json.loads(run(cli,'--project',row['name'],'tasks','--json'))['tasks']
    win,box=modal(parent,tr('任务导出预览…'))
    ttk.Label(box,text=tr('只读预览，不会生成文件或读取原始会话。'),wraplength=510).pack(anchor='w')
    labels=[f"T{i:02}    #{t['steps'][0]}–{t['steps'][-1]}    "+' / '.join(t['clients']) for i,t in enumerate(tasks,1)]
    picker=ttk.Combobox(box,width=48,values=labels,state='readonly')
    picker.pack(fill='x',pady=9)
    details=ttk.Label(box,wraplength=500,justify='left')
    details.pack(fill='x',pady=6)
    def render(_=None):
        i=picker.current()
        if not 0<=i<len(tasks):return
        details.configure(text='')
        data=json.loads(run(cli,'--project',row['name'],'report','--task',tasks[i]['id'],'--preview'))
        lines=[tr(k)+step_numbers(data[v]) for k,v in [('所选步骤','steps'),('隐藏步骤','hidden'),('省略补丁','omitted')]]
        if notes:=capture_notes(data,tr):lines.append(notes)
        if not data['standalone_possible']:lines.append(tr('有缺口，无法独立重放。'))
        elif data.get('capture')=='partial':lines.append(tr('步骤连续，仅可重放已留档的源码。尚未实际重放。'))
        else:lines.append(tr('范围连续，尚未实际重放。'))
        details.configure(text='\n\n'.join(lines))
    if tasks:
        picker.current(len(tasks)-1)
        render()
        picker.bind('<<ComboboxSelected>>',render)
    else:details.configure(text=tr('没有可归组的任务。'))
    ttk.Label(box,text=tr('预览只列步骤。完整报告包含其他任务，独立报告还会包含项目基线。'),
              style='Small.TLabel',wraplength=500).pack(anchor='w',pady=6)
    ttk.Button(box,text=tr('关闭'),command=win.destroy).pack(anchor='e')
    return win

def run_setup(parent,button,tr,work,done,*,progress='正在检查源码并创建本地基线…'):
    """Keep the event loop live. Freeze choices and keep the window until the write ends."""
    from tkinter import ttk
    if button.instate(['disabled']):return
    # Show progress in the existing button without stealing focus.
    root=parent.winfo_toplevel()
    widgets=[]
    def freeze(container):
        for child in container.winfo_children():
            if child.winfo_toplevel()!=root:continue
            if child.winfo_class()=='Listbox':
                if child.cget('state')=='normal':
                    widgets.append(child)
                    child.configure(state='disabled')
            elif isinstance(child,ttk.Widget) and not isinstance(child,(ttk.Frame,ttk.Label)):
                if not child.instate(['disabled']):
                    widgets.append(child)
                    child.state(['disabled'])
            freeze(child)
    previous=root.protocol('WM_DELETE_WINDOW')
    close=root.register(lambda:root.bell())
    root.tk.call('wm','protocol',root._w,'WM_DELETE_WINDOW',close)
    freeze(root)
    title=button.cget('text')
    button.configure(text=tr(progress))
    results=queue.SimpleQueue()
    def run():
        try:work()
        except Exception as exc:results.put(exc)
        else:results.put(None)
    def poll():
        try:error=results.get_nowait()
        except queue.Empty:
            root.after(70,poll)
            return
        root.tk.call('wm','protocol',root._w,'WM_DELETE_WINDOW',previous)
        root.deletecommand(close)
        for widget in widgets:
            if not widget.winfo_exists():continue
            if isinstance(widget,ttk.Widget):widget.state(['!disabled'])
            else:widget.configure(state='normal')
        button.configure(text=title)
        if error:
            msg=str(error)
            if 'Retry using the original project folder' in msg:
                raise ValueError(tr('上次添加未完成。请用原来的项目短名、文件夹、记录范围和客户端权限重试，并核对提示词开关。'))
            if 'Project name in use' in msg:raise ValueError(tr('请使用未占用的小写项目短名。'))
            if 'The project or scope type changed' in msg:raise ValueError(tr('项目或所选范围已改变，请重新选择。'))
            if 'Choose an empty source directory' in msg:
                import ast
                tail=msg.rpartition('one with eligible files: ')[2].strip()
                try:name=ast.literal_eval(tail) if tail[:1] in ("'",'"') else ''
                except (SyntaxError,ValueError):name=''
                target=' '.join(name.split()) if isinstance(name,str) else ''
                raise ValueError(tr('所选项没有可记录的文件，请取消勾选该项或检查文件类型。')+('  '+target if target else ''))
            raise error
        done()
    try:threading.Thread(target=run).start()
    except RuntimeError as exc:results.put(exc)
    root.after(70,poll)

def add_panel(parent,root,projects,choices,recommended,scope,run,cli,tr,select,catalog):
    import tkinter as tk
    from tkinter import ttk,messagebox
    stat=root.stat()
    supported='promptRecording' in projects.get('default',{})
    optional={}
    rows=choices(root,optional if supported else None)
    if not rows and not optional:raise ValueError(tr('没有找到可记录的源码，请重新选择。'))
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
    hint='仅记录所选内容。项目钩子需单独勾选，默认关闭。' if rows else '请在「更多文件类型」中选择后缀。'
    ttk.Label(box,text=tr(hint),wraplength=500).pack(anchor='w',pady=4)
    area=ttk.Frame(box)
    area.pack(fill='both',expand=True)
    listing=tk.Listbox(area,selectmode='multiple',exportselection=False,height=7)
    scroll=ttk.Scrollbar(area,command=listing.yview)
    listing.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    listing.pack(side='left',fill='both',expand=True)
    def update_count(event=None):
        submit_button.configure(state='normal' if listing.curselection() else 'disabled')
    picker=CapturePicker(box,listing,tr,scope,update_count,enabled=supported)
    listing.bind('<<ListboxSelect>>',update_count)
    opts=client_choices(box,tr,catalog,'optionalClients' in projects.get('default',{}))
    def submit():
        project=name.get().strip()
        if not re.fullmatch('[a-z][a-z0-9_-]{0,31}',project) or project in projects:
            raise ValueError(tr('请使用未占用的小写项目短名。'))
        picked=picker.picked()
        if not picked:raise ValueError(tr('请至少选择一个源码目录或文件'))
        flags=[k for k,v in opts.items() if v.get()]
        detail=project+'\n'+str(root)+'\n\n'+tr('记录范围')+' · '+str(len(picked))+'\n'
        detail+=', '.join(n+('/' if directory else '') for n,directory in picked[:12])
        if len(picked)>12:detail+=' …'
        if picker.extensions():detail+='\n'+tr('更多文件类型')+' · '+', '.join(picker.extensions())
        detail+='\n'+tr('项目客户端')+' · '+(', '.join(flags) or '—')+'\n'+tr('仅本地')
        if supported:detail+=' · '+tr('提示词记录已开启' if picker.prompts.get() else '提示词记录已关闭')
        if not messagebox.askyesno(tr('确认添加项目'),detail,parent=win,default='no'):return
        stamp=scope.selection_stamp(root,picked,[stat.st_dev,stat.st_ino])
        args=(cli,'projects','add',project,root,'--selection-check',stamp,*('--scope='+n for n,_ in picked),
              *('--'+key for key in flags),*picker.args())
        def done():
            win.destroy()
            select(project)
            client_notice(flags,tr,catalog)
        run_setup(win,submit_button,tr,lambda:run(*args),done)
    submit_button=ttk.Button(box,text=tr('确认添加项目'),command=submit)
    submit_button.pack(fill='x',pady=6)
    picker.load(rows,optional,recommended)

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
        status_label=labels[info['status']]
        if info['client']=='deepseek' and info['status']=='file_only':
            status_label='仅确认文件存在，未核对会话内容'
        status.configure(text=info['client']+'  ·  '+tr(status_label))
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
    ttk.Label(box,text=tr('只关联选定的 Codex 对话，默认比对工具输入和源码补丁。候选仅在本机显示，不导入提示词，不确认作者，不上传。'),
              wraplength=480).pack(anchor='w',pady=10)
    history=tk.BooleanVar(value=False)
    models=tk.BooleanVar(value=False)
    status=tk.StringVar()
    ttk.Label(box,textvariable=status,wraplength=480).pack(anchor='w',pady=6)
    opt=ttk.Checkbutton(box,text=tr('同时核对本轮型号'),variable=models)
    opt.pack(anchor='w',pady=4)
    ttk.Label(box,text=tr('允许读取所选对话的轮次元数据和工具回执编号。仅为补丁匹配的文件保留候选型号，关闭后清除。'),
              wraplength=480).pack(anchor='w')
    previous=ttk.Checkbutton(box,text=tr('同时核对已有快照（最多 4096 条）'),variable=history)
    previous.pack(anchor='w',pady=4)
    def show(result):
        linked=result.get('linked')
        state.update(result,suspended=result.get("suspended",False))
        models.set(bool(result.get('models')))
        history.set(False)
        line=tr('已关联一个对话' if linked else '未选择对话')+'  ·  '+tr('核对 {checked} 条，候选 {candidates} 条，冲突 {conflicts} 条').format(**result)
        if models.get():line+='\n'+tr('有候选型号的文件变动 {count} 条').format(count=result.get('model_files',0))
        status.set(line)
        active='codex' in row['hooks'] and row['state']!='paused'
        choose.configure(state='normal' if active and not linked else 'disabled')
        if state['suspended']:status.set(line+'\n'+tr('范围已变更，原关联暂停。续用只核对之后的补丁。'))
        opt.configure(state='normal' if (active or models.get()) and not state['suspended'] else 'disabled')
        clear.configure(state='normal' if linked or result.get('candidates') or result.get('conflicts') else 'disabled')
        changes()
    def changes():
        linked=state.get('linked')
        updating=linked and models.get()!=bool(state.get('models'))
        previous.configure(state='normal' if (not linked or (updating and models.get())) and
                           'codex' in row['hooks'] and row['state']!='paused' else 'disabled')
        renew=state.get('suspended')
        save.configure(text=tr('续用原关联' if renew else '应用型号设置'),
                       state='normal' if updating or renew and 'codex' in row['hooks'] and row['state']!='paused' else 'disabled')
    def submit(args):
        if history.get() and args[0] in ('--link','--enable-models'):args.append('--history')
        results=queue.Queue()
        def work():
            try:results.put(query(*args))
            except Exception:results.put(None)
        def poll():
            if not win.winfo_exists():return
            try:result=results.get_nowait()
            except queue.Empty:return win.after(120,poll)
            show(result or state)
            if result is None:messagebox.showerror('TrailHistory',tr('无法核对。请检查选定对话、项目目录和来源设置。'),parent=win)
        for control in (previous,opt,choose,clear,save):control.configure(state='disabled')
        status.set(tr('正在核对…'))
        threading.Thread(target=work,daemon=True).start()
        win.after(120,poll)
    def link():
        filename=filedialog.askopenfilename(parent=win,title=tr('选择一个 Codex 对话文件'),initialdir=str(Path.home()/'.codex/sessions'),
                                            filetypes=[('Codex JSONL','*.jsonl')])
        if filename:submit(['--link',filename]+(['--models'] if models.get() else []))
    def forget():
        if messagebox.askyesno(tr('断开并清除候选'),tr('仅删除此项目的对话关联和候选索引。保留原始对话和 Git 历史。'),parent=win,default='no'):
            submit(['--forget'])
    opt.configure(command=changes)
    choose=ttk.Button(box,text=tr('选择一个 Codex 对话文件'),command=link)
    choose.pack(fill='x',pady=4)
    save=ttk.Button(box,text=tr('应用型号设置'),command=lambda:submit(['--renew-scope' if state.get('suspended') else '--enable-models' if models.get() else '--disable-models']))
    save.pack(fill='x',pady=4)
    clear=ttk.Button(box,text=tr('断开并清除候选'),command=forget)
    clear.pack(fill='x',pady=4)
    if 'codex' not in row['hooks'] or row['state']=='paused':
        ttk.Label(box,text=tr('关联前请先开启此项目的 Codex 接入并继续留档。'),wraplength=480).pack(anchor='w',pady=6)
    show(state)
