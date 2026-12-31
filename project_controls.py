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
    value=ttk.Entry(box,width=25)
    value.pack(side='left',fill='x',expand=True,padx=5)
    button=ttk.Button(box,text=t('预览变更…','Preview…','預覽變更…'))
    button.pack(side='right')
    hint=ttk.Label(body,wraplength=460)
    hint.pack(anchor='w')
    def guide(event=None):
        hint['text']=(t('输入一级目录或文件名，例如 scripts','Enter a top-level folder or file, e.g. scripts','輸入一級目錄或檔名，例如 scripts') if mode.current()<2 else
                      t('项目内相对路径，例如 src/local.py','Relative path, e.g. src/local.py','專案內相對路徑，例如 src/local.py') if mode.current()==2 else
                      '  '.join(scope.OPTIONAL_SUFFIXES))
    mode.bind('<<ComboboxSelected>>',guide)
    guide()
    def preview():
        text=value.get()
        if not text:return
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
        field=ttk.Entry(form)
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
    def check(detach=False):
        key,value,name=(field.get().strip() for field in fields)
        show('')
        run(lambda:pub.check(r,key,value or None,name=name or None,detach=detach,cancel=cancel),
            lambda result:show(key+' · '+labels[result[0]]),online=not detach)
    def status():
        def done(entries):
            show('\n'.join(k+' · '+labels[v['status']] for k,v in entries.items()) or
                 t('暂无回执','No receipts','暫無回執'))
        run(lambda:pub.read(r),done)
    def collect(refresh=False,save=False):
        path=None
        if save:
            path=filedialog.asksaveasfilename(parent=page,defaultextension='.json')
            if not path:return
        show('')
        def done(pair):
            graph,counts=pair
            result=' · '.join(labels[k]+' '+str(n) for k,n in counts.items())
            if not counts:result=t('没有待核对编号','No IDs to check','沒有待核對編號')
            show(result+'\n'+(path or json.dumps(graph,ensure_ascii=False,indent=2)))
        run(lambda:export.collect(r,refresh=refresh,out=path,progress=progress,cancel=cancel),done,online=True)
    for box,label,cmd in [
        (actions,t('核对并关联','Verify & link','核對並關聯'),check),
        (actions,t('断开本机关联','Unlink locally','斷開本機關聯'),lambda:check(True)),
        (actions,t('查看上次状态（离线）','Last checks (offline)','查看上次狀態（離線）'),status),
        (batch,t('核对全部编号（含草稿）','Check all IDs incl. drafts','核對全部編號（含草稿）'),lambda:collect(True)),
        (batch,t('预览已关联清单','Preview linked','預覽已關聯清單'),collect),
        (batch,t('导出新清单…','Export new file…','匯出新清單…'),lambda:collect(save=True))]:
        ttk.Button(box,text=label,command=cmd).pack(side='left',padx=3)
