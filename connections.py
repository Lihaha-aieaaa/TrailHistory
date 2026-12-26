"""Optional desktop controls for the default installation. No network calls on open."""
import json,queue,secrets,threading,time,webbrowser

def open_panel(parent,r,change,refresh):
    import tkinter as tk
    from tkinter import ttk,messagebox,simpledialog
    from tkinter.scrolledtext import ScrolledText
    languages=r.extension('languages')
    language=languages.read(languages.preference())
    def tr(key):return languages.translate(language,key)
    remote=r.extension('remote')
    share=r.extension('share')
    win=tk.Toplevel(parent)
    win.title('TrailHistory · '+tr('连接与分享'))
    win.transient(parent)
    win.grab_set()

    box=ttk.Frame(win,padding=18)
    box.pack(fill='both',expand=True)
    status=tk.StringVar(value=tr('登录、私有同步和分享可分别使用。'))
    buttons=[]
    def label(text):
        ttk.Label(box,text=text,wraplength=510).pack(anchor='w',pady=4)
    def button(text,fn):
        b=ttk.Button(box,text=text,command=fn)
        b.pack(fill='x',pady=3)
        buttons.append(b)
    def ask(title,text,**kw):
        return simpledialog.askstring(title,text,parent=win,**kw)
    def yes(title,text):
        return messagebox.askyesno(title,text,parent=win,default='no')
    def job(title,work,done):
        # Only the main thread touches Tk. Keep the panel responsive during login and downloads.
        results=queue.Queue()
        def worker():
            try:results.put((done,work(lambda text:results.put((status.set,text)))))
            except Exception as exc:results.put((None,str(exc)))
        def poll():
            try:callback,value=results.get_nowait()
            except queue.Empty:
                win.after(100,poll)
                return
            if callback==status.set:
                callback(value)
                win.after(100,poll)
                return
            for b in buttons:b.configure(state='normal')
            win.protocol('WM_DELETE_WINDOW',win.destroy)
            status.set(tr('操作完成') if callback else tr('操作未完成'))
            if callback:callback(value)
            else:messagebox.showerror(title,value,parent=win)
        win.protocol('WM_DELETE_WINDOW',lambda:status.set(tr('请等待当前操作完成。')))
        for b in buttons:b.configure(state='disabled')
        status.set(title+'…')
        threading.Thread(target=worker,daemon=True).start()
        win.after(100,poll)
    def finish(_):
        win.destroy()
        refresh()
    label(tr('项目客户端'))
    def clients():
        chosen=[name for name,val in flags.items() if val.get()]
        if not chosen:return
        if yes(tr('接入项目'),tr('在这个项目写入所选客户端的钩子，记录筛查后的提示词和工具事件。请在客户端里审阅并重开项目。')):
            job(tr('正在接入'),lambda _:change(*[v for name in chosen for v in ('--enable',name)]),finish)
    row=ttk.Frame(box)
    row.pack(anchor='w')
    flags={}
    for key in r.extension('hooks').PROJECT_HOOKS:
        if not r.CFG.get(key):
            flags[key]=tk.BooleanVar()
            ttk.Checkbutton(row,text=key,variable=flags[key]).pack(side='left',padx=3)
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
            identity=remote.create(gh,repo)
            note(tr('已建私有仓库，正在核对身份和权限…'))
            try:
                change('--github',repo,'--expected-id',str(identity))
            except Exception as exc:
                raise RuntimeError(tr('已创建 {repo}，请检查绑定状态，不要重复建库。').format(repo=repo)+'\n'+str(exc)) from exc
        def bound(_):
            messagebox.showinfo(tr('已启用私有同步'),repo+'\n'+tr('后台会在运行时自动推送。可在连接面板立即同步并核对。'),parent=win)
            finish(None)
        job(tr('创建私有仓库'),connect,bound)
    if not r.REPO:button(tr('创建私有仓库并开启自动同步'),create)
    else:
        def sync(_):r.sync(force=True)
        button(tr('立即核对并同步'),lambda:job(tr('同步中'),sync,lambda _:status.set(tr('远端已核对')+'　'+r.head()[:12])))
    label(tr('CommonTraces　仅支持有原始记录的 Codex 会话'))
    def available():
        if share.executable():return True
        if yes(tr('安装 CommonTraces'),tr('下载并校验官方 CLI 0.4.9？安装完成后请再次点击原按钮。')):
            job(tr('安装 CommonTraces'),lambda _:share.install(remote.fetch),lambda _:status.set(tr('已安装，请继续操作。')))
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
    button(tr('登录或检查 CommonTraces 账号'),login)
    def configure():
        if not available():return
        rules=share.cli('folders')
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
            if include:share.cli('include',str(r.ROOT))
        job(tr('准备本地清洗'),work,lambda _:status.set(tr('已就绪，未上传任何会话。')))
    button(tr('检查清洗工具与项目允许范围'),configure)
    def review(pair):
        link,folder=pair
        page=tk.Toplevel(win)
        page.title(tr('本地复核')+' · '+link['round'])
        page.transient(win)
        page.grab_set()
        page.protocol('WM_DELETE_WINDOW',lambda:(page.destroy(),win.grab_set()))
        ttk.Label(page,text=tr('逐行检查完整会话、疑点和备注，尤其是姓名、路径和未公开信息。')).pack(pady=5)
        if share.generation(r):
            ttk.Label(page,text=tr('本地清理不会裁剪原始会话。分享整份会话可能再次包含已清理的步骤。'),wraplength=550).pack(pady=4)
        tabs=ttk.Notebook(page)
        tabs.pack(fill='both',expand=True)
        for filename in ('trace.cleaned.jsonl','trace.review.json'):
            text=ScrolledText(tabs,width=80,height=21,wrap='word')
            tabs.add(text,text=filename)
            text.insert('end',(folder/filename).read_text(encoding='utf-8'))
            text.configure(state='disabled')
        title,notes,outcome=tk.StringVar(),tk.StringVar(),tk.StringVar(value='unsure')
        for field,var in [(tr('任务标题'),title),(tr('交付、验证与未测范围'),notes)]:
            ttk.Label(page,text=field).pack(anchor='w')
            ttk.Entry(page,textvariable=var).pack(fill='x')
        ttk.Combobox(page,textvariable=outcome,values=['worked','partly','failed','unsure'],state='readonly').pack()
        def send():
            meta=dict(title=title.get(),notes=notes.get(),outcome=outcome.get())
            def confirm(prompt):
                return simpledialog.askstring(tr('仅发送无图私有草稿'),prompt,parent=page) or ''
            send_button.configure(state='disabled')
            try:url=share.draft(r,link,folder,meta,confirm)
            except Exception:
                send_button.configure(state='normal')
                raise
            page.destroy()
            win.grab_set()
            status.set(tr('草稿已保存，未公开。'))
            webbrowser.open(url)
        send_button=ttk.Button(page,text=tr('我已复核，确认发送私有草稿…'),command=send)
        send_button.pack(pady=6)
    def choose():
        if not available():return
        items=share.closed_sessions(r)
        if not items:raise ValueError(tr('没有已结束且可核对的 Codex 会话。历史补录仅作项目证据。'))
        chooser=tk.Toplevel(win)
        chooser.title(tr('选择要在本机清洗的完整会话'))
        chooser.transient(win)
        chooser.grab_set()
        chooser.protocol('WM_DELETE_WINDOW',lambda:(chooser.destroy(),win.grab_set()))
        ttk.Label(chooser,text=tr('请对照时间线选择轮次。每条对应整个会话，可能含多轮或跨项目内容。'),wraplength=490).pack(pady=8)
        listing=tk.Listbox(chooser,width=64,height=12)
        listing.pack(fill='both',expand=True)
        for item in items:
            listing.insert('end',time.strftime('%Y-%m-%d %H:%M',time.localtime(item['time']))+
                           '    '+item['round']+'    '+item.get('mode','unknown'))
        def prep():
            if not listing.curselection():return
            link=items[listing.curselection()[0]]
            chooser.destroy()
            win.grab_set()
            def work(note):
                source=share.locate(r,link)
                r.extension('storage').guard(r)
                return link,share.prepare(r,r.HOME/'share',source,link['round'])
            job(tr('无图清洗中'),work,review)
        ttk.Button(chooser,text=tr('仅在本机清洗，不上传'),command=prep).pack(pady=6)
    button(tr('选择会话，清洗与复核…'),choose)
    ttk.Label(box,textvariable=status,wraplength=510).pack(anchor='w',pady=10)
