"""Per-step, in-memory viewer. A local encrypted selection requires separate consent."""
import queue,threading,time

def stamp(when,fmt='%m-%d %H:%M'):
    return time.strftime(fmt,time.localtime(when))

def _glyph(c):
    # Keep directional controls and zero-width format characters visible.
    return c if c.isprintable() or c in '\r\n\t' else ascii(c)[1:-1]

def visible(text):
    return ''.join(map(_glyph,text))

def original_span(text,shown,start,end):
    """Map a selection back without interpreting literal escape sequences."""
    if not 0<=start<end<=len(shown):return None
    if text==shown:return start,end
    if visible(text)!=shown:return None
    pos=0
    left=None
    for i,c in enumerate(text):
        if pos==start:left=i
        pos+=len(_glyph(c))
        if pos==end and left is not None:return left,i+1
        if pos>=end:return None  # A boundary cuts through a displayed escape.

def open_panel(parent,project,t,load,jump):
    import tkinter as tk
    from tkinter import messagebox,ttk
    win=tk.Toplevel(parent)
    title=t('原始讨论','Original discussion','原始討論')
    win.title(f'{title}  ·  {project}  —  TrailHistory')
    win.minsize(680,470)
    win.geometry(f'{max(680,min(1000,win.winfo_screenwidth()-60))}x{max(470,min(650,win.winfo_screenheight()-100))}')
    win.columnconfigure(0,weight=1)
    win.rowconfigure(3,weight=1)
    win.busy=False
    done=threading.Event()
    poll_id=None
    reader=page=None
    shift=0
    status=tk.StringVar(win)
    cross=tk.BooleanVar(win)
    minutes=tk.StringVar(win,'10')
    header=ttk.Frame(win,padding=(16,10,16,4))
    header.grid(row=0,column=0,sticky='ew')
    heading=win.heading=ttk.Label(header,text=title,style='Section.TLabel')
    heading.pack(anchor='w')
    warning=ttk.Label(header,style='Small.TLabel',justify='left',wraplength=640,
        text=t('原文可能含私人信息。只读当前会话的选定时段，不清洗、不上传。时间接近不能证明作者。',
               'Raw text may be private. Read one time window locally. No cleaning or upload. Timing does not establish authorship.',
               '原文可能含私人資訊。只讀目前對話的選定時段，不清洗、不上傳。時間接近不能證明作者。'))
    warning.pack(anchor='w',pady=(3,0))
    header.bind('<Configure>',lambda e:warning.configure(wraplength=max(420,e.width-36)))
    bar=ttk.Frame(win,padding=(16,3))
    bar.grid(row=1,column=0,sticky='ew')
    strip=ttk.Frame(win,padding=(16,2))
    strip.grid(row=2,column=0,sticky='ew')
    body=ttk.Frame(win,style='Paper.TFrame',padding=8)
    body.grid(row=3,column=0,padx=16,pady=6,sticky='nsew')
    body.columnconfigure(0,weight=2,uniform='sides')
    body.columnconfigure(2,weight=3,uniform='sides')
    body.rowconfigure(1,weight=1)
    ttk.Label(body,text=t('按住 Shift 连选消息','Shift-click for a range','按住 Shift 連選訊息'),style='Meta.TLabel').grid(row=0,column=0,sticky='w',pady=(0,5))
    caption=ttk.Label(body,style='Group.TLabel')
    caption.grid(row=0,column=2,sticky='w',padx=(12,0))
    style=ttk.Style(win)
    colors=dict(fg=style.lookup('TLabel','foreground') or '#222',bg=style.lookup('Paper.TFrame','background') or '#fff',
                selectbackground='#2458ac',selectforeground='white',highlightthickness=1,relief='flat',bd=0,
                exportselection=False,font='TkDefaultFont')
    items=win.messages=tk.Listbox(body,width=1,height=4,selectmode='extended',activestyle='none',**colors)
    detail=win.body=tk.Text(body,width=1,height=4,wrap='word',padx=10,pady=6,spacing3=4,state='disabled',**colors)
    for i,w in ((0,items),(2,detail)):
        scroll=ttk.Scrollbar(body,orient='vertical',command=w.yview)
        w.configure(yscrollcommand=scroll.set)
        w.grid(row=1,column=i,sticky='nsew',padx=(12 if i else 0,0))
        scroll.grid(row=1,column=i+1,sticky='ns')
    bottom=ttk.Frame(win,padding=(16,2,16,10))
    bottom.grid(row=4,column=0,sticky='ew')
    feedback=ttk.Label(bottom,textvariable=status,wraplength=640,style='Small.TLabel')
    feedback.pack(anchor='w',pady=(0,5))
    bottom.bind('<Configure>',lambda e:feedback.configure(wraplength=max(420,e.width-36)))
    buttons=ttk.Frame(bottom)
    buttons.pack(fill='x')
    def button(box,label,fn,primary=False):
        widget=ttk.Button(box,text=label,width=0,padding=(8,5),command=fn,style='Primary.TButton' if primary else 'TButton')
        widget.pack(side='left',padx=(0,6))
        return widget
    def enable(w,allowed):w.state(['!disabled' if allowed else 'disabled'])
    def show(text):
        detail.configure(state='normal')
        detail.delete('1.0','end')
        if text:detail.insert('end',visible(text))
        detail.configure(state='disabled')
        detail.yview_moveto(0)
    def clear():
        nonlocal page
        page=None
        items.delete(0,'end')
        caption.configure(text='')
        choice.set('')
        choice.configure(values=())
        show('')
    def selected():
        indices=items.curselection()
        return indices if indices and indices[-1]-indices[0]+1==len(indices) else ()
    def timed():
        return getattr(reader,'client','codex')=='codex'
    def caption_for(line,fmt):
        return label(line)+('  ·  '+stamp(line.time,fmt) if timed() else '')
    def controls():
        ready=reader is not None and not win.busy
        allowed=ready and (reader.kind!='parent' or cross.get())
        for widget in (read,earlier,later):enable(widget,allowed)
        enable(check,ready)
        enable(radius,ready)
        enable(saved,allowed and reader.saved)
        enable(remove,ready and reader.saved)
        enable(save,allowed and page and selected())
        enable(copy_button,allowed and page and selected() and getattr(reader,'can_backup',False))
        enable(choice,allowed and page and choice.get())
        enable(back,allowed and page and choice.get())
    def pick(event=None):
        if not page:return
        subset=items.curselection()
        numbers={}
        for i in subset:
            for n in page.rows[i].steps:numbers[n]=page.steps[n]
        # A manual context link is not a tool receipt.
        ids=[f'#{n}' for n in sorted(numbers)]
        choice.configure(values=ids)
        choice.set(f'#{reader.number}' if reader.number in numbers else ids[0] if ids else '')
        if not subset:
            show('')
            caption.configure(text='')
        else:
            i=items.index('active')
            line=page.rows[i if i in subset else subset[0]]
            text=caption_for(line,'%H:%M:%S')
            if len(subset)>1:
                text=t(f'已选 {len(subset)} 条消息',f'{len(subset)} selected',f'已選 {len(subset)} 則訊息')
                if not selected():text=t('请连续选择','Select a continuous range','請連續選擇')
            caption.configure(text=text)
            if len(subset)==1:show(line.text)
            else:show('\n\n'.join(f'{caption_for(page.rows[n],"%m-%d %H:%M")}\n{page.rows[n].text}' for n in subset))
        controls()
    def label(line):
        if line.role=='user':return t('提问','User','提問')
        if line.phase=='commentary':return t('进度','Progress','進度')
        return t('回复','Reply','回覆')
    def render(result):
        nonlocal page
        page=result
        for x in result.rows:
            marker='  #'+str(reader.number if reader.number in x.steps else x.steps[0]) if x.steps else ''
            brief=' '.join(visible(x.text[:100]).split())[:64]
            prefix=stamp(x.time,'%H:%M')+'  ' if timed() else ''
            items.insert('end',f'{prefix}{label(x)}{marker}   {brief}')
        count=len(result.rows)
        if count:
            i=min(range(count),key=lambda i:(reader.number not in result.rows[i].steps,
                  result.rows[i].role!='user',abs(result.rows[i].time-reader.time) if timed() else 0))
            items.selection_set(i)
            items.activate(i)
            items.see(i)
            pick()
            status.set(t(f'{count} 条 · # 表示同轮步骤，其他消息仅供对照。',f'{count} messages · # marks same-turn steps. Others are context only.',
                         f'{count} 則 · # 表示同輪步驟，其他訊息僅供對照。'))
            if not timed() and reader.client=='gemini':
                status.set(t('提问与已留档原文唯一匹配。Gemini CLI 未提供轮次编号，仅供对照。',
                             'One matching prompt. Gemini CLI supplies no turn ID. Use as context only.',
                             '提問與已留檔原文唯一相符。Gemini CLI 未提供輪次編號，僅供對照。'))
        else:status.set(t('没有可显示的问答。可尝试扩大时段或查看更早的提问。','No visible exchange. Widen the window or go back to the question.',
                          '沒有可顯示的問答。可嘗試擴大時段或查看更早的提問。'))
        if result.skipped:
            status.set(status.get()+t(f' 隐私保护或缺少提问，已略过 {result.skipped} 条。',f' {result.skipped} hidden for privacy or missing requests.',
                                      f' 隱私保護或缺少提問，已略過 {result.skipped} 則。'))
    def run(fn,finish):
        nonlocal poll_id
        if win.busy:return
        win.busy=True
        controls()
        status.set(t('正在核对本机记录…','Checking local records…','正在核對本機記錄…'))
        results=queue.SimpleQueue()
        def work():
            try:results.put(('ok',fn()))
            except Exception as error:results.put((type(error).__name__,None))
        def poll():
            nonlocal poll_id
            poll_id=None
            try:kind,result=results.get_nowait()
            except queue.Empty:
                poll_id=win.after(40,poll)
                return
            win.busy=False
            if kind=='ok':finish(result)
            else:
                clear()
                if kind in ('Wide','SourceLimit') and not timed():
                    status.set(t('原件或本轮文字过大。请在原客户端查看。','Session or turn too large. Open it in the original client.',
                                 '原件或本輪文字過大。請在原用戶端查看。'))
                elif kind in ('Full','QuotaReached'):
                    status.set(t('已到存储上限。请检查对话备份和项目额度。','Storage limit reached. Check backup and project limits.',
                                 '已達儲存上限。請檢查對話備份和專案額度。'))
                elif kind=='Duplicate':
                    status.set(t('此片段已有备份。保留已有遮盖，没有再次保存。','Selection already saved. Existing masks kept. No duplicate created.',
                                 '此片段已有備份。保留已有遮蓋，沒有再次儲存。'))
                elif kind=='Ambiguous':
                    status.set(t('无法唯一核对这轮问答。请在原客户端检查重复提问、分支或消息变更。',
                                 'Cannot identify this exchange. Check repeated prompts, branches or edited messages in the client.',
                                 '無法唯一核對這輪問答。請在原用戶端檢查重複提問、分支或訊息變更。'))
                elif kind=='Wide':
                    status.set(t('时段内数据过多，请缩短时段。没有保存。','Too much data. Choose a shorter window. Nothing saved.',
                                 '時段內資料過多，請縮短時段。沒有儲存。'))
                else:status.set(t('原会话、授权或关联已变化。请检查设置并重新打开。','Session, access or link changed. Check settings and reopen.',
                                 '原對話、授權或關聯已變更。請檢查設定並重新開啟。'))
            controls()
        threading.Thread(target=work,daemon=True).start()
        poll_id=win.after(20,poll)
    def locate():
        if not timed():
            note=(t('唯一提问匹配 · 仅供对照','Unique prompt · context only','唯一提問相符 · 僅供對照') if reader.client=='gemini'
                  else t('按原生轮次定位','Match by turn ID','按原生輪次定位'))
            interval.configure(text=note)
            return
        text=stamp(reader.time+60*(shift-int(minutes.get())))+'  –  '+stamp(reader.time+60*(shift+int(minutes.get())))
        interval.configure(text=text)
    def preview(delta=0,pinned=False):
        nonlocal shift
        if win.busy:return
        amount=int(minutes.get())
        shift=0 if delta==0 else shift+2*amount*delta
        if abs(shift)>1440*7:
            shift-=2*amount*delta
            status.set(t('请从更近的步骤打开。','Open a closer step.','請從較近的步驟開啟。'))
            return
        clear()
        if pinned and timed():
            interval.configure(text=t('已关联片段。备份请先读取对应时段，以便核对拒绝备份的要求。',
                                      'Linked excerpt. Open its time window before backup to check opt-outs.',
                                      '已關聯片段。備份請先讀取對應時段，以便核對拒絕備份的要求。'))
        elif pinned:interval.configure(text=t('已关联的片段','Linked excerpt','已關聯的片段'))
        else:locate()
        options=dict(approved=True,cross=cross.get(),minutes=amount,shift=shift,saved=pinned,cancel=done.is_set)
        run(lambda:reader.preview(**options),render)
    def attach():
        numbers=selected()
        if not page or not numbers or win.busy:return
        count=len(numbers)
        prompt=t(f'将选中的 {count} 条消息关联到步骤 #{reader.number}？仅在本机保存位置，替换此步原有关联。不会复制原文或上传。',
                 f'Link {count} messages to #{reader.number}? This replaces its local reference. No transcript copy or upload.',
                 f'將選取的 {count} 則訊息關聯至步驟 #{reader.number}？僅在本機儲存位置，取代此步舊關聯。不複製原文或上傳。')
        if not messagebox.askyesno(title,prompt,parent=win,default='no'):return
        reviewed=page
        run(lambda:reader.pin(reviewed,numbers[0],numbers[-1],approved=True,cancel=done.is_set),
            lambda _:status.set(t('已关联到本机。原会话删除后不能还原正文。','Linked locally. If the original is deleted, text cannot be recovered.',
                                  '已在本機關聯。原對話刪除後無法還原原文。')))
    def save_copy():
        numbers=selected()
        if not page or not numbers or win.busy:return
        runtime=reader.r
        vault=runtime.extension('vault_store')
        if not vault.exists(runtime):
            language=runtime.extension('languages')
            runtime.extension('vault_panel').open_panel(win,runtime,language.read(language.preference()))
            status.set(t('请先设置恢复口令，再点一次备份所选。','Set up a recovery passphrase, then choose Back up again.',
                         '請先設定復原口令，再按一次備份所選。'))
            return
        count=len(numbers)
        prompt=t(f'将所选 {count} 条原文加密保存在本机？可能含隐私或其他项目内容。移除关联或原件后副本仍保留。不上传。',
                 f'Save these {count} messages in the local encrypted vault? Text can include private or cross-project details. Copies survive unlinking and source removal. No upload.',
                 f'將選取的 {count} 則原文加密儲存在本機？可能含隱私或其他專案內容。移除關聯或原檔後副本仍保留。不上傳。')
        if not messagebox.askyesno(title,prompt,parent=win,default='no'):return
        reviewed=page
        run(lambda:reader.backup(reviewed,numbers[0],numbers[-1],approved=True,cancel=done.is_set),
            lambda _:status.set(t('已加密保存。可在项目的「对话备份」独立打开。','Encrypted. Open the copy in project Backups.',
                                  '已加密儲存。可在專案的「對話備份」獨立開啟。')))
    def unlink():
        if messagebox.askyesno(title,t('仅移除此步的关联？原会话和留档不变。','Remove this link? Conversation and archive stay intact.',
                '只移除此步的關聯？原對話和留檔保持不變。'),parent=win,default='no'):
            clear()
            run(reader.forget,lambda _:status.set(t('已解除关联。','Link removed.','已解除關聯。')))
    def reveal():
        if not page or not choice.get():return
        n=int(choice.get()[1:])
        if n in page.steps:
            jump(page.steps[n])
            if win.winfo_exists():win.destroy()
    def ready(value):
        nonlocal reader
        reader=value
        heading.configure(text=getattr(reader,'title','Codex')+f'  ·  #{reader.number}  ·  '+stamp(reader.time,'%Y-%m-%d %H:%M'))
        if not timed():
            for widget in (range_box,earlier,later):widget.pack_forget()
            if reader.client=='gemini':
                for widget in (choice,back):widget.pack_forget()
            warning.configure(text=t('将核对本机会话，只显示所选问答。上方时间为留档时间。原文可能含隐私，不清洗、不上传。',
                                     'Checks one local session. Only the selected exchange is shown. Time above is the archive time. Raw text may be private. No upload.',
                                     '將核對本機對話，只顯示所選問答。上方時間為留檔時間。原文可能含隱私，不清洗、不上傳。'))
        if reader.kind=='parent':check.pack(side='left')
        locate()
        if not timed():
            status.set(t('请核对项目、客户端和步骤后再读取。','Check the project, client and step before reading.',
                         '請核對專案、用戶端和步驟後再讀取。'))
            return
        status.set(t('请确认查看范围后再读取。','Review the time window before reading.','請確認查看範圍後再讀取。'))
    def reset(event=None):
        nonlocal shift
        clear()
        shift=0
        if reader:locate()
        status.set('')
        controls()
    def close(event):
        nonlocal page,reader
        if event.widget is win:
            done.set()
            if poll_id is not None:win.after_cancel(poll_id)
            page=reader=None
    range_box=ttk.Frame(bar)
    range_box.pack(side='left')
    ttk.Label(range_box,text=t('前后各','±','前後各')).pack(side='left')
    radius=win.radius=ttk.Combobox(range_box,values=(1,5,10,30,60),width=3,textvariable=minutes,state='readonly')
    radius.pack(side='left',padx=5)
    radius.bind('<<ComboboxSelected>>',reset)
    ttk.Label(range_box,text=t('分钟','min','分鐘')).pack(side='left',padx=(0,8))
    interval=ttk.Label(bar)
    interval.pack(side='left')
    saved=win.saved_button=button(strip,t('查看已关联','Open linked','查看已關聯'),lambda:preview(pinned=True))
    copy_button=win.backup_button=button(strip,t('备份所选…','Back up…','備份所選…'),save_copy)
    check=win.cross_check=ttk.Checkbutton(strip,variable=cross,command=reset,text=t(
            '同意跨目录查看，可能含其他项目内容','Include linked chat. Other projects may appear.',
            '同意跨目錄查看，可能含其他專案內容'))
    nav=ttk.Frame(bar)
    nav.pack(side='right')
    earlier=win.earlier=button(nav,'‹',lambda:preview(-1))
    read=win.read_button=button(nav,t('仅本机查看','Read locally','僅在本機查看'),preview,True)
    later=button(nav,'›',lambda:preview(1))
    choice=win.step_choice=ttk.Combobox(buttons,state='readonly',width=7)
    choice.pack(side='left',padx=(0,5))
    back=win.jump_button=button(buttons,t('查看步骤','Go to step','查看步驟'),reveal)
    save=win.save_button=button(buttons,t('关联所选讨论','Link selection','關聯所選討論'),attach,True)
    remove=win.remove_button=button(buttons,t('移除关联','Unlink','移除關聯'),unlink)
    ttk.Button(buttons,text=t('关闭','Close','關閉'),width=0,command=win.destroy).pack(side='right')
    items.bind('<<ListboxSelect>>',pick)
    win.bind('<Escape>',lambda _:win.destroy())
    win.bind('<Destroy>',close,add='+')
    run(load,ready)
    return win
