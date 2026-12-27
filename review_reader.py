"""Read-only projection of one verified, cleaned transcript. No filesystem or transport."""
import bisect,collections,json,re

ROLES={'user':'用户','assistant':'模型','tool':'工具返回','system':'系统','session':'会话头'}
FILTERS={'all':'全部记录','dialog':'用户和模型回复','issues':'待核对','gap':'记录缺口','tools':'工具调用与返回','masked':'已遮盖'}
PLACEHOLDER=re.compile(r'\[[A-Z][A-Z_]*_[0-9]+\]')
CATEGORIES={'PERSON','COMPANY','ORG','PHONE','ACCOUNT','USER','SECRET','IP','ID','URL','EMAIL','BIRTHDATE',
            'ADDRESS','GOV_ID','DATE','LOCATION','NAME','CARD','KEY','TOKEN','OTHER'}

def unique(pairs):
    obj=dict(pairs)
    if len(obj)!=len(pairs):raise ValueError('Duplicate field')
    return obj

def plain(value):
    if not isinstance(value,str):value=json.dumps(value,ensure_ascii=False)
    # Tk does not accept isolated surrogates. Keep controls visible instead of cutting the text.
    return value.encode('utf-8','backslashreplace').decode().replace('\x00',r'\u0000')

def decoded(value):
    if isinstance(value,str) and value.lstrip().startswith(('{','[')):
        try:return json.loads(value,object_pairs_hook=unique)
        except (ValueError,RecursionError):pass
    return value

def arguments(value):
    value=decoded(value)
    if isinstance(value,(dict,list)):
        # Pretty print ordinary tool input, never expand deeply nested records without a bound.
        compact=plain(value)
        if len(compact)>32000 or compact.count('[')+compact.count('{')>100:return compact
        return plain(json.dumps(value,ensure_ascii=False,indent=2))
    return plain(value)

def findings(report):
    data=json.loads(report,object_pairs_hook=unique)
    if not isinstance(data,dict) or not isinstance(data.get('unsure',[]),list):raise ValueError('Invalid report')
    for item in data.get('unsure',[]):
        if not isinstance(item,dict) or type(item.get('line'))!=int:continue
        key=item.get('label')
        yield item['line'],key if isinstance(key,str) and key in CATEGORIES else 'OTHER',item.get('text')

def report_line(report,n):
    # Only explicit local reveal uses the original finding text. Never show other report fields.
    return '\n\n'.join(label+'   '+plain(json.dumps(text,ensure_ascii=False))
                        for line,label,text in findings(report) if n==line and isinstance(text,str))

class Reader:
    """Preserve physical JSONL positions. Only references, no original log or report text."""
    def __init__(self,body,summary,report):
        self.body=body
        self.starts=[0]
        self.turns=[]
        self.roles=[]
        self.groups={k:set() for k in FILTERS if k!='all'}
        self.blocked=set(summary.get('blocked',[]))
        self.groups['issues'].update(self.blocked)
        self.groups['issues'].update(summary.get('unsure',[]))
        self.groups['gap'].update(summary.get('gap_lines',[]))
        self.categories=collections.defaultdict(collections.Counter)
        for n,label,_ in findings(report):
            if n in self.groups['issues']:self.categories[n][label]+=1
        calls=collections.defaultdict(list)
        replies=collections.defaultdict(list)
        self.pairs=collections.defaultdict(list)
        self.names={}
        if not body:raise ValueError('Empty review')
        start=0
        while start<len(body):
            end=body.find('\n',start)
            if end<0:end=len(body)
            line=body[start:end]
            start=end+1
            self.starts.append(min(start,len(body)))
            n=len(self.starts)-1
            obj=json.loads(line,object_pairs_hook=unique)
            if not isinstance(obj,dict):raise ValueError('Invalid record')
            if n==1 and obj.get('type')=='session' and 'message' not in obj:
                self.roles.append('session')
                continue
            msg=obj.get('message')
            if not isinstance(msg,dict) or msg.get('role') not in ('user','assistant','tool','system'):
                raise ValueError('Invalid message')
            role=msg['role']
            self.roles.append(role)
            if role=='user':self.turns.append(n)
            if role in ('user','assistant') and plain(msg.get('content') or '').strip():self.groups['dialog'].add(n)
            entries=msg.get('toolCalls',[])
            if not isinstance(entries,list) or (entries and role!='assistant'):raise ValueError('Invalid tool calls')
            if role=='tool' or entries:self.groups['tools'].add(n)
            if PLACEHOLDER.search(line):self.groups['masked'].add(n)
            if role=='tool':
                cid=msg.get('toolCallId')
                if isinstance(cid,str) and cid.strip():replies[cid].append(n)
                else:self.groups['gap'].add(n)
            for item in entries:
                if not isinstance(item,dict) or not isinstance(item.get('function'),dict):raise ValueError('Invalid tool call')
                cid=item.get('id')
                if isinstance(cid,str) and cid.strip():calls[cid].append(n)
                else:self.groups['gap'].add(n)
        self.lines=len(self.roles)
        for key in replies.keys()-calls.keys():self.groups['gap'].update(replies[key])
        for key,requests in calls.items():
            targets=replies.get(key,[])
            if len(requests)==len(targets)==1 and requests[0]<targets[0]:
                a,b=requests[0],targets[0]
                self.pairs[a].append(b)
                self.pairs[b].append(a)
                self.names[key]=b
            else:self.groups['gap'].update(requests+targets)
        for values in self.groups.values():values.intersection_update(range(1,self.lines+1))

    def raw(self,n):
        if not 1<=n<=self.lines:raise ValueError('Invalid line')
        return self.body[self.starts[n-1]:self.starts[n]].rstrip('\r\n')

    def turn(self,n):return bisect.bisect_right(self.turns,n)

    def peers(self,n):return self.pairs.get(n,[])

    def role(self,n):
        row=json.loads(self.raw(n))
        return row.get('message',{})

    def editable(self,n):
        """Values that can still be masked. Ignore keys, tool IDs and existing aliases."""
        def strings(value):
            if isinstance(value,str):yield from PLACEHOLDER.split(value)
            elif isinstance(value,(list,dict)):
                for item in (value.values() if isinstance(value,dict) else value):
                    yield from strings(item)
        msg=self.role(n)
        for key in ('content','reasoningContent'):
            if isinstance(msg.get(key),str):yield from strings(msg[key])
        for call in msg.get('toolCalls',[]):
            yield from strings(decoded(call['function'].get('arguments')))

    def preview(self,n):
        msg=self.role(n)
        text=plain(msg.get('content') or '').strip()
        if not text:text=' · '.join(plain(c['function'].get('name') or '')[:40] for c in msg.get('toolCalls',[])[:3])
        return ' '.join(text[:90].split())[:90]

    def detail(self,n,tr,*,search=False):
        msg=self.role(n)
        if not msg:return self.raw(n)
        parts=[]
        if not search:
            labels=self.categories.get(n)
            if labels:parts.append(tr('初次报告标记')+'   '+' · '.join(f'{key} ×{labels[key]}' for key in sorted(labels)))
        if msg.get('content'):parts.append(plain(msg['content']))
        for call in msg.get('toolCalls',[]):
            fn=call['function']
            cid=call.get('id')
            target=self.names.get(cid) if isinstance(cid,str) else None
            name=plain(fn.get('name',''))
            if not search:
                name=tr('工具调用')+'   '+name+(' → #'+str(target) if target else ' · '+tr('记录缺口'))
            parts.append(name+'\n'+arguments(fn.get('arguments','')))
        if msg.get('reasoningContent') and not search:
            masked=not PLACEHOLDER.sub('',plain(msg['reasoningContent'])).strip()
            parts.append(tr('附加字段已遮盖。') if masked else tr('另有附加字段，请核对清洗原文。'))
        return '\n\n'.join(parts)

    def find(self,mode,term=''):
        numbers=range(1,self.lines+1) if mode=='all' else sorted(self.groups[mode])
        term=term.strip().casefold()
        if not term:return list(numbers)
        return [n for n in numbers if term in self.detail(n,str,search=True).casefold()]



def conversation(tabs,tr,reader,show_original,pages,report):
    """Render a bounded list and one message at a time. Inputs come only from the verified copy."""
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText
    ui=ttk.Frame(tabs,padding=10)
    tabs.insert(0,ui,text=tr('会话详情'))
    tabs.select(ui)
    style=ttk.Style(ui)
    paper=style.lookup('Paper.TFrame','background') or 'white'
    ink=style.lookup('TLabel','foreground') or 'black'
    tone=style.lookup('Status.TLabel','foreground') or ink
    warn=style.lookup('Warning.Status.TLabel','foreground') or ink
    modes=list(FILTERS)
    selected=ttk.Combobox(ui,state='readonly',width=20,values=[
        tr(FILTERS[key])+'  '+str(reader.lines if key=='all' else len(reader.groups[key])) for key in modes])
    selected.current(0)
    selected.grid(row=0,column=0,sticky='ew',padx=(0,9))
    bar=ttk.Frame(ui)
    bar.grid(row=0,column=1,sticky='ew')
    query=ttk.Entry(bar,width=8,exportselection=False)
    query.pack(side='left',expand=True,fill='x')
    def button(box,title,cmd,**opts):
        w=ttk.Button(box,text=tr(title),command=cmd,style='Inline.TButton',width=0,**opts)
        w.pack(side='left',padx=(5,0))
        return w
    button(bar,'搜索',lambda:filter_rows())
    button(bar,'清空',lambda:reset())
    line=ttk.Entry(bar,width=7,exportselection=False)
    line.pack(side='left',padx=(12,0))
    button(bar,'跳到行',lambda:go())
    ui.columnconfigure(0,weight=1,minsize=215)
    ui.columnconfigure(1,weight=3,minsize=320)
    ui.rowconfigure(1,weight=1)
    rail=ttk.Frame(ui)
    rail.grid(row=1,column=0,sticky='nsew',pady=9,padx=(0,9))
    rail.columnconfigure(0,weight=1)
    rail.rowconfigure(0,weight=1)
    style.configure('Review.Treeview',rowheight=32,background=paper,fieldbackground=paper,foreground=ink,
                    font='TkDefaultFont',borderwidth=0)
    style.map('Review.Treeview',background=[('selected','#2458ac')],foreground=[('selected','white')])
    table=ttk.Treeview(rail,columns=('row','body'),show='tree',displaycolumns=('row','body'),
                       style='Review.Treeview',height=11,selectmode='browse')
    table.column('#0',width=0,minwidth=0,stretch=False)
    table.column('row',width=70,minwidth=58,stretch=False)
    table.column('body',width=154,minwidth=80)
    table.tag_configure('alert',foreground=warn)
    table.tag_configure('user',foreground=tone)
    table.grid(row=0,column=0,sticky='nsew')
    scroll=ttk.Scrollbar(rail,command=table.yview)
    scroll.grid(row=0,column=1,sticky='ns')
    table.configure(yscrollcommand=scroll.set)
    detail=ttk.Frame(ui,style='Paper.TFrame',padding=(12,9))
    detail.grid(row=1,column=1,sticky='nsew',pady=9)
    head=ttk.Label(detail,style='Status.TLabel',justify='left',wraplength=430)
    head.pack(fill='x',pady=(0,6))
    body=ScrolledText(detail,wrap='word',exportselection=False,background=paper,foreground=ink,
                      selectforeground='white',selectbackground='#2458ac',borderwidth=0,highlightthickness=0,
                      width=34,height=10,spacing3=5,font='TkDefaultFont',state='disabled')
    reveal=ttk.Button(detail,text=tr('显示本行初次疑点（可能含隐私）'),command=lambda:toggle(),style='Inline.TButton')
    revealed=False
    overflow=ttk.Frame(detail,style='Paper.TFrame')
    back=button(overflow,'上一页',lambda:part(-1))
    count=ttk.Label(overflow,style='Meta.TLabel')
    count.pack(side='left',padx=8)
    forward=button(overflow,'下一页',lambda:part(1))
    links=ttk.Frame(detail,style='Paper.TFrame')
    links.pack(side='bottom',fill='x',pady=(5,0))
    origin=button(links,'清洗原文',lambda:show_original(active))
    context=button(links,'看上下文',lambda:jump(active))
    peer=ttk.Combobox(links,state='readonly',width=15)
    body.pack(fill='both',expand=True)
    lower=ttk.Frame(ui)
    lower.grid(row=2,column=0,columnspan=2,sticky='ew')
    previous=button(lower,'上一组',lambda:move(-1))
    following=button(lower,'下一组',lambda:move(1))
    status=ttk.Label(lower,style='Small.TLabel')
    status.pack(side='left',padx=(9,0))
    prev_turn=button(lower,'上一轮',lambda:turn(-1))
    next_turn=button(lower,'下一轮',lambda:turn(1))
    size=60
    matched=[]
    offset=0
    active=0
    current=None
    page=0

    def enabled(widget,flag):widget.configure(state='normal' if flag else 'disabled')
    def write(text):
        body.configure(state='normal')
        body.delete('1.0','end')
        body.insert('1.0',text)
        body.configure(state='disabled')
        body.yview_moveto(0)
    def part(delta):
        nonlocal page
        page+=delta
        write(current.text(page))
        if len(current)>1:
            if not overflow.winfo_manager():overflow.pack(before=body,side='bottom',fill='x',pady=(4,0))
            count.configure(text=f'{page+1} / {len(current)}')
            enabled(back,page>0)
            enabled(forward,page+1<len(current))
        else:overflow.pack_forget()
    def toggle():
        nonlocal current,page,revealed
        if revealed:
            display(active)
            return
        revealed=True
        reveal.configure(text=tr('收起疑点，返回清洗正文'))
        current=pages(report_line(report,active) or tr('没有文字，请核对清洗原文。'))
        page=0
        part(0)
    def display(n):
        nonlocal active,current,page,revealed
        active=n
        revealed=False
        reveal.pack_forget()
        if n in reader.categories:
            reveal.configure(text=tr('显示本行初次疑点（可能含隐私）'))
            reveal.pack(before=body,anchor='w',pady=(0,6))
        line.delete(0,'end')
        peer.pack_forget()
        enabled(origin,n>0)
        enabled(context,n>0)
        k=reader.turn(n)
        enabled(prev_turn,k>1)
        enabled(next_turn,n>0 and k<len(reader.turns))
        if not n:
            current=None
            head.configure(text=tr('没有匹配记录'))
            write('')
            overflow.pack_forget()
            return
        line.insert(0,str(n))
        role=reader.roles[n-1]
        flags=[]
        if n in reader.blocked:flags.append(tr('禁止发送'))
        elif n in reader.groups['issues']:flags.append(tr('待核对'))
        if n in reader.groups['gap']:flags.append(tr('记录缺口'))
        heading=[tr('第 {n} 轮').format(n=k) if k else tr('会话头'),tr(ROLES[role]),'#'+str(n)]
        head.configure(text='  ·  '.join(heading+flags),style='Warning.Status.TLabel' if flags else 'Status.TLabel')
        current=pages(reader.detail(n,tr) or tr('没有文字，请核对清洗原文。'))
        page=0
        part(0)
        paired=reader.peers(n)
        if paired:
            peer.configure(values=[tr(ROLES[reader.roles[j-1]])+'   #'+str(j) for j in paired])
            peer.set(tr('跳到配对记录'))
            peer.pack(side='left',padx=5)
    def on_pick(_):
        ids=table.selection()
        if ids and int(ids[0])!=active:display(int(ids[0]))
    def fill(focus=None):
        table.delete(*table.get_children())
        visible=matched[offset:offset+size]
        for n in visible:
            role=reader.roles[n-1]
            flag=n in reader.groups['issues'] or n in reader.groups['gap']
            desc=tr(ROLES[role])+'  '+reader.preview(n)
            table.insert('','end',iid=str(n),values=(('! ' if flag else '')+'#'+str(n),desc),
                         tags=('alert' if flag else role,))
        enabled(previous,offset>0)
        enabled(following,offset+size<len(matched))
        status.configure(text=f'{offset+1}–{offset+len(visible)} / {len(matched)}' if visible else '0 / 0')
        n=focus if focus in visible else visible[0] if visible else 0
        if n:
            table.selection_set(str(n))
            table.focus(str(n))
            table.see(str(n))
        display(n)
    def move(direction):
        nonlocal offset
        offset+=size*direction
        fill()
    def filter_rows(_=None):
        nonlocal matched,offset
        offset=0
        matched=reader.find(modes[selected.current()],query.get())
        fill()
    def reset():
        query.delete(0,'end')
        selected.current(0)
        filter_rows()
    def jump(n):
        nonlocal matched,offset
        if not 1<=n<=reader.lines:return
        tabs.select(ui)
        selected.current(0)
        query.delete(0,'end')
        matched=reader.find('all')
        offset=(n-1)//size*size
        fill(n)
    def go(_=None):
        value=line.get().strip()
        if value.isascii() and value.isdecimal() and len(value)<=9 and 1<=int(value)<=reader.lines:
            jump(int(value))
        else:status.configure(text=tr('请输入行号')+f' 1–{reader.lines}')
    def turn(direction):
        i=reader.turn(active)-1+direction
        if 0<=i<len(reader.turns):jump(reader.turns[i])
    def paired(_):
        i=peer.current()
        if 0<=i<len(reader.peers(active)):jump(reader.peers(active)[i])
    def conceal(_):
        if revealed and tabs.select()!=str(ui):display(active)
    tabs.bind('<<NotebookTabChanged>>',conceal,add='+')
    table.bind('<<TreeviewSelect>>',on_pick)
    selected.bind('<<ComboboxSelected>>',filter_rows)
    peer.bind('<<ComboboxSelected>>',paired)
    query.bind('<Return>',filter_rows)
    line.bind('<Return>',go)
    jump(reader.turns[0] if reader.turns else 1)
    return jump

