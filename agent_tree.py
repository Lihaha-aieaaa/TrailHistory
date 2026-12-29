"""Local collaboration projection. One turn per node, one retained event per step.

Only a validated relationship may draw a parent edge. The liveness hints below
describe retained observations, never a process inventory or file authorship.
"""
import argparse,collections,hashlib,json,re,time

RECENT=120
MARKERS=('last.json','graph.json','links','candidates.json','association.json','trimmed.json','verified-results.json','milestones','model-notes.json')
EDGES={
    'root':('主对话','Main session','主對話'),
    'independent':('独立轮次 · 角色未确认','Independent turn · Role unknown','獨立輪次 · 角色未確認'),
    'call':('跨客户端调用','Cross-client call','跨用戶端呼叫'),
    'native':('原生子代理','Native subagent','原生子代理'),
    'declared':('指定接力','Declared handoff','指定接力'),
    'candidate':('候选上级（未合并）','Possible parent (separate)','候選上層（未合併）'),
    'legacy':('旧记录 · 上级未核实','Legacy · unverified parent','舊記錄 · 上層未核實'),
    'related':('文件关联','File evidence','檔案關聯'),
    'unresolved':('上级未确认','Unresolved parent','上層未確認'),
    'unknown':('关系未确认','Unknown relation','關係未確認'),
    'spawned':('派发回执','Dispatch receipt','派發回條')}
STATUS={
    'ended':('已结束','Ended','已結束'),
    'recent':('近期活动','Recent activity','近期活動'),
    'unknown':('缺结束回执','No end event','缺結束回條'),
    'patch':('补丁匹配','Patch match','補丁相符'),
    'partial':('部分匹配','Partial match','部分相符'),
    'path':('仅路径候选','Path only','僅路徑候選'),
    'dispatched':('已派发','Dispatched','已派發')}
VERDICT={
    'failed':'验证失败 驗證失敗 failed failure',
    'passed':'验证通过 驗證通過 passed success',
    'tool_error':'工具错误 工具錯誤 tool error',
    'sandbox_unavailable':'受阻 blocked',
    'unknown':'结果未知 結果未知 unknown'}
ACTIONS={'test':'验证 驗證 check test','edit':'编辑 編輯 edit','subagent':'启动 啟動 start',
         'delegation-pending':'启动 啟動 start','prompt':'任务开始 任務開始 request start',
         'shell':'命令 shell','change':'源码变化 原始碼變更 change'}

def revision(home):
    """Fixed-cost foreground refresh hint, including changes without new commits."""
    digest=hashlib.sha256()
    for name in MARKERS:
        try:st=(home/name).lstat()
        except OSError:continue
        digest.update(f'{name}/{st.st_ino}/{st.st_mtime_ns};'.encode())
    return digest.hexdigest()[:24]

def pending(r):
    """Read only the bounded, project-local dispatch index, never any transcript."""
    try:
        path=r.HOME/'calls.json'
        info=r.host.regular_file(path)
        if info.st_size>1024*1024:return {}
        with r.host.open_source(path,expected=info) as f:
            data=json.loads(f.read(1024*1024+1))
        if not isinstance(data,dict) or len(data)>1024:return {}
        calls=r.extension('calls')
        return {cid:row for cid,row in calls.recent(r,data).items()
                if calls.pending_spawn(cid,row) or
                (row.get('attempt') is True and not row.get('blocked') and re.fullmatch('[0-9a-f]{64}',cid)
                 and isinstance(row.get('parent'),str) and re.fullmatch('[0-9a-f]{10}',row['parent']))}
    except (OSError,ValueError,RecursionError,OverflowError):return {}

def layout(rows):
    """Preorder, stable sibling order, independent roots newest activity first."""
    children=collections.defaultdict(list)
    for row in rows:
        children[row['parent']].append(row)
    def end(row):
        return max([row['steps'][-1]['n'] if row['steps'] else 0]+[end(s) for s in children[row['id']]])
    ordered=[]
    def visit(node,depth,open_lanes):
        if ordered and depth:
            ordered[-1]['lines']=[[d,d,d] for d in open_lanes]+[[depth-1,depth,depth]]
        node.update(lane=depth,lines=[])
        ordered.append(node)
        siblings=children[node['id']]
        for i,sub in enumerate(siblings):
            visit(sub,depth+1,open_lanes+([depth] if i+1<len(siblings) else []))
    for row in sorted(children[None],key=end,reverse=True):visit(row,0,[])
    return ordered

def relationship(nodes,key):
    """A retained parent path must terminate and stay within the lineage limit."""
    seen=set()
    for _ in range(65):
        if key in seen or key not in nodes:return False
        seen.add(key)
        key=nodes[key]['parent']
        if key is None:return True
    return False

def missing_parents(r,nodes,events,links,receipts):
    # A skipped prompt must stay skipped. A validated local dispatch or direct
    # link can still name a parent with zero retained steps. Look up only those
    # fixed keys, never enumerate the links directory or synthesize a prompt.
    parents={key:events[node['steps'][0]-1] for key,node in nodes.items()}
    todo=[v['parent'] for v in receipts.values()]
    todo.extend(e['parent_round'] for e in parents.values() if e.get('parent_round'))
    added=set()
    visited=set()
    while todo:
        key=todo.pop()
        if key in visited or key in parents:continue
        visited.add(key)
        link=r.relationship(key,cache=links)
        source=link.get('agent')
        if (source not in r.extension('adapters').CLIENTS or not link.get('session') or link.get('retrospective')
                or link.get('mode') in ('side','rewind') or type(link.get('time'))!=int
                or not 0<link['time']<32503680000):continue
        parents[key]=dict(link,source=source)
        nodes[key]=dict(round=key,source=source,parent=None,edge='unknown',steps=[],observed=link['time'])
        added.add(key)
        if link.get('parent_round'):todo.append(link['parent_round'])
    if not added:return
    for key,e in parents.items():
        if key in added or e.get('parent_round') in added:
            edge,parent=r.extension('versions').relationship(e,parents)
            nodes[key].update(edge=edge,parent=parent)

def turns(r,view,events,analysis,links,receipts):
    nodes=r.extension('participants').projection(analysis,events,r.extension('lineage').role)
    for node in nodes.values():
        first=events[node['steps'][0]-1]
        if first.get('mode')=='subagent' and not first.get('edge'):
            node.update(edge='legacy',parent=None)
    missing_parents(r,nodes,events,links,receipts)
    invalid=[node for key,node in nodes.items() if node['parent'] and not relationship(nodes,key)]
    for node in invalid:node.update(edge='unresolved',parent=None)
    # A patch/path match belongs to a separate, uncounted evidence group. It
    # does not join a dispatch, even if the client, model and times all agree.
    last,previous=0,None
    for n,e in enumerate(events,1):
        if e['round']!='local' or e.get('candidate_conflict') or e.get('unconfirmed'):continue
        hints=view.candidate_list(e)
        if not hints or None in e.get('candidate_files',{}).values():continue
        if len({(h['client'],h['session'],h.get('role'),h.get('model')) for h in hints})!=1:continue
        hint=hints[0]
        # Keep disjoint bursts separate: no artificial parentage across gaps,
        # no single giant node for an entire project-wide linked session.
        identity=(hint['client'],hint['session'],hint.get('role'),hint.get('model'))
        if identity!=previous or n!=last+1:
            key='evidence-'+e['commit'][:20]
            nodes[key]=dict(round=key,source=hint['client'],edge='related',parent=None,steps=[],hint=hint)
        node=nodes[key]
        last,previous=n,identity
        node['steps'].append(n)
    return nodes

def step_rows(view,t,events,layout,groups,names,notes,prompts,roles):
    """Use the archive's exact version and check result. No paths or test command."""
    by_step={}
    for link,version,_ in layout:
        i=link['number']
        if not i:continue
        state=link['state']
        checks={check['step']:check for check in version['tests']}
        for n in range(version['first'],version['last']+1):
            e=events[n-1]
            sha=e['commit']
            group=groups.get(n,'')
            step=view.step(n,e,checks,group,t,names,notes.get(sha),prompts.get(sha),in_tree=True,turn_role=roles.get(e['round']))
            if e['action'] in ('subagent','delegation-pending') and 'child_exit' not in e:
                # The historical action label also described tentative links.
                # Never use its role noun as evidence of a child.
                step['action']=t('启动','Start','啟動')
            test=checks.get(n)
            tags=[group,ACTIONS.get(e['action'],''),state,*view.STATES[state]]
            if (note:=step.get('model_note')) and not note.get('manual') and not note['reported']:
                if 'unknown' in (note['value'],note.get('inherited')):tags.append('型号未知 型號未知 model-unknown')
                elif note.get('inherited'):
                    prefix='本会话沿用 本對話沿用 session-label ' if note.get('scope')=='session' else '本轮沿用 本輪沿用 turn-label '
                    tags.append(prefix+note['inherited'])
                else:tags.append('本机补填 本機補填 local-label '+note['value'] if note['value'] else '缺型号 缺型號 missing-model')
            if e.get('step_model'):tags.append(view.model_label(e['step_model'],t))
            if 'child_exit' in e:
                tags.append(VERDICT['failed' if e['child_exit'] else 'passed'])
            else:step['result']=''
            if test:
                result=test['result']
                tags.append(VERDICT[result])
                code=test['exit_code']
                step['result']='exit='+('?' if code is None else str(code))
                if result in ('tool_error','sandbox_unavailable','unknown'):
                    step['result']+=' · '+t('结果未确认','Result unverified','結果未確認')
            if e['files']:tags.append('文件变更 檔案變更 changed files')
            if sha in prompts:tags.append('提示词 提示詞 prompt')
            if sha in notes:tags.append('说明 說明 note')
            hints=view.candidate_list(e)
            if hints:
                patches=sum(h['evidence']=='patch' for h in hints)
                if patches:tags.append('补丁 补丁匹配 補丁相符 patch')
                if patches and patches<len(e['files']):tags.extend(STATUS['partial'])
                if patches<len(hints):tags.append('路径 路徑 path')
            step.update(version=view.version(i),version_state=state,version_text=t(*view.STATES[state]),time=view.stamp(e['timestamp']),tags=' '.join(dict.fromkeys(tags)))
            by_step[n]=step
    return by_step

def model_relation(model,parent):
    if any(not v or v in ('multiple','filtered','partial') for v in (model,parent)):return 'unknown'
    return 'same' if model==parent else 'different'

def counts_text(counts,t):
    n,a,b,c,p=(counts[k] for k in ('children','recent','ended','unknown','pending'))
    return t(f'{n} 个子代理 · 近期 {a} · 已结束 {b} · 缺结束回执 {c} · 待回报 {p}',
             f'{n} subagents · {a} recent · {b} ended · {c} without end event · {p} pending',
             f'{n} 個子代理 · 近期 {a} · 已結束 {b} · 缺結束回條 {c} · 待回報 {p}')

def build(r,t,*,key=None,latest=False,query=None):
    view=r.extension('version_view')
    people=r.extension('participants')
    mark=revision(r.HOME)
    links={}
    baseline,events,names,prompts,notes,error,analysis,tasks=view.evidence(r,t,links)
    groups=view.task_labels(tasks)
    now=time.time()
    receipts=pending(r)
    nodes=turns(r,view,events,analysis,links,receipts)
    roles={key:node.get('role') for key,node in nodes.items()}
    by_step=step_rows(view,t,events,view.archive_layout(r,baseline,analysis),groups,names,notes,prompts,roles)
    for cid,info in receipts.items():
        if not cid.startswith('spawn:'):continue
        parent=nodes.get(info['parent'])
        if not parent or parent['source']!='codex' or parent['edge']=='related':continue
        oid='dispatch-'+hashlib.sha256(cid.encode()).hexdigest()[:16]
        nodes[oid]=dict(round=oid,source='codex',parent=info['parent'],edge='spawned',steps=[],sent=info['time'])
    # Keep A numbers the same in archive, full tree and filtered views.
    # Evidence and dispatch rows are not additional confirmed agents.
    counts=collections.Counter()
    for node in nodes.values():
        if 'label' in node:continue
        prefix={'spawned':'P','related':'E'}.get(node['edge'],'R')
        counts[prefix]+=1
        node['label']=f'{prefix}{counts[prefix]:02}'
    invocations=r.extension('invocations')
    attempts=invocations.project(nodes,links)
    if latest and not key:
        key=next((e['round'] for e in reversed(events) if e.get('trace') and e['round'] in nodes),None)
        if not key:key=next((k for k in nodes if k in links),None)
    if key or latest:
        trace=links.get(key,{}).get('trace',key)
        nodes={k:v for k,v in nodes.items() if (links.get(v['parent'] if 'sent' in v else k,{}).get('trace') or k)==trace}
    rows=[]
    active={}
    expiries=[]
    models={k:events[v['steps'][0]-1].get('reported_model') for k,v in nodes.items() if v['steps']}
    for k,node in nodes.items():
        if 'observed' in node:
            models[k]=r.extension('adapters').turn_model(links[k])
    for k,node in nodes.items():
        nums=node['steps']
        edge=node['edge']
        # An independent trace without a parent can still be an unknown role.
        # Use the same evidence as the version card before naming it "main".
        display='independent' if edge=='root' and node.get('role')=='unknown' else edge
        first=events[nums[0]-1] if nums else links.get(k,{})
        link=links.get(k,{})
        source=node['source']
        if link.get('agent')!=source:link={}
        parent=node['parent'] if node['parent'] in nodes else None
        model=models.get(k)
        relation=model_relation(model,models.get(parent)) if edge in ('native','call') else 'unknown'
        child=first.get('mode') in ('subagent','terminal-child') or edge in ('native','call')
        last=events[nums[-1]-1]['timestamp'] if nums else node.get('observed') or node['sent']
        if edge=='related':
            # A related node represents file changes, not the lifetime of a turn.
            total=sum(len(events[n-1]['files']) for n in nums)
            patches=sum(h['evidence']=='patch' for n in nums for h in view.candidate_list(events[n-1]))
            status=people.coverage(patches,total)
        elif edge=='spawned':
            status='dispatched'
            expiries.append(last+86400)
        elif link.get('closed') is True:status='ended'
        elif link and 0<=now-last<RECENT and source not in ('kimi','zcode','external'):
            status='recent'
            expiries.append(last+RECENT)
        else:status='unknown'
        if child and edge!='related' and link.get('session'):
            identity=source,link['session']
            # A late close belongs only to that turn. A newer turn supersedes
            # the older status, while both remain searchable in history.
            order=(not link.get('end_only'),nums[0] if nums else 0)
            if identity not in active or order>active[identity][0]:active[identity]=order,status
        role=t('子代理','Subagent','子代理') if child else ''
        if edge=='related':
            title=view.candidate_label(node['hint'],t,names)
        else:
            title=names.get(source,source)
            if edge!='spawned' and source in names:
                mode=first.get('client_mode') or first.get('mode')
                title=view.client(source,mode if mode not in ('subagent','terminal-child','declared-child') else None,
                                  first.get('local_launcher') or link.get('local_launcher'),t,names)
            if edge!='spawned':title+=' · '+view.model_label(model,t)
        label=t(*EDGES[display])
        if child and edge not in ('native',):label=role+' · '+label
        status_text=t(*STATUS[status])
        if edge=='related' and patches:status_text+=f' {patches}/{total}'
        if link.get('interrupted') is True:status_text=t('已中断','Interrupted','已中斷')
        steps=[by_step[n] for n in nums]
        spans=people.spans(nums)
        groups_here=list(dict.fromkeys(groups[n] for n in nums if n in groups))
        changed=sum(bool(events[n-1]['files']) for n in nums)
        results=collections.Counter(step['tone'] for step in steps if step['tone'])
        summary=[people.intervals(spans[:3])+(' …' if len(spans)>3 else '')] if nums else []
        if nums:
            for tone,action in (('bad','failed'),('ok','passed'),('warn','test')):
                if results[tone]:
                    summary.append(t(*people.WORK[action])+(' ×'+str(results[tone]) if results[tone]>1 else ''))
            if changed:summary.append(t(f'{changed} 步有变更',f'Changes in {changed} step'+('s' if changed!=1 else ''),f'{changed} 步有變更'))
            else:summary.append(t('未见文件变更','No file changes observed','未見檔案變更'))
        elif edge!='spawned':summary.append(t('仅有调用记录','Call evidence only','僅有呼叫紀錄'))
        else:summary.append(t('等待子代理首次上报','Awaiting first child event','等待子代理首次回報'))
        detail=[]
        if edge=='spawned':
            detail.append(t('仅收到派发回执，未计入子代理数。','Receipt only. Excluded from subagent count.','僅收到派發回條，未計入子代理數。'))
        elif edge=='related':
            detail.append(t('按每一步的文件变更计数。关联到会话不代表该会话独自完成了全部改动。',
                            'Counts file changes per step. A session match does not imply sole authorship.',
                            '按每一步的檔案變更計數。關聯到對話不代表該對話獨自完成了全部修改。'))
            if node['hint'].get('bound') and not node['hint'].get('model'):
                detail.append(t('跨目录关联只核对工具调用和改动，没有这轮的型号记录。',
                                'Cross-folder matching checks tool calls and edits. No model is recorded for this turn.',
                                '跨目錄關聯只核對工具呼叫和修改，沒有這輪的型號紀錄。'))
        elif status=='recent':
            detail.append(t('近 2 分钟见到留档事件，运行状态未核实。','Recorded in the last 2 minutes. Live status unverified.','近 2 分鐘內有留檔事件，執行狀態未核實。'))
        elif status=='unknown':
            detail.append(t('未见本轮结束回执。','No end event for this turn.','未見本輪結束回條。'))
        if link.get('reply_observed') is True:
            detail.append(t('已观察到回复。','Reply observed.','已觀察到回覆。'))
        if link.get('end_only'):detail.append(t('只收到本轮的结束事件。','End event only.','僅收到本輪結束事件。'))
        if model in ('filtered','partial'):
            detail.append(t('未识别的型号或部署别名已丢弃。','Unrecognized model IDs or aliases discarded.','未識別的型號或部署別名已捨棄。'))
        elif model:detail.append(t('型号由客户端报告。','Client-reported model.','型號由用戶端回報。'))
        if model in ('multiple','partial'):
            detail.append(t('请按步骤查看型号，未上报的步骤不推断。','See model IDs by step. Missing reports stay unassigned.','請按步驟查看型號，未回報的步驟不推斷。'))
        if changed and edge!='related':detail.append(t('变更可能含并发写入。','Concurrent edits possible.','變更可能含並行寫入。'))
        # File coverage belongs to each step. The aggregate badge must not
        # make a path-only step match a combined query such as "#12 patch".
        tags=[source,edge,*EDGES[display]]
        if edge!='related':tags.extend([status,*STATUS[status]])
        if child:tags+=['子代理 subagent child']
        if display=='root':tags.append('主会话 主模型 主代理 main')
        if link.get('reply_observed') is True:tags.append('回复 回覆 reply')
        if relation=='different':tags.append('跨模型 不同模型 cross-model')
        if relation=='same':tags.append('同模型 same-model')
        if link.get('interrupted') is True:tags.append('中断 中斷 interrupted')
        if source=='deepseek' and link.get('bridge_gap') is True:
            summary.insert(0,t('桥接可能有缺口','Possible bridge gap','橋接可能有缺口'))
            detail.append(t('本轮中途桥接停止或重载，可能缺少工具结果。已收到的记录仍保留。',
                            'Bridge stopped or reloaded during this turn. Some results may be missing. Recorded steps are retained.',
                            '本輪中途橋接停止或重載，可能缺少工具結果。已收到的記錄仍保留。'))
            tags.append('桥接 缺口 重载 橋接 重載 bridge-gap reload')
        entries=attempts.get(k,[])
        if entries:
            dispatch=invocations.describe(entries,t,view.stamp)
            summary.insert(0,dispatch['summary'])
            detail.insert(0,dispatch['detail']+'\n')
            tags.append(dispatch['tags'])
            results[dispatch['tone']]+=1
            if link.get('attempts_truncated'):
                detail.append(t('仅显示前 128 次调用。','Only the first 128 attempts are shown.','僅顯示前 128 次呼叫。'))
        group=groups_here[0] if len(groups_here)==1 else ''
        rows.append(dict(id=k,short=k[-10:],parent=parent,title=title,group=group,state=edge,status=status,
            attempts=entries,check_tone=next((s for s in ('bad','warn','ok') if results[s]),''),
            role_text=label,status_text=status_text,state_text=label+' · '+status_text,reply=link.get('reply_observed') is True,model_relation=relation,
            tags=' '.join(tags),intervals=spans,steps=steps,summary=' · '.join(summary),detail=' '.join(detail),
            time=view.stamp(last),refs=[],parents=[],files=[],files_truncated=False,hints={},boundary=False))
    rows=layout(rows)
    labels={k:node['label'] for k,node in nodes.items()}
    for row in rows:
        row['label']=labels[row['id']]
        if row['parent']:
            parent=t('上级 ','Parent ','上層 ')+labels[row['parent']]
            if row['state'] in ('native','call'):
                rel=row['model_relation']
                if rel=='different':parent+=t(' · 报告型号不同',' · Different reported models',' · 回報型號不同')
                elif rel=='same':parent+=t(' · 报告型号相同',' · Same reported model',' · 回報型號相同')
                else:parent+=t(' · 型号关系未知',' · Model relation unknown',' · 型號關係未知')
            row['detail']=parent+'\n'+row['detail']
    counts=collections.Counter(s for _,s in active.values())
    counts=dict(children=len(active),recent=counts['recent'],ended=counts['ended'],unknown=counts['unknown'],
                pending=sum(row['status']=='dispatched' for row in rows))
    if error and rows:rows[0]['detail']+='\n'+view.note_warning(t)
    if query is not None:rows=select(rows,query)
    return dict(format='trailhistory.agents/1',rows=rows,current=counts_text(counts,t),counts=counts,
                refs=[],available=True,truncated=not baseline,revision=mark,expires=min(expiries,default=0))

def agent_index(row):
    state='role_text' if row.get('state')=='related' else 'state_text'
    node='\n'.join(row.get(k,'') for k in ('label','short','title','group',state,'tags'))
    steps=[(s['n'],s['id'],s.get('time',''),'\n'.join(s.get(k,'') for k in ('version','action','tags','time')).casefold()) for s in row['steps']]
    return node.casefold(),steps,row.get('time','')

def minute(value):
    if m:=re.fullmatch(r'([01]?[0-9]|2[0-3]):([0-5][0-9])',value):return int(m[1])*60+int(m[2])

def within(times,stamp):
    if not times:return True
    value=minute(stamp[-5:])
    return value is not None and all(lo<=value<=hi if lo<=hi else lo<=value or value<=hi for lo,hi in times)


def agent_matches(index,query):
    """Match all step-specific terms on one real step, even in a turn with gaps."""
    words=[]
    spans=[]
    times=[]
    for word in query.casefold().split():
        match=re.fullmatch(r'#([0-9]{1,19})(?:[-–]#?([0-9]{1,19}))?',word)
        if match:spans.append((int(match[1]),int(match[2] or match[1])))
        elif (clock:=re.fullmatch(r'([0-9]{1,2}:[0-9]{2})[-–]([0-9]{1,2}:[0-9]{2})',word)) and None not in (pair:=(minute(clock[1]),minute(clock[2]))):
            times.append(pair)
        else:words.append(word)
    found={}
    for i,(node,steps,stamp) in enumerate(index):
        if any(word in ('同模型','不同模型','跨模型','same-model','cross-model') and word not in node.split() for word in words):continue
        needed=[word for word in words if word not in node]
        if not spans and ((not needed and not times) or (not steps and within(times,stamp) and all(w in stamp for w in needed))):
            found[i]=None
            continue
        for n,sha,recorded,text in steps:
            if all(lo<=n<=hi for lo,hi in spans) and within(times,recorded) and all(word in text for word in needed):
                found[i]=sha
                break
    return found

def select(rows,query):
    matches=agent_matches([agent_index(row) for row in rows],query)
    parents={row['id']:row['parent'] for row in rows}
    keep=set()
    for i in matches:
        key=rows[i]['id']
        while key and key not in keep:
            keep.add(key)
            key=parents[key]
    return layout([dict(row,matched=i in matches,match_step=matches.get(i)) for i,row in enumerate(rows) if row['id'] in keep])

def render(data):
    if not data['rows']:return '本地近期历史中未找到协作链'
    lines=[data['current']]
    for row in data['rows']:
        prefix='  '*row['lane']+('└ ' if row['lane'] else '')
        if row.get('matched'):
            prefix+='● '
            match=next((s for s in row['steps'] if s['id']==row.get('match_step')),None)
            if match:prefix+=f"#{match['n']} {match['action']} {match['result']}  "
        lines.append(prefix+'  '.join([row['label'],row['title'],row['state_text'],row['summary'],row['short']]))
    return '\n'.join(lines)

def text(r,key=None):
    return render(build(r,r.extension('version_view').tr('zh'),key=key,latest=True))

def main(r,argv):
    parser=argparse.ArgumentParser(prog='tree',allow_abbrev=False,description='按调用关系查看留档。未指定筛选时显示最近一条协作链。')
    parser.add_argument('key',nargs='?',help='协作链或轮次编号')
    parser.add_argument('--find',help='按实际步骤检索，保留上级。例 "#20–26 子代理 验证"')
    parser.add_argument('--json',action='store_true',help='输出本地检索索引。未指定编号时涵盖所有轮次。')
    args=parser.parse_args(argv)
    if args.key and not re.fullmatch('[0-9a-f]{10}',args.key):parser.error('无效的协作链编号')
    data=build(r,r.extension('version_view').tr('zh'),key=args.key,latest=not args.json and args.find is None,query=args.find)
    print(json.dumps(data,ensure_ascii=False) if args.json else render(data))
