"""Project actions. Keep network, file checks and policy updates off the Tk thread."""
import json

def selection(panel,body,row,run,cli,refresh,dashboard,scope,tr,t,project_key):
    from tkinter import ttk,messagebox
    box=ttk.Frame(body)
    box.pack(fill='x',pady=6)
    options=[(t('新增范围','Add entry','新增範圍'),'--add-scope'),
             (t('移出范围','Remove entry','移出範圍'),'--remove-scope'),
             (t('排除文件','Exclude file','排除檔案'),'--exclude-file'),
             (t('增加扩展名','Add extension','增加副檔名'),'--extension'),
             (t('移除扩展名','Remove extension','移除副檔名'),'--remove-extension')]
    mode=ttk.Combobox(box,state='readonly',width=16,values=[v for v,k in options])
    mode.current(0)
    mode.pack(side='left')
    value=ttk.Combobox(box,width=25)
    value.pack(side='left',fill='x',expand=True,padx=5)
    button=ttk.Button(box,text=t('预览变更…','Preview…','預覽變更…'))
    button.pack(side='right')
    hint=ttk.Label(body,wraplength=460)
    hint.pack(anchor='w')
    def guide(event=None):
        index=mode.current()
        optional=row.get('extensions',[])
        choices={1:sorted(row['scope']),3:[s for s in scope.OPTIONAL_SUFFIXES if s not in optional],4:optional}
        values=choices.get(index,[])
        value.configure(values=values,state='readonly' if index in choices else 'normal')
        value.set('')
        button.configure(state='normal')
        if index in choices:
            if not values:
                button.configure(state='disabled')
                hint['text']=t('没有可选项，请选择其他操作。','No matching entries. Choose another action.','沒有可選項，請選擇其他操作。')
            else:
                if len(values)==1:value.current(0)
                hint['text']=t('从列表选择一项，再预览变更。','Choose from the list, then preview.','從清單選擇一項，再預覽變更。')
            return
        hint['text']=(t('输入一级目录或文件名，例如 scripts','Enter a top-level folder or file, e.g. scripts','輸入一級目錄或檔名，例如 scripts') if index==0 else
                      t('项目内相对路径，例如 src/local.py','Relative path, e.g. src/local.py','專案內相對路徑，例如 src/local.py'))
    mode.bind('<<ComboboxSelected>>',guide)
    guide()
    def preview():
        text=value.get()
        if not text:
            hint['text']=t('请先输入或选择要变更的项目。','Enter or select an entry first.','請先輸入或選擇要變更的項目。')
            value.focus_set()
            return
        label,flag=options[mode.current()]
        args=(cli,'projects','update',row['name'],flag+'='+text,'--json')
        plan={}
        def inspect():plan.update(json.loads(run(*args,'--dry-run')))
        def confirm():
            if plan['project']!=project_key(row['name'],row['root']):raise ValueError('Project changed')
            if not plan['changed']:
                hint['text']=t('范围未改变','No change','範圍未變更')
                return
            lines=[row['root'],label+' · '+text,
                   t('保留历史、排除规则与客户端权限。变更后请重新核对讨论授权。',
                     'History, exclusions and client permissions stay. Review discussion access after changes.',
                     '保留歷史、排除規則與用戶端權限。變更後請重新核對討論授權。')]
            if plan['sync']:lines.append(t('此项目已启用同步，新纳入的源码也会同步。',
                     'Sync is on. Newly selected source files will also sync.','此專案已啟用同步，新納入的原始碼也會同步。'))
            if not messagebox.askyesno(t('确认监控范围','Confirm selection','確認監控範圍'),
                                       '\n\n'.join(lines),default='no',parent=panel):return
            def done():
                panel.destroy()
                refresh()
            dashboard.run_setup(panel,button,tr,lambda:run(*args,'--apply','--selection-check',plan['selection_check']),
                                done,progress='正在检查并更新，请稍候…')
        dashboard.run_setup(panel,button,tr,inspect,confirm,progress='正在检查并更新，请稍候…')
    button.configure(command=preview)
    value.bind('<Return>',lambda _:button.invoke())

def public(page,r,t,run,progress,cancel):
    from tkinter import ttk,filedialog
    from tkinter.scrolledtext import ScrolledText
    pub=r.extension('publication')
    export=r.extension('collaboration_export')
    ttk.Label(page,wraplength=690,text=t(
        '核对和导出会匿名访问 CommonTraces 的指定编号和公开文件。不会上传或发布。清单包含协作关系，分享前请复核。',
        'Checks and exports fetch item IDs and public files anonymously from CommonTraces. No upload. Review relationships before sharing.',
        '核對和匯出會匿名存取 CommonTraces 的指定編號和公開檔案。不會上傳或發佈。分享前請複核協作關係。')).pack(anchor='w')
    form=ttk.Frame(page)
    form.pack(fill='x',pady=6)
    form.columnconfigure(1,weight=1)
    fields=[]
    for i,title in enumerate([t('本机轮次','Local round','本機輪次'),t('公开编号或链接','Public ID or URL','公開編號或連結'),
                              t('复核目录短名（多份时填）','Review folder (if several)','複核目錄短名（多份時填）')]):
        ttk.Label(form,text=title).grid(row=i,column=0,sticky='w')
        field=ttk.Entry(form) if i==1 else ttk.Combobox(form)
        field.grid(row=i,column=1,sticky='ew',padx=6,pady=2)
        fields.append(field)
    actions=ttk.Frame(page)
    actions.pack(fill='x')
    batch=ttk.Frame(page)
    batch.pack(fill='x',pady=6)
    display=ScrolledText(page,height=7,width=65,wrap='word',state='disabled')
    display.pack(fill='both',expand=True)
    def show(value):
        display.configure(state='normal')
        display.delete('1.0','end')
        display.insert('end',value)
        display.configure(state='disabled')
    labels={'verified':t('内容一致','Verified','內容一致'),'draft':t('私有草稿回执','Draft receipt','私有草稿回執'),
            'detached':t('已断开','Detached','已斷開'),'unavailable':t('不可用或未公开','Unavailable or private','無法使用或未公開'),
            'unmatched':t('内容不一致','Mismatch','內容不一致')}
    local_id,remote,folder=fields
    names=[]
    def pick_round(_):
        options=[name for name in names if name.startswith(local_id.get()+'-')]
        folder.configure(values=options)
        folder.set(options[0] if len(options)==1 else '')
        remote.delete(0,'end')
    def pick_folder(_):
        local_id.set(folder.get()[:10])
        remote.delete(0,'end')
    local_id.bind('<<ComboboxSelected>>',pick_round)
    folder.bind('<<ComboboxSelected>>',pick_folder)
    def check(detach=False):
        key,value,name=(field.get().strip() for field in fields)
        if not key and name:key=name[:10]
        if not key or (name and not name.startswith(key+'-')):
            show(t('先离线选择同一轮次的副本，或填写轮次和对应目录。','Select a matching local copy offline or enter a round and matching folder.',
                   '先離線選擇同一輪次的副本，或填寫輪次和對應目錄。'))
            return
        if not name and sum(n.startswith(key+'-') for n in names)>1:
            show(t('这一轮有多份副本，请从复核目录列表选择。','Multiple copies. Choose a review folder.','這一輪有多份副本，請從複核目錄清單選擇。'))
            return
        run(lambda:pub.check(r,key,value or None,name=name or None,detach=detach,cancel=cancel),
            lambda result:show(key+' · '+labels[result[0]]),online=not detach)
    def status():
        def done(result):
            copies,entries=result
            names[:]=sorted(set(copies)|set(entries))
            rounds=sorted({name[:10] for name in names})
            local_id.configure(values=rounds)
            folder.configure(values=names)
            if len(rounds)==1 and not any(field.get() for field in fields):
                local_id.current(0)
                pick_round(None)
            unlinked=t('未关联','No link','未關聯')
            guide=t('从上方列表选择轮次和副本。有回执可留空公开编号，外部投稿请填公开编号或链接。',
                    'Pick a round and copy above. Leave the ID blank for a receipt, or enter an external public ID or URL.',
                    '從上方清單選擇輪次和副本。有回條可留空公開編號，外部投稿請填公開編號或連結。')
            show(guide+'\n'+'\n'.join(n+' · '+(labels[entries[n]['status']] if n in entries else unlinked)
                 for n in names) if names else t('本项目还没有复核副本或回执。','No review copies or receipts in this project.','本專案尚無複核副本或回條。'))
        run(lambda:(pub.review_names(r),pub.read(r)),done)
    def collect(refresh=False,save=False):
        path=None
        if save:
            path=filedialog.asksaveasfilename(parent=page,defaultextension='.json')
            if not path:return
        def done(pair):
            graph,counts=pair
            result=' · '.join(labels[k]+' '+str(n) for k,n in counts.items())
            if not counts:result=t('没有待核对编号','No IDs to check','沒有待核對編號')
            totals=' · '.join(title+' '+str(len(graph[key])) for key,title in (
                ('nodes',t('轮次','Rounds','輪次')),('edges',t('确认关系','Confirmed links','確認關係')),
                ('candidates',t('候选','Candidates','候選')),('checks',t('验证','Checks','驗證'))))
            show(result+'\n'+totals+'\n'+(path or json.dumps(graph,ensure_ascii=False,indent=2)))
        run(lambda:export.collect(r,refresh=refresh,out=path,progress=progress,cancel=cancel),done,online=True)
    show(t('可先点「选择副本与状态（离线）」，从本项目已有副本中选择，无需手输代号。',
           'Use Copies & status (offline) to pick a local review without typing its code.',
           '可先按「選擇副本與狀態（離線）」，從本專案已有副本中選擇，無需手輸代號。'))
    for box,label,cmd in [
        (actions,t('核对并关联','Verify & link','核對並關聯'),check),
        (actions,t('断开本机关联','Unlink locally','斷開本機關聯'),lambda:check(True)),
        (actions,t('选择副本与状态（离线）','Copies & status (offline)','選擇副本與狀態（離線）'),status),
        (batch,t('核对全部编号（含草稿）','Check all IDs incl. drafts','核對全部編號（含草稿）'),lambda:collect(True)),
        (batch,t('预览已关联清单','Preview linked','預覽已關聯清單'),collect),
        (batch,t('导出新清单…','Export new file…','匯出新清單…'),lambda:collect(save=True))]:
        ttk.Button(box,text=label,command=cmd).pack(side='left',padx=3)
