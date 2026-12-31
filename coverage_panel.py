"""On-demand local dashboard. Only public, aggregate statistics go to stdout."""
import json,queue,threading,time

def snapshot(r,cancel=lambda:False):
    links={}
    with r.lock('capture.lock'):
        events=r.extension('report').history(r,local=True,links=links)
        if cancel():raise InterruptedError()
        try:r.extension('associations').decorate(r,events,desktop=True)
        except (ValueError,OSError,KeyError,TypeError):bad=True
        else:bad=False
        try:archive=r.extension('bound_archive').view(r)
        except Exception:archive=dict(mode='error',matches={},patches={},items=[])
    analysis=r.extension('versions').analyze(events,r.extension('adapters').CLIENTS)
    groups=r.extension('task_index').collect(r,events,archive['patches'],links=links,analysis=analysis)
    if cancel():raise InterruptedError()
    health=r.extension('health').collect(r,events,groups,links=links,analysis=analysis,cancel=cancel)
    if bad:health['status']['issues'].append('association')
    if archive['mode']=='error':health['status']['issues'].append('bound')
    backed=[n for n in groups['inferred'] if events[n-1]['commit'] in archive['matches']]
    health['buckets']['no_discussion_copy']=sorted(set(groups['inferred'])-set(backed))
    health['discussions']=dict(mode=archive['mode'],follow=archive.get('follow',False),
            paused=archive.get('paused',False),matched=len(backed),
            pending=sum(i['status']=='pending' for i in archive['items']),
            missing=sum(i['status']=='missing' for i in archive['items']))
    return events,groups,health,archive

def main(r,argv):
    if argv!=['--json']:raise ValueError('coverage --json')
    stats=snapshot(r)[2]
    stats['scope']={k:len(value) if isinstance(value,list) else value for k,value in stats['scope'].items()}
    print(json.dumps(stats,ensure_ascii=False))

def open_panel(parent,r,lang,association):
    import tkinter as tk
    from tkinter import ttk,messagebox
    t=r.extension('version_view').tr(lang)
    title=t('记录健康与任务','Recording health & tasks','記錄健康與任務')
    win=tk.Toplevel(parent)
    win.title(title+' · '+r.extension('projects').panel_title(r))
    win.geometry(f'{min(960,win.winfo_screenwidth()-32)}x{min(690,win.winfo_screenheight()-88)}')
    win.minsize(760,490)
    win.busy=False
    stop=threading.Event()
    top=ttk.Frame(win,padding=10)
    top.pack(fill='x')
    status=ttk.Label(top,wraplength=530)
    status.pack(side='left')
    refresh=ttk.Button(top,text=t('刷新','Refresh','重新整理'))
    refresh.pack(side='right')
    cancel=ttk.Button(top,text=t('取消','Cancel','取消'),command=stop.set,state='disabled')
    cancel.pack(side='right',padx=4)
    meter=ttk.Progressbar(win,mode='indeterminate')
    meter.pack(fill='x',padx=12)
    book=win.book=ttk.Notebook(win)
    book.pack(fill='both',expand=True,padx=10,pady=8)
    pages={}
    for key,text in [('health',t('健康与缺口','Coverage','健康與缺口')),
                     ('archive',t('讨论关联','Discussions','討論關聯')),
                     ('tasks',t('任务归组','Tasks','任務分組')),
                     ('public',t('公开协作','Public links','公開協作'))]:
        pages[key]=ttk.Frame(book,padding=10)
        pages[key].refresh_controls=None
        book.add(pages[key],text=text)
    def action(dest):
        if win.busy:return
        if dest=='vault':return r.extension('vault_panel').open_panel(win,r,lang)
        if dest=='association':return association()
        book.select(pages[dest])

    def run(fn=None,done=None,*,online=False):
        if win.busy:return
        win.busy=True
        frozen=[]
        def freeze(container):
            for child in container.winfo_children():
                if isinstance(child,(ttk.Button,ttk.Checkbutton,ttk.Entry)) and not child.instate(['disabled']):
                    child.state(['disabled'])
                    frozen.append(child)
                elif isinstance(child,ttk.Frame):freeze(child)
        for page in pages.values():freeze(page)
        stop.clear()
        refresh['state']='disabled'
        cancel['state']='normal'
        meter.configure(mode='indeterminate')
        meter.start(25)
        checking=t('正在核对公开编号…','Checking public IDs…','正在核對公開編號…')
        status['text']=checking if online else t('正在本机处理…','Working locally…','正在本機處理…')
        def worker():
            try:
                value=fn() if fn else None
                if not done:value=snapshot(r,stop.is_set)
                events.put(('done',value))
            except InterruptedError:events.put(('cancel',None))
            except r.extension('vault_store').Full:events.put(('quota',None))
            except r.extension('bound_archive').IndexFull:events.put(('index',None))
            except TimeoutError:events.put(('busy',None))
            except Exception:events.put(('error',None))
        def poll():
            while True:
                try:kind,value=events.get_nowait()
                except queue.Empty:
                    win.after(60,poll)
                    return
                if kind!='progress':break
                meter.stop()
                meter.configure(mode='determinate',value=value)
                status['text']=(checking if online else t('核对已授权会话','Checking approved session','核對已授權對話'))+f'  {value:.0f}%'
            meter.stop()
            win.busy=False
            for child in frozen:
                if child.winfo_exists():child.state(['!disabled'])
            # Selections can change while a worker is running. Recompute dynamic actions
            # from the current rows, without reloading or replacing unfinished edits.
            for page in pages.values():
                if page.refresh_controls:page.refresh_controls()
            cancel['state']='disabled'
            refresh['state']='normal'
            status['text']={
                'done':t('核对完成，未上传','Check complete. No upload.','核對完成，未上傳') if online else t('仅本机 · 按需刷新','Local only · refresh on demand','僅本機 · 按需更新'),
                'cancel':t('已取消。刷新后可继续。','Cancelled. Refresh to continue.','已取消。重新整理後可繼續。'),
                'index':t('讨论索引已满，已停止增量。备份仍可独立打开。','Discussion index full. Copies remain available.','討論索引已滿。備份仍可獨立開啟。'),
                'busy':t('后台正在处理，请稍后刷新。','Worker busy. Refresh shortly.','背景處理中，請稍後重新整理。'),
                'quota':t('备份空间不足，请核对预算。','Check the backup budget.','備份空間不足，請核對預算。'),
                'error':t('请核对编号、复核目录、权限和输出路径。','Check the ID, review folder, permissions and destination.','請核對編號、複核目錄、權限和輸出路徑。') if online else t('未完成。请刷新并核对权限、原件、扫描器或存储空间。','Incomplete. Refresh and check access, original, scanner and storage.',
                          '未完成。請重新整理並核對權限、原件、掃描器或儲存空間。')}[kind]
            if kind=='done':(done or render)(value)
        threading.Thread(target=worker,daemon=True).start()
        win.after(60,poll)
    events=queue.SimpleQueue()
    def progress(pos,end):events.put(('progress',100*pos/max(end,1)))

    def render(payload):
        rows,groups,stats,data=payload
        for page in pages.values():
            page.refresh_controls=None
            for child in page.winfo_children():child.destroy()
        select=r.extension('task_panel').build(pages['tasks'],lang,r,rows,groups,run,action)
        def jump(ids):
            action('tasks')
            select(ids)
        r.extension('health_panel').build(pages['health'],lang,stats,jump,action)
        r.extension('project_controls').public(pages['public'],r,t,run,progress,stop.is_set)
        discussions(pages['archive'],r,t,data,stats,rows,jump,action,run,progress,stop.is_set,lang)
    win.bind('<Destroy>',lambda e:stop.set() if e.widget is win else None,add='+')
    refresh.configure(command=run)
    run()
    return win

def discussions(page,r,t,data,stats,rows,jump,action,run,progress,cancel,lang):
    import tkinter as tk
    from tkinter import ttk,messagebox
    api=r.extension('bound_archive')
    labels={'evidence':t('仅修改证据','Evidence only','僅修改證據'),
            'related':t('仅项目相关','Project only','僅專案相關'),
            'full':t('完整可见会话','Full visible session','完整可見對話'),
            'error':t('无法读取','Unavailable','無法讀取'),'stale':t('范围已变更','Scope changed','範圍已變更')}
    mode=data['mode']
    paused=data.get('paused')
    label=labels[mode]
    if data.get('follow'):label+=' · '+t('已启用增量','Following','已啟用增量')
    if data.get('ready') is False:label+=' · '+t('点击原范围继续','Select same scope to continue','按原範圍繼續')
    if paused:label=labels[mode]+' · '+t('已暂停，点原范围继续','Paused. Select scope to resume','已暫停，按原範圍繼續')
    bar=ttk.Frame(page)
    bar.pack(fill='x')
    alias=data.get('alias')
    title=ttk.Label(bar,text=(('Codex · '+alias+'   ') if alias else '')+label,wraplength=390)
    def button(box,title,cmd,side='left'):
        b=ttk.Button(box,text=title,command=cmd,width=0)
        b.pack(side=side,padx=2)
        return b
    button(bar,t('管理绑定…','Binding…','管理綁定…'),lambda:action('association'),'right')
    button(bar,t('对话备份…','Backups…','對話備份…'),lambda:action('vault'),'right')
    title.pack(side='left',fill='x',expand=True)
    def line(text):
        ttk.Label(page,text=text,wraplength=686,justify='left').pack(anchor='w',pady=3)
    if alias:
        start=data.get('since',0)
        interval=(t('从绑定时起','Since binding','從綁定時起')+' '+time.strftime('%Y-%m-%d %H:%M',time.localtime(start))) if start else t('含已授权历史','Authorized history included','含已授權歷史')
        line(t('原件尾号','Original suffix','原件尾號')+' '+data.get('suffix','—')+'  ·  '+interval)
    if mode=='error':
        line(t('索引或备份库不可用，请检查本机文件。','Check index and backup storage.','索引或備份庫不可用，請檢查本機檔案。'))
        return
    if data.get('suspended'):
        line(t('范围变更后已暂停。若要继续，请在「管理绑定」中续用原关联，然后刷新。已有副本仍可打开。',
               'Paused after scope change. Resume in Binding and refresh to continue. Existing copies remain available.',
               '範圍變更後已暫停。請在「管理綁定」中續用原關聯，然後重新整理。已有副本仍可開啟。'))
        return
    if not alias or stats['vault']['state'] in ('off','error'):
        line(t('请先绑定一个 Codex 原件，在「对话备份」里设置本项目恢复口令，再刷新。默认只关联修改证据。',
               'Bind one Codex original, set a project recovery password in Backups and refresh. Evidence only by default.',
               '請先綁定一個 Codex 原件，在「對話備份」設定專案還原密碼，再重新整理。預設只關聯修改證據。'))
        return
    line(t('只读取当前绑定，跳过拒录及敏感内容。项目模式按提问分段，存疑的片段仅供预览。暂停后恢复将跳过暂停期间的新增内容。',
           'Only the bound file is read. Refusals and sensitive content are skipped. Uncertain excerpts require review. Resume skips paused activity.',
           '只讀取目前綁定，跳過拒錄及敏感內容。專案模式按提問分段，存疑的片段僅供預覽。暫停後恢復會跳過暫停期間的新增內容。'))
    controls=ttk.Frame(page)
    controls.pack(fill='x')
    follow=tk.BooleanVar(master=page,value=data.get('follow',False))
    expected=data['revision']
    def confirm(text):
        return messagebox.askyesno('Codex · '+alias,text,parent=page,default='no')
    def change(scope):
        if scope=='evidence' and not confirm(t('撤销讨论授权并断开本机讨论索引？保留补丁证据和所有加密副本。',
            'Revoke access and unlink this discussion index? Patches and all backups stay.',
            '撤銷討論授權並斷開本機討論索引？保留修補證據和所有加密副本。')):return
        reading=scope in ('related','full')
        watch=follow.get()
        if reading:
            more=t('以后自动增量','Follow future turns','以後自動增量') if watch else t('仅本次','Once','僅本次')
            if not confirm(labels[scope]+' · '+more+'\n'+t('读取绑定范围内的历史并加密保存？切换范围将重建讨论索引，保留已有副本。',
                'Read and encrypt authorized history? Changing scope rebuilds the index and retains existing copies.',
                '讀取綁定範圍內的歷史並加密儲存？切換範圍會重建討論索引，保留已有副本。')):return
            if scope=='full' and not confirm(t('额外授权此会话的全部可见问答？可能含其他主题。仅在已核对整个范围后继续。',
                'Also authorize ALL visible exchanges in this session? Other topics may be included. Continue only after reviewing the entire scope.',
                '額外授權此對話的全部可見問答？可能含其他主題。請先核對整個範圍。')):return
        def apply():
            revision=api.configure(r,scope,expected=expected,approved=reading,confirm_full=scope=='full',follow=watch)
            if reading:api.process(r,expected=revision,progress=progress,cancel=cancel)
        run(apply)
    for key in ('related','full'):
        button(controls,labels[key]+'…',lambda k=key:change(k))
    ttk.Checkbutton(controls,variable=follow,text=t('同时启用后续增量','Also follow','同時啟用後續增量')).pack(side='left')
    if mode!='evidence':
        button(controls,t('撤销…','Revoke…','撤銷…'),lambda:change('evidence'),'right')
        if not paused:button(controls,t('暂停','Pause','暫停'),lambda:change('pause'),'right')
    items=data['items']
    counts=stats['discussions']
    line(f"{t('关联修改','Matched changes','關聯修改')} {counts['matched']}   ·   "+
         f"{t('待确认','Pending','待確認')} {counts['pending']}   ·   "+
         f"{t('缺失副本','Missing copies','缺失副本')} {counts['missing']}   ·   "+
         t('勾选增量后点击范围按钮生效','Apply follow by clicking a scope button','勾選增量後按範圍按鈕生效'))
    if not items:return
    footer=ttk.Frame(page)
    footer.pack(side='bottom',fill='x',pady=3)
    frame=ttk.Frame(page)
    frame.pack(fill='both',expand=True)
    tree=ttk.Treeview(frame,show='headings',selectmode='browse',columns=('date','turn','amount','steps','state'),height=6)
    scroll=ttk.Scrollbar(frame,command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    tree.pack(fill='both',expand=True)
    for key,title,width in [('date',t('时间','Date','時間'),125),('turn',t('候选轮次','Candidate turn','候選輪次'),120),
                            ('amount',t('消息','Messages','訊息'),80),('steps',t('补丁','Patches','修補'),70),
                            ('state',t('备份','Backup','備份'),175)]:
        tree.heading(key,text=title,anchor='w')
        tree.column(key,width=width,anchor='w')
    for n,item in reversed(list(enumerate(items))):
        state={'saved':t('已备份','Saved','已備份'),'pending':t('待确认','Pending','待確認'),
               'missing':t('副本缺失','Missing','副本缺失')}[item['status']]
        if item['aborted']:state+=' · '+t('中断','Interrupted','中斷')
        tree.insert('','end',iid=str(n),values=(time.strftime('%m-%d %H:%M',time.localtime(item['time'])),
                    item['group'],item['count'],len(item['hits']),state))
    def selected():return items[int(tree.selection()[0])]
    def preview():
        digest=selected()['digest']
        def show(messages):
            box=tk.Toplevel(page)
            box.title(t('仅本机预览','Local preview','僅本機預覽'))
            from tkinter.scrolledtext import ScrolledText
            body=ScrolledText(box,wrap='word',width=76,height=23)
            for role,text in messages:body.insert('end',role+'\n'+text+'\n\n')
            body.configure(state='disabled')
            def accept():
                box.destroy()
                run(lambda:api.process(r,expected=expected,preview=digest,save=True,cancel=cancel))
            options=ttk.Frame(box)
            options.pack(fill='x',side='bottom')
            button(options,t('仅备份此片段','Back up this excerpt','僅備份此片段'),accept)
            button(options,t('关闭','Close','關閉'),box.destroy,'right')
            body.pack(side='bottom',fill='both',expand=True)
        run(lambda:api.process(r,expected=expected,preview=digest,cancel=cancel),show)
    view=button(footer,t('预览待确认片段…','Preview pending…','預覽待確認片段…'),preview)
    saved=button(footer,t('定位加密副本…','Locate copy…','定位加密副本…'),
                 lambda:r.extension('vault_panel').open_panel(page,r,lang,focus=selected()['uid']))
    steps=button(footer,t('查看匹配步骤','Show steps','查看相符步驟'),lambda:jump(
        [n for n,e in enumerate(rows,1) if e['commit'] in selected()['hits']]))
    def update(event=None):
        if page.winfo_toplevel().busy:return
        view['state']='normal' if tree.selection() and not paused and selected()['status']=='pending' else 'disabled'
        saved['state']='normal' if tree.selection() and selected()['status']=='saved' else 'disabled'
        steps['state']='normal' if tree.selection() and selected()['hits'] else 'disabled'
    page.refresh_controls=update
    tree.bind('<<TreeviewSelect>>',update)
    update()
