"""Tk views for a single project. Jobs and review receipts outlive these widgets."""
import time

PHASE={'starting':'正在启动本机任务','locating':'正在核对会话和项目范围','checking':'正在检查本机工具和原件',
       'cleaning':'无图清洗中','validating':'正在检查清洗结果'}
RESULT={'ready':'清洗完成，等待你复核。未上传。','blocked':'仍有敏感内容，本次不能发送。',
        'media':'未通过无图检查，请核对附件或编码数据。未上传。','unsafe':'清洗工具未通过安全检查，无法发送。',
        'space':'可用磁盘空间不足，未开始清洗。','local':'仅在本机清洗完成。此副本不能上传。',
        'sent':'私有草稿已发送，可自行清理本地副本。',
        'failed':'清洗未完成。请检查工具、目录权限和会话状态。未上传。','skipped':'范围或会话状态已变，已跳过。未上传。',
        'check_sent':'这份副本已有发送标记，请先核对网站。不会自动重发。',
        'retry':'上次清洗中断，约两分钟后从头重试一次。未上传。',
        'interrupted':'清洗中断，未上传。请重新选择会话进行本机清洗。','size':'清洗文本或报告超过复核限制，未上传。',
        'format':'请检查原件格式、项目范围和结束事件。无法核对时仅保留项目索引，未上传。',
        'decoder':'读取压缩日志需要支持 Zstandard 的 Python、Node.js 或 zstd。未上传。',
        'version':'请核对 CommonTraces 版本和本机清洗模型。未上传。',
        'changed':'清洗期间会话发生变化，请等会话结束后重试。未上传。'}
MODES=('关闭定期清洗','每天一次','积满指定数量','每天或积满，先到先清洗')

PAGE_CHARS=65536
# Tk on macOS repeatedly measures the entire logical line during word wrap.
# Keep original bytes/offsets intact; page only pathological long lines more finely.
LINE_CHARS=4096

class Document:
    """Keep the original string, page boundaries and starting line numbers only."""
    def __init__(self,body):
        self.body=body
        self.starts=[0]
        self.first=[1]
        start=0
        # Pack complete short rows together. Split a long row at a page boundary,
        # keeping the same line number on every continuation page.
        while start<len(body):
            end=start
            stop=min(start+PAGE_CHARS,len(body))
            while end<stop:
                limit=min(end+LINE_CHARS,stop)
                nl=body.find('\n',end,limit)
                pos=nl+1 if nl>=0 else limit
                if pos-end>1024 and max(body[end:pos])>'\uffff':pos=end+1024
                if pos<len(body) and body[pos-1]!='\n':
                    if end==start:end=pos
                    break
                end=pos
            if end==len(body):break
            self.starts.append(end)
            self.first.append(self.first[-1]+body.count('\n',start,end))
            start=end
        self.lines=self.first[-1]+body.count('\n',start)-int(body.endswith('\n'))
    def __len__(self):return len(self.starts)
    def text(self,i):return self.body[self.starts[i]:self.starts[i+1] if i+1<len(self) else None]
    def locate(self,n):
        from bisect import bisect_left
        if not 1<=n<=self.lines:raise ValueError('Invalid line')
        i=bisect_left(self.first,n)
        if i==len(self) or self.first[i]>n:i-=1
        return i,n-self.first[i]+1

def prepare_view(r,pair):
    # Worker only. Reject even a newer, valid receipt if it is for a different review.
    _,folder,summary,index,_,archive=pair
    index.correlate(archive)
    docs,shown=r.extension('share').display_copy(r,folder,summary['blocked'],local_only=summary.get('local_only',False))
    if shown!=(summary['reviewed_sha256'],summary['report_sha256']):
        raise ValueError('复核文件已改变')
    reader=r.extension('review_reader').Reader(docs['trace.cleaned.jsonl'],summary,docs['trace.review.json'])
    return pair,docs,shown,reader

def document_tab(tabs,tr,filename,body,*,private=False):
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText
    doc=Document(body)
    box=ttk.Frame(tabs)
    tabs.add(box,text=filename)
    nav=ttk.Frame(box)
    style=ttk.Style(box)
    text=ScrolledText(box,width=60,height=12,wrap='word',exportselection=False,state='disabled',
                      background=style.lookup('Paper.TFrame','background') or 'white',
                      foreground=style.lookup('TLabel','foreground') or 'black')
    text.tag_configure('target',background='#ffe9ab',foreground='#352800')
    current=None
    def show(i):
        nonlocal current
        if current==i:return
        current=i
        text.configure(state='normal')
        text.delete('1.0','end')
        text.insert('1.0',doc.text(i))
        text.configure(state='disabled')
        text.yview_moveto(0)
        caption.configure(text=tr('第 {page}/{total} 页 · 从原文第 {line} 行开始').format(
            page=i+1,total=len(doc),line=doc.first[i]))
        prev.configure(state='normal' if i else 'disabled')
        next_button.configure(state='normal' if i+1<len(doc) else 'disabled')
    prev=ttk.Button(nav,text=tr('上一页'),command=lambda:show(current-1))
    prev.pack(side='left')
    next_button=ttk.Button(nav,text=tr('下一页'),command=lambda:show(current+1))
    next_button.pack(side='right')
    caption=ttk.Label(nav)
    caption.pack()
    def reveal():
        if private:
            notice.pack_forget()
            hide_button.pack(side='bottom',anchor='e',pady=4)
        if len(doc)>1:nav.pack(fill='x',pady=4)
        text.pack(fill='both',expand=True)
        show(0)
    if private:
        def hide(event=None):
            nonlocal current
            if current is None or not text.winfo_exists():return
            current=None
            text.configure(state='normal')
            text.delete('1.0','end')
            text.configure(state='disabled')
            for widget in (text,nav,hide_button):widget.pack_forget()
            notice.pack(fill='both',expand=True)
        hide_button=ttk.Button(box,text=tr('收起本机报告'),command=hide)
        box.bind('<Unmap>',hide,add='+')
        notice=ttk.Frame(box,padding=20)
        notice.pack(fill='both',expand=True)
        ttk.Label(notice,text=tr('初次报告可能含未遮盖的路径和敏感词。它只保存在本机，不会随草稿发送。'),
                  wraplength=540,justify='left').pack(anchor='w',pady=10)
        ttk.Button(notice,text=tr('显示本机报告'),command=reveal).pack(anchor='w')
        return
    reveal()
    def jump(n):
        i,row=doc.locate(n)
        tabs.select(box)
        show(i)
        text.tag_remove('target','1.0','end')
        text.tag_add('target',f'{row}.0',f'{row}.end')
        text.see(f'{row}.0')
    return jump


def assistance(local,tr,api,reader_api,reader,report,index,summary,preview,show_line,*,batch,authorize):
    """Model replies can only populate this opt-in, unchecked list of local candidates."""
    import tkinter as tk
    from tkinter import ttk,messagebox,simpledialog
    page=local.winfo_toplevel()
    catalog=api.candidates(reader_api,reader,report,index)
    packet=None
    row=ttk.Frame(local)
    row.pack(fill='x',pady=4)
    def copy():
        nonlocal packet
        packet=api.offer(catalog,summary,truncated=index.truncated or bool(index.unavailable))
        content=api.prompt(packet,tr)
        page.clipboard_clear()
        page.clipboard_append(content)
        handoff.configure(text=tr('已复制复核摘要'))
        receive.configure(state='normal')
        state.set(tr('只粘贴本次返回的 JSON。没有自动调用模型。'))
    def start_batch():
        nonlocal packet
        packet=None
        receive.configure(state='disabled')
        handoff.configure(text=tr('复制给模型的复核摘要'))
        state.set('')
        def approved(selected,content):
            nonlocal packet
            page.clipboard_clear()
            page.clipboard_append(content)
            packet=selected
            receive.configure(state='normal')
            state.set(tr('已复制所选文字。粘贴给信任的模型，再导入其 JSON。'))
        batch_dialog(page,tr,batch,reader,summary,authorize,approved)
    def receive_reply():
        if not packet:return
        selected=packet['format']==batch.BATCH
        hint=('请粘贴本批次的 mask-plan JSON。只接受行号和位置，不执行指令。' if selected else
              '在此粘贴模型返回的 JSON。只接受本次摘要中的代号，不执行指令。')
        raw=simpledialog.askstring(tr('导入模型建议'),tr(hint),parent=page)
        if raw is None:return
        try:
            if selected:codes,choices=batch.parse(raw,packet)
            else:codes,choices=api.parse(raw,packet),catalog
        except ValueError:
            messagebox.showerror(tr('导入模型建议'),tr('建议格式错误、已过期或包含未知代号。未修改。'),parent=page)
            return
        if not codes:
            state.set(tr('模型没有提议遮盖项目，仍需本人逐行确认。'))
            return
        choose_advice(page,tr,codes,choices,preview,show_line)
    handoff=ttk.Button(row,text=tr('复制给模型的复核摘要'),style='Inline.TButton',width=0,command=copy)
    handoff.pack(side='left')
    ttk.Button(row,text=tr('选几行给模型…'),style='Inline.TButton',width=0,command=start_batch).pack(side='left',padx=5)
    receive=ttk.Button(row,text=tr('导入模型建议'),state='disabled',style='Inline.TButton',width=0,command=receive_reply)
    receive.pack(side='left',padx=5)
    state=tk.StringVar(row,value=tr('代号和统计，最多 100 项。'))
    ttk.Label(local,textvariable=state,style='Small.TLabel',wraplength=540).pack(anchor='w',pady=(0,3))
    if not catalog:handoff.configure(state='disabled')

def batch_dialog(page,tr,batch,reader,summary,authorize,approved):
    """A selection is ephemeral. Cancelling, typing or closing invalidates the preview."""
    import queue,threading
    import tkinter as tk
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText
    w=tk.Toplevel(page)
    w.title(tr('只授权选中的清洗副本行'))
    w.transient(page)
    w.grab_set()
    w.geometry(f'{min(816,w.winfo_screenwidth()-72)}x{min(610,w.winfo_screenheight()-98)}')
    box=ttk.Frame(w,padding=14)
    box.pack(fill='both',expand=True)
    timer=None
    selected=None
    def cancel(_=None):
        w.destroy()
        page.grab_set()
    w.protocol('WM_DELETE_WINDOW',cancel)
    w.bind('<Escape>',cancel)
    ttk.Label(box,text=tr('输入清洗副本行号，逗号分隔。例如 2, 5。限 20 行、合计 16000 字。'),wraplength=540).pack(anchor='w')
    row=ttk.Frame(box)
    row.pack(fill='x',pady=6)
    lines=tk.StringVar(w)
    field=ttk.Entry(row,textvariable=lines,exportselection=False)
    field.pack(side='left',fill='x',expand=True)
    check=tk.BooleanVar(w,False)
    notice=tk.StringVar(w)
    footer=ttk.Frame(box)
    footer.pack(side='bottom',fill='x',pady=(6,0))
    ttk.Button(footer,text=tr('取消'),command=cancel).pack(side='left')
    def invalidate(*_):
        nonlocal selected
        selected=None
        check.set(False)
        accept.configure(state='disabled')
        copy.configure(state='disabled')
        notice.set('')
        text.configure(state='normal')
        text.delete('1.0','end')
        text.configure(state='disabled')
    def view():
        nonlocal selected
        invalidate()
        try:
            packet=batch.selection(reader,lines.get(),summary)
            content=batch.prompt(packet,tr)
        except ValueError:
            notice.set(tr('仅选用户、助手或工具的可见文字行，请检查行号和长度。'))
            return
        selected=packet,content
        text.configure(state='normal')
        # Keep long JSON rows responsive on macOS. Offset calculation uses unmodified text.
        text.insert('end',content)
        text.configure(state='disabled')
        accept.configure(state='normal')
    def commit():
        nonlocal timer
        if not selected or not check.get() or timer is not None:return
        packet,content=selected
        for control in (accept,field,preview,copy):control.configure(state='disabled')
        notice.set(tr('正在核对授权与副本…'))
        done=queue.SimpleQueue()
        def verify():
            try:done.put(authorize(packet))
            except Exception:done.put(None)
        def poll():
            nonlocal timer
            if done.empty():
                timer=w.after(60,poll)
                return
            timer=None
            guard=done.get()
            try:
                allowed=selected==(packet,content) and check.get() and callable(guard) and guard() is True
            except Exception:allowed=False
            if allowed:
                approved(packet,content)
                cancel()
                return
            invalidate()
            field.configure(state='normal')
            preview.configure(state='normal')
            notice.set(tr('本次选择已失效，请重新核对。'))
        threading.Thread(target=verify,daemon=True).start()
        timer=w.after(60,poll)
    preview=ttk.Button(row,text=tr('仅预览'),command=view)
    preview.pack(side='right',padx=(8,0))
    copy=ttk.Button(footer,text=tr('同意并复制本批次'),state='disabled',command=commit)
    copy.pack(side='right')
    ttk.Label(box,text=tr('下方是将复制的全部内容。清洗可能漏掉隐私，剪贴板可能同步到其他设备。粘贴给云端模型会把文字交给服务商。'),
              wraplength=580,justify='left').pack(anchor='w',pady=(3,6))
    accept=ttk.Checkbutton(box,variable=check,state='disabled',text=tr('我已逐行核对，同意仅复制这批文字给我选择的模型。'),
                           command=lambda:copy.configure(state='normal' if selected and check.get() else 'disabled'))
    accept.pack(side='bottom',anchor='w',pady=(3,0))
    ttk.Label(box,textvariable=notice,wraplength=540).pack(side='bottom',anchor='w')
    text=ScrolledText(box,width=56,height=8,wrap='char',exportselection=False,state='disabled')
    text.pack(fill='both',expand=True)
    # Also release the Tcl callback when the parent review is destroyed.
    token=lines.trace_add('write',invalidate)
    def dispose(event):
        nonlocal selected
        if event.widget is not w:return
        selected=None
        if timer is not None:w.after_cancel(timer)
        lines.trace_remove('write',token)
    w.bind('<Destroy>',dispose,add='+')
    field.focus_set()
    return w

def _draft_dialog(page,tr,title):
    import tkinter as tk
    from tkinter import ttk
    win=tk.Toplevel(page)
    win.title(tr(title)+' · '+page.title())
    win.transient(page)
    win.geometry(f'{min(770,win.winfo_screenwidth()-52)}x{min(565,win.winfo_screenheight()-98)}')
    win.grab_set()
    def close(_=None):
        win.destroy()
        page.grab_set()
    win.protocol('WM_DELETE_WINDOW',close)
    win.bind('<Escape>',close)
    body=ttk.Frame(win,padding=15)
    body.pack(fill='both',expand=True)
    buttons=ttk.Frame(body)
    buttons.pack(side='bottom',fill='x',pady=(12,0))
    ttk.Button(buttons,text=tr('取消'),command=close).pack(side='left')
    return win,body,buttons,close

def note_text(body,content=''):
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText
    style=ttk.Style(body)
    text=ScrolledText(body,wrap='word',font='TkDefaultFont',height=4,width=44,exportselection=False,
                      background=style.lookup('Paper.TFrame','background') or 'white',
                      foreground=style.lookup('TLabel','foreground') or 'black')
    text.insert('1.0',content)
    text.pack(fill='both',expand=True)
    return text

def choose_models(page,tr,models,items,selected,notes,apply):
    """Work on a fresh selection. Cancel, Escape or window close leave the form untouched."""
    import tkinter as tk
    from tkinter import ttk
    win,body,buttons,close=_draft_dialog(page,tr,'选择型号说明')
    ttk.Label(body,text=tr('只选这份会话里愿意分享的型号。点击选中，再点取消。自定义名称也会随备注发出。'),
              wraplength=642,justify='left').pack(anchor='w')
    ttk.Label(body,text=tr('user 为本人补填，client 为客户端上报。step 指单步，turn 指一轮，session preference 是会话偏好。'),
              wraplength=640,justify='left',style='Small.TLabel').pack(anchor='w',pady=(4,8))
    area=ttk.Frame(body)
    area.pack(fill='both',expand=True)
    style=ttk.Style(body)
    listing=tk.Listbox(area,selectmode='multiple',exportselection=False,width=42,height=5,
                       activestyle='dotbox',font='TkDefaultFont',selectbackground='#2458ac',selectforeground='white',
                       background=style.lookup('Paper.TFrame','background') or 'white',
                       foreground=style.lookup('TLabel','foreground') or 'black')
    x=ttk.Scrollbar(area,orient='horizontal',command=listing.xview)
    y=ttk.Scrollbar(area,command=listing.yview)
    listing.configure(xscrollcommand=x.set,yscrollcommand=y.set)
    x.pack(side='bottom',fill='x')
    y.pack(side='right',fill='y')
    listing.pack(expand=True,fill='both')
    for i,item in enumerate(items):
        listing.insert('end',item.text)
        if item in selected:listing.selection_set(i)
    caption=ttk.Label(body)
    caption.pack(anchor='w',pady=(8,4))
    preview=note_text(body)
    def picked():return tuple(items[i] for i in listing.curselection())
    def update(_=None):
        selection=picked()
        content=models.compose(notes(),selection)
        caption.configure(text=tr('最终备注预览 · 已选 {n} 项 · {count}/4000').format(n=len(selection),count=len(content)))
        preview.configure(state='normal')
        preview.delete('1.0','end')
        preview.insert('1.0',content)
        preview.configure(state='disabled')
        preview.yview_moveto(1)
        submit.configure(state='normal' if not selection or len(content)<=models.LIMIT else 'disabled')
    def save():
        values=picked()
        close()
        apply(values)
    submit=ttk.Button(buttons,text=tr('应用选择'),command=save,style='Primary.TButton')
    submit.pack(side='right')
    listing.bind('<<ListboxSelect>>',update)
    listing.focus_set()
    update()
    return win

def confirm_draft(page,tr,prompt,send):
    """The full final text must be readable even on small screens with long notes."""
    import tkinter as tk
    from tkinter import ttk
    win,body,buttons,close=_draft_dialog(page,tr,'仅发送无图私有草稿')
    answer=tk.StringVar(win)
    field=ttk.Entry(body,textvariable=answer,exportselection=False)
    field.pack(side='bottom',fill='x',pady=(9,0))
    text=note_text(body,prompt)
    text.configure(state='disabled')
    def accept():
        value=answer.get()
        close()
        send(value)
    submit=ttk.Button(buttons,text=tr('发送私有草稿'),style='Primary.TButton',command=accept,state='disabled')
    submit.pack(side='right')
    def validate(*_):
        submit.configure(state='normal' if answer.get()=='DRAFT '+prompt.split()[-2] else 'disabled')
    token=answer.trace_add('write',validate)
    win.bind('<Destroy>',lambda event:answer.trace_remove('write',token) if event.widget is win else None,add='+')
    field.focus_set()
    return win

def choose_advice(page,tr,codes,catalog,preview,show_line):
    import tkinter as tk
    from tkinter import ttk
    w=tk.Toplevel(page)
    w.title(tr('核对模型建议'))
    w.transient(page)
    w.grab_set()
    def cancel(_=None):
        w.destroy()
        page.grab_set()
    w.protocol('WM_DELETE_WINDOW',cancel)
    w.bind('<Escape>',cancel)
    box=ttk.Frame(w,padding=15)
    box.pack(expand=True,fill='both')
    ttk.Label(box,text=tr('下方是真实候选内容，仅在本机显示。点击方框逐项选择。预览会匹配整份清洗副本。'),
              wraplength=558,justify='left').pack(anchor='w',pady=5)
    area=ttk.Frame(box)
    area.pack(fill='both',expand=True,pady=6)
    table=ttk.Treeview(area,columns=('select','code','type','line','value'),show='headings',
                       height=min(8,len(codes)),selectmode='browse')
    for key,title,width in [('select','选择',61),('code','代号',65),('type','类别',106),('line','副本行',108),('value','本机内容',268)]:
        table.heading(key,text=tr(title))
        table.column(key,width=width,stretch=key=='value')
    for code in codes:
        item=catalog[code]
        table.insert('','end',iid=code,values=('☐',code,item['kind'],'#'+str(item['lines'][0]),item['term']))
    scroll=ttk.Scrollbar(area,command=table.yview)
    table.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    table.pack(expand=True,fill='both')
    name=ttk.Label(box,wraplength=590,justify='left')
    name.pack(fill='x',pady=(2,8))
    buttons=ttk.Frame(box)
    buttons.pack(fill='x')
    picked=set()
    def toggle(key):
        if key not in catalog:return
        picked.symmetric_difference_update([key])
        table.set(key,'select','☑' if key in picked else '☐')
        submit.configure(state='normal' if picked else 'disabled')
    def details(_):
        key=table.focus()
        if key in catalog:
            name.configure(text=key+'    '+catalog[key]['term'])
            locate.configure(state='normal')
    def click(e):
        key=table.identify_row(e.y)
        if key and table.identify_column(e.x)=='#1':toggle(key)
    def locate_first():
        key=table.focus()
        if key in catalog:
            cancel()
            show_line(catalog[key]['lines'][0])
    def next_step():
        if not picked:return
        terms=[catalog[key]['term'] for key in codes if key in picked]
        cancel()
        preview(terms)
    table.bind('<<TreeviewSelect>>',details)
    table.bind('<Button-1>',click)
    table.bind('<space>',lambda _:toggle(table.focus()))
    ttk.Button(buttons,text=tr('取消'),command=cancel).pack(side='left')
    locate=ttk.Button(buttons,text=tr('看上下文'),command=locate_first,state='disabled')
    locate.pack(side='left',padx=6)
    submit=ttk.Button(buttons,text=tr('预览所选遮盖'),state='disabled',command=next_step)
    submit.pack(side='right')
    table.focus_set()
    return w

def mask_preview(page,tr,reader,result,apply):
    """Exact edited rows, paged and isolated. Never run the commands shown here."""
    import tkinter as tk
    from tkinter import ttk
    w=tk.Toplevel(page)
    w.title(tr('本机遮盖预览'))
    w.transient(page)
    w.grab_set()
    w.geometry(f'{min(920,page.winfo_screenwidth()-80)}x{min(630,page.winfo_screenheight()-105)}')
    def close(_=None):
        w.destroy()
        page.grab_set()
    w.protocol('WM_DELETE_WINDOW',close)
    w.bind('<Escape>',close)
    box=ttk.Frame(w,padding=12)
    box.pack(fill='both',expand=True)
    ttk.Label(box,text=tr('涉及 {lines} 行，共替换 {count} 处。尚未写入，不会上传。').format(
              lines=len(result['lines']),count=result['count']),style='Section.TLabel').pack(anchor='w',pady=5)
    ttk.Label(box,text=tr('只改本机清洗正文。标题和备注将保留，不会一起遮盖。发送前请重新逐行复核，并检查标题、备注和型号。'),wraplength=650).pack(anchor='w')
    buttons=ttk.Frame(box)
    buttons.pack(side='bottom',fill='x',pady=(8,0))
    ttk.Button(buttons,text=tr('取消'),command=close).pack(side='left')
    def save():
        close()
        apply(result['digest'])
    ttk.Button(buttons,text=tr('确认仅替换本机副本'),command=save).pack(side='right')
    where=ttk.Combobox(box,state='readonly',values=['#'+str(n) for n in result['lines']],width=17)
    where.pack(anchor='w',pady=6)
    where.current(0)
    # Use exact JSON lines, one at a time. Reuse the existing document pager even for huge tool inputs.
    rows=result['body'].split('\n')
    tabs=ttk.Notebook(box)
    tabs.pack(fill='both',expand=True)
    def update(_=None):
        n=result['lines'][where.current()]
        for child in tabs.winfo_children():child.destroy()
        document_tab(tabs,tr,tr('替换前'),reader.raw(n))
        document_tab(tabs,tr,tr('替换后'),rows[n-1].rstrip('\r'))
        tabs.select(1)
    where.bind('<<ComboboxSelected>>',update)
    update()
    return w

def client(r,link):
    spec=r.extension('adapters').CLIENTS.get(link.get('agent'))
    if not spec:return '—'
    mode=link.get('local_launcher') or link.get('mode')
    surface={'cli':'CLI','kimi-cli':'CLI','desktop/IDE':'Desktop / IDE','desktop':'Desktop',
             'headless':'CLI','kimi-app':'Desktop','subagent':'Subagent'}.get(mode,'')
    return spec.title+(' · '+surface if surface and not spec.title.endswith(surface) else '')

def choose(parent,tr,items,coverage,evidence,start,*,skipped=()):
    import tkinter as tk
    from tkinter import ttk
    chooser=tk.Toplevel(parent)
    chooser.title(tr('选择要在本机清洗的完整会话'))
    chooser.transient(parent)
    chooser.grab_set()
    def close(_=None):
        chooser.destroy()
        parent.grab_set()
    chooser.protocol('WM_DELETE_WINDOW',close)
    chooser.bind('<Escape>',close)
    skin=ttk.Style(chooser)
    paper=skin.lookup('Paper.TFrame','background') or skin.lookup('TFrame','background')
    ink=skin.lookup('TLabel','foreground') or 'black'
    chooser.configure(background=skin.lookup('TFrame','background'))
    ttk.Label(chooser,text=tr('请对照时间线选择轮次。每条对应整个会话，可能含多轮或跨项目内容。'),
              wraplength=510,justify='left').grid(row=0,column=0,columnspan=2,padx=16,pady=13,sticky='w')
    listing=tk.Listbox(chooser,width=64,height=max(2,min(len(items),7)),exportselection=False,selectmode='browse',
                       background=paper,foreground=ink,selectbackground='#2458ac',selectforeground='white',
                       activestyle='none',borderwidth=0,highlightthickness=1)
    listing.grid(row=1,column=0,sticky='nsew',padx=(16,0))
    scroll=ttk.Scrollbar(chooser,command=listing.yview)
    scroll.grid(row=1,column=1,sticky='ns',padx=(0,16))
    listing.configure(yscrollcommand=scroll.set)
    chooser.columnconfigure(0,weight=1)
    chooser.rowconfigure(1,weight=1)
    for item in items:
        listing.insert('end','  '+time.strftime('%Y-%m-%d %H:%M',time.localtime(item['time']))+
                       '    '+item['round']+'    '+item['client'])
    explanation=ttk.Label(chooser,wraplength=510,justify='left')
    explanation.grid(row=2,column=0,columnspan=2,padx=16,pady=12,sticky='w')
    row=ttk.Frame(chooser)
    row.grid(row=3,column=0,columnspan=2,padx=16,pady=(0,14),sticky='ew')
    def describe(_=None):
        selection=listing.curselection()
        submit.configure(state='normal' if selection else 'disabled')
        if not selection:
            explanation.configure(text=tr('请先点选上方一条会话，核对后再清洗。'))
            return
        item=coverage.get(items[selection[0]]['round'])
        lines=evidence(item,tr)
        if item:lines.insert(0,tr('会话留档中有 {changes} 个改动步骤和 {checks} 次验证。').format(**item))
        explanation.configure(text='\n'.join(lines))
    def prep():
        if not listing.curselection():return
        turn=items[listing.curselection()[0]]['round']
        submit.configure(state='disabled')
        close()
        start(turn)
    ttk.Button(row,text=tr('取消'),command=close).pack(side='left')
    if skipped:
        from tkinter import messagebox
        title=tr('哪些会话未列入？')
        ttk.Button(row,text=title,command=lambda:messagebox.showinfo(title,'\n'.join(skipped),parent=chooser)).pack(side='left',padx=8)
    submit=ttk.Button(row,text=tr('仅在本机清洗，不上传'),command=prep,style='Primary.TButton',state='disabled')
    submit.pack(side='right')
    listing.bind('<<ListboxSelect>>',describe)
    describe()
    listing.focus_set()
    return chooser

def schedule(parent,r,api,tr,refresh):
    import tkinter as tk
    from tkinter import ttk,messagebox
    data=api.status(r)
    win,box=r.extension('dashboard').modal(parent,tr('定期清洗…'))
    def close(_=None):
        win.destroy()
        parent.grab_set()
    win.protocol('WM_DELETE_WINDOW',close)
    win.bind('<Escape>',close)
    ttk.Label(box,text=r.ROOT.name,style='Section.TLabel').pack(anchor='w')
    def label(text):ttk.Label(box,text=tr(text),justify='left',wraplength=440).pack(anchor='w',pady=6)
    label('只处理启用后新建的 Codex 主会话。每个聊天算一个，子代理不计入。同一聊天多轮合并，结束并静置 10 分钟后处理。')
    choice=ttk.Combobox(box,values=[tr(k) for k in MODES],state='readonly',width=34)
    choice.current(api.MODES.index(data['mode']))
    choice.pack(fill='x',pady=6)
    row=ttk.Frame(box)
    row.pack(fill='x')
    ttk.Label(row,text=tr('数量门槛（1–100 个会话）')).pack(side='left')
    number=tk.StringVar(win,value=str(data['threshold']))
    count=ttk.Spinbox(row,from_=1,to=100,textvariable=number,width=6)
    count.pack(side='right')
    def update(_=None):count.configure(state='normal' if choice.current() in (2,3) else 'disabled')
    choice.bind('<<ComboboxSelected>>',update)
    update()
    local=tk.BooleanVar(win,value=data.get('local_only',False))
    ttk.Checkbutton(box,text=tr('仅本地复核，明确允许此项目根目录'),variable=local).pack(anchor='w',pady=(10,0))
    label('勾选后，允许在已排除的项目根目录清洗新会话，不含子目录。副本不能发送，不修改 CommonTraces 规则。')
    label('每天指每隔 24 小时。后台留档运行时依次处理。清洗完整会话可能包含跨项目内容，只生成本地副本，不登录、不上传。')
    label('关闭后清空待办，已开始的清洗可以完成，原件和结果保留。')
    def save():
        mode=api.MODES[choice.current()]
        text=number.get() if mode in ('count','either') else str(data['threshold'])
        if not text.isascii() or not text.isdecimal() or len(text)>3 or not 1<=int(text)<=100:
            messagebox.showerror(win.title(),tr('请输入 1 到 100 的整数。'),parent=win)
            return
        prompt=tr('允许此项目按所选条件在本机清洗完整会话？不会上传。')
        if local.get():prompt+='\n'+tr('此授权包括被排除的根目录，只能在本机查看。')
        if mode!='off' and not messagebox.askyesno(win.title(),r.ROOT.name+'\n'+prompt,default='no',parent=win):return
        try:api.configure(r,mode,int(text),local_only=local.get())
        except (OSError,ValueError):
            messagebox.showerror(win.title(),tr('未保存。请核对项目和 Codex 接入状态。'),parent=win)
            return
        close()
        refresh()
    ttk.Button(box,text=tr('保存设置'),style='Primary.TButton',command=save).pack(fill='x',pady=6)
    return win

def progress(data,tr):
    job=data['job']
    if job:
        minutes,seconds=divmod(max(0,int(time.time())-job['started']),60)
        size=f"  ·  {job['size']/1048576:.1f} MiB" if 'size' in job else ''
        stage=tr(PHASE[job['phase']])
        if job['phase']=='cleaning' and 'percent' in job:
            stage+=' · '+tr('模型读取 {percent}%').format(percent=job['percent'])
        return stage+size+f'  ·  {minutes:02}:{seconds:02d}\n'+tr('可关闭窗口。重新打开此项目的上传轨迹即可查看进度，不会自动上传。')
    if data['results']:return tr(RESULT.get(data['results'][0].get('state'),RESULT['failed']))
    return ''

def recent(parent,r,api,tr,open_review):
    from tkinter import ttk
    data=api.status(r)
    win,box=r.extension('dashboard').modal(parent,tr('本机清洗记录…'))
    def close(_=None):
        win.destroy()
        parent.grab_set()
    win.protocol('WM_DELETE_WINDOW',close)
    win.bind('<Escape>',close)
    ttk.Label(box,text=tr('最近 64 次本机清洗。仅本人点选才会打开副本。'),wraplength=490).pack(anchor='w',pady=5)
    area=ttk.Frame(box)
    area.pack(fill='both',expand=True,pady=6)
    table=ttk.Treeview(area,columns=('when','client','round','result'),show='headings',height=9,selectmode='browse')
    for col,title,width in [('when','时间',110),('client','客户端',163),('round','轮次',118),('result','状态',202)]:
        table.heading(col,text=tr(title))
        table.column(col,width=width)
    names=r.extension('adapters').names()
    for i,item in enumerate(data['results']):
        table.insert('','end',iid=str(i),values=(time.strftime('%m-%d %H:%M',time.localtime(item['time'])),
                    names.get(item.get('agent'),'—'),item['round'],tr(RESULT.get(item.get('state'),RESULT['failed']))))
    scroll=ttk.Scrollbar(area,command=table.yview)
    scroll.pack(side='right',fill='y')
    table.configure(yscrollcommand=scroll.set)
    table.pack(side='left',fill='both',expand=True)
    info=ttk.Label(box,wraplength=445)
    info.pack(anchor='w',pady=6)
    def selected(_=None):
        if not table.selection():return
        item=data['results'][int(table.selection()[0])]
        info.configure(text=tr(RESULT.get(item.get('state'),RESULT['failed'])))
        show.configure(state='normal' if item.get('folder') else 'disabled')
    def view():
        if not table.selection():return
        item=data['results'][int(table.selection()[0])]
        if item.get('folder'):
            close()
            open_review(item['folder'])
    show=ttk.Button(box,text=tr('查看清洗结果'),command=view,state='disabled')
    show.pack(fill='x')
    table.bind('<<TreeviewSelect>>',selected)
    table.bind('<Return>',lambda _:view())
    table.bind('<Double-1>',lambda e:view() if table.identify_row(e.y) else None)
    return win

def sent(parent,r,tr,language,items,refresh):
    """Preview only the exact files with confirmed delivery. No default selection."""
    import tkinter as tk
    from tkinter import ttk,messagebox
    api=r.extension('sent_reviews')
    win,box=r.extension('dashboard').modal(parent,tr('清理已发送副本…'))
    def close(_=None):
        win.destroy()
        parent.grab_set()
    win.protocol('WM_DELETE_WINDOW',close)
    win.bind('<Escape>',close)
    ttk.Label(box,text=r.extension('projects').panel_title(r),style='Section.TLabel',wraplength=495).pack(anchor='w')
    def note(key):
        ttk.Label(box,text=tr(key),wraplength=495,justify='left').pack(anchor='w',pady=5)
    if not items:
        note('没有可核对成功回执的本地草稿副本。发送状态不明、文件变动或缺少回执时不会清理。')
        ttk.Button(box,text=tr('关闭'),command=close).pack(anchor='e')
        return win
    note('永久移除所选本地清洗副本、报告和回执，同时断开对应的本机公开编号关联。保留防重送标记、原始会话、项目留档和网站内容。无法撤销。')
    area=ttk.Frame(box)
    area.pack(fill='both',expand=True,pady=6)
    table=ttk.Treeview(area,columns=('when','round','size'),show='headings',height=7,selectmode='extended')
    for col,title,width in [('when','发送时间',140),('round','复核代号',229),('size','大小',108)]:
        table.heading(col,text=tr(title));table.column(col,width=width)
    scroll=ttk.Scrollbar(area,command=table.yview)
    scroll.pack(side='right',fill='y')
    table.configure(yscrollcommand=scroll.set)
    table.pack(side='left',fill='both',expand=True)
    for i,item in enumerate(items):
        table.insert('','end',iid=str(i),values=(time.strftime('%m-%d %H:%M',time.localtime(item['time'])),
                     item['folder'],f"{item['bytes']/1048576:.2f} MiB"))
    size=ttk.Label(box)
    size.pack(anchor='w',pady=5)
    ack=tk.BooleanVar(win)
    def selected():return [items[int(i)] for i in table.selection()]
    def update(_=None):
        rows=selected()
        size.configure(text=tr('已选 {count} 份，本地文件共 {size}。').format(count=len(rows),
                       size=f"{sum(row['bytes'] for row in rows)/1048576:.2f} MiB"))
        submit.configure(state='normal' if rows and ack.get() else 'disabled')
    def changed(_):
        ack.set(False)
        update()
    ttk.Checkbutton(box,text=tr('我已核对网站上的草稿，确认清理后无法撤销'),variable=ack,command=update).pack(anchor='w')
    note('请本人核对项目和范围。不要让 AI 代填、代点或代为验证。')
    def confirm():
        if not ack.get() or not selected():return
        rows=selected()
        ack.set(False)
        update()
        try:api.remove(r,rows,win,language)
        except (ValueError,OSError):
            messagebox.showwarning(win.title(),tr('清理未完成。请检查本人验证结果，重新打开并核对剩余副本。'),parent=win)
        close()
        refresh()
    actions=ttk.Frame(box)
    actions.pack(fill='x',pady=8)
    ttk.Button(actions,text=tr('取消'),command=close).pack(side='left')
    submit=ttk.Button(actions,text=tr('本人验证并永久清理…'),style='Risk.TButton',command=confirm)
    submit.pack(side='right')
    table.bind('<<TreeviewSelect>>',changed)
    update()
    return win
