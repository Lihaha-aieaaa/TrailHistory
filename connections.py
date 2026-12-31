"""Optional desktop controls. No client reads or network calls on open."""
import queue,secrets,threading,time,webbrowser

def open_panel(parent,r,change,refresh,*,review_only=False,traces_only=False):
    import tkinter as tk
    from tkinter import ttk,messagebox,simpledialog
    languages=r.extension('languages')
    language=languages.read(languages.preference())
    def tr(key):return languages.translate(language,key)
    share=r.extension('share')
    if traces_only:share.require_project(r)
    search=r.extension('privacy_search')
    jobs=r.extension('redactions')
    panel=r.extension('redaction_panel')
    project_title=r.extension('projects').panel_title(r)
    win=tk.Toplevel(parent)
    if traces_only:win.title(tr('上传轨迹')+' · CommonTraces · '+project_title)
    else:win.title('TrailHistory · '+tr('本地复核' if review_only else '连接与分享'))
    if parent.winfo_viewable():win.transient(parent)
    win.protocol('WM_DELETE_WINDOW',win.destroy)
    win.grab_set()

    dashboard=r.extension('dashboard')
    box=dashboard.scroll_form(win)
    status=tk.StringVar(value=tr('未发送。公开发布需在网站另行操作。' if traces_only else
                                 '只提供本机检查，不登录、不发送。' if review_only else '登录、私有同步和分享可分别使用。'))
    buttons=[]
    def label(text):
        ttk.Label(box,text=text,wraplength=510).pack(anchor='w',pady=4)
    def button(text,fn,style='TButton'):
        b=ttk.Button(box,text=text,command=fn,style=style)
        b.pack(fill='x',pady=3)
        buttons.append(b)
        return b
    def ask(title,text,**kw):
        return simpledialog.askstring(title,text,parent=win,**kw)
    def yes(title,text):
        return messagebox.askyesno(title,text,parent=win,default='no')
    class Notice(Exception):
        """Only curated UI text. Never forward a nested exception."""
    busy=False
    timer=poll_timer=None
    def dispose(event):
        if event.widget is win:
            for handle in (timer,poll_timer):
                if handle is not None:win.after_cancel(handle)
    win.bind('<Destroy>',dispose,add='+')
    def job(title,work,done,*,read_only=False,on_error=None):
        # The thread never holds a Tk object or invokes a Tcl callback.
        nonlocal busy,poll_timer
        if busy:return
        busy=True
        results=queue.Queue()
        def worker():
            try:results.put(('done',work(lambda text:results.put(('status',text)))))
            except Notice as exc:results.put(('error',str(exc)))
            except Exception as exc:
                value=str(exc) if isinstance(exc,ValueError) else ''
                results.put(('error',value if value and not any(c in value for c in ('/','\\','\n')) else ''))
        def poll():
            nonlocal busy,poll_timer
            poll_timer=None
            try:kind,value=results.get_nowait()
            except queue.Empty:
                poll_timer=win.after(100,poll)
                return
            if kind=='status':
                status.set(value)
                poll_timer=win.after(100,poll)
                return
            busy=False
            for b in buttons:b.configure(state='normal')
            win.protocol('WM_DELETE_WINDOW',win.destroy)
            status.set(tr('操作完成') if kind=='done' else tr('操作未完成'))
            update_job()
            if kind=='done':done(value)
            else:
                parent=on_error() if on_error else win
                messagebox.showerror(title,tr(value or '操作未完成，请检查本机工具和项目权限。'),parent=parent)
        # A hidden review form belongs to this window until restore() runs.
        if not read_only or on_error:win.protocol('WM_DELETE_WINDOW',lambda:status.set(tr('请等待当前操作完成。')))
        for b in buttons:b.configure(state='disabled')
        status.set(title+'…')
        threading.Thread(target=worker,daemon=True).start()
        poll_timer=win.after(100,poll)
    if not (traces_only or review_only):
        remote=r.extension('remote')
        def finish(_):
            win.destroy()
            refresh()
        label(tr('项目客户端'))
        def clients():
            chosen=[name for name,val in flags.items() if val.get()]
            if not chosen:return
            if yes(tr('接入项目'),tr('在这个项目写入所选客户端的钩子，记录工具事件。提示词按项目设置记录。请在客户端里审阅并重开项目。')):
                job(tr('正在接入'),lambda _:change(*[v for name in chosen for v in ('--enable',name)]),finish)
        row=ttk.Frame(box)
        row.pack(anchor='w')
        flags={}
        for key in r.extension('hooks').PROJECT_HOOKS:
            if not r.CFG.get(key):
                flags[key]=tk.BooleanVar()
                pos=len(flags)-1
                ttk.Checkbutton(row,text=r.extension('adapters').CLIENTS[key].title,variable=flags[key]).grid(
                    row=pos//3,column=pos%3,sticky='w',padx=3)
        if flags:button(tr('接入勾选的客户端'),clients)
        else:label(tr('已接入所有项目钩子'))
        label('GitHub　'+(r.REPO or tr('未启用同步')))
        account=[]
        def github():
            try:remote.executable()
            except FileNotFoundError:
                if not yes(tr('需要 GitHub CLI'),tr('从 GitHub 下载校验过的 gh 到当前用户目录？')):return
            def sign_in(note):
                try:gh=remote.executable()
                except FileNotFoundError:gh=remote.install()
                def code(value):
                    note(tr('在 github.com/login/device 输入一次性代码')+'  '+value)
                    webbrowser.open('https://github.com/login/device')
                return gh,remote.login(gh,code)
            def ready(result):
                account[:]=result
                status.set(tr('GitHub 已登录')+'　'+result[1])
            job(tr('连接 GitHub'),sign_in,ready)
        button(tr('登录或检查 GitHub 账号'),github)
        def create():
            if not account:
                status.set(tr('请先点击上方 GitHub 登录按钮。'))
                return
            gh,owner=account
            name=ask(tr('新建私有仓库'),tr('仓库名'),initialvalue='trail-history-'+secrets.token_hex(4))
            if not name:return
            repo=owner+'/'+name.strip()
            remote.check_name(repo)
            count=r.git('rev-list','--count','main')
            summary='\n'.join([repo,tr('项目')+'  '+str(r.ROOT),tr('当前范围')+'  '+', '.join(r.CFG['scope']),
                tr('会上传全部 {count} 条历史提交及未来改动，包括已删除的源码、筛查后的提示词和测试摘要。请先在时间线检查隐私。').format(count=count),
                tr('不会上传 CommonTraces。继续吗？')])
            if not yes(tr('确认新建私有仓库并启用持续同步'),summary):return
            def connect(note):
                if r.scope.has_local_only_prompts(r):
                    raise ValueError(tr('历史中有仅限本机保存的提示词，无法开启远程同步。'))
                identity=remote.create(gh,repo)
                note(tr('已建私有仓库，正在核对身份和权限…'))
                try:
                    change('--github',repo,'--expected-id',str(identity))
                except Exception as exc:
                    raise Notice(tr('已创建 {repo}，请检查绑定状态，不要重复建库。').format(repo=repo)) from exc
            def bound(_):
                messagebox.showinfo(tr('已启用私有同步'),repo+'\n'+tr('后台会在运行时自动推送。可在连接面板立即同步并核对。'),parent=win)
                finish(None)
            job(tr('创建私有仓库'),connect,bound)
        if not r.REPO:button(tr('创建私有仓库并开启自动同步'),create)
        else:
            def sync(_):r.sync(force=True)
            button(tr('立即核对并同步'),lambda:job(tr('同步中'),sync,lambda _:status.set(tr('远端已核对')+'　'+r.head()[:12])))
    if traces_only:
        ttk.Label(box,text='CommonTraces  ·  '+project_title,style='Section.TLabel',wraplength=510).pack(anchor='w')
        if r.extension('prompt_policy').disabled(r):label(tr(r.extension('dashboard').PROMPT_NOTICE))
        else:label(tr('按客户端选择已结束的会话，在本机清洗并逐行复核。\n经你确认后，只发送这一份无图私有草稿。'))
    else:label(tr('CommonTraces　按客户端分别复核原始会话'))
    def available():
        if share.executable():return True
        if review_only:raise ValueError(tr('请先安装 CommonTraces。'))
        if yes(tr('安装 CommonTraces'),tr('下载并校验官方 CLI 0.4.9？安装完成后请再次点击原按钮。')):
            job(tr('安装 CommonTraces'),lambda _:share.install(r.extension('remote').fetch),lambda _:status.set(tr('已安装，请继续操作。')))
        return False
    def login():
        if not available():return
        def sign_in(note):
            state=share.cli('whoami')
            if not state['logged_in']:
                data=state.get('waiting_for_approval') or share.cli('login')
                if not data['url'].startswith(share.SITE+'/device'):raise ValueError(tr('请检查授权地址'))
                note(tr('请在 CommonTraces 网页确认登录')+'　'+data['code'])
                webbrowser.open(data['url'])
                for _ in range(60):
                    time.sleep(4)
                    state=share.cli('whoami')
                    if state['logged_in']:break
                else:raise RuntimeError(tr('等待超时，请重试登录检查。'))
            return state['name']
        job(tr('连接 CommonTraces'),sign_in,lambda name:status.set(tr('CommonTraces 已登录')+'　'+name))
    def configure():
        share.require_project(r)
        if not available():return
        job(tr('准备本地清洗'),lambda _:share.cli('folders'),confirm_setup,read_only=True)
    def confirm_setup(rules):
        include=not share.permitted(r.ROOT,rules)
        if include and any(share.matches(r.ROOT,x) for x in rules.get('exclude',[])):
            raise ValueError(tr('项目已被排除，保留原设置。'))
        if include and any(c in str(r.ROOT) for c in '*?['):raise ValueError(tr('目录含通配符，请在 CLI 检查允许范围。'))
        text=tr('检查本地脱敏模型与 Gitleaks，缺失时下载（约 300 MB）。')
        if include:text+='\n'+tr('将以下项目加入 CommonTraces 全局允许列表，保留原有规则。首次设置会限制其他项目。')+'\n'+str(r.ROOT)
        if not yes(tr('准备本地清洗'),text):return
        def work(note):
            for tool in ('gitleaks','model'):
                state=share.cli(tool)
                if state.get('off'):raise ValueError(tool+' '+tr('已禁用'))
                if not state['installed']:
                    note(tr('正在安装 {tool}，可能需要几分钟…').format(tool=tool))
                    share.cli(tool,'install')
                    if not share.cli(tool)['installed']:raise ValueError(tool+' '+tr('未就绪'))
            if include:
                share.require_project(r)
                if share.cli('folders')!=rules:raise ValueError(tr('请先检查 CommonTraces 目录允许及排除列表'))
                share.cli('include',str(r.ROOT))
        job(tr('准备本地清洗'),work,lambda _:status.set(tr('已就绪，未上传任何会话。')))
    def prepare(pair,choices=()):
        view=panel.prepare_view(r,pair)
        link,folder,_,_,_,archive=pair
        sent=share.attempted(folder)
        try:linked=folder.name in r.extension('publication').read(r)
        except (OSError,ValueError,TypeError,KeyError):linked=None
        if choices:
            try:available=r.extension('draft_models').options(r,link,getattr(archive,'model_refs',()))
            except (ValueError,OSError,TimeoutError):available=()
            choices=tuple(c for c in choices if c in available)
        return view,sent,linked,choices
    def review(prepared,form=None):
        (pair,docs,shown,reader),attempted,linked,retained=prepared
        link,folder,summary,index,scope,archive=pair
        local_only=summary.get('local_only',False)
        page=tk.Toplevel(win)
        client=panel.client(r,link)
        page.title(tr('本地复核')+' · '+project_title+' · '+client+' · '+link['round'])
        width=min(1010,max(560,page.winfo_screenwidth()-72))
        height=min(740,max(420,page.winfo_screenheight()-106))
        page.geometry(f'{width}x{height}')
        page.minsize(min(width,730),min(height,496))
        page.transient(win)
        page.grab_set()
        def close(_=None):
            page.destroy()
            win.grab_set()
        page.protocol('WM_DELETE_WINDOW',close)
        ttk.Label(page,text=tr('逐行检查完整会话、疑点和备注，尤其是姓名、路径和未公开信息。'),
                  wraplength=min(width-38,690),justify='left').pack(anchor='w',padx=13,pady=(10,6))
        if share.generation(r):
            ttk.Label(page,text=tr('本地清理不会裁剪原始会话。分享整份会话可能再次包含已清理的步骤。'),
                      wraplength=min(width-38,690)).pack(anchor='w',padx=13,pady=4)
        footer=ttk.Frame(page,padding=(12,6))
        footer.pack(side='bottom',fill='x')
        ttk.Button(footer,text=tr('关闭'),style='Inline.TButton',command=close).pack(side='right')
        ttk.Label(footer,text=client+'  ·  SHA-256  '+shown[0][:16]+'…',style='Small.TLabel').pack(side='left')
        skin=ttk.Style(page)
        skin.configure('Review.Manager.TNotebook.Tab',padding=(8,8))
        skin.map('Review.Manager.TNotebook.Tab',padding=[('selected',(8,8))])
        tabs=ttk.Notebook(page,style='Review.Manager.TNotebook')
        tabs.pack(fill='both',expand=True,padx=10)
        summary_tab=ttk.Frame(tabs)
        tabs.add(summary_tab,text=tr('检查结果'))
        summary_box=dashboard.scroll_form(summary_tab)
        show_original=panel.document_tab(tabs,tr,tr('清洗原文'),docs['trace.cleaned.jsonl'])
        panel.document_tab(tabs,tr,tr('复核报告'),docs['trace.review.json'],private=True)
        show_line=r.extension('review_reader').conversation(tabs,tr,reader,show_original,panel.Document,docs['trace.review.json'])
        def note(key):
            ttk.Label(summary_box,text=tr(key).format(**summary),wraplength=555,justify='left').pack(anchor='w',pady=4)
        ttk.Label(summary_box,text='\n'.join(search.evidence(scope,tr)),wraplength=550,justify='left').pack(anchor='w',pady=3)
        note('提示词 {user} 条，模型回复 {assistant} 条，工具调用与返回配对 {pairs} 组，未配对 {unmatched} 项。')
        if not summary['reply_after_request']:note('最后一条提示词后缺少文字回复。')
        elif not summary['reply_after_tools']:note('最后一次工具调用后缺少文字回复。')
        note('副本含 {aliases} 处本机遮盖。模型标出 {unsure_count} 个待核对项。')
        superseded=summary.get('superseded',False)
        if superseded:note('会话已有新轮次。这是旧副本，只能查看。请在会话结束后重新清洗。')
        if summary['blocked']:note('仍有敏感内容，本次不能发送。')
        if local_only:note('仅供本机复核。这份副本不能发送。')
        note('点选行号核对清洗副本。工具记录配对不代表任务已经完成。')
        numbers=sorted(reader.groups['issues']|reader.groups['gap'])
        if numbers:
            picker=ttk.Combobox(summary_box,state='readonly',width=42)
            blocked=set(summary['blocked'])
            unsure=set(summary['unsure'])
            values=[tr('禁止发送' if n in blocked else '待核对' if n in unsure else '记录缺口')+'   #'+str(n) for n in numbers]
            picker.configure(values=values)
            picker.pack(anchor='w',pady=5)
            def jump(_):
                if picker.current()<0:return
                show_line(numbers[picker.current()])
            picker.bind('<<ComboboxSelected>>',jump)
            picker.set(tr('选择要核对的行'))
        if attempted:note('此副本已尝试发送，请在网站核对，勿重复发送。')
        can_edit=not (superseded or summary['blocked'] or local_only or attempted)
        can_send=can_edit and not review_only and linked is False
        if can_edit:
            local_tab=ttk.Frame(tabs)
            tabs.add(local_tab,text=tr('额外遮盖'))
            local=dashboard.scroll_form(local_tab)
            ttk.Label(local,text=tr('复核摘要只含代号。给模型看文字需另选行并确认。'),wraplength=530).pack(anchor='w')
            codebar=ttk.Frame(local)
            codebar.pack(fill='x',pady=3)
            ttk.Label(codebar,text=folder.name,style='Small.TLabel').pack(side='left')
            def copy_id():
                page.clipboard_clear()
                page.clipboard_append(folder.name)
                copy_button.configure(text=tr('已复制代号'))
            copy_button=ttk.Button(codebar,text=tr('复制复核代号'),command=copy_id)
            copy_button.pack(side='right')
            def preview(terms):
                page.withdraw()
                win.grab_set()
                def restore():
                    page.deiconify()
                    page.grab_set()
                    return page
                def save(expected):
                    # Retain only this dialog's unsent input. No approval or send callback survives.
                    form=(title.get(),notes.get('1.0','end-1c'),outcome.current(),selected) if can_send else None
                    page.withdraw()
                    win.grab_set()
                    def work(_):
                        new_index=search.Index()
                        result=share.redact_local(r,link,folder,terms,index=new_index,shown=shown,preview_hash=expected)
                        return prepare((link,folder,result,new_index,scope,archive),form[3] if form else ())
                    def reopen(updated):
                        page.destroy()
                        review(updated,form)
                    job(tr('额外遮盖'),work,reopen,on_error=restore)
                def ready(result):
                    restore()
                    panel.mask_preview(page,tr,reader,result,save)
                job(tr('正在预览本机遮盖'),lambda _:share.preview_mask(r,folder,reader.body,terms,shown=shown),
                    ready,read_only=True,on_error=restore)
            def authorize(packet):
                return share.authorize_batch(r,link,folder,reader,shown,packet,consent=True)
            panel.assistance(local,tr,r.extension('review_advice'),r.extension('review_reader'),reader,
                             docs['trace.review.json'],index,summary,preview,show_line,
                             batch=r.extension('review_batch'),authorize=authorize)
            listbox=ttk.Frame(local)
            listbox.pack(fill='both',expand=True,pady=3)
            listing=tk.Listbox(listbox,exportselection=False,height=2,selectmode='browse')
            scroll=ttk.Scrollbar(listbox,command=listing.yview)
            scroll.pack(side='right',fill='y')
            listing.configure(yscrollcommand=scroll.set)
            listing.pack(side='left',fill='both',expand=True)
            choices=[]
            location=tk.StringVar()
            for (_,name),item in index.items.items():
                choices.append((name,item))
                num=search.numbers(item['positions'],4)
                listing.insert('end',f"{item['id']}    ×{item['count']}    {num}    {name}")
            ttk.Label(local,textvariable=location,wraplength=530).pack(anchor='w')
            if index.truncated or index.unavailable or archive.unavailable or archive.truncated:
                ttk.Label(local,text=tr('列表未覆盖全部内容，仍需逐行检查。')).pack(anchor='w')
            ttk.Label(local,text=tr('选取一项或输入要遮盖的姓名、项目名等。每次替换所有匹配的文字。'),wraplength=535).pack(anchor='w')
            field=ttk.Entry(local,exportselection=False)
            field.pack(fill='x',pady=4)
            def populate(_):
                if listing.curselection():
                    field.delete(0,'end')
                    ix=listing.curselection()[0]
                    name,item=choices[ix]
                    field.insert(0,name)
                    location.set(tr('副本行')+'  '+search.numbers(item['positions'])+'   ·   '+
                                 tr('同名候选步骤')+'  '+search.numbers(item['candidate_steps']))
                    show_button.configure(state='normal')
            listing.bind('<<ListboxSelect>>',populate)
            def show_item():
                if listing.curselection():show_line(choices[listing.curselection()[0]][1]['positions'][0])
            def apply_mask():
                term=field.get()
                if term.strip():preview([term])
            controls=ttk.Frame(local)
            controls.pack(fill='x')
            show_button=ttk.Button(controls,text=tr('查看首次出现的行'),state='disabled',command=show_item)
            show_button.pack(side='left')
            ttk.Button(controls,text=tr('仅替换清洗副本…'),command=apply_mask).pack(side='right')
        if not can_send:
            reason=('已更新，旧副本只读。请清洗最新轮次。' if superseded else
                    '已尝试发送，请到网站核对。' if attempted else '仍有敏感内容，本次不能发送。' if summary['blocked'] else
                    '此副本有公开关联记录，断开后也不能重复投稿。' if linked else
                    '无法核对本机回执，暂不能投稿。' if linked is None else
                    '仅本机复核，无法从此页发送。')
            ttk.Label(footer,text=tr(reason),style='Small.TLabel',wraplength=350).pack(side='left',padx=10)
            return
        draft=ttk.Frame(tabs,padding=(12,6))
        tabs.add(draft,text=tr('私有草稿'))
        ttk.Label(draft,text=tr('仅发送无图私有草稿'),style='Section.TLabel').pack(anchor='w')
        ttk.Label(draft,text=tr('草稿会离开本机。请核对分享权、完整副本、疑点和投稿信息。不会自动公开。'),
                  wraplength=620,justify='left').pack(anchor='w',pady=6)
        if reader.groups['gap']:
            ttk.Label(draft,text=tr('有 {n} 行记录缺口，请在备注中说明。').format(n=len(reader.groups['gap'])),
                      style='Warning.Status.TLabel').pack(anchor='w',pady=4)
        ttk.Label(draft,text=tr('任务标题')).pack(anchor='w',pady=(7,3))
        title=ttk.Entry(draft,exportselection=False)
        title.pack(fill='x')
        ttk.Label(draft,text=tr('交付、验证与未测范围')).pack(anchor='w',pady=(9,3))
        actions=ttk.Frame(draft)
        actions.pack(side='bottom',fill='x',pady=(4,0))
        models=r.extension('draft_models')
        selected=retained
        refs=getattr(archive,'model_refs',())
        model_row=ttk.Frame(draft)
        model_row.pack(side='bottom',fill='x',pady=(4,0))
        notes=panel.note_text(draft,form[1] if form else '')
        if form:
            title.insert(0,form[0])
            ttk.Label(footer,text=tr('已保留填写内容，请重新核对正文和型号。'),
                      style='Small.TLabel',wraplength=260).pack(side='left',padx=6)
        def content():return ' '.join(notes.get('1.0','end-1c').splitlines())
        count=ttk.Label(model_row,style='Small.TLabel')
        count.pack(side='right')
        def update_notes(_=None):
            total=len(models.compose(content(),selected))
            count.configure(text=tr('附加 {n} 项 · {count}/4000').format(n=len(selected),count=total))
            if notes.edit_modified():notes.edit_modified(False)
        notes.bind('<<Modified>>',update_notes)
        def apply(values):
            nonlocal selected
            selected=values
            update_notes()
        def choose_models():
            def restore():
                page.deiconify()
                page.grab_set()
                return page
            def ready(items):
                restore()
                if not items:
                    apply(())
                    messagebox.showinfo(tr('选择型号说明'),tr('该会话暂无可附加的型号说明。'),parent=page)
                    return
                panel.choose_models(page,tr,models,items,selected,content,apply)
            page.withdraw()
            win.grab_set()
            job(tr('核对本会话的型号'),lambda _:models.options(r,link,refs),ready,read_only=True,on_error=restore)
        if refs:
            ttk.Button(model_row,text=tr('选择型号说明…'),command=choose_models,style='Inline.TButton').pack(side='left')
        else:ttk.Label(model_row,text=tr('该会话暂无可附加的型号说明。'),style='Small.TLabel').pack(side='left')
        update_notes()
        ttk.Label(actions,text=tr('任务结果')).pack(side='left')
        outcome=ttk.Combobox(actions,values=['worked','partly','failed','unsure'],state='readonly',width=10)
        outcome.current(form[2] if form else 3)
        outcome.pack(side='left',padx=8)
        def send():
            meta=dict(title=title.get(),notes=content(),outcome=outcome.get())
            choices=selected
            def restore():
                page.deiconify()
                page.grab_set()
                send_button.configure(state='normal')
                return page
            def saved(url):
                page.destroy()
                status.set(tr('草稿已保存，未公开。'))
                button(tr('打开这份私有草稿 ↗'),lambda:webbrowser.open(url))
            def ready(result):
                prompt,dispatch=result
                restore()
                def approve(answer):
                    page.withdraw()
                    win.grab_set()
                    job(tr('正在核对并发送私有草稿'),lambda _:dispatch(answer),saved,on_error=restore)
                panel.confirm_draft(page,tr,prompt,approve)
            send_button.configure(state='disabled')
            page.withdraw()
            win.grab_set()
            job(tr('正在核对账号、原件与清洗副本'),
                lambda _:share.prepare_draft(r,link,folder,meta,shown=shown,model_notes=choices,tr=tr),ready,read_only=True,on_error=restore)
        send_button=ttk.Button(actions,text=tr('我已复核，确认发送私有草稿…'),command=send)
        send_button.pack(side='right')
    def start(turn):
        try:jobs.start(r,turn)
        except Exception:
            update_job()
            status.set(tr('请检查是否已有清洗任务，或会话已更新。未上传。'))
            return
        status.set('')
        update_job()
    def choose():
        share.require_project(r)
        if not available():return
        def load(_):
            skipped={}
            items=share.closed_sessions(r,skipped)
            reasons=search.exclusions(r,skipped,tr)
            if not items:return [],{},reasons
            data=share.plan(r,search.history(r),items,skipped)
            if not data['permitted']:raise ValueError(tr('请先检查 CommonTraces 目录允许及排除列表'))
            return [dict(i,client=panel.client(r,i)) for i in items],{row['round']:row for row in data['sessions']},reasons
        def ready(data):
            if not data[0]:
                messagebox.showinfo(tr('选择会话，清洗与复核…'),
                    '\n'.join([tr('没有可核对的已结束会话。历史补录仅作项目证据。'),*data[2]]),parent=win)
                return
            def request(turn):
                previous=next((i for i in jobs.status(r)['results'] if i['round']==turn and i.get('folder')),None)
                if previous and not yes(tr('本机清洗记录…'),tr('此轮已有清洗副本，是否仍要重新清洗？选择否将打开现有副本。')):
                    return inspect(previous['folder'])
                start(turn)
            panel.choose(win,tr,*data[:2],search.evidence,request,skipped=data[2])
        job(tr('正在核对会话和项目范围'),load,ready,read_only=True)
    def inspect(name,recheck=False):
        def load(_):
            pair=search.open_review(r,name,recheck=recheck,allow_blocked=not recheck)
            return prepare(pair)
        job(tr('正在校验清洗副本，可以关闭窗口') if not recheck else tr('本地复核'),load,review,read_only=not recheck)
    def reopen(recheck=False):
        share.require_project(r)
        if not available():return
        title=tr('复核外部脱敏…' if recheck else '打开已有复核副本…')
        def pick(names):
            if not names:
                messagebox.showinfo(title,tr('当前项目没有可选副本，请先选择已结束的会话进行本机清洗。'),parent=win)
                return
            dialog,body=dashboard.modal(win,title+' · '+project_title)
            hint=tr('选择或粘贴复核代号。仅核对这一份原件、报告和改过的副本，不发送。' if recheck else
                    '选择或粘贴本项目的复核代号。只读取已有副本和留档索引。')
            ttk.Label(body,text=hint,wraplength=490).pack(anchor='w')
            code=tk.StringVar(master=dialog)
            choice=ttk.Combobox(body,textvariable=code,values=names,width=50)
            choice.pack(fill='x',pady=10)
            def close(_=None):
                code.trace_remove('write',watch)
                dialog.destroy()
                win.grab_set()
            def submit(_=None):
                name=code.get().strip()
                if name not in names:return
                close()
                inspect(name,recheck)
            go=ttk.Button(body,text=tr('核对所选副本' if recheck else '查看所选副本'),command=submit,state='disabled')
            go.pack(side='right')
            ttk.Button(body,text=tr('取消'),command=close).pack(side='right',padx=6)
            def changed(*_):
                go.configure(state='normal' if code.get().strip() in names else 'disabled')
            watch=code.trace_add('write',changed)
            if len(names)==1:choice.current(0)
            choice.focus_set()
            dialog.bind('<Return>',submit)
            dialog.bind('<Escape>',close)
            dialog.protocol('WM_DELETE_WINDOW',close)
        job(title,lambda _:r.extension('publication').review_names(r,include_local=not recheck),pick,read_only=True)
    choose_button=button(tr('选择会话，清洗与复核…'),choose,'Primary.TButton' if traces_only else 'TButton')
    activity=ttk.Frame(box,style='Paper.TFrame',padding=(10,7))
    message=ttk.Label(activity,style='Paper.TLabel',wraplength=464,justify='left')
    message.pack(fill='x')
    def view_latest():
        if not busy:inspect(current_folder)
    current_folder=None
    show=ttk.Button(activity,text=tr('查看清洗结果'),command=view_latest,style='Inline.TButton')
    hide=ttk.Button(activity,text=tr('关闭窗口，后台继续'),command=win.destroy,style='Inline.TButton')
    def records():
        if not busy:panel.recent(win,r,jobs,tr,inspect)
    more=ttk.Button(activity,text=tr('本机清洗记录…'),command=records,style='Inline.TButton')
    def update_job():
        nonlocal timer,current_folder
        if timer is not None:win.after_cancel(timer)
        timer=None
        try:data=jobs.status(r)
        except Exception:
            status.set(tr('暂时无法核对清洗状态，请稍后重新打开。'))
            choose_button.configure(state='disabled')
            return
        running=bool(data['job'])
        recent=data['results']
        choose_button.configure(state='disabled' if running or busy else 'normal')
        text=panel.progress(data,tr)
        if data['mode']!='off':
            mode=tr(panel.MODES[jobs.MODES.index(data['mode'])])
            if data['mode'] in ('count','either'):mode+=f" ({data['threshold']})"
            active=data['job'] or {}
            waiting=len(data['pending'])-int(bool(active) and data['pending'].get(active.get('key'),{}).get('round')==active['round'])
            text+='\n'+mode+'  ·  '+tr('待清洗 {count} 个会话').format(count=waiting)
            if data.get('local_only'):text+='\n'+tr('仅限项目根目录，清洗副本不能上传。')
            if data.get('overflow'):text+='\n'+tr('待办已满，新会话需手动选择。')
        if data.get('damaged'):
            text+='\n'+tr('已隔离异常队列记录。其余会话仍会逐条核验。')
        if text:
            if not activity.winfo_manager():activity.pack(after=choose_button,fill='x',pady=5)
            message.configure(text=text.strip())
            current_folder=recent[0].get('folder') if recent and not running else None
            for control,visible in ((show,current_folder),(hide,running),(more,recent)):
                if visible:
                    if not control.winfo_manager():control.pack(side='left',pady=(5,0),padx=(0,6))
                    control.configure(state='disabled' if busy else 'normal')
                else:control.pack_forget()
        else:activity.pack_forget()
        if running or data['mode']!='off':
            timer=win.after(1000 if running else 15000,update_job)
    if traces_only:
        def clean_sent():
            def ready(items):panel.sent(win,r,tr,language,items,update_job)
            job(tr('核对本机发送回执'),lambda _:r.extension('sent_reviews').list_sent(r),ready,read_only=True)
        row=ttk.Frame(box)
        row.pack(fill='x',pady=3)
        def inline(key,command):
            control=ttk.Button(row,text=tr(key),command=command,style='Inline.TButton')
            control.pack(side='left',fill='x',expand=True,padx=3)
            buttons.append(control)
        if r.extension('adapters').enabled('codex',r.CFG) or (r.HOME/jobs.STATE).is_file():
            inline('定期清洗…',lambda:panel.schedule(win,r,jobs,tr,update_job))
        if r.extension('owner_check').availability():inline('清理已发送副本…',clean_sent)
    update_job()
    button(tr('打开已有复核副本…'),reopen)
    if not review_only:button(tr('复核外部脱敏…'),lambda:reopen(True))
    if not review_only:
        if traces_only:ttk.Separator(box).pack(fill='x',pady=8)
        button(tr('检查清洗工具与项目允许范围'),configure)
        button(tr('登录或检查 CommonTraces 账号'),login)
    if traces_only:
        button(tr('打开 CommonTraces 投稿页 ↗'),lambda:webbrowser.open(share.SITE+'/contribute'))
    ttk.Label(win,textvariable=status,wraplength=510).pack(side='bottom',fill='x',padx=12,pady=6,
                                                         before=win.winfo_children()[0])
    return win
