"""Read-only native graph for the desktop manager. Only explicit actions invoke the supplied loader."""
import queue,threading

WORDS={
    '时间线':('Timeline','時間軸'),
    '留档版本':('Versions','留檔版本'),
    'Git 分支':('Git branches','Git 分支'),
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

def open_window(parent,title,lang,load,report):
    # Headless installations import every runtime module during setup.
    from tkinter import Toplevel
    class Timeline(TimelineView,Toplevel):
        pass
    return Timeline(parent,title,lang,load,report)

def option(key,value):
    # A tracked path or branch may itself look like an option to argparse.
    return (key+'='+value,) if value.startswith('-') else (key,value)

class TimelineView:
    def __init__(self,parent,title,lang,load,report):
        import tkinter as tk
        from tkinter import font,ttk
        super().__init__(parent)
        self.load=load
        self.lang=lang
        self.rows=[]
        self.selected=None
        self.mode='archive'
        self.busy=False
        self.timer=None
        self.preview=None
        self.context_buttons=[]
        self.title(f'{self.tr("时间线")}  ·  {title}  —  TrailHistory')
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
        self.toolbar(title,report)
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
        self.fetch('archive')

    def tr(self,key):
        return key if self.lang=='zh' else WORDS[key][int(self.lang=='zh-Hant')]

    def toolbar(self,title,report):
        from tkinter import ttk
        bar=ttk.Frame(self,style='Paper.TFrame',padding=(14,12))
        bar.pack(fill='x')
        actions=ttk.Frame(bar,style='Paper.TFrame')
        actions.pack(side='right')
        self.report=ttk.Button(actions,text=self.tr('离线报告')+' ↗',width=0,command=report)
        self.report.pack(side='right')
        self.refresh=ttk.Button(actions,text='↻ '+self.tr('刷新'),width=0,command=self.reload)
        self.refresh.pack(side='right',padx=(6,8))
        self.guide_button=ttk.Button(actions,text=self.tr('复制协作提示词'),width=0,command=self.copy_guide)
        self.guide_button.pack(side='right')
        self.archive_button=ttk.Button(bar,text=self.tr('留档版本'),width=0,command=lambda:self.fetch('archive'))
        self.git_button=ttk.Button(bar,text=self.tr('Git 分支'),width=0,command=lambda:self.fetch('git'))
        self.archive_button.pack(side='left')
        self.git_button.pack(side='left',padx=(4,10))
        self.branch=ttk.Combobox(bar,state='readonly',width=18)
        self.branch.bind('<<ComboboxSelected>>',lambda _:self.reload())
        self.project=ttk.Label(bar,text=title,style='Paper.TLabel',font=self.bold,anchor='w')
        self.project.pack(side='left',fill='x',expand=True)
        def arrange(event):
            needed=actions.winfo_reqwidth()+self.archive_button.winfo_reqwidth()+self.git_button.winfo_reqwidth()+158
            side='right' if event.width>=needed else 'bottom'
            if actions.pack_info()['side']!=side:actions.pack_configure(side=side,anchor='e',pady=0 if side=='right' else (5,0))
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
        foot=ttk.Frame(parent,padding=(10,5))
        foot.pack(fill='x',side='bottom')
        ttk.Label(foot,textvariable=self.count,style='Small.TLabel').pack(side='right')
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
            self.graph.bind('<'+key+'>',lambda _,delta=step:self.select((self.selected or 0)+delta))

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
        self.info.master.tkraise()
        for name,color in [('ok',self.ok),('warn',self.colors[3]),('bad',self.bad),('quiet',self.quiet)]:
            self.info.tag_configure(name,foreground=color)
        self.info.tag_configure('strong',font=self.bold,spacing1=9)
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

    def request(self,args,done):
        """Wait only for a user-initiated job. Tk is never touched by the worker."""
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
            self.busy=False
            self.status.set('' if data else self.tr('加载失败，请刷新重试。'))
            for widget in (self.refresh,self.archive_button,self.git_button,self.guide_button,*self.context_buttons):
                widget.state(['!disabled'])
            self.branch.configure(state='readonly')
            done(data)
            self.enable_patch()
        self.busy=True
        self.status.set(self.tr('加载中…'))
        for widget in (self.refresh,self.archive_button,self.git_button,self.guide_button,
                       self.patch_button,self.pin,self.compare_button,*self.context_buttons):
            widget.state(['disabled'])
        self.branch.configure(state='disabled')
        threading.Thread(target=run,daemon=True).start()
        self.timer=self.after(15,poll)

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer=None
        super().destroy()

    def reload(self):
        branch=self.branch.get() if self.mode=='git' and self.branch.current()>0 else ''
        self.fetch(self.mode,branch)

    def fetch(self,mode,branch=''):
        if self.busy:
            self.close_preview()
            return
        current=self.rows[self.selected]['id'] if mode==self.mode and self.selected not in (0,None) else None
        if self.mode!=mode:self.query.set('')
        self.mode=mode
        self.height=max(60,2*self.body.metrics('linespace')+24)
        if mode=='archive':self.height+=self.small.metrics('linespace')+3
        self.graph.configure(yscrollincrement=self.height)
        self.ref=branch
        self.rows=[]
        self.max_lane=0
        self.selected=None
        self.matches=[]
        self.index=[]
        self.base=None
        self.details()
        self.count.set('')
        self.git_button.configure(style='Primary.TButton' if mode=='git' else 'TButton')
        self.archive_button.configure(style='Primary.TButton' if mode=='archive' else 'TButton')
        if mode=='git':
            self.project.pack_forget()
            self.branch.pack(side='left',fill='x',expand=True)
        else:
            self.branch.pack_forget()
            self.project.pack(side='left',fill='x',expand=True)
        def show(data):
            self.rows=data['rows'] if data else []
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
        self.request((mode,)+self.ref_args(),show)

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

    def find(self,*args):
        query=self.query.get().strip().casefold()
        if len(args)==1 and self.matches:
            at=self.matches.index(self.selected) if self.selected in self.matches else -1
            self.select(self.matches[(at+args[0])%len(self.matches)])
            return 'break'
        self.matches=[i for i,text in enumerate(self.index) if query in text]
        if self.matches:
            self.select(self.matches[0])
        else:
            self.count.set(self.tr('没有匹配项') if query else '')
            self.selected=None
            self.details()
            if query:self.item_title.set(self.tr('没有匹配项'))
            self.draw()

    def select(self,i):
        if not self.rows:return
        i=max(0,min(i,len(self.rows)-1))
        if self.selected!=i:
            self.selected=i
            self.details()
        if self.matches:
            n=self.matches.index(i)+1 if i in self.matches else '–'
            self.count.set(f'{n} / {len(self.matches)}')
        top=self.graph.canvasy(0)
        if i*self.height<top or (i+1)*self.height>top+self.graph.winfo_height():
            self.graph.yview_moveto(max(0,i-self.graph.winfo_height()//(2*self.height))/len(self.rows))
        self.draw()

    def resize(self,event=None):
        width=self.graph.winfo_width()
        self.pitch=min(20,max(12,int((width*.32-35)/max(self.max_lane,1))))
        self.content=max(width,260+self.pitch*self.max_lane)
        if self.content>width and not self.hbar.winfo_manager():
            self.hbar.pack(side='bottom',fill='x',before=self.graph)
        elif self.content<=width:self.hbar.pack_forget()
        self.graph.configure(scrollregion=(0,0,self.content,len(self.rows)*self.height))
        self.draw()

    def wheel(self,event):
        delta=event.delta
        if delta:self.scroll('scroll',-1 if delta>0 else 1,'units')
        return 'break'

    def scroll(self,*args):
        self.graph.yview(*args)
        self.draw()

    def click(self,event):
        i=int(self.graph.canvasy(event.y)//self.height)
        if 0<=i<len(self.rows):
            self.graph.focus_set()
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
        stop=min(len(self.rows),start+g.winfo_height()//h+4)
        subset=range(start,stop)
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
        write(title,-dy,row['title'],self.bold,self.ink,limit-title)
        tag='  ·  '.join(filter(None,[self.tr('基准') if row is self.base else '',row['group'],*row['refs'][:3]]))
        offset=0 if summary else dy
        start=left
        if tag:
            tag=fit(self.small,tag,(right-left)*.48)
            size=self.small.measure(tag)
            self.graph.create_rectangle(left,y+offset-self.small.metrics('linespace')/2-1,
                                        left+size+12,y+offset+self.small.metrics('linespace')/2+1,
                                        fill=color,outline='')
            self.graph.create_text(left+6,y+offset,text=tag,font=self.small,anchor='w',
                                   fill=self.paper)
            start+=size+21
        state=row['state_text']
        if row['boundary']:state+=' · '+self.tr('边界')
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
        self.back.pack_forget()
        self.info.master.tkraise()
        if text is self.context:self.changes.pack(fill='x')
        text.configure(state='normal')
        text.delete('1.0','end')
        text.configure(state='disabled')
        if self.selected is not None:self.item_title.set(self.rows[self.selected]['title'])

    def show_context(self,step):
        if self.busy or self.mode!='archive':return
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

    def reset_info(self):
        for button in self.context_buttons:button.destroy()
        self.context_buttons.clear()
        self.info.configure(state='normal')
        self.info.delete('1.0','end')

    def details(self):
        from tkinter import ttk
        self.close_preview()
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
            add(row['short']+'   ·   '+row['time'],'quiet')
            if row['refs']:add('   /   '.join(row['refs']),'ok')
            if row['detail']:add(row['detail'])
            if row['parents']:
                label=self.tr('父提交' if self.mode=='git' else '上个版本')
                add(label+'  '+'  '.join(s[:9] for s in row['parents']),'quiet')
            if row['steps']:add(self.tr('步骤与验证'),'strong')
            for step in row['steps']:
                add(f"#{step['n']}   {step['source']}  ·  {step['action']}",'strong')
                if self.mode=='archive' and (step.get('context') or '').strip():
                    button=ttk.Button(self.info,text=step['context']+'  ›',width=0,padding=(7,3),
                                      state='disabled' if self.busy else 'normal',
                                      command=lambda s=step:self.show_context(s))
                    self.info.window_create('end',window=button,pady=3)
                    self.context_buttons.append(button)
                    add('')
                if step['info']:add(step['info'],'quiet')
                if step['result']:add(step['result'],step['tone'])
            if row.get('hints'):
                for path,hint in row['hints'].items():add(path+'  ·  '+hint,'warn')
            self.populate(row)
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
        if self.base is not None:self.base=None
        else:self.base=self.rows[self.selected]
        self.details()
        self.draw()

    def compare(self):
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
        ready=not self.busy and self.selected is not None
        self.pin.configure(text=self.tr('清除基准' if self.base else '设为基准'),state='normal' if ready else 'disabled')
        text=self.tr('回到单步') if self.comparison else self.tr('比较')+('  '+self.base['label'] if self.base else '')
        self.compare_button.configure(text=text,state='normal' if ready and self.base else 'disabled')
        self.patch_button.configure(state='normal' if ready and self.files.curselection() else 'disabled')

    def file_selected(self,event):
        self.enable_patch()
        self.close_preview()

    def patch(self,event=None):
        if self.busy or self.selected is None or not self.files.curselection():return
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
