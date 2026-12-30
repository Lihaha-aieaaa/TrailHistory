"""Local history review. State, authentication and deletion belong to the supplied callbacks."""
import secrets,time

def open_panel(window,projects,selected,preview,apply,tr,backend,*,labels=None):
    import tkinter as tk
    from tkinter import ttk
    panel=tk.Toplevel(window)
    panel.title(tr('管理本地记录…'))
    panel.transient(window)
    panel.grab_set()
    panel.columnconfigure(0,weight=1)
    panel.rowconfigure(2,weight=1)
    width=min(750,panel.winfo_screenwidth()-36)
    height=min(640,panel.winfo_screenheight()-95)
    panel.geometry(f'{width}x{height}')
    panel.minsize(min(width,650),min(height,525))
    tight=height<540
    clients,actions,language=labels or ({},{},'zh')
    index={'zh':0,'en':1,'zh-Hant':2}[language]
    heading=ttk.Frame(panel,style='Paper.TFrame',padding=(18,7 if tight else 13))
    heading.grid(row=0,column=0,sticky='ew')
    heading.columnconfigure(1,weight=1)
    ttk.Label(heading,text=tr('本地记录'),style='Name.TLabel').grid(row=0,column=0,sticky='w',padx=(0,14))
    chooser=ttk.Combobox(heading,name='project',state='readonly',values=projects,width=16)
    chooser.grid(row=0,column=1,sticky='ew')
    chooser.set(selected)
    path=tk.StringVar(panel)
    location=ttk.Entry(heading,textvariable=path,state='readonly',width=1)
    location.grid(row=1,column=0,columnspan=3,sticky='ew',pady=(9,0))
    notice=ttk.Label(panel,name='notice',style='Small.TLabel',wraplength=width-52,justify='left')
    notice.grid(row=1,column=0,sticky='ew',padx=20,pady=(9,0))
    body=ttk.Frame(panel,padding=(18,5 if tight else 9,18,8 if tight else 16))
    body.grid(row=2,column=0,sticky='nsew')
    busy=False
    state=None
    reviewed=None
    traces=[]
    def watch(variable,callback):
        traces.append((variable,variable.trace_add('write',callback)))
    def release():
        # Tcl owns these callbacks. Remove them before dropping a full preview.
        for variable,token in traces:variable.trace_remove('write',token)
        traces.clear()
    panel.bind('<Destroy>',lambda event:release() if event.widget==panel else None)
    def button(parent,key,text,command,style='TButton'):
        return ttk.Button(parent,name=key,text=tr(text),command=command,style=style,width=0)
    def note(parent,text,style='Small.TLabel'):
        item=ttk.Label(parent,text=text,wraplength=min(550,width-90),style=style,justify='left')
        item.pack(fill='x',pady=1 if tight else 4)
        return item
    def close(event=None):
        if busy:return
        if reviewed:display(reviewed[2:] if reviewed[2] else None)
        else:panel.destroy()
    def reset():
        nonlocal reviewed
        reviewed=None
        release()
        for widget in body.winfo_children():widget.destroy()
    def refresh(event=None,message=''):
        nonlocal state
        if busy:return
        reset()
        state=None
        path.set('')
        notice.configure(text=tr('正在核对…'))
        panel.update_idletasks()
        name=chooser.get()
        if name in projects:
            try:state=preview(name)
            except (OSError,RuntimeError,ValueError):pass
        display(message=message)
    def row_values(row):
        try:when=time.strftime('%Y-%m-%d  %H:%M:%S',time.localtime(row['time']))
        except (ValueError,OSError,OverflowError):when='—'
        source=clients.get(row['source']) or tr('Codex 后台' if row['source']=='background' else '本地')
        action=actions.get(row['action'])
        label=action[index] if action else tr('清理衔接点' if row['action']=='boundary' else '留档')
        return row['n'],when,source,label
    def display(selection=None,message=''):
        reset()
        project=chooser.get()
        bar=ttk.Frame(body)
        bar.pack(side='bottom',fill='x',pady=(8,0))
        button(bar,'close','关闭',close,'Quiet.TButton').pack(side='left')
        if not state:
            notice.configure(text=tr('无法读取本地记录。请刷新后重试。'))
            return
        path.set(''.join(ch if ch.isprintable() else ascii(ch)[1:-1] for ch in state['project']))
        location.xview_moveto(1)
        count=state['steps']
        size=state['archive_bytes']/1048576
        summary=tr('{n} 步 · 本地留档 {size:.2f} MiB').format(n=count,size=size)
        summary+='    ·    '+tr('清理时间线不会移除加密对话备份。')
        notice.configure(text=(tr(message)+'    ·    ' if message else '')+summary)
        if not backend:note(body,tr('此设备无法验证本人身份，仅可查看记录。'))
        if state['backup']:
            note(body,tr('已有旧版撤销副本，处理后才能分段清理。')+f"    {state['backup_bytes']/1048576:.2f} MiB")
            if state['local'] and backend:
                button(bar,'purge','永久删除撤销副本',lambda:review(project,'purge'),'Risk.TButton').pack(side='right')
                if state['can_undo']:button(bar,'undo','撤销清空',lambda:review(project,'undo')).pack(side='right',padx=8)
                else:note(body,tr('已出现新记录，无法恢复旧副本。'))
            return
        if not count:
            note(body,tr('没有可清理的步骤。'))
            return
        synced=state['synced']
        if synced:note(body,tr('仅能从最早一步开始，至少保留最后一步。这里只检查本机同步记录，不会改动远端。'))
        elif state['local']:note(body,tr('点选一步，按住 Shift 连选，或直接输入起止步骤。'))
        else:note(body,tr('无法确认本地留档或同步状态，仅可查看。'))
        rows=state['rows']
        if len(rows)!=count or any(row['n']!=i for i,row in enumerate(rows,1)):
            note(body,tr('步骤不完整，不能清理。'))
            return
        table=ttk.Frame(body,style='Paper.TFrame')
        table.pack(fill='both',expand=True,pady=(5,10))
        steps=ttk.Treeview(table,name='steps',show='headings',height=5,
                           columns=('n','time','source','action'),selectmode='extended')
        for k,title,w in [('n','步骤',64),('time','本地时间',195),('source','触发来源',125),('action','事件',136)]:
            steps.heading(k,text=tr(title),anchor='w')
            steps.column(k,anchor='w',width=w,minwidth=45)
        scroll=ttk.Scrollbar(table,command=steps.yview)
        steps.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        steps.pack(side='left',fill='both',expand=True)
        for row in rows:steps.insert('','end',iid=str(row['n']),values=row_values(row))
        if not (state['local'] or synced) or not backend or (synced and count==1):return
        bounds=ttk.Frame(body)
        bounds.pack(fill='x')
        first=tk.StringVar(body,'1' if synced else '')
        last=tk.StringVar(body)
        for key,title,var in [('start','起始步',first),('end','结束步',last)]:
            ttk.Label(bounds,text=tr(title)).pack(side='left')
            field=ttk.Entry(bounds,name=key,textvariable=var,width=7)
            field.pack(side='left',padx=(6,15),ipady=3)
            if key=='start' and synced:field.state(['readonly'])
        result=note(body,'')
        current=None
        syncing=False
        def choose(span):
            nonlocal syncing
            syncing=True
            first.set(str(span[0]) if span else '1' if synced else '')
            last.set(str(span[1]) if span else '')
            syncing=False
            edited()
        def edited(*args):
            nonlocal current
            if syncing:return
            lo,hi=first.get(),last.get()
            valid=all(len(s)<=5 and s.isascii() and s.isdecimal() for s in (lo,hi))
            a,b=(int(lo),int(hi)) if valid else (0,0)
            valid=1<=a<=b<=count and (not synced or (a==1 and b<count))
            current=(a,b) if valid else None
            submit.state(['!disabled' if valid else 'disabled'])
            if not synced:prefix.state(['!disabled' if valid else 'disabled'])
            result.configure(text=impact(a,b,count) if valid else tr('请选择有效的连续步骤。' if hi else '尚未选择步骤。'))
            desired=tuple(map(str,range(a,b+1))) if valid else ()
            if steps.selection()!=desired:
                steps.selection_set(desired)
                if valid:steps.see(str(b))
        def picked(event):
            selected=steps.selection()
            if not selected:
                if current:choose(None)
                return
            a,b=int(selected[0]),int(selected[-1])
            if current==(a,b) and len(selected)==b-a+1:return
            if len(selected)!=b-a+1:choose(None)
            else:choose((1 if synced else a,b))
        steps.bind('<<TreeviewSelect>>',picked)
        if not synced:
            prefix=button(bounds,'prefix','从最早到此步',lambda:choose((1,current[1])) if current else None)
            prefix.pack(side='left')
            button(bounds,'all','选中全段',lambda:choose((1,count))).pack(side='right')
        def review_steps():
            if current:review(project,'clear' if current==(1,count) else 'trim',*current)
        submit=button(bar,'review','复核范围…',review_steps,'Primary.TButton')
        submit.pack(side='right')
        watch(first,edited)
        watch(last,edited)
        choose(selection)
        steps.focus_set()
    def impact(a,b,count):
        return tr('第 {a}–{b} 步   ·   移除 {drop} 步   ·   保留 {keep} 步原记录').format(a=a,b=b,drop=b-a+1,keep=count-b+a-1)
    def review(project,op,a=0,b=0):
        nonlocal reviewed
        if busy or reviewed or project!=chooser.get() or not backend:return
        snapshot=state
        reset()
        request=reviewed=(project,op,a,b)
        undo=op=='undo'
        bar=ttk.Frame(body)
        bar.pack(side='bottom',fill='x',pady=(6,0))
        cancel=button(bar,'cancel','取消',close)
        cancel.pack(side='left')
        title={'undo':'撤销清空','purge':'永久删除撤销副本','trim':'永久移除所选步骤','clear':'清空时间线'}[op]
        area=ttk.Frame(body,style='Paper.TFrame',padding=(16,10))
        area.pack(fill='x')
        note(area,tr(title),'Name.TLabel')
        if a:
            note(area,impact(a,b,snapshot['steps']),'Status.TLabel')
            rows=snapshot['rows']
            note(area,row_values(rows[a-1])[1]+'   →   '+row_values(rows[b-1])[1],'Meta.TLabel')
            if b==snapshot['steps']:explain='最新留档的完整源码仍可还原，用于继续记录。移除的是步骤和旧版本。'
            else:explain='从下一份保留的源码接续，可能增加衔接点。后续步骤重新编号，共享文件仍占空间。'
            note(area,tr(explain),'Paper.TLabel')
        else:note(area,tr('恢复原时间线，不会改动项目文件。' if undo else '永久删除旧副本，当前时间线保持不变。'),'Paper.TLabel')
        note(area,tr('不修改项目文件、客户端原会话、手动导出或已上传内容。原会话仍可能包含这段记录。'),'Meta.TLabel')
        note(body,tr('请本人核对项目和范围。不要让 AI 代填、代点或代为验证。'))
        ack=tk.BooleanVar(body)
        typed=tk.StringVar(body)
        code=f'{secrets.randbelow(10000):04d}'
        statement='我确认恢复此项目的旧记录' if undo else '我知道删除后无法撤销，也不会保留新副本'
        checkbox=ttk.Checkbutton(body,name='ack',text=tr(statement),variable=ack)
        checkbox.pack(anchor='w',pady=4)
        challenge=ttk.Frame(body)
        challenge.pack(fill='x',pady=5)
        ttk.Label(challenge,text=tr('请手动输入本次复核码')).pack(side='left')
        ttk.Label(challenge,name='challenge',text=code,font=('TkFixedFont',17,'bold')).pack(side='left',padx=15)
        def valid(text,change):return not text or len(text)<=4 and len(change)==1 and text.isascii() and text.isdecimal()
        entry=ttk.Entry(challenge,name='typed',width=7,textvariable=typed)
        entry.configure(validate='key',validatecommand=(entry.register(valid),'%P','%S'))
        entry.pack(side='left',ipady=4)
        entry.bind('<<Paste>>',lambda event:'break')
        entry.bind('<<PasteSelection>>',lambda event:'break')
        progress=note(body,tr('下一步将请求系统验证。')+'    '+backend)
        def update(*args):
            submit.state(['!disabled' if not busy and ack.get() and typed.get()==code else 'disabled'])
        def commit():
            nonlocal busy,state
            if (busy or not ack.get() or typed.get()!=code or reviewed is not request or
                    project!=chooser.get() or state is not snapshot):return
            busy=True
            typed.set('')
            for widget in (submit,cancel,chooser,reload,entry,checkbox):widget.state(['disabled'])
            progress.configure(text=tr('请将手指放在指纹传感器上。' if backend=='fprintd' else '正在验证本人身份…'))
            panel.update_idletasks()
            try:
                state=apply(project,snapshot,op,a,b,panel)
            except (ValueError,RuntimeError,OSError) as error:
                message={'cancelled':'验证未通过或已取消，记录未改动。','unavailable':'此设备无法验证本人身份，仅可查看记录。',
                        'stale':'留档已变化，请重新选择。','busy':'项目正忙，请稍后重试。'}.get(str(error),'操作未完成')
                if str(error)!='cancelled':state=None
            else:message='操作完成'
            finally:
                busy=False
                chooser.state(['!disabled','readonly'])
                reload.state(['!disabled'])
            if state is None:refresh(message=message)
            else:display(message=message)
        submit=button(bar,'confirm','验证并恢复' if undo else '验证并永久删除',commit,'TButton' if undo else 'Risk.TButton')
        submit.pack(side='right')
        watch(ack,update)
        watch(typed,update)
        update()
        cancel.focus_set()
    reload=button(heading,'refresh','刷新',refresh)
    reload.grid(row=0,column=2,padx=(9,0))
    chooser.bind('<<ComboboxSelected>>',refresh)
    panel.bind('<Escape>',close)
    panel.protocol('WM_DELETE_WINDOW',close)
    refresh()
    return panel
