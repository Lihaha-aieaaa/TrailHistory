"""Turn-local CLI attempts. Only a separately confirmed call edge proves a child.

The bridge owns command recognition. The recorder owns scoped, locked writes.
This module never reads a command, an output stream or a client session.
"""
import re,time

LIMIT=128
FAILURES={'denied','error','timeout','interrupted','failed'}
STATES={'pending','ok','unknown'}|FAILURES
ID=re.compile('[a-f0-9]{16}')

def receipt(adapter,kind,data,sid,identifier):
    """Accept only the adapter's structured, foreground launch envelope."""
    info=data.get('invocation')
    if (not adapter.CLIENTS[kind].bridge or not isinstance(info,dict) or info.get('target')!='codex'
            or str(data.get('tool_name','')).lower() not in ('bash','pwsh','shell','terminal','exec','exec_command')):
        return
    now=int(time.time())
    item=dict(target='codex',started=now,state='pending',exit_code=None)
    previous=identifier(kind,sid,info.get('retry_of'))
    if previous:item['retry']=previous[:16]
    if data.get('hook_event_name')=='PostToolUse':
        value=data.get('tool_response')
        if not isinstance(value,dict):value={}
        code=adapter.exit_value(value)
        if code is not None and abs(code)>9999:code=None
        state='unknown' if code is None else 'failed' if code else 'ok'
        for flag,outcome in (('runner_failed','error'),('denied','denied'),('timed_out','timeout'),
                             ('aborted','interrupted'),('tool_error','error')):
            if value.get(flag) is True:
                state=outcome
                break
        else:
            if adapter.shell_error(data,code):state='error'
        item.update(finished=now,state=state,exit_code=code)
    return item

def observe(r,owner,cid,item):
    """Merge pre/post idempotently. Atomic replacement refreshes the links marker."""
    # relationship() resolves parent links for display. Persist only the raw
    # record so a delayed parent can still be linked after the receipt.
    if not re.fullmatch('[0-9a-f]{10}',owner):return
    path=r.HOME/'links'/(owner+'.json')
    if path.is_symlink() or path.resolve()!=path:return
    link=r.read(path,{})
    if not isinstance(link,dict) or link.get('round')!=owner:return
    rows=link.setdefault('attempts',[])
    if not isinstance(rows,list):return
    key=cid[:16]
    old=next((v for v in rows if isinstance(v,dict) and v.get('key')==key),None)
    if old is None:
        if len(rows)>=LIMIT:
            if link.get('attempts_truncated'):return
            link['attempts_truncated']=True
        else:rows.append(dict(item,key=key))
    elif item['state']=='pending':return
    elif old.get('state')=='pending':
        old.update(state=item['state'],exit_code=item['exit_code'],finished=item['finished'])
    elif (old.get('state'),old.get('exit_code'))!=(item['state'],item['exit_code']):
        if old.get('conflict'):return
        old.update(state='unknown',exit_code=None,conflict=True)
    else:return
    r.write(path,link)
    # Only a first, non-conflicting terminal receipt may trigger reconciliation.
    return (item['state'] in ('ok','failed') and not link.get('attempts_truncated')
            and not (old and old.get('conflict')))

def valid(row):
    if not isinstance(row,dict) or row.get('target')!='codex':return False
    code=row.get('exit_code')
    return (isinstance(row.get('state'),str) and row['state'] in STATES and
            isinstance(row.get('key'),str) and ID.fullmatch(row['key']) and
            type(row.get('started')) is int and 0<row['started']<32503680000 and
            (code is None or type(code) is int and abs(code)<=9999))

def project(nodes,links):
    """Pure projection. Never expose receipt digests, raw labels or session IDs."""
    children={}
    prior={}
    entries={}
    for key,node in nodes.items():
        link=links.get(key,{})
        if node['source']!=link.get('agent'):continue
        if (node['edge']=='call' and node['parent'] in nodes and link.get('confidence')=='confirmed'
                and link.get('parent_round')==node['parent'] and isinstance(link.get('call_id'),str)
                and ID.fullmatch(link['call_id'])):
            token=(node['parent'],link['call_id'],node['source'])
            children[token]='' if token in children else node['label']
        items=link.get('attempts')
        if not isinstance(items,list) or not items:continue
        entries[key]=[v for v in items[:LIMIT] if valid(v)]
        for i,item in enumerate(entries[key],1):
            if item['state'] in FAILURES:
                prior[item['key']]=(key,i,item)
    groups={}
    for key,items in entries.items():
        link=links[key]
        attempts=[]
        for i,item in enumerate(items,1):
            state=item['state']
            child=children.get((key,item['key'],item['target']),'')
            retry=''
            previous=item.get('retry')
            if isinstance(previous,str) and previous in prior:
                parent,n,prev=prior[previous]
                before=links[parent]
                if (prev['target']==item['target'] and (parent!=key or n<i)
                        and link.get('agent')==before.get('agent') and link.get('session')==before.get('session')
                        and link.get('session') and type(prev.get('finished')) is int
                        and 0<=item['started']-prev['finished']<=600):
                    retry=nodes[parent]['label']+' · '+str(n)
            if state=='pending' and (link.get('closed') or link.get('bridge_gap')):state='unknown'
            attempts.append(dict(number=i,target=item['target'],started=item['started'],state=state,
                                 exit_code=item['exit_code'],child=child,retry_of=retry))
        if attempts:groups[key]=attempts
    return groups

REASONS={
    'denied':('权限受限','Access denied','權限受限'),
    'error':('工具错误','Tool error','工具錯誤'),
    'timeout':('超时','Timeout','逾時'),
    'interrupted':('已中断','Interrupted','已中斷')}

def describe(items,t,stamp):
    """Translate once for the agent tree and the version inspector."""
    headlines=[]
    lines=[]
    tags=set()
    tones=set()
    for item in items:
        code,state,child,retry=(item[k] for k in ('exit_code','state','child','retry_of'))
        bad=state in FAILURES
        ok=state=='ok' and bool(child) and code==0
        if retry:tags.update(('重试','重試','retry'))
        if bad:
            title=t('调用失败','Call failed','呼叫失敗')
            if state in REASONS:title+=' · '+t(*REASONS[state])
            tags.update(('调用失败','呼叫失敗','call-failed'))
        elif ok:
            title=t('重试成功','Retry succeeded','重試成功') if retry else t('调用成功','Call succeeded','呼叫成功')
        elif state=='pending':
            title=t('等待命令返回','Waiting for exit','等待指令回傳') if child else t('等待子代理','Waiting for child','等待子代理')
        elif state=='ok':
            title=t('命令退出 0','Command exited 0','指令結束 0')
        else:title=t('结果未确认','Result unverified','結果未確認')
        if retry and not ok:title=t('重试','Retry','重試')+' · '+title
        tones.add('bad' if bad else 'ok' if ok else 'warn')
        if title not in headlines:headlines.append(title)
        parts=[stamp(item['started'])[-5:],str(item['number'])+'. Codex CLI']
        if retry:parts.append(t('重试自 ','Retry of ','重試自 ')+retry)
        parts.append(title)
        if code is not None:parts.append('exit='+str(code))
        if child:parts.append(t('子代理已关联','Child linked','子代理已關聯')+' '+child)
        elif state!='pending':parts.append(t('子会话未确认','Child unconfirmed','子對話未確認'))
        lines.append(' · '.join(parts))
        tags.update(parts[2:])
        tags.update(('codex','cli',state))
        if state in REASONS:tags.update(REASONS[state])
    if any(v['state']=='denied' for v in items):
        lines.append(t('如需再试，请在 Harness 中核对命令，仅授权本次启动。','To retry, review the command in Harness and approve only this launch.',
                       '如需重試，請在 Harness 核對指令，僅授權本次啟動。'))
    return dict(summary=' → '.join(headlines),detail='\n'.join(lines),tags=' '.join(sorted(tags)),
                tone=next(tone for tone in ('bad','warn','ok') if tone in tones))
