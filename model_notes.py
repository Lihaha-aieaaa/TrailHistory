"""Project-local optional labels, separate from client receipts and attribution."""
import json,re,time

FILE='model-notes.json'
REMINDERS='model-reminders.json'
SHA=re.compile('[0-9a-f]{40}')
LIMIT=10000

# This small free-entry alphabet is only for an explicitly saved local label.
# Hooks, suggestions and public evidence keep using the client allowlist.
CUSTOM=re.compile(r'[A-Za-z0-9\u3400-\u9fff][A-Za-z0-9\u3400-\u9fff ._+-]{1,47}')
PRIVATE=re.compile(r'(?i)(?:\d{11}|[a-z0-9]{22}|\b(?:sk-|gh[pousr]_|github_pat_|bearer|password|secret|token|api[ _-]?key)|密钥|密码|令牌)')
RESERVED={'auto','default','unknown','multiple','partial','filtered','none','null','unset','unknown model','未报告型号','未知','未知型号','默认','自动'}
def custom_label(r,v):
    return (isinstance(v,str) and CUSTOM.fullmatch(v) and v==v.strip() and len(v.encode())<=64
            and any(c.isalpha() for c in v) and v.casefold() not in RESERVED and not PRIVATE.search(v) and not r.BLOCK.search(v))

def read(r):
    path=r.HOME/FILE
    if r.host.linked(path):raise ValueError('Unsafe label file')
    if not path.exists():return {}
    data=r.host.read_stable(path,r.host.regular_file(path),2*1024*1024)
    labels=json.loads(data.decode('utf-8'),object_pairs_hook=r.extension('events').unique_fields)
    model=r.extension('adapters').model
    if not isinstance(labels,dict) or len(labels)>LIMIT:raise ValueError('Invalid local labels')
    for k,v in labels.items():
        if isinstance(v,dict):
            if set(v) not in ({'turn'},{'session'}) or v.get('session')=='unknown':raise ValueError('Invalid label scope')
            v=anchor(v)
        if not SHA.fullmatch(k) or not (model(v) or v=='unknown' or custom_label(r,v)):raise ValueError('Invalid local label')
    return labels

def anchor(value):
    return next(iter(value.values())) if isinstance(value,dict) else value

def scope(value):
    return next(iter(value)) if isinstance(value,dict) else 'step'

def eligible(link,client,action):
    if not link.get('session') or link.get('agent')!=client or link.get('retrospective'):return False
    if action in ('subagent','delegation-pending'):
        return link.get('edge') in ('native','call') and link.get('confidence')=='confirmed'
    return True

def reusable(link,catalog,expected=None):
    # Legacy and generated turn IDs cannot establish the scope of a user's choice.
    if (link.get('explicit_turn') is not True or link.get('edge') not in ('root','native','call')
        or link.get('confidence') not in ('independent','confirmed') or link.get('bridge_gap')
        or link.get('pending_call') or link.get('model_filtered')):return False
    if not link.get('reported_model') and not link.get('model_steps'):return True
    # An independent matching receipt wins for this turn without cancelling the
    # preference. Never carry it through partial, unrecognised or mixed signals.
    steps=link.get('model_steps',{})
    return bool(expected and catalog.model(expected) and link.get('reported_model')==expected
                and isinstance(steps,dict) and all(v==expected for v in steps.values()))

def consistent(values):
    return sum(isinstance(v,dict) for v in values)<=1 and len({anchor(v) for v in values if v})<=1

def session_key(link,catalog,expected=None):
    if (link.get('edge')!='root' or link.get('confidence')!='independent' or not link.get('trace')
        or not link.get('session') or not reusable(link,catalog,expected)
        or any(link.get(k) for k in ('parent','parent_round','candidate_parent_session','candidate_parent_round',
                                     'end_only','retrospective','share_blocked','call_id','depth'))):return
    if surface:=catalog.preference_surface(link):return surface,link['trace']

def forward(events,links,labels,catalog):
    """Project in first-seen turn order. A late step in an old turn never restarts a rule."""
    if not links or not any(scope(v)=='session' for v in labels.values()):return {}
    turns={}
    for n,e in enumerate(events,1):
        group=turns.setdefault((e['source'],e['round']),{})
        if e['commit'] in labels:group[e['commit']]=(labels[e['commit']],n)
    active={}
    inherited={}
    for (client,key),entries in turns.items():
        link=links.get(key,{})
        if not link or link.get('agent')!=client:
            # A gap in the same client's history cannot prove continuity.
            active.pop(client,None)
            continue
        streams=active.setdefault(client,{})
        session=link.get('session')
        if entries:
            streams.pop(session,None)
            signature=session_key(link,catalog)
            if signature and consistent([value for value,_ in entries.values()]):
                for sha,(value,n) in entries.items():
                    if scope(value)=='session':streams[session]=(signature,anchor(value),sha,n)
        elif session in streams:
            expected,value,sha,n=streams[session]
            if expected!=session_key(link,catalog,value):del streams[session]
            elif not link.get('reported_model'):inherited[key]=(value,sha,n)
    return inherited

def decorate(r,events,links=None):
    """Project-local suggestions from the current projection, never from original logs."""
    catalog=r.extension('adapters')
    role=r.extension('lineage').role
    names=catalog.names()
    try:labels=read(r)
    except (OSError,ValueError,RecursionError):return False
    continued=forward(events,links,labels,catalog)
    recent={}
    pending=[]
    turns={}
    for e in reversed(events):
        client=e['source']
        if e.get('retrospective') or e.get('unconfirmed'):continue
        sha=e['commit']
        saved=labels.get(sha,'')
        value=anchor(saved)
        custom=bool(value and value!='unknown' and not catalog.model(value))
        if client in ('filesystem','external') and e.get('files') and links is not None:
            # No evidence of who wrote the files. Allow a voluntary note only.
            e['model_note']=dict(value=value,custom=custom,reported=False,choices=[],manual=True)
            continue
        if client not in names or not e.get('session') or e['round']=='local':continue
        link=links.get(e['round'],{}) if links is not None else dict(e,agent=client)
        if not eligible(link,client,e['action']) and not saved:continue
        exact=e.get('step_model') or e.get('reported_model')
        reported=catalog.model(exact)
        mode=role(e)
        group=(client,e.get('client_mode') or e.get('mode'),e.get('local_launcher'),e.get('parent_agent'),mode,link.get('session') or e['session'])
        if saved or not reported:
            note=e['model_note']=dict(value=value,custom=custom,reported=bool(reported),turn=scope(saved)=='turn')
            if scope(saved)=='session':note['session']=True
            pending.append((note,group))
            if reusable(link,catalog) and not exact:
                if session_key(link,catalog):note['can_session']=True
                if not saved and e['round'] in continued:
                    note['inherited'],note['anchor'],note['anchor_step']=continued[e['round']]
                    note['scope']='session'
                turns.setdefault((client,e['session'],e['round']),[]).append((note,sha))
        choice=reported or catalog.model(value)
        if choice:
            values=recent.setdefault(group,[])
            if choice not in values and len(values)<5:values.append(choice)
    for note,key in pending:note['choices']=recent.get(key,[])
    for items in turns.values():
        anchors=[(note['value'],sha) for note,sha in items if note['turn'] or note.get('session')]
        if not consistent([labels.get(sha,'') for _,sha in items]):
            for note,_ in items:note.pop('can_session',None)
            continue
        for note,sha in items:
            if not anchors or note['turn'] or note.get('session'):
                note['can_turn']=True
                note['count']=len(items)
            else:
                note.pop('can_session',None)
                if not note['value']:note['inherited'],note['anchor']=anchors[0]
    return True

def describe(e,note,t,role,client,stamp,environment):
    """Only fixed guidance and a non-sensitive local reference reach the form."""
    if note.get('manual'):
        return t('只看到文件变化。可自愿注明你已确认的型号，无法由速度推断作者。','File change only. Optionally note a known model. Speed cannot identify the author.','只看到檔案變化。可自願註明已確認的型號，無法由速度推斷作者。')
    hints={
        'codex':('查看 Codex 这次任务的模型记录。','Check the model in this Codex task.','查看 Codex 這次任務的型號紀錄。'),
        'claude':('查看 Claude Code 这次调用的模型记录。','Check this invocation in Claude Code.','查看 Claude Code 這次呼叫的型號紀錄。'),
        'deepseek':('查看 DeepSeek Harness 本次调用的模型选择。','Check the model selected for this Harness call.','查看 DeepSeek Harness 本次呼叫的型號選擇。'),
        'gemini':('核对 Gemini 本次回复使用的型号。','Check this Gemini response for its model ID.','核對 Gemini 本次回覆使用的型號。'),
        'opencode':('查看 OpenCode 这条消息中的模型 ID。','Check the model ID on this OpenCode message.','查看 OpenCode 這則訊息的模型 ID。'),
        'kimi':('查看 Kimi 对应代理本轮的步骤记录。','Check the step details for this Kimi agent.','查看 Kimi 對應代理本輪的步驟紀錄。'),
        'zcode':('查看 ZCode 这条消息的模型选择。','Check the selected model on this ZCode message.','查看 ZCode 這則訊息的模型選擇。'),
        'antigravity':('核对 Antigravity 此次调用的模型。','Check the model used by this Antigravity invocation.','核對 Antigravity 此次呼叫的型號。')}
    source=e['source']
    owner=client.get(e.get('parent_agent')) if e.get('edge') in ('native','call') else None
    who={'child':t('子代理','Subagent','子代理'),'main':t('主会话','Main session','主對話')}.get(role,t('角色未确定','Role unknown','角色未確定'))
    ident=t('会话','Session','對話')+' '+e['session'][:6]+' · '+t('轮次','Turn','輪次')+' '+e['round'][:6]
    context=who+' · '+stamp(e['timestamp'])
    if owner:context=owner+' → '+environment+' · '+context
    elif environment!=client[source]:context=environment+' · '+context
    reason=t('只填本次执行型号，勿用上级或 default。','Use the execution model, not the parent or default.','只填本次執行型號，勿用上層或 default。')
    if e.get('reported_model') in ('multiple','partial'):
        reason=t('本轮信号不一致，请逐步核对。','Mixed signals. Check each step separately.','本輪訊號不一致，請逐步核對。')
    return context+'\n'+ident+'\n'+t(*hints.get(source,('请核对客户端原始记录。','Check the client record.','請核對用戶端原始紀錄。')))+' '+reason

def save(r,request):
    fields={'id','previous','value'}
    if not isinstance(request,dict) or not fields<=request.keys()<=fields|{'turn','was_turn','custom','session','was_session'}:raise ValueError()
    sha,old,value=(request[k] for k in ('id','previous','value'))
    turn,was,session,was_session=(request.get(k,False) for k in ('turn','was_turn','session','was_session'))
    if (any(type(flag)!=bool for flag in (turn,was,session,was_session)) or (turn and session)
        or ((turn or session) and not value) or (session and value=='unknown')):raise ValueError()
    if not all(isinstance(v,str) for v in (sha,old,value)) or not SHA.fullmatch(sha):raise ValueError()
    catalog=r.extension('adapters')
    custom=request.get('custom',False)
    if type(custom)!=bool:raise ValueError()
    if value and value!='unknown':
        raw=value.strip()
        value=catalog.selection(raw)
        if not value:
            if not custom or not custom_label(r,raw):return dict(status='invalid')
            account=r.account_rule()
            if account and account.search(raw):return dict(status='invalid')
            try:r.scan(('model = '+raw+'\n').encode())
            except RuntimeError:return dict(status='invalid')
            value=raw
    with r.lock('capture.lock'):
        if not r.scope.active(r):raise ValueError()
        labels=read(r)
        prior=labels.get(sha,'')
        if anchor(prior)!=old or was!=(scope(prior)=='turn') or was_session!=(scope(prior)=='session'):return dict(status='stale')
        r.git('merge-base','--is-ancestor',sha,'refs/heads/main')
        title=r.extension('events').TITLE
        event=title.match(r.git('log','--no-show-signature','-1','--format=%s',sha))
        if not event:raise ValueError()
        client,task,action=event.groups()
        if value:
            if client in ('filesystem','external'):
                if value=='unknown' or turn or session or not r.git('diff-tree','--no-commit-id','--name-only','-r',sha):raise ValueError()
            else:
                if client not in catalog.names() or task=='local':raise ValueError()
                link=r.relationship(task)
                if not eligible(link,client,action):raise ValueError()
                if client=='codex' and action=='prompt' and r.extension('report').is_suggestion(r,link):
                    return dict(status='stale')
                if catalog.model(catalog.step_model(link,sha) or catalog.turn_model(link)):return dict(status='stale')
                if turn or session:
                    if not reusable(link,catalog) or (session and not session_key(link,catalog)):return dict(status='stale')
                    # Only explicit changes to a turn rule inspect other labelled commits.
                    if labels:
                        rows=r.git('log','--no-walk','--format=%H%x09%s','--stdin',stdin=('\n'.join(labels)+'\n').encode())
                        for row in rows.splitlines():
                            other,_,subject=row.partition('\t')
                            if other!=sha and subject.startswith(f'[{client} {task}] ') and labels[other]!=value:
                                return dict(status='stale')
            if len(labels)>=LIMIT and not old:raise ValueError()
            labels[sha]={'session':value} if session else {'turn':value} if turn else value
        elif old:del labels[sha]
        else:return dict(status='stale')
        if labels:
            if len(json.dumps(labels,ensure_ascii=True))>2*1024*1024:raise ValueError()
            r.write(r.HOME/FILE,labels)
        else:(r.HOME/FILE).unlink()
        return dict(status='saved')

def main(r,stream):
    try:
        raw=stream.read(513)
        if len(raw)>512:raise ValueError()
        result=save(r,json.loads(raw.decode('utf-8'),object_pairs_hook=r.extension('events').unique_fields))
    except (ValueError,RuntimeError,OSError,RecursionError):result=dict(status='unavailable')
    print(json.dumps(result))

def reminders(r,events,links,since,now):
    """Once per turn, only for new tool-backed changes or checks, never file activity alone."""
    catalog=r.extension('adapters')
    names=catalog.names()
    labels=read(r)
    continued=forward(events,links,labels,catalog)
    seen=set()
    rows=[]
    for n,e in enumerate(events,1):
        client,key=e['source'],e['round']
        if client not in names or key in continued or (client,key) in seen or not (e['files'] or e['action']=='test'):continue
        seen.add((client,key))
        link=links.get(key,{})
        if (not max(since,now-3600)<=e['timestamp']<=now or not eligible(link,client,e['action'])
            or not (link.get('explicit_turn') or client in ('gemini','antigravity'))
            or link.get('edge') not in ('root','call','native')
            or link.get('confidence') not in ('independent','confirmed') or link.get('bridge_gap')
            or link.get('time',0)<since or catalog.turn_model(link) or link.get('model_steps')
            or e['commit'] in labels or link.get('share_blocked')):continue
        rows.append(dict(id=e['commit'],key=key,n=n,client=client,role=r.extension('lineage').role(link),time=e['timestamp']))
    if not rows or not labels:return rows[-32:]
    for e in events:
        if e['commit'] in labels:seen.discard((e['source'],e['round']))
    return [row for row in rows if (row['client'],row['key']) in seen][-32:]

def publish_hints(r,events,links):
    """Opt-in fixed-size cache. Reuse the local report's already loaded links."""
    if not r.host.MAC:return
    path=r.HOME/REMINDERS
    try:
        pref=r.BASE.parent/'trail-history-model-alerts'
        raw=r.host.read_stable(pref,r.host.regular_file(pref),24).strip()
        # Require the same positive decimal timestamp as the native preference.
        if not raw.isdigit() or raw.startswith(b'0'):return
        since=int(raw)
        now=int(time.time())
        if since>now or r.host.linked(path):return
        data=reminders(r,events,links,since,now)
        if data:
            if not path.is_file() or path.stat().st_size>16384 or r.cached(path,{}).get('rows')!=data:
                r.write(path,dict(rows=data))
        elif path.exists():path.unlink()
    except (ValueError,TypeError,KeyError,OSError,RecursionError,RuntimeError):pass
