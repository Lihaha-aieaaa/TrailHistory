"""Optional desktop controls. No client reads or network calls on open."""
import json,queue,secrets,threading,time,webbrowser

def open_panel(parent,r,change,refresh,*,review_only=False,traces_only=False):
    import tkinter as tk
    from tkinter import ttk,messagebox,simpledialog
    from tkinter.scrolledtext import ScrolledText
    languages=r.extension('languages')
    language=languages.read(languages.preference())
    def tr(key):return languages.translate(language,key)
    share=r.extension('share')
    if traces_only:share.require_project(r)
    search=r.extension('privacy_search')
    win=tk.Toplevel(parent)
    if traces_only:win.title(tr('上传轨迹')+' · CommonTraces · '+r.ROOT.name)
    else:win.title('TrailHistory · '+tr('本地复核' if review_only else '连接与分享'))
    if parent.winfo_viewable():win.transient(parent)
    win.grab_set()

    box=ttk.Frame(win,padding=18)
    box.pack(fill='both',expand=True)
    status=tk.StringVar(value=tr('未发送。公开发布需在网站另行操作。' if traces_only else
                                 '只提供本机检查，不登录、不发送。' if review_only else '登录、私有同步和分享可分别使用。'))
    buttons=[]
    def label(text):
        ttk.Label(box,text=text,wraplength=510).pack(anchor='w',pady=4)
    def button(text,fn,style='TButton'):
        b=ttk.Button(box,text=text,command=fn,style=style)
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
    if not (traces_only or review_only):
        remote=r.extension('remote')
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
    if traces_only:
        ttk.Label(box,text='CommonTraces  ·  '+r.ROOT.name,style='Section.TLabel',wraplength=510).pack(anchor='w')
        label(tr('选择已结束的 Codex 会话，在本机清洗并逐行复核。\n经你确认后，只发送无图私有草稿。'))
    else:label(tr('CommonTraces　仅支持有原始记录的 Codex 会话'))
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
            if include:
                share.require_project(r)
                share.cli('include',str(r.ROOT))
        job(tr('准备本地清洗'),work,lambda _:status.set(tr('已就绪，未上传任何会话。')))
    def review(pair):
        link,folder,summary,index,scope,archive=pair
        index.correlate(archive)
        docs,shown=share.display_copy(r,folder,summary['blocked'])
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
        summary_box=ttk.Frame(tabs,padding=14)
        tabs.add(summary_box,text=tr('检查结果'))
        clean_text=None
        for filename,body in docs.items():
            text=ScrolledText(tabs,width=76,height=16,wrap='word',exportselection=False)
            tabs.add(text,text=filename)
            text.insert('end',body)
            text.configure(state='disabled')
            if clean_text is None:clean_text=text
        def show_line(n):
            tabs.select(clean_text)
            clean_text.tag_remove('target','1.0','end')
            clean_text.tag_configure('target',background='#ffe9ab',foreground='#352800')
            clean_text.tag_add('target',f'{n}.0',f'{n}.end')
            clean_text.see(f'{n}.0')
        def note(key):
            ttk.Label(summary_box,text=tr(key).format(**summary),wraplength=555,justify='left').pack(anchor='w',pady=4)
        ttk.Label(summary_box,text='\n'.join(search.evidence(scope,tr)),wraplength=550,justify='left').pack(anchor='w',pady=3)
        note('提示词 {user} 条，模型回复 {assistant} 条，工具调用与返回配对 {pairs} 组，未配对 {unmatched} 项。')
        if summary.get('reviewed_sha256'):
            ttk.Label(summary_box,text='SHA-256  '+summary['reviewed_sha256'][:16]+'…').pack(anchor='w')
        if not summary['reply_after_request']:note('最后一条提示词后缺少文字回复。')
        elif not summary['reply_after_tools']:note('最后一次工具调用后缺少文字回复。')
        note('副本含 {aliases} 处本机遮盖。模型标出 {unsure_count} 个待核对项。')
        if summary['blocked']:note('仍有敏感内容，本次不能发送。')
        note('点选行号核对清洗副本。工具记录配对不代表任务已经完成。')
        numbers=sorted(set(summary['blocked']+summary['unsure']+summary['gap_lines']))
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
        if not summary['blocked']:
            local=ttk.Frame(tabs,padding=12)
            tabs.add(local,text=tr('文件名与额外遮盖'))
            ttk.Label(local,text=tr('代号只对本次副本有效。名称仅在此页显示，不会发给模型。'),wraplength=530).pack(anchor='w')
            codebar=ttk.Frame(local)
            codebar.pack(fill='x',pady=3)
            ttk.Label(codebar,text=folder.name,style='Small.TLabel').pack(side='left')
            def copy_id():
                page.clipboard_clear()
                page.clipboard_append(folder.name)
                copy_button.configure(text=tr('已复制代号'))
            copy_button=ttk.Button(codebar,text=tr('复制复核代号'),command=copy_id)
            copy_button.pack(side='right')
            listing=tk.Listbox(local,exportselection=False,height=6)
            listing.pack(fill='both',expand=True,pady=3)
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
                if not term.strip():return
                if not messagebox.askyesno(tr('额外遮盖'),tr('只改本机清洗副本。替换后需重新逐行核对，表单将清空。'),
                                            parent=page,default='no'):return
                field.delete(0,'end')
                page.destroy()
                win.grab_set()
                def work(_):
                    new_index=search.Index()
                    result=share.redact_local(r,link,folder,[term],index=new_index,shown=shown)
                    return link,folder,result,new_index,scope,archive
                job(tr('额外遮盖'),work,review)
            controls=ttk.Frame(local)
            controls.pack(fill='x')
            show_button=ttk.Button(controls,text=tr('查看首次出现的行'),state='disabled',command=show_item)
            show_button.pack(side='left')
            ttk.Button(controls,text=tr('仅替换清洗副本…'),command=apply_mask).pack(side='right')
        if summary['blocked'] or review_only:
            ttk.Button(page,text=tr('关闭'),command=lambda:(page.destroy(),win.grab_set())).pack(pady=5)
            return
        title,notes,outcome=tk.StringVar(),tk.StringVar(),tk.StringVar(value='unsure')
        for caption,var in [(tr('任务标题'),title),(tr('交付、验证与未测范围'),notes)]:
            ttk.Label(page,text=caption).pack(anchor='w')
            ttk.Entry(page,textvariable=var).pack(fill='x')
        ttk.Combobox(page,textvariable=outcome,values=['worked','partly','failed','unsure'],state='readonly').pack()
        def send():
            meta=dict(title=title.get(),notes=notes.get(),outcome=outcome.get())
            def confirm(prompt):
                return simpledialog.askstring(tr('仅发送无图私有草稿'),prompt,parent=page) or ''
            send_button.configure(state='disabled')
            try:url=share.draft(r,link,folder,meta,confirm,shown=shown)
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
        share.require_project(r)
        if not available():return
        events=search.history(r)
        items=share.closed_sessions(r)
        data=share.plan(r,events,items)
        if not data['permitted']:raise ValueError(tr('请先检查 CommonTraces 目录允许及排除列表'))
        coverage={row['round']:row for row in data['sessions']}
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
        explanation=tk.StringVar()
        ttk.Label(chooser,textvariable=explanation,wraplength=495,justify='left').pack(anchor='w',padx=10,pady=5)
        def describe(_=None):
            if not listing.curselection():return
            item=coverage.get(items[listing.curselection()[0]]['round'])
            lines=search.evidence(item,tr)
            if item:lines.insert(0,tr('会话留档中有 {changes} 个改动步骤和 {checks} 次验证。').format(**item))
            explanation.set('\n'.join(lines))
        listing.bind('<<ListboxSelect>>',describe)
        def prep():
            if not listing.curselection():return
            link=items[listing.curselection()[0]]
            chooser.destroy()
            win.grab_set()
            def work(note):
                source=share.locate(r,link)
                r.extension('storage').guard(r)
                summary={}
                scope=coverage.get(link['round'])
                archive=search.archive_for_review(r,events,scope)
                index=search.Index()
                folder=share.prepare(r,r.HOME/'share',source,link['round'],summary=summary,index=index)
                return link,folder,summary,index,scope,archive
            job(tr('无图清洗中'),work,review)
        ttk.Button(chooser,text=tr('仅在本机清洗，不上传'),command=prep).pack(pady=6)
    def reopen(recheck=False):
        share.require_project(r)
        if not available():return
        if recheck:
            name=ask(tr('复核外部脱敏…'),tr('输入复核代号。仅核对这一份原件、报告和改过的副本，不发送。'))
        else:
            name=ask(tr('打开已有复核副本…'),tr('输入本项目的复核代号。只读取已有副本和留档索引。'))
        if name and name.strip():job(tr('本地复核'),lambda _:search.open_review(r,name.strip(),recheck=recheck),review)
    button(tr('选择会话，清洗与复核…'),choose,'Primary.TButton' if traces_only else 'TButton')
    button(tr('打开已有复核副本…'),reopen)
    if not review_only:button(tr('复核外部脱敏…'),lambda:reopen(True))
    if not review_only:
        if traces_only:ttk.Separator(box).pack(fill='x',pady=8)
        button(tr('检查清洗工具与项目允许范围'),configure)
        button(tr('登录或检查 CommonTraces 账号'),login)
    if traces_only:
        button(tr('打开 CommonTraces 投稿页 ↗'),lambda:webbrowser.open(share.SITE+'/contribute'))
    ttk.Label(box,textvariable=status,wraplength=510).pack(anchor='w',pady=10)
    return win
