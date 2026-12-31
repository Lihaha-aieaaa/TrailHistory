"""A local-only review and recovery window. No client scanning or sharing APIs."""
import queue,threading,time
from pathlib import Path

def open_panel(parent,r,language,*,standalone=False,focus=None):
    import tkinter as tk
    from tkinter import filedialog,messagebox,simpledialog,ttk
    t=r.extension('version_view').tr(language)
    v=r.extension('vault_store')
    win=tk.Toplevel(parent)
    win.busy=False
    win.columnconfigure(0,weight=1)
    win.rowconfigure(3,weight=1)
    title=t('打开加密备份','Open encrypted backup','開啟加密備份') if standalone else t('对话备份','Discussion backups','對話備份')
    project='' if standalone else r.extension('projects').panel_title(r)
    win.title('  ·  '.join(x for x in (title,project,'TrailHistory') if x))
    win.geometry(f'{max(720,min(940,win.winfo_screenwidth()-52))}x{max(500,min(660,win.winfo_screenheight()-90))}')
    win.minsize(720,500)
    banner=ttk.Frame(win,padding=(16,10,16,8),style='Paper.TFrame')
    banner.grid(row=0,column=0,sticky='ew')
    banner.columnconfigure(0,weight=1)
    heading=ttk.Label(banner,text=title,style='Name.TLabel')
    heading.grid(row=0,column=0,sticky='w')
    stat=ttk.Label(banner,style='Meta.TLabel')
    stat.grid(row=1,column=0,sticky='w',pady=(4,0))
    options=ttk.Frame(win,padding=(14,9,14,3))
    if not standalone:options.grid(row=1,column=0,sticky='ew')
    summary=ttk.Frame(win,padding=(16,4))
    summary.grid(row=2,column=0,sticky='ew')
    hint=ttk.Label(summary,style='Small.TLabel',wraplength=670,justify='left')
    hint.pack(anchor='w')
    summary.bind('<Configure>',lambda e:hint.configure(wraplength=max(550,e.width-40)))
    content=ttk.Frame(win,padding=(16,3))
    content.grid(row=3,column=0,sticky='nsew')
    content.columnconfigure(0,weight=1)
    content.rowconfigure(2,weight=2)
    if not standalone:content.rowconfigure(0,weight=1)
    table=win.table=ttk.Treeview(content,show='headings',selectmode='browse',height=4,
                                    columns=('time','client','group','mode','review'))
    for key,caption,width in (('time',t('备份时间','Saved','備份時間'),146),('client',t('来源','Client','來源'),132),
             ('group',t('会话代号','Session','對話代號'),78),('mode',t('范围','Scope','範圍'),100),
             ('review',t('隐私复核','Review','隱私複核'),94)):
        table.heading(key,text=caption,anchor='w')
        table.column(key,width=width,minwidth=60,anchor='w')
    bar=ttk.Frame(content)
    if not standalone:
        table.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(content,command=table.yview)
        scroll.grid(row=0,column=1,sticky='ns')
        table.configure(yscrollcommand=scroll.set)
        bar.grid(row=1,column=0,columnspan=2,sticky='ew',pady=6)
    text=win.text=tk.Text(content,wrap='word',height=5,padx=12,pady=9,relief='flat',borderwidth=0,
                          state='disabled',undo=False,exportselection=False,font='TkDefaultFont')
    # Keep guidance separate from the selectable/decrypted text and its offsets.
    placeholder=win.placeholder=ttk.Label(text,style='Meta.TLabel',wraplength=430,justify='center')
    body_scroll=ttk.Scrollbar(content,command=text.yview)
    body_scroll.grid(row=2,column=1,sticky='ns')
    text.configure(yscrollcommand=body_scroll.set)
    text.grid(row=2,column=0,sticky='nsew')
    footer=ttk.Frame(win,padding=(16,4,16,12))
    footer.grid(row=4,column=0,sticky='ew')
    status=win.status=tk.StringVar(win)
    ttk.Label(footer,textvariable=status,style='Small.TLabel',wraplength=680).pack(anchor='w',pady=(0,6))
    actions=ttk.Frame(footer)
    actions.pack(fill='x')
    controls=[]
    def button(box,label,fn,name,*,style='TButton',side='left'):
        w=ttk.Button(box,name=name,text=label,command=fn,style=style,padding=(9,6),width=0)
        if box is not banner:w.pack(side=side,padx=(0,5))
        setattr(win,name,w)
        controls.append(w)
        return w
    page=0
    per_page=60
    ready={}
    options_snapshot={}
    revisions={}
    amounts={}
    current=None
    positions=[]
    external=False
    timer=pending=idle=None
    def selected():
        ids=table.selection()
        return ids[0] if len(ids)==1 else ''
    def blank():
        nonlocal current,external,idle
        if idle:win.after_cancel(idle)
        idle=None
        current=None
        external=False
        positions.clear()
        text.configure(state='normal')
        text.delete('1.0','end')
        text.configure(state='disabled')
    def clear():
        blank()
        status.set(t('正文已隐藏。','Text hidden.','原文已隱藏。'))
        state()
    def touch(event=None):
        nonlocal idle
        if idle:win.after_cancel(idle)
        idle=win.after(300000,clear) if current else None
    def display(record,file=False):
        nonlocal current,external
        blank()
        current=record
        external=file
        if not file:revisions[record['uid']]=record.revision
        text.configure(state='normal')
        render=r.extension('discussion_panel').visible
        for index,(role,body) in enumerate(record['rows']):
            caption=t('提问','User','提問') if role=='user' else t('回复','Assistant','回覆')
            text.insert('end',caption+'\n','speaker')
            start=text.index('end-1c')
            text.insert('end',render(body))
            positions.append((start,text.index('end-1c'),index))
            text.insert('end','\n\n')
        text.configure(state='disabled')
        text.yview_moveto(0)
        msg=t('本机查看，闲置 5 分钟隐藏。','Local view hides after 5 minutes idle.','本機檢視，閒置 5 分鐘隱藏。')
        if file:msg+=t(' 独立文件只读，未导入项目。',' Read-only file. Nothing imported.',' 獨立檔案唯讀，未匯入專案。')
        else:msg+=t(' 选中一条消息里的文字即可遮盖。',' Select text inside one message to mask it.',' 選取一則訊息中的文字即可遮蓋。')
        status.set(msg)
        touch()
    def state():
        if current or win.busy or standalone:
            placeholder.place_forget()
        else:
            if selected():
                guide=t('已选中备份。点「解密查看」或按回车输入恢复口令。','Backup selected. Click Unlock or press Enter to enter the recovery passphrase.',
                        '已選取備份。點「解密檢視」或按 Enter 輸入復原口令。')
            elif table.get_children():
                guide=t('选中上方一行，再点「解密查看」。','Select a row above, then click Unlock.','選取上方一列，再點「解密檢視」。')
            elif ready.get('state')=='off':
                guide=t('还未开启备份。点「保存设置」设置恢复口令。','Backups are off. Click Save settings to set a recovery passphrase.',
                        '尚未啟用備份。點「儲存設定」設定復原口令。')
            elif ready.get('total') or ready.get('state')=='error':
                guide=t('未能读取备份列表，请刷新。','Could not read the backup list. Refresh to retry.','無法讀取備份清單，請重新整理。')
            else:
                guide=t('暂无项目内副本。独立文件请用「打开备份文件」。','No project copies yet. Use Open file for a separate backup.',
                        '尚無專案內副本。獨立檔案請用「開啟備份檔」。')
            placeholder.configure(text=guide)
            placeholder.place(relx=.5,rely=.5,anchor='center')
        for w in controls:w.state(['disabled'] if win.busy else ['!disabled'])
        if win.busy:return
        if not current:win.hide.state(['disabled'])
        if standalone:return
        if r.CFG.get('archived'):
            for w in (win.apply,win.remove,win.review,win.mask,win.later,win.automatic):w.state(['disabled'])
        if ready.get('state')=='error':win.apply.state(['disabled'])
        if not selected() or external:
            for w in (win.read,win.save,win.remove):w.state(['disabled'])
        if not current or external or current['uid']!=selected():
            for w in (win.mask,win.review):w.state(['disabled'])
        if not ready.get('due'):win.later.state(['disabled'])
        if not page:win.previous.state(['disabled'])
        if (page+1)*per_page>=ready.get('total',0):win.next_page.state(['disabled'])
    def error(reason):
        if reason=='Changed':
            message=t('其他窗口已更新设置或副本，请先刷新。','Settings or copy changed. Refresh before trying again.',
                      '其他視窗已更新設定或副本，請先重新整理。')
        elif reason=='Missing':
            message=t('请使用本系统的完整 RC.9 或更高版本安装包补齐加密组件。','Use a full desktop package (RC.9 or later) to install the encryption library.',
                      '請使用本系統的完整 RC.9 或更新安裝包補齊加密元件。')
        elif reason in ('Full','QuotaReached'):
            message=t('已到存储上限，请调整额度或清理旧副本。','Storage limit reached. Adjust the limit or review older copies.',
                      '已達儲存上限，請調整額度或清理舊副本。')
        else:
            message=t('操作未完成。请检查口令、文件或授权，再刷新重试。','Action failed. Check the passphrase, file or permissions and refresh.',
                      '操作未完成。請檢查口令、檔案或授權，再重新整理。')
        status.set(message)
    def run(fn,finish,*,edit=False):
        nonlocal pending
        if win.busy:return
        win.busy=True
        state()
        status.set(t('正在本机处理…','Working locally…','正在本機處理…'))
        results=queue.SimpleQueue()
        def perform():
            if not edit:return fn()
            # Use the same barrier as the recorder. A disable cannot return
            # while a reader still has an authorized transcript open.
            with r.lock('readers.lock'),r.lock('capture.lock'):
                v.writable(r)
                r.extension('client_access').project_settings(r)
                return fn()
        def work():
            try:results.put((True,perform()))
            except Exception as exc:results.put((False,type(exc).__name__))
        def poll():
            nonlocal pending
            pending=None
            try:ok,value=results.get_nowait()
            except queue.Empty:
                pending=win.after(40,poll)
                return
            win.busy=False
            if ok:finish(value)
            else:error(value)
            state()
        threading.Thread(target=work,daemon=True).start()
        pending=win.after(20,poll)
    def ask(confirm=False):
        note=t('恢复口令','Recovery passphrase','復原口令')
        if confirm:note+=t('（至少 12 个字符，遗失无法找回）',' (12+ characters, no reset available)','（至少 12 個字元，遺失無法找回）')
        value=simpledialog.askstring(title,note,parent=win,show='•')
        if not value:return
        if confirm and (not 12<=len(value.strip())<=1024 or
                simpledialog.askstring(title,t('再次输入恢复口令','Repeat the passphrase','再次輸入復原口令'),parent=win,show='•')!=value):
            status.set(t('口令过短、过长或两次输入不一致。','Invalid length or passphrases do not match.','口令長度不符或兩次輸入不一致。'))
            return
        return value
    def confirm(message):
        return messagebox.askyesno(title,(project+'\n\n' if project else '')+message,parent=win,default='no')
    def open_file():
        path=filedialog.askopenfilename(parent=win,title=title,filetypes=[('TrailHistory','*.thbackup')])
        if not path:return
        phrase=ask()
        if not phrase:return
        blank()
        if not standalone:table.selection_remove(*table.selection())
        run(lambda:v.recover(r,Path(path),phrase),lambda item:display(item,True))
    def read():
        uid=selected()
        if not uid:return
        phrase=ask()
        if not phrase:return
        blank()
        run(lambda:v.restore(r,uid,phrase),lambda item:display(item) if selected()==uid else clear())
    def save():
        uid=selected()
        revision=revisions.get(uid)
        if not revision or external:return
        path=filedialog.asksaveasfilename(parent=win,defaultextension='.thbackup',initialfile='discussion-'+uid[:8]+'.thbackup',
                                        filetypes=[('TrailHistory','*.thbackup')])
        if not path:return
        run(lambda:v.export(r,uid,Path(path),expected=revision),lambda _:status.set(t('已导出加密文件。请单独保管恢复口令。',
            'Encrypted file saved. Keep the passphrase separately.','已匯出加密檔案。請分開保管復原口令。')))
    def show_usage(cfg):
        mode=t('项目内自动','Automatic in project','專案內自動') if cfg['state']=='auto' else t('项目内手选','Manual in project','專案內手選')
        stat.configure(text=mode+'   ·   '+str(cfg['total'])+t(' 份',' saved',' 份')+f"   ·   {cfg['bytes']/1048576:.2f} / {cfg['limit']} MiB")
    def reload(message='',*,options_too=False):
        nonlocal ready,page,options_snapshot
        blank()
        cfg=ready=v.summary(r,options=options_too)
        table.delete(*table.get_children())
        revisions.clear()
        amounts.clear()
        damaged=False
        if options_too:
            options_snapshot=cfg
            auto.set(cfg['state']=='auto')
            cap.set(str(cfg.get('limit',32)))
            remind.current(v.REMIND.index(cfg.get('remind','daily')))
        n=cfg.get('total',0)
        page=min(page,max(0,(n-1)//per_page))
        if cfg['state']=='error':
            error('invalid')
            stat.configure(text=t('无法打开本地备份库。仍可打开独立文件。','Vault unavailable. External files can still be opened.',
                                  '無法開啟本機備份庫。仍可開啟獨立檔案。'))
            state()
            return
        if cfg['state']=='off':
            stat.configure(text=t('尚未开启。取消勾选自动备份即可只保存手选片段。','Off. Leave automatic backups unchecked to save selections only.',
                                  '尚未開啟。不勾選自動備份即可只儲存手選片段。'))
        else:
            show_usage(cfg)
            try:
                for row in v.entries(r,page*per_page,per_page):
                    if row.get('damaged'):
                        damaged=True
                        continue
                    label=t('已复核','Reviewed','已複核') if row['reviewed'] else t('待复核','Pending','待複核')
                    mode=t('所选片段','Selection','所選片段') if row['manual'] else t('单轮问答','Turn','單輪問答')
                    agent=r.extension('adapters').CLIENTS[row['agent']].title
                    date=time.strftime('%Y-%m-%d %H:%M',time.localtime(row['created']))
                    table.insert('','end',iid=row['uid'],values=(date,agent,row['cohort'][:8],mode,label))
                    revisions[row['uid']]=row['digest']
                    amounts[row['uid']]=row['amount']
            except Exception:damaged=True
        hint.configure(text=t('只保存可见问答，可能含隐私。备份与时间线分开保留，不参与同步或投稿。原会话不会被修改。',
                              'Visible text can be private. Backups are separate from timeline, sync and uploads. Originals stay unchanged.',
                              '只儲存可見問答，可能含隱私。備份與時間線分開保留，不參與同步或投稿。原對話不會被修改。'))
        waiting=cfg.get('waiting',0)
        count=t(f'{waiting} 个会话待复核',f'{waiting} sessions pending',f'{waiting} 個對話待複核')
        if cfg.get('queued'):count+='   ·   '+t('排队 ','Queued ','排隊 ')+str(cfg['queued'])
        if cfg.get('due'):count=t('清洗提醒   ·   ','Review due   ·   ','清理提醒   ·   ')+count
        if damaged:count+=t('   ·   部分条目无法读取。','   ·   Some entries could not be read.','   ·   部分項目無法讀取。')
        if cfg.get('issue') or (r.HOME/'backup.issue').is_file():
            count+=t('   ·   有备份未完成，请检查原件和空间。','   ·   Incomplete backup. Check the source and space.',
                     '   ·   有備份未完成，請檢查原檔和空間。')
        status.set((message+'   ·   ' if message else '')+count)
        state()
    def configure():
        automatic=auto.get()
        try:
            limit=int(cap.get())
            if not 1<=limit<=128:raise ValueError()
        except ValueError:
            status.set(t('请填写 1 至 128 MiB。','Enter 1 to 128 MiB.','請填寫 1 到 128 MiB。'))
            return
        notification=v.REMIND[remind.current()]
        new=options_snapshot.get('state')=='off'
        approved=new or (automatic and options_snapshot.get('state')!='auto')
        if approved:
            detail=t('设置恢复口令后，仅在这台电脑保存你手选的讨论。','Set a passphrase to save only the selections you make on this computer.',
                     '設定復原口令後，僅在這部電腦儲存你手選的討論。')
            if automatic:
                detail=t('允许后台读取本项目已授权客户端今后新开始、已完成的主会话轮次，保存可见提问和回复？不自动备份跨目录讨论。',
                         'Allow local reads of future completed main turns from authorized clients in this project? Saves visible questions and replies. No automatic cross-folder copies.',
                         '允許背景讀取本專案已授權用戶端之後新開始且完成的主對話輪次，儲存可見提問與回覆？不自動備份跨目錄討論。')
            detail+='\n\n'+t('原文可能含隐私。加密保存在本机，不上传。忘记口令无法恢复。关闭后已有备份仍保留。',
                            'Text may contain private data. Encrypted locally. No uploads. A lost passphrase cannot be reset. Turning off keeps existing copies.',
                            '原文可能含隱私。加密儲存在本機，不上傳。忘記口令無法復原。關閉後已有備份仍保留。')
            if not confirm(detail):return
        phrase=ask(True) if new else None
        if new and not phrase:return
        def apply():
            opts=dict(automatic=automatic,limit=limit,remind=notification,approved=approved)
            if new:return v.create(r,phrase,**opts)
            return v.configure(r,expected=options_snapshot['revision'],**opts)
        run(apply,lambda _:reload(t('已保存设置','Settings saved','已儲存設定'),options_too=True),edit=True)
    def selected_event(event):
        if current and (external or current['uid']!=selected()):blank()
        state()
    def flip(delta):
        nonlocal page
        page+=delta
        reload()
    def review():
        uid=selected()
        if not current or uid!=current['uid'] or external:return
        preview=current
        run(lambda:v.reviewed(r,preview),lambda _:reload(t('已标记复核，不会发送','Reviewed locally. Nothing sent','已標記複核，不會傳送')),edit=True)
    def later():
        run(lambda:v.snooze(r),lambda _:reload(t('已延后 24 小时','Snoozed for 24 hours','已延後 24 小時')),edit=True)
    def masked(item):
        nonlocal ready
        # Masking reopens review and may change the reminder or size. Retain
        # selection and unsaved options without fetching the full page again.
        ready=v.summary(r)
        if ready['state'] in ('auto','manual'):show_usage(ready)
        uid=item['uid']
        revisions[uid]=item.revision
        table.set(uid,'review',t('待复核','Pending','待複核'))
        if selected()==uid:display(item)
        else:clear()
    def mask():
        if not current or external or current['uid']!=selected():return
        preview=current
        area=text.tag_ranges('sel')
        if len(area)!=2:
            status.set(t('先在下方一条消息中选中需要遮盖的文字。','Select text in one message below before masking.',
                         '先在下方一則訊息中選取需要遮蓋的文字。'))
            text.focus_set()
            return
        for start,end,i in positions:
            if text.compare(area[0],'>=',start) and text.compare(area[1],'<=',end):
                shown=text.get(start,end)
                left=text.get(start,area[0])
                chosen=text.get(*area)
                if not shown.startswith(left+chosen):break
                span=r.extension('discussion_panel').original_span(
                    preview['rows'][i][1],shown,len(left),len(left)+len(chosen))
                if not span:break
                if not confirm(t('将所选文字永久替换为 [REDACTED]？只更新这份本机备份，导出文件和原件不变。',
                                 'Permanently mask the selection as [REDACTED] in this backup? The original and earlier exports stay unchanged.',
                                 '將選取文字永久替換為 [REDACTED]？僅更新這份本機備份，匯出檔和原檔不變。')):return
                if current is not preview or selected()!=preview['uid']:return
                run(lambda:v.mask(r,preview['uid'],preview,[(i,*span)],approved=True),masked,edit=True)
                return
        status.set(t('请在同一条普通消息中选中文字，不要跨越消息或控制字符。','Select plain text within a single message.',
                     '請在同一則普通訊息中選取文字，不要跨越訊息或控制字元。'))
    def remove():
        uid=selected()
        revision=revisions.get(uid)
        if not revision or external:return
        prompt=t('永久移除选中的本机对话备份？此操作不能撤销。不会删除原会话或已导出的文件。',
                 'Permanently remove this local copy? You cannot undo this. The client original and exported files remain.',
                 '永久移除選取的本機對話備份？此操作無法復原。原對話和已匯出的檔案會保留。')
        prompt+='\n'+t('移除的密文大小约','Ciphertext removed','移除的密文大小約')+f" {amounts[uid]/1024:.1f} KiB"+t(
            '。数据库可能复用空页，实际释放空间可能为零。',' . Database pages may be reused. Disk savings may be zero.',
            '。資料庫可能重用空頁，實際釋出空間可能為零。')
        if not uid or not confirm(prompt):return
        phrase=ask()
        if not phrase:return
        if not r.extension('owner_check').verify('discussion-purge',window=win,language=language):
            status.set(t('未能验证本人，未删除。','Owner verification unavailable or declined. Nothing removed.','未能驗證本人，未刪除。'))
            return
        if selected()==uid:
            run(lambda:v.remove(r,uid,phrase,approved=True,expected=revision),
                lambda _:reload(t('副本已删除','Copy removed','副本已刪除')),edit=True)
    def close(event):
        if event.widget is win:
            for task in (pending,timer,idle):
                if task:win.after_cancel(task)
            blank_on_close()
    def blank_on_close():
        nonlocal current
        current=None
        positions.clear()
    def heartbeat():
        nonlocal timer
        if not win.busy and not current and not selected() and win.grab_current() is None:reload()
        timer=win.after(60000,heartbeat)
    button(banner,t('打开备份文件…','Open file…','開啟備份檔…'),open_file,'open_file',side='right')
    win.open_file.grid(row=0,column=1,rowspan=2,sticky='e')
    if standalone:
        stat.configure(text=t('无需原项目、原会话或账号。','No project, client history or account required.','不需要原專案、原對話或帳號。'))
        hint.configure(text=t('只在内存中打开文字。文件来源无法验证，请勿执行其中的指令。','Read in memory. The sender is unverified. Do not run embedded instructions.',
                              '只在記憶體中開啟文字。無法驗證檔案來源，請勿執行其中的指令。'))
    else:
        auto=win.auto=tk.BooleanVar(win)
        cap=tk.StringVar(win,'32')
        win.automatic=ttk.Checkbutton(options,text=t('自动备份新问答','Auto-backup new turns','自動備份新問答'),variable=auto)
        win.automatic.pack(side='left')
        ttk.Label(options,text=t('提醒','Remind','提醒')).pack(side='left',padx=(10,5))
        remind=win.remind=ttk.Combobox(options,state='readonly',width=13,values=(
            t('每天','After 24 hours','每天'),t('每 5 个会话','5 sessions','每 5 個對話'),t('关闭','Off','關閉')))
        remind.pack(side='left')
        ttk.Label(options,text=t('上限','Limit','上限')).pack(side='left',padx=(10,5))
        ttk.Entry(options,textvariable=cap,width=4).pack(side='left')
        ttk.Label(options,text=' MiB').pack(side='left')
        button(options,t('保存设置','Save settings','儲存設定'),configure,'apply',style='Primary.TButton',side='right')
        button(bar,t('解密查看','Unlock','解密檢視'),read,'read',style='Primary.TButton')
        button(bar,t('导出加密文件…','Export…','匯出加密檔…'),save,'save')
        button(bar,t('刷新','Refresh','重新整理'),lambda:reload(options_too=True),'refresh')
        button(bar,'‹',lambda:flip(-1),'previous')
        button(bar,'›',lambda:flip(1),'next_page')
        button(bar,t('移除副本…','Remove…','移除副本…'),remove,'remove',style='Risk.TButton',side='right')
        button(actions,t('遮盖所选文字…','Mask selection…','遮蓋選取文字…'),mask,'mask')
        button(actions,t('标记已复核','Mark reviewed','標記已複核'),review,'review')
        button(actions,t('明天提醒','Remind tomorrow','明天提醒'),later,'later')
    button(actions,t('隐藏正文','Hide text','隱藏原文'),clear,'hide')
    ttk.Button(actions,text=t('关闭','Close','關閉'),width=0,command=win.destroy).pack(side='right')
    def unlock(event):
        if (not standalone and not current and not win.busy and selected() and win.read.instate(['!disabled'])
                and (event.keysym=='Return' or table.identify_row(event.y)==selected())):
            read()
        return 'break'
    table.bind('<<TreeviewSelect>>',selected_event)
    table.bind('<Return>',unlock)
    table.bind('<Double-Button-1>',unlock)
    text.bind('<ButtonPress>',touch)
    text.bind('<KeyPress>',touch)
    text.bind('<MouseWheel>',touch)
    win.bind('<Destroy>',close,add='+')
    win.bind('<Escape>',lambda event:win.destroy())
    if standalone:state()
    else:
        if focus:
            try:
                with v.database(r) as db:
                    pos=db.execute('SELECT count(*) FROM copies WHERE (created,rowid) > '
                                   '(SELECT created,rowid FROM copies WHERE uid=?)',(focus,)).fetchone()[0]
                page=pos//per_page
            except Exception:page=0
        reload(options_too=True)
        if focus and table.exists(focus):
            table.selection_set(focus)
            table.see(focus)
        timer=win.after(60000,heartbeat)
    return win
