"""Task corrections affect this local view only. No I/O on Tk's thread."""
KINDS={
    'session':('会话链','Session','對話鏈'),'label':('任务标签','Task tag','任務標籤'),
    'imported':('补录','Imported','補錄'),'round':('单轮','Turn','單輪'),
    'manual':('手动','Manual','手動'),'discussion':('候选','Candidate','候選'),
    'unassigned':('未归组','Ungrouped','未歸組')}
OUTCOMES={
    'unverified':('未验证','Unverified','未驗證'),'paused':('已暂停','Paused','已暫停'),
    'success':('成功','Success','成功'),'partial':('部分成功','Partial success','部分成功'),
    'failed':('失败','Failed','失敗'),'abandoned':('已放弃','Abandoned','已放棄'),
    'reverted':('已回退','Reverted','已回復')}
STATES={'interrupted':('已中断','Interrupted','已中斷'),'closed':('已结束','Ended','已結束'),
        'open':('未结束','Open','未結束'),'unknown':('结束状态未知','End unknown','結束狀態未知')}

def evidence(groups,t):
    labels={}
    for key,title in [('formal',('已有分组','Recorded','既有分組')),('uncertain',('上级未确认','Parent unclear','上層未確認')),
                      ('inferred',('补丁候选','Patch hint','修補候選')),('partial',('部分命中','Partial match','部分相符')),
                      ('conflicts',('证据冲突','Conflict','證據衝突'))]:
        labels.update(dict.fromkeys(groups[key],t(*title)))
    return labels

def build(parent,lang,r,events,groups,run,action):
    import tkinter as tk
    from tkinter import ttk
    module=r.extension('task_index')
    view=r.extension('version_view')
    t=view.tr(lang)
    labels=evidence(groups,t)
    names=r.extension('adapters').names()
    invocations=r.extension('invocations')
    outcomes=[t(*OUTCOMES[k]) for k in module.OUTCOMES]
    items={v['id']:v for v in groups['tasks']}
    if groups['unassigned']:items['unassigned']=dict(kind='unassigned',name='',steps=groups['unassigned'])
    step_group={n:k for k,v in items.items() for n in v['steps']}
    parent.columnconfigure(0,weight=1)
    parent.rowconfigure(1,weight=1)
    tip=t('左侧多选可合并任务。右侧多选步骤可拆分。候选仅表示同轮补丁线索，不能确认作者。',
          'Select tasks to merge or steps to split. Candidates share a turn with matching patches. Authorship is unknown.',
          '左側多選可合併任務。右側多選步驟可拆分。候選只代表同輪修補線索，無法確認作者。')
    if groups['revision'] is None:
        tip=t('本机修正索引异常，暂时只显示自动归组，已停止写入。','Local corrections unavailable. Showing automatic groups read-only.',
              '本機修正索引異常，暫時只顯示自動歸組，已停止寫入。')
    instructions=ttk.Label(parent,text=tip,wraplength=680)
    instructions.grid(row=0,column=0,sticky='w',pady=5)
    lists=ttk.Frame(parent)
    lists.grid(row=1,column=0,sticky='nsew')
    lists.columnconfigure(0,weight=1)
    lists.columnconfigure(1,weight=3)
    lists.rowconfigure(0,weight=1)

    def table(column,cols):
        frame=ttk.Frame(lists)
        frame.grid(row=0,column=column,sticky='nsew',padx=2)
        tree=ttk.Treeview(frame,columns=list(cols),show='headings',height=9)
        scroll=ttk.Scrollbar(frame,command=tree.yview)
        scroll.pack(side='right',fill='y')
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side='left',fill='both',expand=True)
        for key,(title,width) in cols.items():
            tree.heading(key,text=title,anchor='w')
            tree.column(key,width=width,minwidth=32,anchor='w',stretch=key in ('name','detail'))
        return tree

    tasks=table(0,dict(name=(t('本机任务','Local task','本機任務'),155),
                       total=(t('步数','Steps','步數'),46),state=(t('结果','Outcome','結果'),94)))
    steps=table(1,dict(n=('#',55),time=(t('时间','Time','時間'),96),
                       link=(t('原始证据','Evidence','原始證據'),105),detail=(t('步骤','Activity','步驟'),210)))
    info=ttk.Frame(parent)
    info.grid(row=2,column=0,sticky='ew',pady=5)
    detail=tk.Text(info,width=1,height=4,wrap='word',relief='flat',state='disabled',font='TkDefaultFont')
    scroll=ttk.Scrollbar(info,command=detail.yview)
    scroll.pack(side='right',fill='y')
    detail.configure(yscrollcommand=scroll.set)
    detail.pack(fill='x',expand=True)
    editor=ttk.Frame(parent)
    editor.grid(row=3,column=0,sticky='ew')
    editor.columnconfigure(1,weight=1)
    ttk.Label(editor,text=t('任务名','Task name','任務名稱')).grid(row=0,column=0)
    name=tk.StringVar(master=parent)
    ttk.Entry(editor,textvariable=name,width=17).grid(row=0,column=1,sticky='ew',padx=5)
    result=ttk.Combobox(editor,state='readonly',values=outcomes,width=13)
    result.grid(row=0,column=2,padx=4)
    result.current(0)
    bar=ttk.Frame(parent)
    bar.grid(row=4,column=0,sticky='ew',pady=5)

    def show(text):
        detail['state']='normal'
        detail.delete('1.0','end')
        detail.insert('1.0',text)
        detail['state']='disabled'
        detail.yview_moveto(0)

    def submit(op):
        ids=[int(i) for i in steps.selection()]
        if op=='group':
            keys=tasks.selection()
            if 'unassigned' in keys:return
            ids=[n for key in keys for n in items[key]['steps']]
        if op!='undo' and not ids:return
        title=name.get().strip() if op in ('group','split') else ''
        outcome=module.OUTCOMES[result.current()] if op in ('group','split') else op
        run(lambda:module.edit(r,events,groups,ids,name=title,outcome=outcome))

    save=ttk.Button(editor,command=lambda:submit('group'))
    save.grid(row=0,column=3)
    buttons={}
    for op,title in [('split',('选中步骤另组','Group steps','選取步驟另組')),
                     ('exclude',('移出任务','Ungroup','移出任務')),
                     ('restore',('恢复自动归组','Restore auto','還原自動歸組')),
                     ('undo',('撤销上次修正','Undo edit','復原上次修正'))]:
        button=ttk.Button(bar,text=t(*title),command=lambda op=op:submit(op))
        button.pack(side='left',padx=2)
        buttons[op]=button
    ttk.Button(bar,text=t('讨论关联','Discussions','討論關聯'),command=lambda:action('archive')).pack(side='right')
    help_text=ttk.Label(parent,text=t('名称限 64 字，请勿填隐私信息。结果仅适用于选中的步骤。协作清单可能包含你的判断。',
          'Up to 64 characters. Avoid private details. Outcomes apply to selected steps and may appear in collaboration exports.',
          '名稱限 64 字，請勿填隱私資訊。結果僅適用於選取的步驟。協作清單可能包含你的判斷。'),wraplength=680)
    help_text.grid(row=5,column=0,sticky='w')
    def wrap(event):
        for label in (instructions,help_text):label.configure(wraplength=max(440,event.width-32))
    parent.bind('<Configure>',wrap)

    def controls():
        if parent.winfo_toplevel().busy:return
        writable=groups['revision'] is not None
        keys=tasks.selection()
        merge=t('合并所选任务','Merge tasks','合併所選任務')
        title=merge if len(keys)>1 else t('保存整组','Save whole task','儲存整組')
        save.configure(text=title,state='normal' if writable and keys and 'unassigned' not in keys else 'disabled')
        for op,button in buttons.items():
            enabled=groups['edits'] if op=='undo' else steps.selection()
            button.configure(state='normal' if enabled and writable else 'disabled')

    def activity(n):
        e=events[n-1]
        client=view.client(e['source'],e.get('mode'),e.get('local_launcher'),t,names)
        title=t(*view.ACTIONS.get(e['action'],('活动','Activity','動態')))
        test=groups['checks'].get(n)
        if test:
            title={'passed':t('验证通过','Passed','驗證通過'),'failed':t('验证失败','Failed','驗證失敗')}.get(
                test,t('验证待核对','Check unverified','驗證待核對'))
        node=groups['agents'].get(e['round'])
        if node:client=node['label']+' '+client
        return client+' · '+title

    def describe(_=None):
        controls()
        selected=steps.selection()
        if not selected:return
        result.current(0)
        n=int(selected[0])
        e=events[n-1]
        key=step_group[n]
        title=items[key]['name'] or key
        lines=[f"#{n}  {activity(n)}  ·  {title}"]
        if len(selected)>1:
            lines.insert(0,t('已选择','Selected','已選取')+' '+str(len(selected)))
        if e['files']:lines.append(view.title(e['files'],t))
        node=groups['agents'].get(e['round'])
        if node:
            parentage=(node['parent']+' → ' if node['parent'] else '')+node['label']
            lines.append(parentage+' · '+t(*STATES[node['state']]))
            if node['attempts']:lines.append(invocations.describe(node['attempts'],t,view.stamp)['detail'])
            if node['truncated']:lines.append(t('部分调用已省略','Some calls omitted','部分呼叫已省略'))
        show('\n'.join(lines))

    pending=None
    def render(ids):
        nonlocal pending
        if pending:steps.after_cancel(pending)
        pending=None
        steps.delete(*steps.get_children())
        def batch(start=0):
            nonlocal pending
            pending=None
            for n in ids[start:start+120]:
                e=events[n-1]
                stamp=view.stamp(e.get('timestamp',0))[5:]
                steps.insert('','end',iid=str(n),values=(n,stamp,labels.get(n,t('未知','Unknown','未知')),activity(n)))
            if start+120<len(ids):pending=steps.after(1,batch,start+120)
        batch()
        controls()

    def choose(_=None):
        selection=tasks.selection()
        if not selection:return
        item=items[selection[0]] if len(selection)==1 else {}
        name.set(item.get('name',''))
        result.current(module.OUTCOMES.index(item.get('outcome','unverified')))
        ids=sorted(n for key in selection for n in items[key]['steps'])
        render(ids)
        lines=[t('步骤','Steps','步驟')+' '+str(len(ids))]
        if item and item['kind']!='unassigned':
            lines.extend([item['id'],t('变动','Changes','變動')+f" {item['changes']}",
                          t('验证','Checks','驗證')+f" {item['tests']}"])
        show('  ·  '.join(lines))

    def select_steps(ids):
        tasks.selection_remove(*tasks.selection())
        name.set('')
        result.current(0)
        found=sorted({n for n in ids if n in step_group})
        render(found)
        show(t('健康面板筛选','Filtered from health','健康面板篩選')+f'  {len(found)} / {len(ids)}  ·  '+
             t('不显示后台建议或隐藏步骤。','Background suggestions and hidden steps are excluded.',
               '不顯示背景建議或隱藏步驟。'))

    parent.refresh_controls=controls
    tasks.bind('<<TreeviewSelect>>',choose)
    steps.bind('<<TreeviewSelect>>',describe)
    for key,item in reversed(items.items()):
        title=t(*KINDS[item['kind']])
        status=''
        if key!='unassigned':
            suffix=item['name'] or (key[6:] if item['kind']=='label' else '#'+str(item['steps'][0]))
            title+=' · '+suffix
            status=t(*OUTCOMES[item['outcome']])
        tasks.insert('','end',iid=key,values=(title,len(item['steps']),status))
    controls()
    if items:
        first=next(reversed(groups['tasks']),{}).get('id','unassigned')
        tasks.selection_set(first)
    return select_steps
