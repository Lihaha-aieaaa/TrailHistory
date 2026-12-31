"""Health page. All I/O happens in the project worker before building this view."""
import time

STATES={
    'running':('监听中','Watching','監看中'),'offline':('后台未响应','Watcher offline','背景未回應'),
    'attention':('需核对版本或状态','Check version or status','需核對版本或狀態'),
    'paused':('已暂停','Paused','已暫停'),'archived':('已归档','Archived','已封存')}
ORIGINAL={
    'off':('未关联','Not linked','未關聯'),'unchecked':('暂未检查','Unchecked','暫未檢查'),
    'present':('位置和文件号相符','File identity matches','位置和檔案編號相符'),
    'missing':('原件缺失','Original missing','原件遺失'),'replaced':('文件已更换','File replaced','檔案已更換'),
    'truncated':('文件已截断','File truncated','檔案已截斷'),'invalid':('无法核实','Unavailable','無法核實')}
SPACE={
    'history':('源码历史','Source history','原始碼歷程'),'vault':('加密备份','Encrypted copies','加密備份'),
    'guard':('重点文件保护','Protected files','重點檔案保護'),'reports':('报告与分享副本','Reports and sharing copies','報告與分享副本'),
    'index':('索引与关联','Indexes and links','索引與關聯'),'cache':('临时缓存','Cache','暫存'),
    'other':('运行文件与其他数据','Runtime and other data','執行檔與其他資料')}
MODES={'off':('未设置','Not configured','未設定'),'auto':('自动','Automatic','自動'),
       'manual':('手选','Manual','手選'),'error':('无法读取','Unavailable','無法讀取')}
REASONS={'opt_out':('按要求跳过','Opted out','依要求略過'),'disabled':('记录关闭','Off','記錄關閉'),
         'private':('隐私','Privacy','隱私'),'credential':('疑似凭据','Possible credential','疑似憑證'),
         'unavailable':('未收到','Unavailable','未收到'),'context':('上下文或图片','Context or image','上下文或圖片'),
         'too_long':('过长','Too long','過長'),'scanner_unavailable':('扫描器不可用','Scanner unavailable','掃描器無法使用')}

def stamp(seconds):
    if seconds:
        try:return time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(seconds))
        except (ValueError,OSError,OverflowError):pass
    return '—'

def size(value):
    return f'{value/1048576:.2f} MiB' if value>=1048576 else f'{value/1024:.1f} KiB'

def originals(stats,t):
    yield t('跨目录原件','Bound original','跨目錄原件'),t(*ORIGINAL[stats['binding']]),[],t(
        '仅检查已绑定文件的身份和大小。移走或删除后不会搜索。已有独立备份可在备份页恢复。',
        'Only file identity and size are checked. Moved originals are never searched for. Restore separate copies in Backups.',
        '只檢查已綁定檔案的身分和大小。移走或刪除後不會搜尋。已有獨立備份可在備份頁還原。'),'association'
    v=stats['vault']
    failed=v['state']=='error' or v.get('issue') or 'backup' in stats['status']['issues']
    mode=t(*MODES[v['state']])
    if failed:mode+=' · '+t('异常','Issue','異常')
    note=t('请核对备份设置、空间和最近失败。','Check preferences, available space and recent failures.',
           '請核對備份設定、空間與最近失敗。') if failed else t(
        '备份数不等于会话数。请用恢复口令抽查。','Copies may span fewer sessions. Verify a copy with the recovery password.',
        '備份數不等於對話數。請用還原密碼抽查。')
    if v.get('limit'):
        note+=f" {size(v['bytes'])} / {v['limit']} MiB · "+t('排队','Queued','排隊')+f" {v['queued']}"
    yield t('加密问答备份','Encrypted backups','加密問答備份'),mode,[],note,'vault'

def rows(stats,t):
    """The last column is the number of selectable steps, or representative turns."""
    b=stats['buckets']
    def count(key):return len(b.get(key,()))
    def gap(name,base,missing,description,dest=''):
        ids=b.get(missing,[])
        total=count(base)
        return name,f'{total-len(ids)} / {total}' if total else '—',ids,description,dest
    def subset(name,key,description,dest=''):
        return name,count(key),b.get(key,[]),description,dest

    s=stats['status']
    issues=s['issues']
    if issues:
        notes=[]
        if 'capture' in issues:
            notes.append(t('源码检查拦截。请在项目设置中核对敏感内容。已隔离文件数',
                           'Source screening blocked changes. Check sensitive content in project settings. Isolated files',
                           '原始碼檢查攔截。請在專案設定核對敏感內容。已隔離檔案數')+' '+str(s['isolated'] or '—'))
        if 'storage' in issues:
            notes.append(t('空间不足，请核对存储上限。','Review the storage limit.','空間不足，請核對儲存上限。'))
        notes.append(t('请在项目设置中查看异常项','Check these items in project settings','請在專案設定查看異常項')+' · '+', '.join(issues))
        yield t('当前异常','Current issues','目前異常'),len(issues),[],'\n'.join(notes),''
    if s['state'] not in ('running','archived'):
        yield t('后台监听','Watcher','背景監看'),t(*STATES[s['state']]),[],t(
            '请核对项目是否暂停、常驻版本和启动状态。','Check pause status, installed version and watcher startup.',
            '請核對專案是否暫停、常駐版本與啟動狀態。'),''
    yield from originals(stats,t)
    d=stats.get('discussions')
    if d:
        note=t('仅计入匹配了独立备份的补丁候选。待确认的片段不会自动保存。',
               'Only patch candidates with backups count. Pending excerpts require your review.',
               '只計有獨立備份的修補候選。待確認片段不會自動儲存。')
        if 'bound' in issues:note+=t(' 增量备份异常，请核对范围与空间。',' Check access and space for incremental backups.',' 增量備份異常，請核對範圍與空間。')
        note+=f"  {t('待确认','Pending','待確認')} {d['pending']} · {t('缺失副本','Missing','缺失副本')} {d['missing']}"
        yield (t('跨目录讨论 · 匹配步骤','Cross-folder · matched steps','跨目錄討論 · 相符步驟'),(
            f"{d['matched']} / {len(stats['membership']['inferred'])}" if stats['membership']['inferred'] else '—'),
            b.get('no_discussion_copy',[]),note,'archive')
    if count('partial'):
        yield subset(t('部分快照','Partial snapshots','部分快照'),'partial',t(
            '这些步骤未完整保存所选源码。重放可能不完整。','Some selected source was omitted. Replay may be incomplete.',
            '這些步驟未完整保存所選原始碼。重播可能不完整。'))
    relation=t('每步只归一类。客户端触发能确认对应轮次，不能证明每个文件的作者。含冲突的步骤优先列入冲突。',
               'Each step counts once. A client trigger identifies a turn, not the author. Conflicts take precedence over candidates.',
               '每步只歸一類。用戶端觸發能確認對應輪次，無法證明每個檔案的作者。含衝突的步驟優先列入衝突。')
    yield gap(t('文件监听 · 有补丁匹配','Watcher · patch matches','檔案監看 · 有修補相符'),'watch','no_patch',t(
        '至少一个文件的路径和新增内容吻合。短修改、删除或缺少工具回执可能无法匹配。可核对跨目录关联。',
        'At least one path and its added lines match. Short edits, deletions or missing tool receipts may not match. Review the binding.',
        '至少一個檔案的路徑和新增內容吻合。短修改、刪除或缺少工具回條可能無法相符。可核對跨目錄關聯。'),'association')
    if count('some_files'):
        yield subset(t('仅部分文件匹配','Partial patch matches','僅部分檔案相符'),'some_files',t(
            '本步还有文件没有补丁证据。','Some files in the step have no patch evidence.','本步還有檔案沒有修補依據。'),'association')
    source=' · '.join(f'{key} × {n}' for key,n in stats['sources'].items())
    yield subset(t('源码变动步骤','Source changes','原始碼變更步驟'),'changes',source+'\n'+relation)
    for key,label in (('direct',('客户端轮次触发','Client turn triggers','用戶端輪次觸發')),
                      ('candidate',('候选关联','Candidate links','候選關聯')),
                      ('conflict',('来源线索冲突','Conflicting sources','來源線索衝突')),
                      ('unknown',('无会话线索','No session evidence','無對話線索'))):
        yield subset('  '+t(*label),key,relation,'association' if key!='direct' else '')
    groups=stats['membership']
    for key,label in (('unassigned',('未归组步骤','Ungrouped steps','未歸組步驟')),
                      ('conflicts',('任务冲突','Task conflicts','工作衝突')),
                      ('uncertain',('上级未确认','Unverified parent','上層未確認')),
                      ('formal',('原任务关系','Original membership','原工作關係')),
                      ('inferred',('推断归组','Inferred groups','推論歸組')),
                      ('manual',('手动归组','Manual grouping','手動歸組'))):
        steps=groups[key]
        yield t(*label),len(steps),steps,t(
            '任务页可拆分、合并。手动修正与原有证据分开统计，同一步可能有多项标记。归组不确认作者。',
            'Split or merge in Tasks. Corrections and evidence are counted separately and may overlap. Groups do not prove authorship.',
            '工作頁可拆分、合併。手動修正與原有依據分開統計，同一步可能有多項標記。歸組不確認作者。'),'tasks'
    roles=t('只统计已记录的客户端轮次。按每轮第一步定位。未确认的角色保留未知。',
            'Client turns only. Open the first step of each turn. Unconfirmed roles remain unknown.',
            '只統計已記錄的用戶端輪次。按每輪第一步定位。未確認的角色保留未知。')
    for key,label in (('main',('主对话轮次','Main turns','主對話輪次')),
                      ('child',('子代理轮次','Subagent turns','子代理輪次')),
                      ('declared',('指定接力','Declared handoffs','指定接力')),
                      ('no_role',('角色未知','Unknown role','角色未知'))):
        yield subset(t(*label),key,roles)
    model=t(
        '只统计客户端明确上报的单一型号。候选、过滤或多个型号单独核对。','Counts a single reported model per turn. Review filtered, mixed and candidate models separately.',
        '只統計用戶端明確回報的單一型號。候選、過濾或多個型號需單獨核對。')
    yield gap(t('型号明确 · 客户端轮次','Reported model · client turns','型號明確 · 用戶端輪次'),'rounds','no_model',model)
    yield gap(t('  主对话型号','  Main model','  主對話型號'),'main','no_main_model',model)
    yield gap(t('  子代理型号','  Subagent model','  子代理型號'),'child','no_child_model',model)
    reasons=stats['prompt_reasons']
    yield gap(t('提示词 · 主对话','Saved prompt · main turns','提示詞 · 主對話'),'main','no_prompt',t(
        '仅主对话。关闭记录、隐私拦截或未收到提示词都会留空。请尊重跳过要求。',
        'Main turns only. Capture may be disabled, blocked for privacy or unavailable. Respect opt-outs.',
        '僅主對話。關閉記錄、隱私攔截或未收到提示詞都會留空。請尊重略過要求。')+
        '\n'+' · '.join(t(*REASONS.get(k,('其他或未知','Other or unknown','其他或未知')))+f' × {n}' for k,n in reasons.items()))
    if count('withheld'):
        yield subset(t('按要求或隐私规则跳过','Withheld by request or policy','依要求或隱私規則略過'),'withheld',
                      t('无需补填。','No action needed.','無需補填。'))
    yield gap(t('公开回复信号 · 主对话','Reply signal · main turns','公開回覆訊號 · 主對話'),'main','no_reply',t(
        '客户端报告了可见回复，不代表已经备份。部分客户端不提供此信号。','A public reply was observed. It may have no backup. Some clients omit this signal.',
        '用戶端回報了可見回覆，不代表已經備份。部分用戶端不提供此訊號。'),'archive')
    yield gap(t('工具信号 · 客户端轮次','Tool signal · client turns','工具訊號 · 用戶端輪次'),'rounds','no_tool',t(
        '观察到编辑、命令、检查或其他工具步骤。纯讨论通常不需要工具，并非所有调用都会产生步骤。',
        'An edit, command, check or tool step was recorded. Discussion may require no tools. Some calls leave no step.',
        '觀察到編輯、指令、檢查或其他工具步驟。純討論通常不需要工具，並非所有呼叫都會產生步驟。'))
    yield gap(t('原件索引 · 客户端轮次','Reference · client turns','原件索引 · 用戶端輪次'),'rounds','no_reference',t(
        '只看已有索引。可在项目的「原始会话」中逐轮核验原件是否可用。','Index only. Verify individual turns under Original sessions.',
        '只看已有索引。可在專案的「原始對話」中逐輪核驗原件是否可用。'))
    checks=t('仅统计已记录的检查。并发变动、延迟上报或不可靠的退出码不会确认源码版本通过。请在修改完成后单独复测。',
             'Recorded checks only. Concurrent edits, delayed reports or uncertain exits cannot verify a version. Recheck after editing.',
             '僅統計已記錄的檢查。並行變更、延遲回報或不可靠的結束碼不會確認原始碼版本通過。請在修改後單獨複測。')
    yield gap(t('版本结果明确 · 检查步骤','Version result · checks','版本結果明確 · 檢查步驟'),'tests','no_result',checks)
    yield subset(t('  通过','  Passed','  通過'),'passed',checks)
    yield subset(t('  失败','  Failed','  失敗'),'failed',checks)

def details(stats,t):
    scope=stats['scope']
    def show(items):return ', '.join(items) or '—'
    yes=t('开','On','開')
    no=t('关','Off','關')
    summary='\n'.join((
        t('已选','Selection','已選')+' · '+show(scope['selected']),
        t('顶层源码','Top-level sources','頂層原始碼')+' · '+(yes if scope['top'] else no),
        t('额外文件','Additional files','額外檔案')+' · '+show(scope['extra']),
        t('额外类型','Additional types','額外類型')+' · '+show(scope['extensions']),
        t('明确排除','Excluded files','明確排除')+' · '+show(scope['excluded']),
        t('默认后缀','Default extensions','預設副檔名')+' · '+show(scope['suffixes']),
        t('指定名称','Special filenames','指定名稱')+' · '+show(scope['special']),
        t('忽略目录','Ignored folders','忽略資料夾')+' · '+show(scope['ignored']),
        t('只记录允许类型。默认跳过隐藏项、链接、敏感名称和可疑内容。',
          'Only eligible types. Hidden items, links, sensitive names and suspicious content are skipped by default.',
          '只記錄允許類型。預設跳過隱藏項、連結、敏感名稱與可疑內容。'),
        t('提示词记录','Prompt capture','提示詞記錄')+' · '+(yes if scope['prompts'] else no)))
    yield t('监控范围与排除','Scope and exclusions','監控範圍與排除'),stats['status']['monitored'],[],summary,''
    store=stats['storage']
    if store:
        value=size(store['bytes'])
        if store['limit'] is not None:value+=f" / {store['limit']} MiB"
        summary='\n'.join(t(*SPACE[k])+' · '+size(v) for k,v in store['categories'].items())
        summary+='\n'+stamp(store['at'])+' · '+t(
            '只统计本项目。原件保存在客户端，未计入。','This project only. Client originals excluded.',
            '只統計本專案。原件保存在用戶端，未計入。')
    else:
        value='—'
        summary=t('统计不可用，请刷新重试。','Storage unavailable. Refresh to retry.','統計不可用，請重新整理再試。')
    yield t('存储分布','Storage breakdown','儲存分布'),value,[],summary,''

def build(parent,lang,stats,select_steps,action):
    import tkinter as tk
    from tkinter import ttk
    lang_id={'zh':0,'en':1,'zh-Hant':2}[lang]
    def t(*args):return args[lang_id]
    s=stats['status']
    top=ttk.Frame(parent)
    top.pack(fill='x',pady=4)
    title=[t(*STATES[s['state']]),t('心跳','Heartbeat','心跳')+' '+stamp(s['heartbeat']),
           t('最近客户端活动','Client event','最近用戶端活動')+' '+stamp(s['activity']),
           t('最近留档','Last saved','最近留檔')+' '+stamp(s['last'])]
    if s['partial']:title.append(t('仅部分','Partial','僅部分'))
    ttk.Label(top,text='   ·   '.join(title),wraplength=710,justify='left').pack(anchor='w')
    counts=[(t('步骤','Steps','步驟'),stats['steps']),(t('任务','Tasks','工作'),stats['tasks']),
            (t('会话','Sessions','對話'),stats['sessions']),(t('轮次','Turns','輪次'),len(stats['buckets'].get('rounds',[]))),
            (t('备份','Copies','備份'),stats['vault'].get('total',0 if stats['vault']['state']=='off' else '—'))]
    bar=ttk.Frame(parent)
    bar.pack(fill='x',pady=(0,5))
    ttk.Label(bar,text='   ·   '.join(f'{name} {n}' for name,n in counts)).pack(side='left')
    table=ttk.Frame(parent)
    tree=ttk.Treeview(table,show='headings',columns=('metric','count','view'),selectmode='browse',height=8)
    for key,title,width in (('metric',t('记录项目','Record','記錄項目'),265),
                            ('count',t('结果 / 适用范围','Result / applicable','結果 / 適用範圍'),190),
                            ('view',t('可查看','Inspect','可查看'),130)):
        tree.heading(key,text=title,anchor='w')
        tree.column(key,width=width,anchor='w')
    scroll=ttk.Scrollbar(table,orient='vertical',command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    tree.pack(fill='both',expand=True)
    footer=ttk.Frame(parent)
    note=tk.Text(footer,wrap='word',width=20,height=4,relief='flat',font='TkDefaultFont',state='disabled')
    y=ttk.Scrollbar(footer,orient='vertical',command=note.yview)
    note.configure(yscrollcommand=y.set)
    y.pack(side='right',fill='y')
    note.pack(fill='x',expand=True)
    controls=ttk.Frame(parent)
    # Reserve room for the actions and explanation before expanding the list.
    controls.pack(side='bottom',fill='x',pady=2)
    footer.pack(side='bottom',fill='x',pady=4)
    table.pack(fill='both',expand=True)
    inspect=ttk.Button(controls,text=t('查看对应步骤','Show steps','查看對應步驟'))
    inspect.pack(side='left')
    fix=ttk.Button(controls)
    destinations={'association':t('管理跨目录关联','Manage binding','管理跨目錄關聯'),
                  'tasks':t('管理任务','Manage tasks','管理工作'),
                  'archive':t('核对讨论范围','Review discussions','核對討論範圍'),
                  'vault':t('管理备份','Manage copies','管理備份')}
    items={}
    def add(row):
        label,result,steps,description,dest=row
        if steps:
            prefix=t('缺失或待核','Gaps','缺失或待核') if isinstance(result,str) and ' / ' in result else t('记录','Records','記錄')
            col=f'{prefix} {len(steps)}'
        else:col='—'
        key=tree.insert('','end',values=(label,result if result is not None else '—',col))
        items[key]=steps,description,dest
        return key
    def choose(key):
        tree.selection_set(key)
        tree.see(key)
        tree.focus(key)
    def update(event=None):
        if parent.winfo_toplevel().busy:return
        if not tree.selection():
            inspect.configure(state='disabled')
            fix.pack_forget()
            return
        steps,description,dest=items[tree.selection()[0]]
        note.configure(state='normal')
        note.delete('1.0','end')
        note.insert('1.0',description)
        note.configure(state='disabled')
        inspect.configure(state='normal' if steps else 'disabled',command=lambda:select_steps(steps))
        if dest:
            fix.configure(text=destinations[dest],command=lambda:action(dest))
            fix.pack(side='left',padx=5)
        else:fix.pack_forget()
    for row in rows(stats,t):add(row)
    for row in details(stats,t):
        key=add(row)
        ttk.Button(bar,text=row[0],command=lambda k=key:choose(k)).pack(side='right',padx=2)
    parent.refresh_controls=update
    tree.bind('<<TreeviewSelect>>',update)
    choose(next(iter(items)))
    update()
