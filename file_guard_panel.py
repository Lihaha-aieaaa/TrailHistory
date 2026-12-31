"""Manual, project-scoped protection controls. File access and authentication belong to the callbacks."""
from pathlib import Path
import time

def display(value):
    return ''.join(c if c.isprintable() else ascii(c)[1:-1] for c in str(value))

def stamp(seconds):
    try:return time.strftime('%Y-%m-%d  %H:%M:%S',time.localtime(seconds))
    except (OSError,ValueError,OverflowError):return '—'

def open_panel(window,project_title,root,language,load,protect,save_copy,acknowledge,remove,changed,purge,restore,save_previous,revision=None):
    import tkinter as tk
    from tkinter import ttk,filedialog
    index={'zh':0,'en':1,'zh-Hant':2}[language]
    def tr(zh,en,hant):return (zh,en,hant)[index]
    title=tr('重点文件保护','Protected files','重點檔案保護')
    states={
        'unchanged':tr('与基线一致','Matches baseline','與基準一致'),
        'modified':tr('内容已修改','Modified','內容已修改'),
        'replaced':tr('已替换或重建','Replaced or recreated','已替換或重建'),
        'deleted':tr('已删除','Deleted','已刪除'),
        'unsafe':tr('链接或不安全路径','Link or unsafe path','連結或不安全路徑'),
        'unavailable':tr('暂时无法核对','Cannot check','暫時無法核對'),
        'restored':tr('已恢复基线内容','Back to baseline','已還原基準內容'),
        'verified':tr('副本重新通过校验','Backup verified again','副本已重新通過驗證'),
        'damaged':tr('本机副本异常','Copy error','本機副本異常'),
        'permission':tr('权限变化','Permissions changed','權限變更'),
        'recovered':tr('本人确认恢复','Restored with your approval','本人確認還原'),
    }
    roles={'main':tr('主代理','Main agent','主代理'),'subagent':tr('子代理','Subagent','子代理')}
    scope=tr('只能选择此项目登记范围内的普通文件。隐藏、排除的文件和链接不可选。每个文件最多 16 MiB，最多 16 个，基线合计 64 MiB。恢复前版本另有 64 MiB 上限。',
             'Choose a regular file in the registered scope. Hidden files, excluded paths and links are ineligible. Up to 16 files, 16 MiB each and 64 MiB of baselines. Pre-restore copies have a separate 64 MiB limit.',
             '只能選取此專案登記範圍內的一般檔案。隱藏、排除的檔案與連結不可選。每個檔案最多 16 MiB，最多 16 個，基準合計 64 MiB。還原前版本另有 64 MiB 上限。')
    baseline=tr('原件可照常使用。首次副本固定保存在本机，清空常规留档会保留它。原有留档和同步规则不变。',
                'Keep using the original. The first copy stays on this device even if you clear history. Existing archive and sync rules still apply.',
                '原件可照常使用。首次副本固定保存在本機，清空一般留檔仍會保留它。原有留檔與同步規則不變。')
    stopped=tr('已取消盯防 · 副本保留','Off · copy retained','已取消監看 · 副本保留')
    resume=tr('重新选择已取消盯防的文件会沿用原副本，恢复盯防。','Selecting a file again resumes monitoring with its original baseline.',
              '重新選取已取消監看的檔案會沿用原副本，恢復監看。')
    limits=tr('同一账户下的恶意软件可能绕过保护。工具回执只表明操作目标，无法证明修改者。Shell、并行及手动修改无法归属。',
              'Malicious software running as you can bypass protection. Receipts show the tool’s target only. They cannot prove authorship or attribute shell, concurrent or manual edits.',
              '同一帳戶下的惡意軟體可能繞過保護。工具回執只表明操作目標，無法證明修改者。Shell、平行及手動修改無法歸屬。')
    destination=tr('请选择项目和 TrailHistory 存储目录之外的新文件，不能覆盖已有文件。',
                   'Choose a new file outside the project and TrailHistory storage. Existing files cannot be overwritten.',
                   '請選取專案與 TrailHistory 儲存目錄之外的新檔案，無法覆寫現有檔案。')
    unavailable=tr('无法读取保护状态，请刷新重试。','Cannot read protection status. Refresh to retry.','無法讀取保護狀態，請重新整理再試。')
    panel=tk.Toplevel(window)
    panel.title(f'{title}  ·  {display(project_title)}  —  TrailHistory')
    if window.state()!='withdrawn':panel.transient(window)
    panel.grab_set()
    width=min(880,panel.winfo_screenwidth()-36)
    height=min(660,panel.winfo_screenheight()-90)
    panel.geometry(f'{width}x{height}')
    panel.minsize(min(610,width),min(460,height))
    panel.columnconfigure(0,weight=1)
    panel.rowconfigure(2,weight=1)
    skin=ttk.Style(panel)
    risk=skin.lookup('Risk.TButton','foreground') or '#a63432'
    quiet=skin.lookup('Small.TLabel','foreground') or '#526480'
    busy=False
    review=None
    can_add=False
    items={}
    shown=None
    marker=None
    def can_restore(item):return item and item['status'] not in ('unsafe','unavailable','damaged')
    def button(parent,name,label,command,style='TButton'):
        return ttk.Button(parent,name=name,text=label,style=style,width=0,command=command)
    def text_box(parent,name):
        box=ttk.Frame(parent,style='Paper.TFrame')
        text=tk.Text(box,name=name,wrap='word',width=1,height=3,bd=0,highlightthickness=0,padx=10,pady=6,
                     bg=skin.lookup('Paper.TFrame','background') or 'white',font='TkDefaultFont',
                     fg=skin.lookup('TLabel','foreground') or 'black',spacing1=2,state='disabled',exportselection=False)
        scroll=ttk.Scrollbar(box,command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        text.pack(fill='both',expand=True)
        text.tag_configure('heading',font='TkHeadingFont',spacing1=5,spacing3=3)
        text.tag_configure('quiet',foreground=quiet)
        text.tag_configure('risk',foreground=risk,spacing1=5)
        return text
    def write(text,lines):
        text.configure(state='normal')
        text.delete('1.0','end')
        for line,tag in lines:text.insert('end',line+'\n',tag)
        text.configure(state='disabled')
        text.yview_moveto(0)
    def current():
        selected=files.selection()
        return items.get(selected[0]) if selected else None
    def events(item):
        yield display(item['name']),'heading'
        watching=item.get('watching',True)
        yield '    ·    '.join((states[item['status']] if watching else stopped,tr('固定基线','Baseline','固定基準')+'  '+stamp(item['created']),
                               f"{item['size']:,} "+tr('字节','bytes','位元組'))),'quiet'
        if not watching:yield resume,'quiet'
        if item['status']=='damaged':
            yield tr('本机副本未通过校验，暂时无法另存。','The local copy failed verification. Save as is unavailable.','本機副本未通過驗證，暫時無法另存。'),'risk'
        elif not can_restore(item):
            yield tr('目前无法安全地恢复到原位置。','Cannot safely restore in place right now.','目前無法安全還原至原位置。'),'risk'
        if item.get('previous_error'):
            yield tr('恢复前版本缺失或已变化。','The pre-restore copy is missing or changed.','還原前版本遺失或已變更。'),'risk'
        if item['unread']:
            yield tr('“我已查看”仅确认此文件当前的提醒，保留事件记录。','Mark reviewed clears only this file’s current alerts. Events are kept.',
                     '「我已查看」只確認此檔案目前的提醒，保留事件記錄。'),'quiet'
        if not item['events']:
            yield tr('暂无变动事件。','No changes recorded yet.','尚無變動事件。'),'quiet'
        else:yield tr('近期事件 · 本机时间','Recent events · local time','近期事件 · 本機時間'),'heading'
        yield limits,'quiet'
        for event in item['events']:
            yield stamp(event['at'])+'    '+states[event['kind']],''
            if event['kind'] in ('recovered','damaged','verified'):continue
            if event['evidence']=='target' and event['client']:
                parts=[tr('同文件工具回执','Tool receipt for this file','同檔案工具回執'),display(event['client'])]
                if event['role'] in roles:parts.append(roles[event['role']])
                if event['round']:parts.append(display(event['round']))
                if event['model']:parts.append(tr('自报型号 ','Reported model ','自報型號 ')+display(event['model']))
                yield '  ·  '.join(parts),'quiet'
            elif event['evidence']=='mixed':
                yield tr('多条线索，无法确认来源。','Mixed evidence. Source unknown.','多條線索，無法確認來源。'),'quiet'
            else:yield tr('来源未确认。','Source unknown.','來源未確認。'),'quiet'
    def selected(event=None):
        nonlocal shown
        if busy or review:return
        item=current()
        # Deleting and reselecting rows queues two Tk events after the synchronous refresh.
        if event and item is shown:return
        shown=item
        watching=not item or item.get('watching',True)
        for widget,enabled in ((save,item and item['status']!='damaged'),(recover,can_restore(item)),(ack,item and item['unread']),
                               (previous,item and item.get('previous')),(stop,item and watching),(erase,item and not watching)):
            widget.state(['!disabled' if enabled else 'disabled'])
        (erase if watching else stop).pack_forget()
        (stop if watching else erase).pack()
        if item and item.get('previous'):previous.pack(side='left')
        else:previous.pack_forget()
        if item:write(details,events(item))
        elif not items and not can_add:write(details,[(unavailable,'risk')])
        elif not items:write(details,[(tr('选择要重点保护的文件','Choose a file to protect','選取要重點保護的檔案'),'heading'),(scope,''),(limits,'quiet')])
        else:write(details,[])

    def refresh(operation='',item=None,path=None):
        nonlocal busy,items,can_add,marker
        if busy:return
        if operation=='ack' and (review or not item or not item['unread']):return
        busy=True
        target=(item or current() or {}).get('id')
        for widget in controls:widget.state(['disabled'])
        notice.configure(text=tr('正在验证本人身份…','Verifying your identity…','正在驗證本人身分…') if operation in ('add','remove','purge','restore')
                         else tr('正在核对…','Checking…','正在核對…'),foreground=quiet)
        panel.update_idletasks()
        error=False
        message=''
        try:
            if operation=='add':
                target=protect(path,panel)
                message=tr('已加入重点文件。','File protection enabled.','已加入重點檔案。')
            elif operation in ('save','previous'):
                callback=save_previous if operation=='previous' else save_copy
                callback(target,item['revision'],path)
                message=tr('已校验并另存为新文件。','Verified and saved to a new file.','已驗證並另存為新檔。')
            elif operation=='ack':
                acknowledge(target,item['revision'])
                message=tr('已确认当前提醒，事件仍保留。','Current alerts reviewed. Events retained.','已確認目前提醒，事件仍保留。')
            elif operation=='remove':
                remove(target,item['revision'],panel)
                message=tr('已取消盯防，保留副本和事件。','Monitoring stopped. Copy and events retained.','已取消監看，保留副本與事件。')
            elif operation=='purge':
                purge(target,item['revision'],panel)
                message=tr('已永久删除该文件的保护副本和事件。','Protection copies and events permanently deleted for this file.',
                           '已永久刪除該檔案的保護副本與事件。')
            elif operation=='restore':
                changed_file=restore(target,item['revision'],panel)
                message=(tr('内容已与基线一致，未写入，原有暂存保持不变。',
                            'Already at baseline. File and earlier safety copy unchanged.','內容已與基準一致，未寫入，原有暫存保持不變。')
                         if changed_file is False else
                         tr('已将基线内容恢复到原位置。','Baseline restored at the original path.','已將基準內容還原至原位置。'))
        except (ValueError,OSError,RuntimeError) as exc:
            error=True
            message=tr('操作未完成。请核对当前状态后重试。','Operation incomplete. Check the current status and retry.','操作未完成。請核對目前狀態後重試。')
            if str(exc)=='Cancelled':
                message=tr('本人验证已取消或系统验证不可用，本次操作未执行。','Identity verification was cancelled or unavailable. No action taken.','本人驗證已取消或系統驗證無法使用，本次操作未執行。')
            elif str(exc)=='Concurrent save':
                message=tr('检测到并发保存，请检查原件并刷新后再决定。','Concurrent save detected. Review the original and refresh.','偵測到同時儲存，請檢查原檔並重新整理。')
            elif str(exc)=='Displaced file retained':
                message=tr('检测到冲突，请保留并检查原件旁的隐藏文件 .trail-restore-*。','Conflict. Keep and inspect the hidden .trail-restore-* file beside the original.','發生衝突，請保留並檢查原檔旁的隱藏檔案 .trail-restore-*。')
            elif operation=='add':message=tr('未能添加。','Cannot add file. ','無法新增。')+scope
            elif operation in ('save','previous'):message=tr('未能另存。','Save failed. ','無法另存。')+destination
        try:data=load()
        except (ValueError,OSError,RuntimeError):data=None
        if revision:
            marker=data['revision'] if data and 'revision' in data else revision()
        items={entry['id']:entry for entry in data['items']} if data else {}
        files.delete(*files.get_children())
        for key,entry in items.items():
            name=Path(entry['name'])
            label=name.name+('    ·    '+str(name.parent) if name.parent!=Path('.') else '')
            pending=entry['unread']
            state=states[entry['status']] if entry.get('watching',True) else stopped
            files.insert('','end',iid=key,values=(display(label),state,pending or '—'),
                         tags=('alert',) if pending or entry['status']=='damaged' else ())
        if items:
            if target not in items:target=next((key for key,e in items.items() if e['unread']),next(iter(items)))
            files.selection_set(target)
            files.focus(target)
            files.see(target)
        pending=sum(entry['unread'] for entry in items.values())
        if data:
            summary=tr('{} 个文件 · {} 条待查看','{} file'+('' if len(items)==1 else 's')+' · {} unread alert'+('' if pending==1 else 's'),
                       '{} 個檔案 · {} 則待查看').format(len(items),pending)
            if not data['active']:
                summary+='    '+tr('监听可能已暂停。请启动或恢复后台，才能持续检查。','Monitoring may be paused. Start or resume the background service for ongoing checks.',
                                  '監看可能已暫停。請啟動或恢復背景服務，才能持續檢查。')
        else:summary=unavailable
        status.configure(text=summary,foreground=risk if not data or pending or not data['active'] else quiet)
        notice.configure(text=message,foreground=risk if error else quiet)
        busy=False
        can_add=bool(data and (len(items)<16 or any(not e.get('watching',True) for e in items.values())))
        show_list()

    def choose():
        if busy or review or not can_add:return
        picked=filedialog.askopenfilename(parent=panel,initialdir=str(root),title=tr('选择重点文件','Choose a file to protect','選取重點檔案'))
        if not picked:return
        path=Path(picked)
        try:
            relative=path.relative_to(root)
            if not relative.parts or '..' in relative.parts:raise ValueError
        except ValueError:
            notice.configure(text=scope,foreground=risk)
            return
        review_file('add',path)

    def save_as(before=False):
        item=current()
        if busy or review or not item:return
        if (not item.get('previous') if before else item['status']=='damaged'):return
        name=Path(item['name'])
        label=tr('另存恢复前版本','Save pre-restore version as','另存還原前版本') if before else tr('另存基线','Save baseline as','另存基準')
        target=filedialog.asksaveasfilename(parent=panel,initialdir=str(root.parent),
            initialfile=name.stem[:48]+('.previous' if before else '.baseline')+name.suffix[:12],
            title=label+'  ·  '+tr('项目外的新文件','New file outside the project','專案外的新檔'))
        if not target:return
        path=Path(target)
        if not path.is_absolute() or path.is_relative_to(root):
            notice.configure(text=destination,foreground=risk)
            return
        refresh('previous' if before else 'save',item,path)

    def review_file(operation,path=None):
        nonlocal review
        if busy or review:return
        item=None if operation=='add' else current()
        if operation!='add' and not item:return
        if operation=='restore' and not can_restore(item):return
        if operation in ('remove','purge') and (operation=='remove')!=item.get('watching',True):return
        name=display(item['name'] if item else path.relative_to(root))
        review=(operation,item,path)
        for widget in actions_on_list:widget.state(['disabled'])
        main.grid_remove()
        confirmation.grid()
        notice.configure(text='')
        agreed.set(False)
        check=''
        if operation=='remove':
            heading=tr('确认取消盯防','Stop monitoring this file','確認取消監看')
            reason=tr('本人验证后停止检查此文件。保留本机副本和已有事件，原件不变。',
                      'After identity verification, checks stop for this file. The local copy, past events and original are kept.',
                      '本人驗證後停止檢查此檔案。保留本機副本與既有事件，原件不變。')
            label=tr('验证并取消盯防','Verify and stop monitoring','驗證並取消監看')
            lines=[(reason,''),(resume,'quiet')]
        elif operation=='purge':
            heading=tr('永久删除保护副本及事件','Permanently delete protection copies and events','永久刪除保護副本與事件')
            reason=tr('本人验证后，此文件的固定基线、恢复前版本和保护事件将永久删除。原件和常规留档不变。',
                      'After identity verification, the baseline, any pre-restore version and all protection events for this file will be deleted permanently. The original and regular archive are unchanged.',
                      '本人驗證後，此檔案的固定基準、還原前版本與保護事件將永久刪除。原件和一般留檔不變。')
            check=tr('我知道删除副本和事件后无法撤销','I understand that deleting the copies and events cannot be undone.','我知道刪除副本與事件後無法復原')
            label=tr('验证并永久删除','Verify and permanently delete','驗證並永久刪除')
            lines=[(reason,'risk')]
        elif operation=='restore':
            heading=tr('恢复到原位置','Restore in place','還原至原位置')
            reason=tr('本人验证后，用固定基线恢复此文件。若原件存在且内容不同，先用当前内容替换上次暂存，再覆盖原件。内容一致时两者都不改。',
                      'After identity verification, restore this file from its baseline. If contents differ, save the current file over the last safety copy before restoring. Matching contents leave both unchanged.',
                      '本人驗證後，用固定基準還原此檔案。若原件存在且內容不同，先用目前內容取代上次暫存，再覆寫原件。內容一致時兩者都不改。')
            missing=tr('若原件已删除，将重新创建，并保留已有的恢复前版本。固定基线不变。',
                       'A missing file is recreated without replacing any saved pre-restore version. The baseline stays unchanged.',
                       '若原件已刪除，將重新建立，並保留既有的還原前版本。固定基準不變。')
            check=tr('我确认将基线写回这个位置','I agree to write the baseline back to this path.','我確認將基準寫回此位置')
            label=tr('验证并恢复原文件','Verify and restore file','驗證並還原原檔')
            lines=[(reason,'risk'),(missing,''),(baseline,'quiet')]
        else:
            heading=tr('确认保护此文件','Protect this file','確認保護此檔案')
            label=tr('验证并开启保护','Verify and protect','驗證並開啟保護')
            auth=tr('开启、取消、恢复或删除副本都需单独进行系统身份验证。',
                    'Starting, stopping, restoring and deleting backups each require device verification.',
                    '開啟、取消、還原或刪除副本均需單獨進行系統身分驗證。')
            lines=[(baseline,''),(auth,''),(resume,''),(scope,'quiet'),(limits,'quiet')]
        write(summary_box,[(heading,'heading'),(name,'heading'),*lines])
        if check:
            consent.configure(text=check)
            consent.grid()
        else:consent.grid_remove()
        confirm.configure(text=label,style='Primary.TButton' if operation=='add' else 'Risk.TButton',
                          state='disabled' if check else 'normal')
        cancel.focus_set()

    def commit():
        if busy or not review:return
        operation,item,path=review
        if operation in ('purge','restore') and not agreed.get():return
        if item and item is not current():return
        refresh(operation,item,path)

    def show_list():
        nonlocal review
        if busy:return
        review=None
        agreed.set(False)
        confirmation.grid_remove()
        main.grid()
        for widget in (reload,files,done,cancel,consent):widget.state(['!disabled'])
        add.state(['!disabled' if can_add else 'disabled'])
        selected()
        files.focus_set()

    def close(event=None):
        if busy:return
        if review:show_list()
        else:
            panel.destroy()
            changed()
        return 'break'

    header=ttk.Frame(panel,style='Paper.TFrame',padding=(15,9))
    header.grid(row=0,column=0,sticky='ew')
    header.columnconfigure(0,weight=1)
    ttk.Label(header,text=title,style='Name.TLabel').grid(row=0,column=0,sticky='w')
    reload=button(header,'refresh',tr('刷新','Refresh','重新整理'),refresh)
    reload.grid(row=0,column=1,padx=8)
    add=button(header,'add',tr('选择文件…','Choose file…','選取檔案…'),choose,'Primary.TButton')
    add.grid(row=0,column=2)
    project=ttk.Entry(header,name='project',width=1)
    project.insert(0,display(project_title)+'    ·    '+display(root))
    project.state(['readonly'])
    project.grid(row=1,column=0,columnspan=3,pady=(6,0),sticky='ew')
    status=ttk.Label(panel,name='status',style='Small.TLabel',justify='left')
    status.grid(row=1,column=0,sticky='ew',padx=16,pady=(6,4))
    main=ttk.Frame(panel,padding=(15,0,15,6))
    main.grid(row=2,column=0,sticky='nsew')
    main.columnconfigure(0,weight=1)
    main.rowconfigure(0,weight=2)
    main.rowconfigure(1,weight=3)
    table=ttk.Frame(main,style='Paper.TFrame')
    table.grid(row=0,column=0,sticky='nsew')
    files=ttk.Treeview(table,name='files',show='headings',height=3,columns=('file','state','pending'),selectmode='browse')
    for key,label,size in [('file',tr('文件 · 所在目录','File · folder','檔案 · 所在目錄'),245),
                           ('state',tr('当前状态','Current state','目前狀態'),182),('pending',tr('待查看','Alerts','待查看'),78)]:
        files.heading(key,text=label,anchor='w')
        files.column(key,anchor='w',width=size,minwidth=70,stretch=key=='file')
    files.tag_configure('alert',foreground=risk)
    scroll=ttk.Scrollbar(table,command=files.yview)
    scroll.pack(side='right',fill='y')
    files.configure(yscrollcommand=scroll.set)
    files.pack(fill='both',expand=True)
    files.bind('<<TreeviewSelect>>',selected)
    details=text_box(main,'details')
    details.master.grid(row=1,column=0,sticky='nsew',pady=(6,0))
    warning=ttk.Label(main,text=baseline,style='Small.TLabel',justify='left')
    warning.grid(row=2,column=0,sticky='ew',pady=6)
    copies=ttk.Frame(main)
    copies.grid(row=3,column=0,sticky='ew',pady=(0,5))
    save=button(copies,'save',tr('校验并另存基线…','Verify and save as…','驗證並另存基準…'),save_as)
    save.pack(side='left')
    recover=button(copies,'restore',tr('恢复到原位置…','Restore in place…','還原至原位置…'),lambda:review_file('restore'))
    recover.pack(side='left',padx=6)
    previous=button(copies,'previous',tr('另存恢复前版本…','Save pre-restore version…','另存還原前版本…'),lambda:save_as(True))
    actions=ttk.Frame(main)
    actions.grid(row=4,column=0,sticky='ew')
    done=button(actions,'close',tr('关闭','Close','關閉'),close,'Quiet.TButton')
    done.pack(side='left')
    management=ttk.Frame(actions)
    management.pack(side='right')
    stop=button(management,'stop',tr('取消盯防…','Stop monitoring…','取消監看…'),lambda:review_file('remove'),'Risk.TButton')
    erase=button(management,'purge',tr('永久删除保护副本及事件…','Delete copies and events permanently…','永久刪除保護副本與事件…'),
                 lambda:review_file('purge'),'Risk.TButton')
    ack=button(actions,'ack',tr('我已查看','Mark reviewed','我已查看'),lambda:refresh('ack',current()))
    ack.pack(side='right',padx=6)
    confirmation=ttk.Frame(panel,padding=(15,0,15,6))
    confirmation.grid(row=2,column=0,sticky='nsew')
    confirmation.columnconfigure(0,weight=1)
    confirmation.rowconfigure(0,weight=1)
    summary_box=text_box(confirmation,'summary')
    summary_box.master.grid(row=0,column=0,columnspan=2,sticky='nsew',pady=(0,8))
    agreed=tk.BooleanVar(panel)
    consent=ttk.Checkbutton(confirmation,name='consent',variable=agreed,
                            command=lambda:confirm.state(['!disabled' if agreed.get() else 'disabled']))
    consent.grid(row=1,column=0,columnspan=2,sticky='w',pady=(0,8))
    cancel=button(confirmation,'cancel',tr('取消','Cancel','取消'),show_list)
    cancel.grid(row=2,column=0,sticky='w')
    confirm=button(confirmation,'confirm','',commit)
    confirm.grid(row=2,column=1)
    notice=ttk.Label(panel,name='notice',style='Small.TLabel',justify='left')
    notice.grid(row=3,column=0,sticky='ew',padx=16,pady=(0,6))
    actions_on_list=(reload,add,files,done,save,recover,previous,ack,stop,erase)
    controls=(*actions_on_list,cancel,confirm,consent)
    def resize(event):
        if event.widget==panel:
            for label in (status,warning,notice):label.configure(wraplength=event.width-36)
    def follow():
        if not (busy or review) and panel.winfo_viewable() and revision()!=marker:refresh()
        panel.after(4000,follow)
    if revision:panel.after(4000,follow)
    panel.bind('<Configure>',resize)
    panel.bind('<Escape>',close)
    panel.protocol('WM_DELETE_WINDOW',close)
    refresh()
    return panel
