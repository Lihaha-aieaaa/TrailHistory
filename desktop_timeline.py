"""Desktop history and optional local model labels. Only the focused collaboration tree checks for updates."""
from bisect import bisect_left,bisect_right
import queue,threading,time

WORDS={
    '补填型号…':('Add model…','補填型號…'),
    '管理补填…':('Edit label…','管理補填…'),
    '待补型号':('Add model','待補型號'),
    '本人说明…':('Personal note…','本人說明…'),
    '单步更正…':('Override step…','單步更正…'),
    '本轮缺失步骤沿用（含后续）':('Use for missing steps in this turn, including future ones','本輪缺失步驟沿用（含後續）'),
    '本主会话从本轮起沿用，手动换型时请更正':('Use from this turn in this main session. Correct it if you switch.','本主對話從本輪起沿用，手動換型時請更正'),
    '本会话沿用':('Session preference','本對話沿用'),
    '保留未知':('Keep unknown','保留未知'),
    '型号未知':('Model unknown','型號未知'),
    '自定义型号（请勿输入密钥或内部地址）':('Custom model ID (no secrets or internal URLs)','自訂型號（請勿輸入密鑰或內部位址）'),
    '已保留未知。知道型号后仍可填写。':('Kept unknown. You can add the model later.','已保留未知。知道型號後仍可填寫。'),
    '本轮沿用':('Turn label','本輪沿用'),
    '仅存本机，不改变作者或验证结果。':('Local only. Authorship and checks stay unchanged.','僅存本機，不改變作者或驗證結果。'),
    '下拉项仅供参考，不确定可以取消。':('Suggestions only. Cancel if unsure.','下拉選項僅供參考，不確定可以取消。'),
    '已有客户端回执。可移除之前的本机补填。':('Client report received. You may clear the earlier local label.','已有用戶端回條。可移除之前的本機補填。'),
    '选择或输入公开型号':('Select or enter a public model ID','選擇或輸入公開型號'),
    '默认保存在本机。投稿时可选择附到备注，不改变作者或验证结果。':('Saved locally. You can include it in draft notes. Authorship and checks stay unchanged.','預設儲存在本機。投稿時可選擇附到備註，不改變作者或驗證結果。'),
    '保存到本机':('Save locally','儲存至本機'),
    '撤回补填':('Clear label','撤回補填'),
    '取消':('Cancel','取消'),
    '请检查拼写。新型号可勾选自定义，勿填敏感信息。':('Check spelling or select Custom for new public IDs.','請檢查拼字。新型號可勾選自訂，勿填敏感資訊。'),
    '未保存，请刷新并检查本步回执。':('Not saved. Refresh and check the step receipt.','未儲存，請重新整理並檢查本步回條。'),
    '时间线':('Timeline','時間軸'),
    '留档版本':('Versions','留檔版本'),
    'Git 分支':('Git branches','Git 分支'),
    '协作树':('Collaboration tree','協作樹'),
    '查看原始讨论…':('Original discussion…','查看原始討論…'),
    '查看已关联讨论…':('Linked discussion…','查看已關聯討論…'),
    '查看跨目录讨论…':('Cross-folder discussion…','查看跨目錄討論…'),
    '查看版本':('View version','查看版本'),
    '暂无协作记录。':('No collaboration records yet.','尚無協作記錄。'),
    '暂无关联步骤。':('No linked steps yet.','尚無關聯步驟。'),
    '未找到对应版本，请刷新协作树。':('Version unavailable. Refresh the tree.','找不到對應版本，請重新整理協作樹。'),
    '所选节点已不在协作树中。':('The selected node is no longer in the tree.','所選節點已不在協作樹中。'),
    '未找到对应的协作记录。':('The linked turn is unavailable.','找不到對應的協作記錄。'),
    '清除搜索后可收起命中路径。':('Clear the search to collapse matching paths.','清除搜尋後可收合相符路徑。'),
    '重点文件保护…':('Protected files…','重點檔案保護…'),
    '上传轨迹…':('Upload traces…','上傳軌跡…'),
    '参与者与分工':('Participants and work','參與者與分工'),
    '空格组合搜索，如 #20–26 DeepSeek 编辑':('Combine terms, e.g. #20–26 DeepSeek edit','以空格組合搜尋，例如 #20–26 DeepSeek 編輯'),
    '全部分支':('All branches','所有分支'),
    '刷新':('Refresh','重新整理'),
    '离线报告':('Offline report','離線報告'),
    '复制协作提示词':('Copy collaboration prompt','複製協作提示詞'),
    '已复制协作提示词':('Collaboration prompt copied','已複製協作提示詞'),
    '复制失败，请重试。':('Copy failed. Try again.','複製失敗，請重試。'),
    '仅显示部分内容':('Showing partial text','僅顯示部分內容'),
    '搜索':('Find','搜尋'),
    '设为基准':('Set base','設為基準'),
    '清除基准':('Clear base','清除基準'),
    '比较':('Compare','比較'),
    '回到单步':('Single change','回到單步'),
    '基准':('Base','基準'),
    '上个版本':('Previous version','上個版本'),
    '未找到本地 Git 历史。':('No local Git history available.','找不到本機 Git 歷史。'),
    '所选版本没有文件差异。':('No files differ between these versions.','所選版本沒有檔案差異。'),
    '加载中…':('Loading…','載入中…'),
    '加载失败，请刷新重试。':('Could not load. Refresh to retry.','載入失敗，請重新整理再試。'),
    '尚无留档。保存纳入范围的源码后刷新。':('No versions yet. Save an in-scope change and refresh.','尚無留檔。儲存納入範圍的原始碼後重新整理。'),
    '没有可显示的 Git 提交。':('No Git commits to show.','沒有可顯示的 Git 提交。'),
    '没有匹配项':('No matches','沒有相符項目'),
    '仅显示部分历史':('Showing partial history','僅顯示部分歷史'),
    '步骤与验证':('Steps and checks','步驟與驗證'),
    '会话诊断':('Session diagnostics','會話診斷'),
    '变更文件':('Files changed','變更檔案'),
    '部分文件已省略':('Some files omitted','部分檔案已省略'),
    '查看差异':('View diff','檢視差異'),
    '返回详情':('Details','返回詳細資料'),
    '没有可显示的差异。':('No diff available.','沒有可顯示的差異。'),
    '仅显示部分差异':('Showing partial diff','僅顯示部分差異'),
    '父提交':('Parents','父提交'),
    '边界':('Boundary','邊界'),
}

def searchable(row):
    parts=[row[k] for k in ('id','label','group','title','summary','state_text','time','detail')]
    parts.extend(row['refs'])
    parts.extend(row['files'])
    parts.extend(row['hints'].values())
    for person in row.get('participants',[]):
        parts.append(person.get('label',''))
        parts.extend(person[k] for k in ('title','role_text','work','evidence'))
    for step in row['steps']:
        parts.extend((str(step['n']),step['source'],step['action'],step['info'],step['result'],step['id']))
    return '\n'.join(parts).casefold()

def fit(face,text,width):
    """Clip to a single canvas line, including labels containing wide characters."""
    text=' '.join(text.split())
    if face.measure(text)<=width:return text
    if width<face.measure('…'):return ''
    lo,hi=0,len(text)
    while lo+1<hi:
        mid=(lo+hi)//2
        if face.measure(text[:mid]+'…')<=width:lo=mid
        else:hi=mid
    return text[:lo]+'…'

def rounded(canvas,left,top,right,bottom,radius,**style):
    canvas.create_polygon(left+radius,top,right-radius,top,right,top,right,top+radius,
                          right,bottom-radius,right,bottom,right-radius,bottom,left+radius,bottom,
                          left,bottom,left,bottom-radius,left,top+radius,left,top,smooth=True,**style)

def open_window(parent,title,lang,load,report,agents,protect=None,traces=None,discussion=None):
    # Headless installations import every runtime module during setup.
    from tkinter import Toplevel
    class Timeline(TimelineView,Toplevel):
        pass
    return Timeline(parent,title,lang,load,report,agents,protect,traces,discussion)

def option(key,value):
    # A tracked path or branch may itself look like an option to argparse.
    return (key+'='+value,) if value.startswith('-') else (key,value)

class TimelineView:
    def __init__(self,parent,title,lang,load,report,agents,protect=None,traces=None,discussion=None):
        import tkinter as tk
        from tkinter import font,ttk
        super().__init__(parent)
        self.agents=agents
        self.protect=protect
        self.traces=traces
        self.discussion=discussion
        self.discussion_buttons=[]
        self.load=load
        self.lang=lang
        self.rows=[]
        self.collapsed=set()
        self.selected=None
        self.mode='archive'
        self.busy=False
        self.timer=None
        self.revision=''
        self.stats=''
        self.preview=None
        self.context_buttons=[]
        self.model_buttons=[]
        self.missing=[]
        self.quality_buttons=[]
        self.quality={}
        self.version_buttons=[]
        self.participant_buttons=[]
        w=min(1190,max(770,self.winfo_screenwidth()-70))
        h=min(760,max(530,self.winfo_screenheight()-105))
        self.geometry(f'{w}x{h}')
        self.minsize(770,530)
        style=ttk.Style(self)
        self.paper=style.lookup('Paper.TFrame','background') or '#ffffff'
        self.ink=style.lookup('TLabel','foreground') or '#152540'
        self.quiet=style.lookup('Meta.TLabel','foreground') or '#506581'
        self.line=style.lookup('TButton','bordercolor') or '#dae2ef'
        dark=sum(self.winfo_rgb(self.paper))<sum(self.winfo_rgb(self.ink))
        self.active='#274861' if dark else '#ddedf9'
        self.sheet=style.lookup('TFrame','background') or self.paper
        self.pending='#473722' if dark else '#fff0d4'
        self.colors=(('#85b5ff','#5dd7bb','#bc9aff','#ffc46b','#ff92a0') if dark else
                     ('#255cbd','#0b806c','#8055bd','#a46006','#c13d58'))
        self.tint=('#203d39','#492c39') if dark else ('#e3f7ed','#ffedef')
        self.bad,self.ok=self.colors[4],self.colors[1]
        face=font.nametofont('TkDefaultFont')
        unit=max(10,min(13,abs(face.actual('size'))))
        family=face.actual('family')
        self.body=font.Font(self,family=family,size=unit)
        self.bold=font.Font(self,family=family,size=unit,weight='bold')
        self.small=font.Font(self,family=family,size=unit-1)
        self.query=tk.StringVar(self)
        self.count=tk.StringVar(self)
        self.status=tk.StringVar(self)
        self.heading=tk.StringVar(self)
        self.item_title=tk.StringVar(self)
        self.files_title=tk.StringVar(self)
        self.toolbar(report)
        self.set_project_title(title)
        panes=tk.PanedWindow(self,orient='horizontal',bg=self.line,sashwidth=4,bd=0,showhandle=False)
        panes.pack(expand=True,fill='both',pady=(1,0))
        left=ttk.Frame(panes,style='Paper.TFrame')
        right=ttk.Frame(panes,style='Paper.TFrame',padding=(14,12))
        panes.add(left,width=int(w*.56),minsize=365,stretch='always')
        panes.add(right,width=int(w*.44),minsize=345,stretch='always')
        self.graph_panel(left)
        self.detail_panel(right)
        self.bind('<Control-f>',self.focus_search)
        if self.tk.call('tk','windowingsystem')=='aqua':self.bind('<Command-f>',self.focus_search)
        self.bind('<Escape>',lambda e:self.close_preview() if self.preview else self.destroy())
        self.bind('<FocusIn>',self.watch)
        self.fetch('archive')

    def tr(self,key):
        return key if self.lang=='zh' else WORDS[key][int(self.lang=='zh-Hant')]

    def set_project_title(self,title):
        self.title(f'{self.tr("时间线")}  ·  {title}  —  TrailHistory')
        self.project.configure(text=title)

    def toolbar(self,report):
        from tkinter import ttk
        bar=ttk.Frame(self,style='Paper.TFrame',padding=(14,12))
        bar.pack(fill='x')
        # Pack project actions first so they can use the entire next row.
        actions=ttk.Frame(bar,style='Paper.TFrame')
        actions.pack(side='right')
        if self.protect:
            self.protect_button=ttk.Button(actions,text=self.tr('重点文件保护…'),width=0,command=self.protect)
            self.protect_button.pack(side='left',padx=(0,6))
        if self.traces:
            self.traces_button=ttk.Button(actions,text=self.tr('上传轨迹…'),width=0,command=self.traces)
            self.traces_button.pack(side='left',padx=(0,6))
        self.guide_button=ttk.Button(actions,text=self.tr('复制协作提示词'),width=0,command=self.copy_guide)
        self.guide_button.pack(side='left')
        tools=ttk.Frame(bar,style='Paper.TFrame')
        tools.pack(side='right',padx=(0,8))
        self.refresh=ttk.Button(tools,text='↻ '+self.tr('刷新'),width=0,command=self.reload)
        self.refresh.pack(side='left',padx=(0,6))
        self.report=ttk.Button(tools,text=self.tr('离线报告')+' ↗',width=0,command=report)
        self.report.pack(side='left')
        self.archive_button=ttk.Button(bar,text=self.tr('留档版本'),width=0,command=lambda:self.fetch('archive'))
        self.git_button=ttk.Button(bar,text=self.tr('Git 分支'),width=0,command=lambda:self.fetch('git'))
        self.agents_button=ttk.Button(bar,text=self.tr('协作树'),width=0,command=lambda:self.fetch('agents'))
        self.modes=dict(archive=self.archive_button,git=self.git_button,agents=self.agents_button)
        self.archive_button.pack(side='left')
        self.git_button.pack(side='left',padx=4)
        self.agents_button.pack(side='left',padx=(0,10))
        self.branch=ttk.Combobox(bar,state='readonly',width=18)
        self.branch.bind('<<ComboboxSelected>>',lambda _:self.reload())
        self.project=ttk.Label(bar,style='Paper.TLabel',font=self.bold,anchor='w')
        self.project.pack(side='left',fill='x',expand=True)
        def arrange(event):
            # Reserve room for the project or branch selector. Measure groups
            # independently so wrapping never changes the next width decision.
            needed=sum(b.winfo_reqwidth() for b in self.modes.values())+162
            for group,gap in ((tools,8),(actions,0)):
                needed+=group.winfo_reqwidth()+gap
                side='right' if event.width>=needed else 'bottom'
                if group.pack_info()['side']!=side:
                    group.pack_configure(side=side,anchor='e',padx=(0,gap if side=='right' else 0),
                                         pady=0 if side=='right' else (5,0))
        bar.bind('<Configure>',arrange)

    def copy_guide(self):
        """Only the static collaboration guide may be copied by the app."""
        import tkinter as tk
        def copy(data):
            self.status.set(self.tr('复制失败，请重试。'))
            if not isinstance(data,dict) or data.get('notice')!='' or data.get('truncated') is not False:return
            text=data.get('text')
            if not isinstance(text,str) or not text.strip():return
            try:
                self.clipboard_clear()
                self.clipboard_append(text)
            except tk.TclError:return
            self.status.set(self.tr('已复制协作提示词'))
        if not self.busy:self.request(('guide',),copy)

    def graph_panel(self,parent):
        import tkinter as tk
        from tkinter import ttk
        box=ttk.Frame(parent,style='Paper.TFrame',padding=(10,10,10,6))
        box.pack(fill='x')
        ttk.Label(box,text=self.tr('搜索'),style='Meta.TLabel').pack(side='left',padx=(0,6))
        self.search=ttk.Entry(box,textvariable=self.query,width=10)
        self.search.pack(side='left',fill='x',expand=True)
        self.search.bind('<Return>',lambda _:self.find(1))
        self.search.bind('<Shift-Return>',lambda _:self.find(-1))
        self.search.bind('<Escape>',self.clear)
        self.query.trace_add('write',self.find)
        for text,cmd in [('↑',lambda:self.find(-1)),('↓',lambda:self.find(1)),('×',self.clear)]:
            ttk.Button(box,text=text,width=2,command=cmd).pack(side='left',padx=(3,0))
        self.model_bar=ttk.Button(parent,command=self.open_missing)
        self.search_hint=ttk.Label(parent,text=self.tr('空格组合搜索，如 #20–26 DeepSeek 编辑'),style='Meta.TLabel')
        foot=ttk.Frame(parent,padding=(10,5))
        foot.pack(fill='x',side='bottom')
        self.count_label=ttk.Label(foot,textvariable=self.count,style='Small.TLabel',justify='left')
        self.count_label.pack(side='right')
        ttk.Label(foot,textvariable=self.status,style='Small.TLabel').pack(side='left',fill='x',expand=True)
        self.graph=tk.Canvas(parent,bg=self.paper,highlightthickness=0,bd=0,takefocus=1,width=300,height=220)
        self.vbar=ttk.Scrollbar(parent,orient='vertical',command=self.scroll)
        self.hbar=ttk.Scrollbar(parent,orient='horizontal',command=self.graph.xview)
        self.vbar.pack(side='right',fill='y')
        self.graph.configure(yscrollcommand=self.vbar.set,xscrollcommand=self.hbar.set)
        self.graph.pack(fill='both',expand=True)
        self.graph.bind('<Configure>',self.resize)
        self.graph.bind('<Button-1>',self.click)
        self.graph.bind('<MouseWheel>',self.wheel)
        self.graph.bind('<Button-4>',lambda _:self.scroll('scroll',-2,'units'))
        self.graph.bind('<Button-5>',lambda _:self.scroll('scroll',2,'units'))
        for key,step in [('Up',-1),('Down',1),('Prior',-8),('Next',8),('Home',-10**8),('End',10**8)]:
            self.graph.bind('<'+key+'>',lambda _,delta=step:self.move(delta))
        for key in ('Left','Right','space'):self.graph.bind('<'+key+'>',self.tree_key)
        self.graph.bind('<Return>',self.open_version)

    def detail_panel(self,parent):
        import tkinter as tk
        from tkinter import ttk
        top=ttk.Frame(parent,style='Paper.TFrame')
        top.pack(fill='x')
        self.back=ttk.Button(top,text='‹ '+self.tr('返回详情'),command=self.close_preview,width=0)
        self.heading_label=ttk.Label(top,textvariable=self.heading,style='Status.TLabel',width=1)
        self.heading_label.pack(side='left',fill='x',expand=True)
        ttk.Label(parent,textvariable=self.item_title,style='Paper.TLabel',font=self.bold,width=1).pack(fill='x',pady=(6,9))
        body=ttk.Frame(parent,style='Paper.TFrame')
        body.pack(fill='both',expand=True)
        body.rowconfigure(0,weight=1)
        body.columnconfigure(0,weight=1)
        def text_area(fixed):
            box=ttk.Frame(body,style='Paper.TFrame')
            box.grid(row=0,column=0,sticky='nsew')
            text=tk.Text(box,wrap='none' if fixed else 'word',height=4,width=20,bd=0,highlightthickness=0,
                         bg=self.paper,fg=self.ink,font='TkFixedFont' if fixed else self.body,spacing1=2,
                         padx=3,exportselection=False,state='disabled')
            scroll=ttk.Scrollbar(box,orient='vertical',command=text.yview)
            scroll.pack(side='right',fill='y')
            text.configure(yscrollcommand=scroll.set)
            if fixed:
                horizontal=ttk.Scrollbar(box,orient='horizontal',command=text.xview)
                horizontal.pack(side='bottom',fill='x')
                text.configure(xscrollcommand=horizontal.set)
            text.pack(fill='both',expand=True)
            return text
        self.info=text_area(False)
        self.diff=text_area(True)
        self.context=text_area(False)
        self.context.tag_configure('quiet',foreground=self.quiet,spacing3=6)
        self.context.tag_configure('section',font=self.bold,foreground=self.colors[0],spacing1=9,spacing3=3)
        self.quality_choice=ttk.Combobox(self.context.master,state='readonly',width=14)
        self.quality_choice.bind('<<ComboboxSelected>>',self.render_quality)
        self.info.master.tkraise()
        for name,color in [('ok',self.ok),('warn',self.colors[3]),('bad',self.bad),('quiet',self.quiet)]:
            self.info.tag_configure(name,foreground=color)
        self.info.tag_configure('strong',font=self.bold,spacing1=9)
        self.info.tag_configure('participant',font=self.bold,spacing1=3)
        self.info.tag_configure('target',background=self.active)
        self.diff.tag_configure('plus',background=self.tint[0],foreground=self.ok)
        self.diff.tag_configure('minus',background=self.tint[1],foreground=self.bad)
        self.diff.tag_configure('hunk',foreground=self.colors[0],background=self.active)
        self.diff.tag_configure('quiet',foreground=self.quiet)
        self.changes=ttk.Frame(parent,style='Paper.TFrame')
        self.changes.pack(fill='x')
        controls=ttk.Frame(self.changes,style='Paper.TFrame')
        controls.pack(fill='x',pady=(8,0))
        self.pin=ttk.Button(controls,text=self.tr('设为基准'),width=0,command=self.toggle_base)
        self.pin.pack(side='left')
        self.compare_button=ttk.Button(controls,text=self.tr('比较'),width=0,command=self.compare)
        self.compare_button.pack(side='left',padx=6)
        line=ttk.Frame(self.changes,style='Paper.TFrame')
        line.pack(fill='x',pady=(12,6))
        self.patch_button=ttk.Button(line,text=self.tr('查看差异'),command=self.patch,state='disabled')
        self.patch_button.pack(side='right')
        ttk.Label(line,textvariable=self.files_title,style='Meta.TLabel').pack(side='left')
        files=ttk.Frame(self.changes,style='Paper.TFrame')
        files.pack(fill='x')
        self.files=tk.Listbox(files,height=5,bd=0,highlightthickness=0,activestyle='none',exportselection=False,
                              selectbackground=self.active,selectforeground=self.ink,bg=self.paper,fg=self.ink)
        vertical=ttk.Scrollbar(files,orient='vertical',command=self.files.yview)
        horizontal=ttk.Scrollbar(files,orient='horizontal',command=self.files.xview)
        vertical.pack(side='right',fill='y')
        horizontal.pack(side='bottom',fill='x')
        self.files.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
        self.files.pack(fill='x',expand=True)
        self.files.bind('<<ListboxSelect>>',self.file_selected)
        self.files.bind('<Double-Button-1>',self.patch)
        self.files.bind('<Return>',self.patch)

    def dispatch(self,args,done):
        """A foreground request supersedes any pending background result. Tk stays on the main thread."""
        if self.timer is not None:self.after_cancel(self.timer)
        result=queue.SimpleQueue()
        load=self.load
        def run():
            try:result.put(load(*args))
            except Exception:result.put(None)
        def poll():
            self.timer=None
            try:data=result.get_nowait()
            except queue.Empty:
                self.timer=self.after(35,poll)
                return
            done(data)
            self.watch()
        threading.Thread(target=run,daemon=True).start()
        self.timer=self.after(15,poll)

    def request(self,args,done):
        def finish(data):
            self.busy=False
            self.status.set('' if data else self.tr('加载失败，请刷新重试。'))
            for widget in (self.refresh,*self.modes.values(),self.guide_button,*self.detail_buttons()):
                widget.state(['!disabled'])
            self.branch.configure(state='readonly')
            done(data)
            self.enable_patch()
        self.busy=True
        self.status.set(self.tr('加载中…'))
        for widget in (self.refresh,*self.modes.values(),self.guide_button,self.patch_button,self.pin,
                       self.compare_button,*self.detail_buttons()):
            widget.state(['disabled'])
        self.branch.configure(state='disabled')
        self.dispatch(args,finish)

    def watching(self):
        if self.mode!='agents' or not self.revision or self.busy or self.preview or not self.winfo_viewable():return False
        focus=self.focus_displayof()
        return focus is not None and focus.winfo_toplevel() is self

    def watch(self,event=None):
        if self.timer is None and self.watching():self.timer=self.after(4000,self.pulse)

    def pulse(self):
        self.timer=None
        def changed(data):
            revision=data and data.get('revision')
            if revision and (revision!=self.revision or 0<self.expires<=time.time()) and self.watching():
                self.dispatch(('agents',),lambda tree:self.show_agents(tree) if tree and self.watching() else None)
        if self.watching():self.dispatch(('pulse',),changed)

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer=None
        super().destroy()

    def reload(self):
        branch=self.branch.get() if self.mode=='git' and self.branch.current()>0 else ''
        self.fetch(self.mode,branch)

    def fetch(self,mode,branch='',*,step_id=None,agent_id=None):
        if self.busy:
            self.close_preview()
            return
        if self.mode==mode=='agents':
            self.close_preview()
            self.request(('agents',),self.show_agents)
            return
        current=self.rows[self.selected]['id'] if mode==self.mode and self.selected not in (0,None) else None
        clear_query=(self.mode!=mode or step_id is not None) and self.query.get()
        self.mode=mode
        self.revision=self.stats=''
        self.height=max(60,2*self.body.metrics('linespace')+24)
        if mode!='git':self.height+=self.small.metrics('linespace')+3
        if mode=='agents':self.height+=12
        self.graph.configure(yscrollincrement=self.height,bg=self.sheet if mode=='agents' else self.paper)
        self.ref=branch
        self.rows=[]
        self.model_bar.pack_forget()
        self.missing=[]
        self.visible=[]
        self.positions={}
        self.agent_ids={}
        self.branches=set()
        self.revealed=set()
        self.max_lane=0
        self.selected=None
        self.matches=[]
        self.match_steps={}
        self.index=[]
        self.base=None
        # Clear the search after dropping the old rows so its trace cannot render an unrelated node.
        if clear_query:self.query.set('')
        else:self.details()
        self.count.set('')
        for name,button in self.modes.items():
            button.configure(style='Primary.TButton' if mode==name else 'TButton')
        if mode=='agents':
            self.search_hint.pack(fill='x',padx=10,pady=(0,6),before=self.vbar)
            self.count_label.pack_configure(side='top',anchor='w')
        else:
            self.search_hint.pack_forget()
            self.count_label.pack_configure(side='right',anchor='center')
            self.count_label.configure(wraplength=0)
        if mode=='git':
            self.project.pack_forget()
            self.branch.pack(side='left',fill='x',expand=True)
        else:
            self.branch.pack_forget()
            self.project.pack(side='left',fill='x',expand=True)
        def show(data):
            self.rows=data['rows'] if data else []
            self.quality=data.get('quality',{}) if mode=='archive' and data else {}
            if mode=='archive':
                self.missing=[step for row in self.rows for step in reversed(row['steps'])
                    if (note:=step.get('model_note')) and not (note['value'] or note.get('manual') or note.get('inherited') or note['reported'])]
                if self.missing:
                    self.model_bar.configure(text=self.tr('待补型号')+'  '+str(len(self.missing))+'  ›')
                    self.model_bar.pack(fill='x',before=self.vbar,padx=10,pady=(0,6))
            self.visible=range(len(self.rows))
            self.note=self.tr('仅显示部分历史') if data and data['truncated'] else ''
            if mode=='git' and data:
                refs=data['refs']
                if branch not in refs:self.ref=''
                self.branch.configure(values=[self.tr('全部分支')]+refs)
                self.branch.current(refs.index(branch)+1 if branch in refs else 0)
                self.note='  ·  '.join(filter(None,[data['current'],self.note]))
            if data:self.status.set(self.note)
            self.index=[searchable(row) for row in self.rows]
            self.max_lane=max((row['lane'] for row in self.rows),default=0)
            self.resize()
            if step_id and data and not self.query.get().strip():
                # Retention can renumber both versions and steps. Only the exact step commit is stable.
                self.matches=list(range(len(self.rows)))
                for i,row in enumerate(self.rows):
                    if any(step['id']==step_id for step in row['steps']):
                        self.select(i,step_id)
                        self.graph.focus_set()
                        return
                self.empty=self.tr('未找到对应版本，请刷新协作树。')
                self.status.set(self.empty)
                self.item_title.set(self.empty)
                self.draw()
                return
            if not self.rows:
                empty='没有可显示的 Git 提交。' if mode=='git' else '尚无留档。保存纳入范围的源码后刷新。'
                if data and not data['available']:empty='未找到本地 Git 历史。'
                self.empty=self.tr(empty if data else '加载失败，请刷新重试。')
                self.draw()
                return
            self.find()
            old=next((i for i,row in enumerate(self.rows) if row['id']==current),None)
            if old is not None and (not self.query.get() or old in self.matches):self.select(old)
        self.empty=self.tr('加载中…')
        self.draw()
        if mode=='agents':self.request(('agents',),lambda data:self.show_agents(data,agent_id))
        else:self.request((mode,)+self.ref_args(),show)

    def show_agents(self,data,agent_id=None):
        if not data:
            self.empty=self.tr('加载失败，请刷新重试。')
            self.draw()
            return
        # Resolve the current selection and viewport when the response arrives, even for row zero.
        old=self.rows[self.selected] if self.selected is not None else None
        first=not self.rows
        top=int(self.graph.canvasy(0)//self.height)
        anchor=self.rows[self.visible[top]]['id'] if 0<=top<len(self.visible) else None
        self.rows=data['rows']
        self.revision=data.get('revision','')
        self.expires=data.get('expires',0)
        self.stats=data['current']
        self.note=self.tr('仅显示部分历史') if data['truncated'] else ''
        self.status.set(self.note)
        self.empty=self.tr('暂无协作记录。')
        self.index=[self.agents.agent_index(row) for row in self.rows]
        self.agent_ids={row['id']:i for i,row in enumerate(self.rows)}
        self.branches={row['parent'] for row in self.rows if row['parent']}
        self.collapsed.intersection_update(self.agent_ids)
        self.selected=self.agent_ids.get(old['id']) if old else None
        if agent_id in self.agent_ids:self.collapsed.difference_update(self.ancestors([self.agent_ids[agent_id]]))
        self.search_rows()
        if agent_id and not self.query.get().strip():
            if agent_id in self.agent_ids:
                self.select(self.agent_ids[agent_id])
                self.graph.focus_set()
            else:
                self.status.set(self.tr('未找到对应的协作记录。'))
                self.item_title.set(self.status.get())
                self.update_count()
                self.draw()
            return
        if first and self.matches:
            self.select(self.matches[0])
            return
        self.selected=self.visible_parent(self.selected)
        if old and self.selected is None:self.status.set(self.tr('所选节点已不在协作树中。'))
        if self.selected is None or self.rows[self.selected]!=old:
            position=self.info.index('@0,0')
            focus=getattr(self.focus_displayof(),'step_action',None)
            self.details()
            if self.selected is not None and old and self.rows[self.selected]['id']==old['id']:
                self.highlight_step(self.match_steps.get(self.selected),scroll=False)
                self.info.yview(position)
            if focus:
                buttons=(*self.context_buttons,*self.version_buttons)
                next((b for b in buttons if b.step_action==focus),self.graph).focus_set()
        self.update_count()
        if self.visible:self.graph.yview_moveto(self.positions.get(self.agent_ids.get(anchor),top)/len(self.visible))
        self.draw()

    def ref_args(self):
        return option('--ref',self.ref) if self.ref else ()

    def focus_search(self,event):
        self.search.focus_set()
        self.search.select_range(0,'end')
        return 'break'

    def clear(self,event=None):
        self.query.set('')
        self.graph.focus_set()
        return 'break'

    def ancestors(self,indices):
        ids=set()
        for i in indices:
            parent=self.rows[i]['parent']
            while parent in self.agent_ids and parent not in ids:
                ids.add(parent)
                parent=self.rows[self.agent_ids[parent]]['parent']
        return ids

    def visible_parent(self,i):
        while i is not None and i not in self.positions:i=self.agent_ids.get(self.rows[i]['parent'])
        return i

    def outline(self):
        """Keep step and selection indices stable. Only canvas positions change when a branch folds."""
        self.visible=[]
        hidden=None
        for i,row in enumerate(self.rows):
            if hidden is not None and row['lane']>hidden:continue
            self.visible.append(i)
            hidden=row['lane'] if row['id'] in self.collapsed and row['id'] not in self.revealed else None
        self.positions={i:p for p,i in enumerate(self.visible)}
        self.max_lane=max((self.rows[i]['lane'] for i in self.visible),default=0)
        self.matches=list(self.match_steps) if self.query.get().strip() else self.visible
        self.resize(redraw=False)

    def toggle(self,i):
        key=self.rows[i]['id']
        if key not in self.branches:return
        if key in self.revealed:
            self.status.set(self.tr('清除搜索后可收起命中路径。'))
            return
        self.collapsed.symmetric_difference_update([key])
        self.outline()
        if self.selected not in self.positions:self.select(i)
        else:
            self.update_count()
            self.draw()

    def tree_key(self,event):
        if self.mode!='agents' or self.selected is None:return
        i=self.selected
        row=self.rows[i]
        parent=self.agent_ids.get(row['parent'])
        branch=row['id'] in self.branches
        folded=row['id'] in self.collapsed and row['id'] not in self.revealed
        if event.keysym=='space':self.toggle(i)
        elif event.keysym=='Left':
            if branch and not folded:self.toggle(i)
            elif parent is not None:self.select(parent)
        elif branch:
            if folded:self.toggle(i)
            else:self.select(i+1)
        return 'break'

    def move(self,delta):
        if not self.visible:return
        pos=self.positions.get(self.selected,0) if self.mode=='agents' else (self.selected or 0)
        self.select(self.visible[max(0,min(pos+delta,len(self.visible)-1))])

    def search_rows(self):
        query=self.query.get().strip().casefold()
        if self.mode=='agents':
            self.match_steps=self.agents.agent_matches(self.index,query) if query else {}
            self.revealed=self.ancestors(self.match_steps)
            if self.status.get()==self.tr('清除搜索后可收起命中路径。'):self.status.set(self.note)
            self.outline()
        elif self.mode=='archive' and query.startswith('#') and query[1:].isdecimal() and len(query)<=20:
            number=int(query[1:])
            self.match_steps={i:step['id'] for i,row in enumerate(self.rows) for step in row['steps'] if step['n']==number}
            self.matches=list(self.match_steps)
        else:
            self.match_steps={}
            self.matches=[i for i,text in enumerate(self.index) if query in text]

    def find(self,*args):
        if len(args)==1 and self.matches:
            if self.selected is None:index=0 if args[0]>0 else -1
            elif args[0]>0:index=bisect_right(self.matches,self.selected)%len(self.matches)
            else:index=bisect_left(self.matches,self.selected)-1
            self.select(self.matches[index])
            return 'break'
        self.search_rows()
        if self.matches:
            keep=self.mode=='agents' and not self.query.get().strip() and self.selected is not None
            self.select(self.visible_parent(self.selected) if keep else self.matches[0])
        else:
            self.selected=None
            self.details()
            self.update_count()
            if self.query.get().strip():self.item_title.set(self.tr('没有匹配项'))
            self.draw()

    def update_count(self):
        result=self.tr('没有匹配项') if self.query.get().strip() else ''
        if self.matches:
            n=self.matches.index(self.selected)+1 if self.selected in self.matches else '–'
            result=f'{n} / {len(self.matches)}'
        self.count.set('  ·  '.join(filter(None,[self.stats,result])))

    def highlight_step(self,step_id,scroll=True):
        self.info.tag_remove('target','1.0','end')
        if step_id:
            where=self.step_positions[step_id]
            self.info.tag_add('target',where,where+' lineend')
            if scroll:
                # Embedded buttons and the file list change the visible text height on a mode switch.
                self.info.update_idletasks()
                self.info.yview(where)

    def select(self,i,step_id=None):
        if not self.rows:return
        i=max(0,min(i,len(self.rows)-1))
        if self.mode=='agents':i=self.visible_parent(i)
        if i is None:return
        step_id=step_id or self.match_steps.get(i)
        if self.selected!=i or (step_id and (self.preview or self.comparison)):
            if self.selected is None and not self.busy:self.status.set(self.note)
            self.selected=i
            self.details()
        self.highlight_step(step_id)
        self.update_count()
        top=self.graph.canvasy(0)
        pos=self.positions[i] if self.mode=='agents' else i
        if pos*self.height<top or (pos+1)*self.height>top+self.graph.winfo_height():
            self.graph.yview_moveto(max(0,pos-self.graph.winfo_height()//(2*self.height))/len(self.visible))
        if self.mode=='agents' and self.content>self.graph.winfo_width():
            indent=self.rows[i]['lane']*self.pitch
            x=self.graph.canvasx(0)
            if indent<x or indent+284>x+self.graph.winfo_width():self.graph.xview_moveto(indent/self.content)
        self.draw()

    def resize(self,event=None,*,redraw=True):
        width=self.graph.winfo_width()
        if self.mode=='agents':
            self.count_label.configure(wraplength=max(280,width-14))
            self.search_hint.configure(wraplength=max(280,width-14))
            self.pitch=min(24,max(14,int((width-284)/max(self.max_lane,1))))
            self.content=max(width,284+self.pitch*self.max_lane)
        else:
            self.pitch=min(20,max(12,int((width*.32-35)/max(self.max_lane,1))))
            self.content=max(width,260+self.pitch*self.max_lane)
        if self.content>width and not self.hbar.winfo_manager():
            self.hbar.pack(side='bottom',fill='x',before=self.graph)
        elif self.content<=width:self.hbar.pack_forget()
        self.graph.configure(scrollregion=(0,0,self.content,len(self.visible)*self.height))
        if redraw:self.draw()

    def wheel(self,event):
        delta=event.delta
        if delta:self.scroll('scroll',-1 if delta>0 else 1,'units')
        return 'break'

    def scroll(self,*args):
        self.graph.yview(*args)
        self.draw()

    def click(self,event):
        pos=int(self.graph.canvasy(event.y)//self.height)
        if 0<=pos<len(self.visible):
            i=self.visible[pos]
            self.graph.focus_set()
            if self.mode=='agents':
                row=self.rows[i]
                x=self.graph.canvasx(event.x)-row['lane']*self.pitch
                if row['id'] in self.branches and 4<=x<=34:
                    self.toggle(i)
                    return
            self.select(i)

    def draw(self):
        g=self.graph
        width=g.winfo_width()
        g.delete('all')
        if width<10:return
        if not self.rows:
            g.create_text(width/2,82,text=self.empty,width=width-40,font=self.body,fill=self.quiet,justify='center')
            return
        h=self.height
        start=max(0,int(g.canvasy(0)//h)-1)
        stop=min(len(self.visible),start+g.winfo_height()//h+4)
        subset=range(start,stop)
        if self.mode=='agents':
            for pos in subset:self.agent_row(pos,self.visible[pos])
            return
        # Include incoming and outgoing edges, even if the parent node is outside the viewport.
        width=self.content
        pitch=self.pitch
        x=lambda lane:20+lane*pitch
        left=x(self.max_lane)+18
        for i in subset:
            if self.selected==i:
                g.create_rectangle(0,i*h,width,(i+1)*h,fill=self.active,outline='')
            elif self.query.get().strip() and i in self.matches:
                g.create_rectangle(0,i*h,4,(i+1)*h,fill=self.colors[3],outline='')
            g.create_line(left,(i+1)*h-1,width,(i+1)*h-1,fill=self.line)
        for i in subset:
            y=i*h+h/2
            for a,b,color in self.rows[i]['lines']:
                g.create_line(x(a),y,x(a),y+h*.34,x(b),y+h*.66,x(b),y+h,
                              smooth=True,width=2.5,fill=self.colors[color%5],tags='edge')
        for i in subset:
            row=self.rows[i]
            cx=x(row['lane'])
            cy=i*h+h/2
            color=self.colors[row['lane']%5]
            radius=min(6,max(3,pitch*.34))
            if i==self.selected:
                g.create_oval(cx-radius-4,cy-radius-4,cx+radius+4,cy+radius+4,outline=color,width=2)
            g.create_oval(cx-radius,cy-radius,cx+radius,cy+radius,outline=color,width=2,
                          fill=self.paper if row['boundary'] else color,tags='node')
            self.row_label(row,left,cy,width,color)

    def agent_row(self,pos,i):
        """An indented list of turns. The square denotes a role, never a Git or archive node."""
        row=self.rows[i]
        g=self.graph
        h=self.height
        y=(pos+.5)*h
        dy=h*.252
        indent=row['lane']*self.pitch
        right=min(self.content,indent+g.winfo_width())-9
        key=row['id']
        role=row['state']
        color=self.colors[{'root':0,'native':1,'call':2,'declared':2,'spawned':3}.get(role,3)]
        selected=self.selected==i
        border=color if selected else (self.colors[3] if i in self.match_steps else self.line)
        rounded(g,indent+7,pos*h+4,right,(pos+1)*h-4,9,fill=self.active if selected else self.paper,
                outline=border,width=2 if selected or i in self.match_steps else 1,tags='agent')
        if key in self.branches:
            x=indent+21
            folded=key in self.collapsed and key not in self.revealed
            points=(x-3,y-5,x+3,y,x-3,y+5) if folded else (x-5,y-3,x,y+3,x+5,y-3)
            g.create_line(*points,width=2,fill=self.quiet,capstyle='round',joinstyle='round',tags='disclosure')
        # Keep the role marker legible on systems without symbol fonts.
        tile=indent+33
        size=max(41,self.small.measure(row['label'])+12)
        cx=tile+size/2
        rounded(g,tile,y-dy-5,tile+size,y+dy+5,7,fill=color,outline='',tags='identity')
        ink=self.paper
        if role in ('root','native'):
            for x in ((cx-4.5,cx+4.5) if role=='native' else (cx,)):
                g.create_oval(x-3.5,y-17,x+3.5,y-10,fill=ink,outline='')
                g.create_arc(x-7,y-8,x+7,y+4,start=0,extent=180,fill=ink,outline='')
        elif role in ('call','declared','spawned'):
            g.create_line(cx-8,y-17,cx-8,y-9,cx+9,y-9,width=2,arrow='last',fill=ink)
        else:g.create_text(cx,y-10,text='?',font=self.bold,fill=ink)
        g.create_text(cx,y+11,text=row['label'],font=self.small,fill=ink)
        left=tile+size+10
        right-=11
        def label(x,cy,text,face,fg,limit,tag):
            text=fit(face,text,limit)
            if text:g.create_text(x,cy,text=text,font=face,fill=fg,anchor='w',tags=tag)
        status=row['status']
        tone,body={'recent':(self.ok,self.tint[0]),'patch':(self.colors[0],self.tint[0]),
                   'unknown':(self.colors[3],self.pending),'dispatched':(self.colors[3],self.pending)}.get(status,(self.quiet,self.sheet))
        badge=row['status_text']
        sw=self.small.measure(badge)+16
        sh=self.small.metrics('linespace')/2+2
        rounded(g,right-sw,y-dy-sh,right,y-dy+sh,sh,fill=body,outline='',tags='activity')
        g.create_text(right-sw/2,y-dy,text=badge,font=self.small,fill=tone,tags='activity-label')
        label(left,y-dy,row['title'],self.bold,self.ink,right-sw-left-7,'agent-title')
        role_text='  ·  '.join(filter(None,[row['role_text'],row['group']]))
        stamp=row['time'][-5:]
        when=right-self.small.measure(stamp)
        if when-left>self.small.measure(role_text)+8:
            g.create_text(right,y,text=stamp,font=self.small,fill=self.quiet,anchor='e')
        label(left,y,role_text,self.small,color,right-left,'role')
        summary=row['summary']
        spans=row['intervals']
        if spans and summary.startswith('#'):summary=summary.partition(' · ')[2]
        for a,b in spans[:3]:
            value=f'#{a}' if a==b else f'#{a}–{b}'
            width=self.small.measure(value)+11
            if left+width>right-10:
                summary='…'
                break
            rounded(g,left,y+dy-sh+1,left+width,y+dy+sh-1,4,fill=self.sheet,outline='')
            g.create_text(left+width/2,y+dy,text=value,font=self.small,fill=self.ink,tags='interval')
            left+=width+5
        if len(spans)>3 and summary!='…':summary='…  '+summary
        result={'ok':self.ok,'bad':self.bad,'warn':self.colors[3]}.get(row.get('check_tone'),self.quiet)
        label(left,y+dy,summary,self.small,result,right-left,'agent-summary')

    def row_label(self,row,left,y,width,color):
        def write(x,offset,text,face,ink,limit):
            value=fit(face,text,limit)
            self.graph.create_text(x,y+offset,text=value,anchor='w',fill=ink,font=face)
            return x+face.measure(value)+10
        right=width-14
        summary=row['summary'] if self.mode=='archive' else ''
        dy=self.height*.28 if summary else max(10,self.body.metrics('linespace')*.65)
        stamp=row['time'][-11:]
        when=right-self.small.measure(stamp)
        if when-left>175:
            write(when,-dy,stamp,self.small,self.quiet,right-when+1)
            limit=when-12
        else:limit=right
        title=write(left,-dy,row['label'],self.bold,color,95)
        write(title,-dy,row['title'],self.bold,self.colors[3] if row.get('bulk_removed') else self.ink,limit-title)
        state=row['state_text']
        if row['boundary']:state+=' · '+self.tr('边界')
        tag='  ·  '.join(filter(None,[self.tr('基准') if row is self.base else '',row['group'],*row['refs'][:3]]))
        offset=0 if summary else dy
        start=left
        if tag:
            # Keep the version state and check counts visible before fitting task tags.
            room=(right-left)*.48
            if self.mode=='archive':room=min(room,right-left-self.small.measure(state)-21)
            tag=fit(self.small,tag,room)
            if tag=='…':tag=''
        if tag:
            size=self.small.measure(tag)
            self.graph.create_rectangle(left,y+offset-self.small.metrics('linespace')/2-1,
                                        left+size+12,y+offset+self.small.metrics('linespace')/2+1,
                                        fill=color,outline='')
            self.graph.create_text(left+6,y+offset,text=tag,font=self.small,anchor='w',
                                   fill=self.paper)
            start+=size+21
        ink=self.colors[3] if row['state'] in ('reverted','restored','repeat') else self.quiet
        write(start,offset,state,self.small,ink,right-start)
        if summary:write(left,dy,summary,self.small,self.quiet,right-left)

    def open_preview(self,text,title):
        self.close_preview()
        self.preview=text
        self.back.pack(side='right',before=self.heading_label)
        self.item_title.set(title)
        text.master.tkraise()
        if text is self.context:self.changes.pack_forget()

    def close_preview(self):
        text=self.preview
        if text is None:return
        self.preview=None
        self.quality_choice.pack_forget()
        self.back.pack_forget()
        self.info.master.tkraise()
        if text is self.context and self.mode!='agents':self.changes.pack(fill='x')
        text.configure(state='normal')
        text.delete('1.0','end')
        text.configure(state='disabled')
        if self.selected is not None:self.item_title.set(self.rows[self.selected]['title'])
        self.watch()

    def open_version(self,event=None,*,step_id=None):
        if self.busy or self.mode!='agents' or self.selected is None:return
        if not step_id and self.query.get().strip() and self.selected not in self.match_steps:return
        steps=self.rows[self.selected]['steps']
        if not steps:return
        target=step_id or self.match_steps.get(self.selected) or steps[0]['id']
        self.fetch('archive',step_id=target)

    def reveal_step(self,sha):
        if not self.winfo_exists():return
        if self.busy:
            self.after(60,lambda:self.reveal_step(sha))
            return
        self.fetch('archive',step_id=sha)
        self.lift()

    def show_context(self,step):
        if self.busy or self.mode=='git':return
        text=self.context
        self.open_preview(text,f"#{step['n']}   ·   {step['context']}")
        text.focus_set()
        def show(data):
            # A selection change or Back while loading invalidates this single in-flight request.
            if data or self.preview is not text:self.status.set(self.note)
            if self.preview is not text:return
            text.configure(state='normal')
            if data and data.get('notice'):text.insert('end',data['notice']+'\n','quiet')
            if data and data.get('truncated'):text.insert('end',self.tr('仅显示部分内容')+'\n','quiet')
            if data and data.get('text'):text.insert('end',data['text'],())
            elif not data or not data.get('notice'):text.insert('end',self.tr('加载失败，请刷新重试。'))
            text.configure(state='disabled')
            text.yview_moveto(0)
        self.request(('context','--id',step['id']),show)

    def show_quality(self):
        if self.busy or self.mode!='archive' or not self.panels:return
        self.open_preview(self.context,self.tr('会话诊断'))
        choice=self.quality_choice
        choice.configure(values=[panel['title'] for panel in self.panels])
        choice.current(0)
        if len(self.panels)>1:choice.pack(before=self.context,fill='x',pady=(0,6))
        self.render_quality()
        (choice if len(self.panels)>1 else self.context).focus_set()

    def render_quality(self,event=None):
        index=self.quality_choice.current()
        if self.preview is not self.context or not 0<=index<len(self.panels):return
        text=self.context
        panel=self.panels[index]
        text.configure(state='normal')
        text.delete('1.0','end')
        if len(self.panels)==1:text.insert('end',panel['title']+'\n','quiet')
        for section in panel['sections']:
            text.insert('end',section['title']+'\n','section')
            text.insert('end',section['text']+'\n',())
        text.configure(state='disabled')
        text.yview_moveto(0)

    def open_missing(self):
        if self.missing and not self.busy:self.label_model(self.missing[0],self.missing)

    def label_model(self,step,others=()):
        import tkinter as tk
        from tkinter import ttk
        if self.busy:return
        note=step['model_note']
        win=tk.Toplevel(self)
        win.title('#'+str(step['n'])+'  ·  '+step['source'])
        win.transient(self)
        win.grab_set()
        body=ttk.Frame(win,padding=16)
        body.pack(fill='both',expand=True)
        if len(others)>1:
            picker=ttk.Combobox(body,state='readonly',width=50,values=[
                f"#{s['n']}  {s['source']}  ·  {s['action']}  ·  {s['model_note'].get('key','')}" for s in others])
            picker.current(next(i for i,s in enumerate(others) if s['id']==step['id']))
            picker.pack(fill='x',pady=(0,8))
            def switch(event):
                if self.busy:return
                selected=others[picker.current()]
                win.destroy()
                self.label_model(selected,others)
            picker.bind('<<ComboboxSelected>>',switch)
        text='已有客户端回执。可移除之前的本机补填。' if note['reported'] else (
            '仅存本机，不改变作者或验证结果。' if note.get('manual') else '默认保存在本机。投稿时可选择附到备注，不改变作者或验证结果。')
        ttk.Label(body,text=self.project.cget('text')+'  ·  '+self.tr(text),wraplength=420).pack(anchor='w')
        if note.get('hint'):ttk.Label(body,text=note['hint'],wraplength=420).pack(anchor='w',pady=(6,0))
        if not note['reported']:ttk.Label(body,text=self.tr('选择或输入公开型号')).pack(anchor='w',pady=(10,0))
        field=ttk.Combobox(body,values=note['choices'],width=38)
        field.set('' if note['value']=='unknown' else note['value'])
        field.pack(fill='x',pady=8)
        if note['reported']:field.configure(state='disabled')
        else:field.focus_set()
        custom=tk.BooleanVar(win,value=bool(note.get('custom')))
        if not note['reported']:
            ttk.Checkbutton(body,text=self.tr('自定义型号（请勿输入密钥或内部地址）'),variable=custom).pack(anchor='w')
        reuse=tk.BooleanVar(win,value=bool(note.get('can_turn') and note.get('turn')))
        session=tk.BooleanVar(win,value=bool(note.get('can_session') and note.get('session')))
        if note.get('can_turn'):
            ttk.Checkbutton(body,text=self.tr('本轮缺失步骤沿用（含后续）')+f" · {note['count']}",variable=reuse,
                            command=lambda:session.set(False)).pack(anchor='w')
        if note.get('can_session'):
            ttk.Checkbutton(body,text=self.tr('本主会话从本轮起沿用，手动换型时请更正'),variable=session,
                            command=lambda:reuse.set(False)).pack(anchor='w')
        hint=self.tr('下拉项仅供参考，不确定可以取消。')
        if note['value']=='unknown':hint=self.tr('已保留未知。知道型号后仍可填写。')
        if inherited:=note.get('inherited'):
            hint=self.tr('本会话沿用' if note.get('scope')=='session' else '本轮沿用')+' · '+(self.tr('型号未知') if inherited=='unknown' else inherited)
        status=ttk.Label(body,text=hint,wraplength=420)
        status.pack(anchor='w',pady=(0,8))
        bar=ttk.Frame(body)
        bar.pack(fill='x')
        def submit(value):
            if self.busy:return
            if len(others)>1:picker.configure(state='disabled')
            def finish(data):
                if data and data.get('status')=='saved':
                    if win.winfo_exists():win.destroy()
                    self.fetch('archive',step_id=step['id'])
                elif win.winfo_exists():
                    if len(others)>1:picker.configure(state='readonly')
                    invalid=data and data.get('status')=='invalid'
                    status.configure(text=self.tr('请检查拼写。新型号可勾选自定义，勿填敏感信息。' if invalid else '未保存，请刷新并检查本步回执。'))
            if len(value)>64:
                finish(dict(status='invalid'))
                return
            self.request(('model-note',dict(id=step['id'],value=value,previous=note['value'],custom=custom.get(),
                session=bool(value and value!='unknown' and session.get()),was_session=bool(note.get('session')),
                turn=bool(value and reuse.get()),was_turn=bool(note.get('turn')))),finish)
        def cancel():
            if not self.busy:win.destroy()
        win.protocol('WM_DELETE_WINDOW',cancel)
        win.bind('<Escape>',lambda _:cancel())
        if not note['reported']:
            def save():submit(field.get().strip()) if field.get().strip() else field.focus_set()
            ttk.Button(bar,text=self.tr('保存到本机'),command=save,style='Primary.TButton').pack(side='right')
            field.bind('<Return>',lambda _:save())
        ttk.Button(bar,text=self.tr('取消'),command=cancel).pack(side='right',padx=5)
        if not note['reported'] and not note.get('manual') and note['value']!='unknown':
            ttk.Button(bar,text=self.tr('保留未知'),command=lambda:submit('unknown')).pack(side='left')
        if note['value']:ttk.Button(bar,text=self.tr('撤回补填'),command=lambda:submit('')).pack(side='left')

    def detail_buttons(self):
        return (*self.context_buttons,*self.discussion_buttons,*self.model_buttons,*self.version_buttons,*self.participant_buttons,*self.quality_buttons)

    def reset_info(self):
        for button in self.detail_buttons():button.destroy()
        self.context_buttons.clear()
        self.discussion_buttons.clear()
        self.model_buttons.clear()
        self.quality_buttons.clear()
        self.panels=[]
        self.version_buttons.clear()
        self.participant_buttons.clear()
        self.step_positions={}
        self.info.configure(state='normal')
        self.info.delete('1.0','end')

    def details(self):
        from tkinter import ttk
        def action(entry,buttons,label,command):
            button=ttk.Button(self.info,text=label+'  ›',width=0,padding=(7,3),
                              state='disabled' if self.busy else 'normal',command=command)
            button.step_action=(entry['id'],buttons is self.context_buttons)
            self.info.window_create('end',window=button,pady=3)
            buttons.append(button)
        self.close_preview()
        tree=self.mode=='agents'
        if tree:self.changes.pack_forget()
        elif not self.changes.winfo_manager():self.changes.pack(fill='x')
        self.comparison=None
        self.file_rows=[]
        self.reset_info()
        self.files.delete(0,'end')
        self.heading.set('')
        self.item_title.set('')
        self.files_title.set(self.tr('变更文件'))
        if self.selected is not None:
            row=self.rows[self.selected]
            self.heading.set(row['label']+'   ·   '+row['state_text'])
            self.item_title.set(row['title'])
            add=lambda text,tag='':self.info.insert('end',text+'\n',tag)
            add('   ·   '.join(filter(None,[row['short'],row['time']])),'quiet')
            if self.mode=='archive':
                self.panels=[self.quality[key] for key in row.get('quality',()) if key in self.quality]
                if self.panels:
                    action(row,self.quality_buttons,self.tr('会话诊断'),self.show_quality)
                    add('')
            if tree and row['summary']:add(row['summary'],'quiet')
            if row['refs']:add('   /   '.join(row['refs']),'ok')
            detail=row['detail']
            if not tree and row.get('participants'):
                if row.get('rollup'):add(row['rollup'],'quiet')
                add(self.tr('参与者与分工'),'strong')
                for person in row['participants']:
                    if person['id']:
                        role=' · '.join(filter(None,[person.get('label'),person['role_text']]))
                        action(person,self.participant_buttons,role,
                               lambda key=person['id']:self.fetch('agents',agent_id=key))
                        add('  '+person['title'],'participant')
                    else:add(person['role_text']+'  ·  '+person['title'],'participant')
                    add('  ·  '.join(filter(None,[person['work'],person['evidence']])),'quiet')
            if detail:add(detail)
            if row['parents']:
                label=self.tr('父提交' if self.mode=='git' else '上个版本')
                add(label+'  '+'  '.join(s[:9] for s in row['parents']),'quiet')
            if row['steps']:add(self.tr('步骤与验证'),'strong')
            elif tree:add(self.tr('暂无关联步骤。'),'quiet')
            for step in row['steps']:
                self.step_positions[step['id']]=self.info.index('end-1c')
                stamp='    '+step['time'][-5:] if tree and step.get('time') else ''
                add(f"#{step['n']}   {step['source']}  ·  {step['action']}"+stamp,'strong')
                context=self.mode!='git' and (step.get('context') or '').strip()
                if tree:
                    state=' · '+step['version_text'] if step.get('version_text') else ''
                    action(step,self.version_buttons,self.tr('查看版本')+' '+step['version']+state,
                           lambda sha=step['id']:self.open_version(step_id=sha))
                if context:
                    if tree:self.info.insert('end','  ',())
                    action(step,self.context_buttons,context,lambda s=step:self.show_context(s))
                if context or tree:add('')
                if self.mode!='git' and self.discussion and (kind:=step.get('discussion')):
                    label={'saved':'查看已关联讨论…','parent':'查看跨目录讨论…'}.get(kind,'查看原始讨论…')
                    action(step,self.discussion_buttons,self.tr(label),
                           lambda sha=step['id']:self.discussion(sha,self.reveal_step))
                    add('')
                if not tree and self.mode=='archive' and (note:=step.get('model_note')):
                    caption=('管理补填…' if note['value'] else '本人说明…' if note.get('manual') else
                             '单步更正…' if note.get('inherited') else '补填型号…')
                    action(step,self.model_buttons,self.tr(caption),lambda s=step:self.label_model(s))
                    add('')
                if step['info']:add(step['info'],'quiet')
                if step['result']:add(step['result'],step['tone'])
            if row.get('hints'):
                for path,hint in row['hints'].items():add(path+'  ·  '+hint,'warn')
            if not tree:self.populate(row)
        self.info.configure(state='disabled')
        self.info.yview_moveto(0)
        self.enable_patch()

    def populate(self,data):
        self.file_rows=data['files']
        self.files.configure(height=max(1,min(5,len(self.file_rows))))
        self.files_title.set(self.tr('变更文件')+f"   {len(self.file_rows)}"+(' +' if data['files_truncated'] else ''))
        self.files.delete(0,'end')
        if data['files_truncated']:self.info.insert('end',self.tr('部分文件已省略')+'\n','warn')
        for item in self.file_rows:
            status,_,path=item.partition('\t')
            self.files.insert('end',status+'    '+path)
            if status in ('A','D'):self.files.itemconfigure('end',fg=self.ok if status=='A' else self.bad)
        if self.file_rows:self.files.selection_set(0)

    def toggle_base(self):
        if self.mode=='agents' or self.selected is None or self.busy:return
        if self.base is not None:self.base=None
        else:self.base=self.rows[self.selected]
        self.details()
        self.draw()

    def compare(self):
        if self.mode=='agents' or self.selected is None or not self.base or self.busy:return
        if self.comparison:
            self.details()
            return
        row=self.rows[self.selected]
        base=self.base
        def show(data):
            if not data or self.selected is None or self.rows[self.selected] is not row:return
            self.status.set(self.note)
            self.close_preview()
            self.comparison=base['id']
            label=base['label']+'  →  '+row['label']
            self.heading.set(label)
            self.reset_info()
            self.info.insert('end',label+'\n','strong')
            if data.get('notice'):self.info.insert('end',data['notice']+'\n')
            elif not data['files']:self.info.insert('end',self.tr('所选版本没有文件差异。'))
            self.populate(data)
            self.info.configure(state='disabled')
        self.request(('compare','--source',self.mode,'--id',row['id'],'--base',base['id'])+self.ref_args(),show)

    def enable_patch(self):
        ready=self.mode!='agents' and not self.busy and self.selected is not None
        self.pin.configure(text=self.tr('清除基准' if self.base else '设为基准'),state='normal' if ready else 'disabled')
        text=self.tr('回到单步') if self.comparison else self.tr('比较')+('  '+self.base['label'] if self.base else '')
        self.compare_button.configure(text=text,state='normal' if ready and self.base else 'disabled')
        self.patch_button.configure(state='normal' if ready and self.files.curselection() else 'disabled')

    def file_selected(self,event):
        self.enable_patch()
        self.close_preview()

    def patch(self,event=None):
        if self.mode=='agents' or self.busy or self.selected is None or not self.files.curselection():return
        row=self.rows[self.selected]
        index=self.files.curselection()[0]
        path=self.file_rows[index].partition('\t')[2]
        comparison=self.comparison
        def show(data):
            if (not data or self.selected is None or self.rows[self.selected] is not row or comparison!=self.comparison or
                    self.files.curselection()!=(index,)):return
            self.status.set(self.note)
            self.open_preview(self.diff,path)
            self.diff.configure(state='normal')
            self.diff.delete('1.0','end')
            if data.get('notice'):self.diff.insert('end',data['notice']+'\n','quiet')
            if data.get('truncated'):self.diff.insert('end',self.tr('仅显示部分差异')+'\n','quiet')
            if not data['text'] and not data.get('notice'):self.diff.insert('end',self.tr('没有可显示的差异。'))
            for line in data['text'].splitlines(keepends=True):
                tag=('hunk' if line.startswith('@@') else 'quiet' if line.startswith(('--- ','+++ ','diff --git','index '))
                     else 'plus' if line.startswith('+') else 'minus' if line.startswith('-') else '')
                self.diff.insert('end',line,tag)
            self.diff.configure(state='disabled')
            self.diff.yview_moveto(0)
            self.diff.xview_moveto(0)
        args=('patch','--source',self.mode,'--id',row['id'])+option('--file',path)+self.ref_args()
        if comparison:args+=('--base',comparison)
        self.request(args,show)
