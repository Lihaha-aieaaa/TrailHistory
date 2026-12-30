"""Read-only data for desktop version graphs. No source scans or client log lookups."""
import argparse,collections,json,re,subprocess,time
from pathlib import PurePosixPath

STATES={
    'current':('当前版本','Current','目前版本'),
    'continued':('主线延续','On path','主線延續'),
    'reverted':('已回退','Rolled back','已回復'),
    'restored':('恢复旧版','Restored','還原舊版'),
    'repeat':('再次采用','Reused','再次採用'),
    'head':('当前提交','HEAD','目前提交'),
    'mainline':('主线提交','First parent','主線提交'),
    'merged':('已合入','Merged','已合併'),
    'side':('未合入','Not merged','未合併'),
    'unknown':('关系未定','Uncertain','關係未定')}
ACTIONS={'boundary':('清理衔接点','Retained source boundary','清理銜接點'),
         'suggestion':('后台跟进建议','Background suggestion','背景接續建議'),
         'child_check':('子代理启动与验证','Child launch and check','子代理啟動與驗證'),
         'delegation-pending':('启动','Start','啟動'),
         'prompt':('任务开始','Request','任務開始'),'subagent':('子代理启动','Subagent started','子代理啟動'),
         'test':('验证','Check','驗證'),'edit':('编辑','Edit','編輯'),'shell':('命令','Shell','指令'),
         'checkpoint':('保存进度','Checkpoint','儲存進度'),'change':('源码变化','Source change','原始碼變更'),
         'request':('需求记录','Request','需求記錄')}
MAX_TEXT=192*1024
MAX_FILES=500

def tr(lang):
    index={'zh':0,'en':1,'zh-Hant':2}[lang]
    return lambda *strings:strings[index]

def stamp(n):
    try:return time.strftime('%Y-%m-%d %H:%M',time.localtime(n))
    except (ValueError,OSError,OverflowError):return '—'

def version(number):return f'V{number:02}'

def title(files,t):
    if not files:return t('未见范围内的文件变化','No visible file changes','未見範圍內的檔案變更')
    paths=[PurePosixPath(f[2:]) for f in files]
    verbs={'A':t('新增','Add','新增'),'M':t('修改','Edit','修改'),'D':t('删除','Delete','刪除')}
    verb=verbs[files[0][0]] if len({f[0] for f in files})==1 else t('更新','Update','更新')
    if len(paths)==1:return verb+' '+paths[0].name
    folder=paths[0].parent
    if folder.parts and all(p.parent==folder for p in paths):
        name=folder.name+'/'
        return f'{verb} {name} · '+t(f'{len(files)} 个文件',f'{len(files)} files',f'{len(files)} 個檔案')
    return f'{verb} {paths[0].name} '+t(f'等 {len(files)} 项',f'and {len(files)-1} more',f'等 {len(files)} 項')

def client(name,role,launcher,t,names):
    labels={'filesystem':('文件监听','File watcher','檔案監看'),'manual':('手动保存','Manual capture','手動儲存'),
            'background':('Codex 后台','Codex background','Codex 背景'),
            'backup':('备份补录','From backup','備份補錄'),'request':('需求补录','Imported request','需求補錄'),
            'note':('留档衔接','History boundary','留存銜接'),'external':('外部工具','External tool','外部工具')}
    if name in labels:return t(*labels[name])
    label=names.get(name) or t('本地','Local','本機')
    if name=='deepseek':
        label='DeepSeek Harness' if not launcher else label
        if launcher=='headless':label+=' CLI'
        elif launcher=='desktop':label+=t(' 桌面',' Desktop',' 桌面')
    if name=='kimi' and role=='kimi-cli':label+=' CLI'
    if name=='kimi' and role=='kimi-app':label+=t(' 桌面',' Desktop',' 桌面')
    if name=='codex' and role=='desktop/IDE':label+=t(' 桌面/IDE',' Desktop/IDE',' 桌面/IDE')
    if name=='codex' and role=='cli':
        label+=' CLI'
        if launcher=='antigravity':label='Antigravity → '+label
    if role in ('subagent','terminal-child','declared-child'):label+=t(' 子代理',' subagent',' 子代理')
    return label

def candidate_list(e):
    if e.get('candidate_session'):return [e['candidate_session']]
    return [v for v in e.get('candidate_files',{}).values() if v]

def note_label(note,t,names):
    parts=[t('模型自述','Self-report','模型自述')]
    if note['client'] in names:parts.append(names[note['client']])
    role=note['role']
    if role=='main':parts.append(t('主代理','Main agent','主代理'))
    if role=='subagent':parts.append(t('子代理','Subagent','子代理'))
    if note['model']!='unknown':parts.append(note['model'])
    return ' · '.join(parts)

def model_label(value,t):
    if value=='unknown':return t('型号未知','Model unknown','型號未知')
    if not value:return t('未报告型号','Model not reported','未回報型號')
    if value=='multiple':return t('本轮出现多个模型','Multiple models in this turn','本輪有多個模型')
    if value=='filtered':return t('型号已过滤','Model ID filtered','型號已過濾')
    if value=='partial':return t('本轮部分型号已过滤','Some model IDs filtered','本輪部分型號已過濾')
    return value

def candidate_label(c,t,names):
    label=client(c['client'],c.get('role'),c.get('launcher'),t,names)
    if c.get('user_thread') and c.get('role')=='desktop/IDE':
        label+=' · '+t('主会话','Main session','主對話')
    if c.get('model'):
        label+=' · '+model_label(c['model'],t)
        if c.get('model_candidate'):label+=t('（候选）',' (candidate)','（候選）')
    return label

def attribution(e,t,names,turn_role):
    source=client(e['source'],e.get('client_mode') or e.get('mode'),e.get('local_launcher'),t,names)
    if e.get('client_mode') and e.get('mode')=='terminal-child':source+=t(' 子代理',' subagent',' 子代理')
    hints=candidate_list(e)
    evidence=[]
    if e.get('candidate_conflict') or None in e.get('candidate_files',{}).values():
        evidence.append(t('候选会话冲突','Conflicting candidates','候選對話衝突'))
    if hints:
        by_file=collections.Counter(candidate_label(c,t,names) for c in hints)
        patch=sum(c['evidence']=='patch' for c in hints)
        if patch:
            matched=[c for c in hints if c['evidence']=='patch']
            labels=list(dict.fromkeys(candidate_label(c,t,names) for c in matched))
            how=t('补丁匹配','Patch match','補丁相符') if patch==len(e['files']) else t('部分匹配','Partial match','部分相符')
            title=' + '.join(labels[:2])+(' …' if len(labels)>2 else '')+' · '+how+f" {patch}/{len(e['files'])}"
            evidence.append(t('按文件路径和新增内容核对，不能证明整份文件的作者。','Based on paths and added lines. Not proof of whole-file authorship.','依檔案路徑與新增內容核對，無法證明整份檔案的作者。'))
        else:
            title=' + '.join(list(by_file)[:2])+' · '+t('路径候选','Path candidate','路徑候選')
        if len(by_file)>1:evidence.append('  /  '.join(f'{name} × {count}' for name,count in by_file.items()))
        if any(c.get('bound') for c in hints):
            evidence.append(t('已关联会话','Linked session','已關聯對話'))
        evidence.append(t('触发来源 ','Trigger ','觸發來源 ')+source)
        return title,evidence
    if e['source']=='filesystem':
        if evidence:return evidence[0],[source]
        return source,[t('没有匹配到会话','No matching session','沒有相符的對話')]
    if e['source'] in names and e['source']!='git':
        if turn_role=='main':
            source+=' · '+t('主会话','Main session','主對話')
        if e['files']:evidence.append(t('工具触发保存，可能同时包含其他改动。','Tool-triggered capture may include concurrent edits.','工具觸發儲存，可能同時包含其他改動。'))
    return source,evidence

def prompt_source(e,names):
    return e['source']=='request' or (e['action']=='prompt' and e['source'] in names and e['source']!='git')

def prompt_links(events,names):
    # A request belongs to its exact turn, not the nearest change or even the
    # next turn of the same client. Keep imported requests on their own steps.
    turns={}
    for e in events:
        if e['round']=='local' or e['source'] not in names or e.get('unconfirmed'):continue
        if e['action']=='prompt':turns.setdefault((e['source'],e['round']),[]).append(e['commit'])
    out={}
    for e in events:
        if e.get('unconfirmed'):continue
        if prompt_source(e,names):out[e['commit']]=e['commit']
        elif (refs:=turns.get((e['source'],e['round']))) and len(refs)==1:out[e['commit']]=refs[0]
    return out

def prompt_hints(events,links,t):
    # Reverse the already checked links. Limit the on-screen list, never fill a gap.
    nums={e['commit']:n for n,e in enumerate(events,1)}
    totals=collections.Counter((e['source'],e['round']) for e in events
                               if e['action']=='prompt' and e['round']!='local' and not e.get('unconfirmed'))
    related=collections.defaultdict(list)
    hints={}
    for sha,source in links.items():
        if source!=sha:
            related[source].append(nums[sha])
            hints[sha]=t('提示词来自','Prompt from','提示詞來自')+f' #{nums[source]}'
    for sha,source in links.items():
        if source!=sha:continue
        e=events[nums[sha]-1]
        if e['source']=='request':
            hints[sha]=t('补录需求，仅保留本步。','Imported request, this step only.','補錄需求，僅此步。')
        elif totals[e['source'],e['round']]>1:
            hints[sha]=t('同轮多条提示词，仅显示本步原文。','Multiple prompts in one turn. This entry only.','同輪多條提示詞，僅顯示本步原文。')
        elif related[sha]:
            ids=related[sha]
            label=t('关联步骤','Linked steps','關聯步驟')
            hints[sha]=label+' '+t('、',', ','、').join(f'#{x}' for x in ids[:12])+(' …' if len(ids)>12 else '')
        else:hints[sha]=t('暂无其他关联步骤','No other linked steps','尚無其他關聯步驟')
    return hints

def step(n,e,tests,group,t,names,notes,prompt,*,in_tree=False,turn_role=None):
    source,info=attribution(e,t,names,turn_role)
    if in_tree and e['source'] in names:
        # This information already appears in the selected node header.
        source=names[e['source']]
        info=[]
    if prompt:info.append(prompt)
    if e.get('prompt_detail'):info.append(e['prompt_detail'])
    if e.get('capture_detail'):info.append(e['capture_detail'])
    action='request' if e['source']=='request' else e['action']
    if e['source']=='background':
        info.append(t('匹配 Codex 固定模板，无原会话或工具回执，不计入用户请求。',
                      'Matched a Codex template without an original session or tool evidence. Excluded from user requests.',
                      '符合 Codex 固定範本，無原始對話或工具回條，不計入使用者請求。'))
    exact=e.get('step_model')
    turn=e.get('reported_model')
    if (model:=exact or turn) and (not in_tree or turn in ('multiple','partial')):
        source+=' · '+model_label(model,t)
        if model in ('filtered','partial'):
            info.append(t('客户端提供了未识别的型号，未保存原名。','Unrecognized model ID discarded.','用戶端提供了未識別的型號，未儲存原名。'))
        elif model=='multiple':
            info.append(t('本步没有独立型号回执。','No model ID for this step.','本步沒有獨立型號回條。'))
        elif exact:info.append(t('本步上报，未核实服务端型号。','Reported on this step. Backend unverified.','本步回報，未核實伺服器型號。'))
        else:info.append(t('本轮上报，本步未单独确认。','Reported for the turn, not this step.','本輪回報，本步未單獨確認。'))
        if exact and turn in ('multiple','partial'):info.append(model_label(turn,t))
    if group:info.append(group)
    if not in_tree and e.get('session'):info.append(e['session'])
    if e['source']=='filesystem' and len(e['files'])>1:
        count=len(e['files'])
        info.append(t(f'同批 {count} 个路径，无法据此判断操作者。',f'{count} paths together. Actor unknown.',f'同批 {count} 個路徑，無法據此判斷操作者。'))
    if not in_tree:
        if e.get('parent_round'):
            parent=names.get(e.get('parent_agent'))
            if parent:info.append(t('上级 ','Parent ','上層 ')+parent+' · '+e['parent_round'])
        elif e.get('edge')=='unresolved':
            info.append(t('上级轮次不确定','Parent turn uncertain','上層輪次未確定'))
        elif e.get('candidate_parent_round') or e.get('candidate_parent_session'):
            info.append(t('上级仅为候选','Possible parent only','上層僅為候選'))
    test=tests.get(n,{})
    tone={'passed':'ok','failed':'bad'}.get(test.get('result'),'warn' if test else '')
    result=e.get('result','').split(' · ')[0] or ('exit=?' if test else '')
    if 'child_exit' in e:
        code=e['child_exit']
        tone='bad' if code else 'ok'
        action='child_check'
        info.append(t('本轮执行回执','Turn execution receipt','本輪執行回條')+' · '+e['child_command'])
        result=('' if in_tree else e['child_command']+' ')+'exit='+str(code)
    if test and test['evidence']!='observed':
        info.append(t('仅为命令结果','Command result only','僅為指令結果'))
    context=''
    if notes:
        reported=list(dict.fromkeys(note_label(note,t,names) for note in notes))
        if e['source']=='filesystem' and not candidate_list(e) and not e.get('candidate_conflict') and not e.get('candidate_files'):
            source=' / '.join(reported)
            info=[t('文件监听，说明由模型主动写入。','Watcher capture with an agent-supplied note.','檔案監看，說明由模型自行填寫。'),*info[1:]]
        else:info.extend(reported)
        context=(t('提示词与改动说明','Prompt & note','提示詞與改動說明') if prompt else
                 t('查看改动说明','View change note','查看修改說明'))
    elif prompt:context=t('查看提示词','View prompt','查看提示詞')
    extra={}
    if e.get('discussion'):
        extra['discussion']=e['discussion']
        if e['discussion']=='saved':
            info.append(t('已关联讨论','Linked discussion','已關聯討論'))
    if e['source'] in names and e['source']!='git' and e.get('session') and not e.get('unconfirmed'):
        # Local timeline JSON retains separate facts even when there is no model ID.
        # Never treat an assigned role, parent, local label or alias as a receipt.
        mode=e.get('environment','unknown')
        role=turn_role or ('child' if e.get('edge') in ('native','call') or e.get('mode') in ('terminal-child','subagent') else 'unknown')
        receipt=exact or turn
        known=receipt and receipt not in ('multiple','filtered','partial')
        extra['execution']=dict(client=e['source'],environment=mode,role=role,round=e['round'],
                                model=receipt if known else 'unknown',
                                evidence=('step' if exact else 'turn') if known else receipt or 'missing')
    if note:=e.get('model_note'):
        extra['model_note']=note
        if note.get('manual'):
            if note['value']:info.append(t('本人说明','Personal note','本人說明')+' · '+note['value'])
        elif note['reported']:
            info.append(t('已收到回执，原补填已停用。','Report received. Local label inactive.','已收到回條，原補填已停用。'))
        elif note['value']:
            info.append(t('本机补填','Local label','本機補填')+' · '+model_label(note['value'],t))
        elif note.get('inherited'):
            scope=(t('本会话沿用','Session preference','本對話沿用')+f" #{note['anchor_step']}"
                   if note.get('scope')=='session' else t('本轮沿用','Turn label','本輪沿用'))
            info.append(scope+' · '+model_label(note['inherited'],t))
        else:info.append(t('缺型号 · 可选填','Missing model · optional','缺型號 · 可選填'))
    return dict(n=n,id=e['commit'],source=source,**extra,
                action=t(*ACTIONS[action]) if action in ACTIONS else t('留档','Recorded','留檔'),
                info=' · '.join(info),result=result,tone=tone,
                context=context)

def annotations(batch,latest,t,names):
    hints={}
    for e in batch:
        moves=e.get('moves',{})
        origins={dest:src for src,dest in moves.items()}
        for name,blob in e['blobs'].items():
            facts=[]
            if name in moves:facts.append(t('同内容移至','Same content moved to','相同內容移至')+' '+moves[name])
            elif name in origins:facts.append(t('同内容来自','Same content from','相同內容來自')+' '+origins[name])
            if e['parent']:
                if latest.get(name)==blob:
                    facts.append(t('至今仍已删除','Still deleted','至今仍已刪除') if blob[0]=='000000' else
                                 t('与当前留档完全相同','Matches current archive','與目前留檔完全相同'))
                elif latest[name][0]=='000000':facts.append(t('后来删除','Later deleted','後來刪除'))
                elif blob[0]=='000000':facts.append(t('后来重建','Later restored','後來重建'))
                else:facts.append(t('后来有修改','Changed later','後來有修改'))
            candidate=e.get('candidate_files',{}).get(name) or e.get('candidate_session')
            if candidate:
                why={'patch':('补丁匹配','Patch match','補丁相符'),'file':('文件候选','File candidate','檔案候選'),
                     'directory':('目录候选','Folder candidate','目錄候選')}[candidate['evidence']]
                facts.insert(0,candidate_label(candidate,t,names)
                             +' · '+t(*why)+' · '+candidate['session'])
            elif e.get('candidate_conflict') or name in e.get('candidate_files',{}):
                facts.insert(0,t('候选会话冲突','Conflicting candidates','候選對話衝突'))
            if facts:hints[name]='  /  '.join(facts)
    return hints

def describe(link,t):
    text=[]
    if link['origin'] is not None:
        origin=version(link['origin'])
        text.append(t(f'记录的源码与 {origin} 完全相同。',f'Tracked files match {origin} exactly.',f'記錄的原始碼與 {origin} 完全相同。'))
    if link['abandoned_by'] is not None:
        target=version(link['abandoned_by'])
        text.append(t(f'{target} 恢复了更早的源码。此版本仍可查看和比较。',
                      f'{target} returned to an earlier tree. This version is still available.',
                      f'{target} 還原了較早的原始碼。此版本仍可查看和比較。'))
    if link['state']=='repeat':
        text.append(t('此版本的留档源码后来再次出现。','This exact archived tree reappeared later.','此版本的留檔原始碼後來再次出現。'))
    return ' '.join(text)

def retained(r,links=None):
    with r.lock('capture.lock'):
        events=r.extension('report').history(r,local=True,timeline=True,links=links)
    baseline=events.pop(0) if events and events[0]['source']=='baseline' else None
    return baseline,events

def evidence(r,t,links=None):
    """Read and number the same retained events for both archive views."""
    if links is None:links={}
    baseline,events=retained(r,links)
    try:r.extension('associations').decorate(r,events,desktop=True)
    except (OSError,ValueError,TypeError,RecursionError):pass  # optional local hints only
    try:r.extension('discussion').decorate(r,events,links)
    except (OSError,ValueError,TypeError,RecursionError):pass
    catalog=r.extension('adapters')
    names=catalog.names()|{'git':'Git'}
    prompts=prompt_hints(events,prompt_links(events,names),t)
    quality=r.extension('quality')
    seen=set()
    for e in events:
        e['environment']=catalog.environment(e['source'],e)
        if e.get('capture')=='partial':e['capture_detail']=t(*quality.PARTIAL)
        reason=quality.prompt_reason(e)
        if reason and reason!='stored':
            key=(e['source'],e['round'],reason)
            if key not in seen:e['prompt_detail']=t(*quality.PROMPTS[reason])
            seen.add(key)
    note_error=False
    try:notes=r.extension('milestones').index(r)
    except (OSError,ValueError):
        note_error=True
        notes={}
    analysis=r.extension('versions').analyze(events,catalog.CLIENTS)
    labels=r.extension('model_notes')
    try:editable=r.scope.active(r)
    except OSError:editable=False
    if editable:
        if not labels.decorate(r,events,links):note_error=True
        for e in events:
            if note:=e.get('model_note'):
                role=r.extension('lineage').role(e)
                note['hint']=labels.describe(e,note,t,role,names,stamp,client(e['source'],e.get('client_mode') or e.get('mode'),e.get('local_launcher'),t,names))
                note['time']=e['timestamp']
                note['key']=e['round']
    # A turn receipt is not a separate Git step or evidence about a particular
    # source tree. Use it only on an otherwise empty, confirmed child launch.
    for row in analysis['collaboration']['rounds']:
        if row['edge']!='call' or row['source']!='codex' or len(row['steps'])!=1:continue
        event=events[row['steps'][0]-1]
        link=links.get(row['round'],{})
        check=link.get('child_check')
        # A late parent receipt confirms the edge without rewriting the original launch action.
        if (event['action'] in ('subagent','delegation-pending','prompt') and not event['files'] and link.get('closed') is True
                and link.get('parent_agent')=='deepseek' and isinstance(check,list) and len(check)==2
                and check[0] in r.extension('events').CHILD_LABELS and type(check[1]) is int and abs(check[1])<=9999):
            event['child_command'],event['child_exit']=check
    tasks=r.extension('tasks').analyze(events,analysis['collaboration'])
    return baseline,events,names,prompts,notes,note_error,analysis,tasks

def task_labels(tasks):
    return {n:f'T{i:02}' for i,task in enumerate(tasks['tasks'],1) for n in task['steps']}

def archive_layout(r,baseline,analysis):
    # Both views share exact version IDs, rollback states and boundary handling.
    versions=list(analysis['versions'])
    if baseline:
        versions.insert(0,dict(first=0,last=0,commit=baseline['commit'],tree=baseline['tree'],tests=[]))
    for link in r.extension('version_graph').layout(versions):
        pos=link['number']-1
        parent=versions[link['parent']-1]['commit'] if link['parent'] else None
        if baseline:
            for k in ('number','parent','origin','abandoned_by'):
                if link[k] is not None:link[k]-=1
        if link['origin']==0 and link['number']==1:
            # V01 may only contain the first request or check, still on the baseline.
            link.update(origin=None,state='continued' if pos+1<len(versions) else 'current')
        yield link,versions[pos],parent

def check_labels(tests,t):
    """Keep the graph compact. Spell out mixed outcomes in the detail pane."""
    if not tests:return t('无验证','No checks','無驗證'),''
    counts=collections.Counter(test['result'] for test in tests.values())
    passed,failed=counts['passed'],counts['failed']
    labels=[(n,mark,t(*label)) for n,mark,label in (
        (passed,'✓',('通过','Passed','通過')),(failed,'×',('失败','Failed','失敗')),
        (len(tests)-passed-failed,'?',('待核','Unverified','待核'))) if n]
    if len(labels)==1:
        n,_,label=labels[0]
        noun='check' if n==1 else 'checks'
        return t(f'检查{label} {n}',f'{n} {noun} {label.lower()}',f'檢查{label} {n}'),''
    compact=t('检查','Checks','檢查')+' '+' '.join(f'{mark}{n}' for n,mark,_ in labels)
    return compact,' · '.join(f'{label} {n}' for n,_,label in labels)

def archive(r,t):
    links={}
    baseline,events,names,prompts,notes,note_error,analysis,tasks=evidence(r,t,links)
    groups=task_labels(tasks)
    people=r.extension('participants')
    turns=people.projection(analysis,events,r.extension('lineage').role)
    invocations=r.extension('invocations')
    attempts=invocations.project(turns,links)
    quality=r.extension('quality').panels(r,events,analysis,tasks,turns,attempts,links,t)
    partial=t(*r.extension('quality').PARTIAL)
    # One round may cross several source versions. Show its history once,
    # under the last retained step in that round, without inventing a step.
    endings={turns[k]['steps'][-1]:k for k in attempts}
    describe_people=people.roster(turns,notes,t,names,model_label,client,r.extension('events').check_labels)
    version_result=r.extension('versions').version_result
    latest={name:blob for e in events for name,blob in e['blobs'].items()}
    rows=[]
    for link,node,parent in archive_layout(r,baseline,analysis):
        first,last=node['first'],node['last']
        batch=events[first-1:last] if first else []
        first_event=batch[0] if first else baseline
        # Use only the checks for this contiguous version, never turn receipts,
        # task totals, or another appearance of the same tree.
        tests={test['step']:dict(test,result=version_result(test)) for test in node['tests']}
        checks,breakdown=check_labels(tests,t)
        steps=[step(n,e,tests,groups.get(n),t,names,notes.get(e['commit']),prompts.get(e['commit']),
                    turn_role=turns.get(e['round'],{}).get('role')) for n,e in enumerate(batch,first)]
        participants=describe_people(batch,first,tests)
        dispatches=[]
        for n in range(first,last+1):
            key=endings.get(n)
            if not key:continue
            info=invocations.describe(attempts[key],t,stamp)
            dispatches.append(turns[key]['label']+' · '+info['detail'])
            for person in participants:
                if person['id']==key:
                    person['work']=info['summary']+' · '+person['work']
                    break
        assigned=list(dict.fromkeys(groups[s['n']] for s in steps if s['n'] in groups))
        panels=list(assigned)
        if 'unassigned' in quality and any(e['source']!='background' and n not in groups for n,e in enumerate(batch,first)):panels.append('unassigned')
        group=' · '.join(assigned[:2])+(' …' if len(assigned)>2 else '')
        files=[change for e in batch for change in e['files']]
        sha=node['commit']
        summary=[]
        if first:summary.append(f'#{first}'+(f'–{last}' if last>first else ''))
        provenance=list(dict.fromkeys(s['source'] for s,e in zip(steps,batch) if e['source']!='background'))[:3]
        if any(e['commit'] in notes for e in batch):summary.append(t('有说明','Note','有說明'))
        if any(e['commit'] in prompts for e in batch):summary.append(t('有提示词','Prompt','有提示詞'))
        rollup=' · '.join(filter(None,[*summary,breakdown]))
        if files and provenance:summary.insert(0,provenance.pop(0))
        if participants and len(participants)>1:
            summary.append(t(f'{len(participants)} 份分工记录',f'{len(participants)} activity records',f'{len(participants)} 份分工記錄'))
        elif not (files and participants):
            summary.extend(provenance)
        if files:caption=title(files,t)
        elif steps:caption=next((s['action'] for s,e in zip(steps,batch) if e['source']!='background'),steps[0]['action'])
        else:caption=t('项目起点','Initial snapshot','專案起點')
        moves=[pair for e in batch for pair in e.get('moves',{}).items()]
        if moves:
            count=len(moves)
            extra=len(files)-2*count
            if count==1:
                old,new=map(PurePosixPath,moves[0])
                caption=t('移动','Move','移動')+' '+(old.name if old.name==new.name else old.name+' → '+new.name)
            else:caption=t(f'移动 {count} 个文件',f'Move {count} files',f'移動 {count} 個檔案')
            if extra:caption+=' · '+t(f'另有 {extra} 项变化',f'{extra} other changes',f'另有 {extra} 項變更')
        # Only show a narrowly formatted imported version, never raw commit subjects.
        releases=[match[1] for e in batch if e['source']=='git' and
                  (match:=re.match(r'^(v?[0-9]+[.][0-9]+[.][0-9]+|(?:beta|rc)[.][0-9]+)·',e['action']))]
        if releases:caption=releases[0]+' · '+caption
        detail=describe(link,t)
        if files and steps and not participants:
            lines=[steps[0]['source']]
            labels=list(dict.fromkeys(note_label(note,t,names) for e in batch for note in notes.get(e['commit'],[])))
            if labels and not all(item in lines[0] for item in labels):lines.append('  /  '.join(labels))
            if detail:lines.append(detail)
            detail='\n'.join(lines)
        if not first:
            detail=t('选择为比较基准，可查看从起点到任一版本的净变化。',
                     'Set this as the base to compare later versions with the initial tree.',
                     '設為比較基準，可查看從起點到任一版本的淨變更。')
        if moves:
            note=t('按同一步内相同的文件内容和权限推断移动。','Moves inferred from identical content and mode in one step.','依同一步內相同的檔案內容及權限推斷移動。')
            detail='\n'.join(filter(None,[note,*[a+' → '+b for a,b in moves[:3]],detail]))
        removed=sum(e.get('bulk_removed',0) for e in batch)
        if removed:
            caption=t(f'⚠ 批量删除 {removed} 个文件',f'⚠ Bulk removal · {removed} files',f'⚠ 批次刪除 {removed} 個檔案')
            notice=t('文件已删除或移出记录范围。可对比上一版查看原内容。',
                     'Files were deleted or left the selected scope. Compare with the prior version.',
                     '檔案已刪除或移出記錄範圍。可比對上一版查看原內容。')
            detail='\n'.join(filter(None,[notice,detail]))
        failed=set()
        for check in tests.values():
            key=check['source'],batch[check['step']-first]['round'],check['command']
            if check['result']=='failed':failed.add(key)
            if check['result']=='passed' and key in failed and check['command']:
                detail=t('同一轮同名检查先失败后通过。','Failed then passed in the same turn with the same check label.','同一輪同名檢查先失敗後通過。')+'\n'+detail
                break
        if not first and baseline['action']=='retained':
            caption=t('清理后保留的起点','Retained baseline','清理後保留的起點')
        if any(e['source']=='note' and e['action']=='boundary' for e in batch):
            caption=t(*ACTIONS['boundary'])
            detail=t('展示保留源码之间的净变化。已移除区间的步骤和单步差异不可用，不计作模型修改。',
                     'Net changes between retained snapshots. The intervening steps and individual diffs are unavailable. No author is implied.',
                     '顯示保留原始碼之間的淨變化。已移除區間的步驟和單步差異無法取得，不計為模型修改。')
        if link['number']==1 and not baseline:
            link['boundary']=True
            detail=t('较早的历史未保存在本机。','Earlier history is not retained locally.','較早的歷史未保存在本機。')
        if link['origin'] is not None:caption=t('恢复至','Restore','還原至')+' '+version(link['origin'])+' · '+caption
        if dispatches:
            rollup+=' · '+t('含调用记录','Includes calls','含呼叫紀錄')
            detail='\n'.join(filter(None,[*dispatches,detail]))
        if note_error and not rows:
            detail=(detail+'\n'+note_warning(t)).strip()
        # V00 has no step or task panel. Put coverage before long, truncated file names.
        incomplete=sum(e.get('capture')=='partial' for e in batch)
        if incomplete or (not first and first_event.get('capture')=='partial'):
            badge=t('含部分快照','Partial capture','含部分快照') if incomplete<len(batch) else partial
            caption=badge+' · '+caption
            warning=t('部分文件可能缺失或保留旧版。','Some files may be absent or out of date.','部分檔案可能缺失或保留舊版。')
            detail='\n'.join(filter(None,[warning,detail]))
        elif first_event.get('parent_capture')=='partial':
            warning=t('上一步仅部分留档。差异以已留档的源码为起点。',
                      'The previous snapshot was partial. Changes are relative to archived files only.',
                      '上一步僅部分留檔。差異以已留檔的原始碼為起點。')
            detail='\n'.join(filter(None,[warning,detail]))
        rows.append(dict(link,id=sha,short=sha[:8],label=version(link['number']),title=caption,group=group,
                         summary=' · '.join(summary),state_text=t(*STATES[link['state']])+' · '+checks,time=stamp(first_event['timestamp']),
                         refs=[],parents=[parent] if parent else [],files=files,files_truncated=False,steps=steps,
                         bulk_removed=removed,participants=participants,rollup=rollup,detail=detail,quality=panels,hints=annotations(batch,latest,t,names)))
    return dict(rows=rows,refs=[],current='',available=True,truncated=not bool(baseline),quality=quality)

def branches(r,t,ref):
    git=r.extension('branch_graph')
    try:data=git.graph(r,ref)
    except git.MissingBranch:
        # A previously selected branch was deleted while the window was open.
        data=git.graph(r)
    if not data['rows']:return data
    # Only whole-tree identity can tie a Git commit to a recorded version.
    trees={}
    with r.lock('capture.lock'):
        records=r.git('log','--reverse','--format=%T%x09%s','main')
    last=None
    n=0
    for record in records.splitlines():
        tree,_,subject=record.partition('\t')
        if subject.startswith('[baseline '):trees[tree]=[version(0)];continue
        if tree!=last:
            n+=1
            trees.setdefault(tree,[]).append(version(n))
        last=tree
    for row in data['rows']:
        state=row['state']
        short=row['id'][:8]
        matches=trees.get(row.pop('tree'),[])
        matching=' · '.join(matches[:2])+(' …' if len(matches)>2 else '')
        detail=[]
        if state=='side':
            detail.append(t('此提交不在 HEAD 的祖先中。未合入并不表示已放弃。',
                            'Not an ancestor of HEAD. This does not imply abandonment.',
                            '此提交不在 HEAD 的祖先中。未合併並不表示已放棄。'))
        if len(row['parents'])>1:
            detail.append(t('按第一个父提交显示合并差异。','Merge changes are relative to the first parent.','依第一個父提交顯示合併差異。'))
        if matching:detail.append(t('源码树完全匹配','Exact tree match','原始碼樹完全符合')+' '+' · '.join(matches))
        caption=title(row['files'],t)
        if len(row['parents'])>1:caption=t('合并','Merge','合併')+' · '+caption
        row.update(short=short,label=short,title=caption,group=matching,summary=f"{len(row['files'])} "+t('个文件','files','個檔案'),
                   state_text=t(*STATES[state]),time=stamp(row['time']),steps=[],detail=' '.join(detail),hints={})
    return data

def archive_delta(r,sha,base,path=None):
    if not re.fullmatch('[0-9a-f]{40}',sha) or (base is not None and not re.fullmatch('[0-9a-f]{40}',base)):
        raise ValueError('Invalid revision')
    with r.lock('capture.lock'):
        # Reachability matters after local compaction, reset or clearing a project.
        git=r.extension('replay').command(r.GIT,r.HOME/'history.git')
        git('merge-base','--is-ancestor',sha,'refs/heads/main')
        if base:git('merge-base','--is-ancestor',base,'refs/heads/main')
        else:base=git('rev-parse','--verify',sha+'^1').decode().strip()
        args=['--literal-pathspecs','diff','--no-ext-diff','--no-textconv','--no-renames','--no-color']
        targets=[base,sha,'--']
        if path is not None:
            if not path or str(PurePosixPath(path))!=path or not r.allowed(path):raise ValueError('Invalid file')
            targets.append(path)
        raw=git(*args,'--name-status','-z',*targets).decode().split('\0')
        # Literal pathspecs can still match directories, so preflight the actual paths.
        if path is not None:
            if len(raw)!=3 or raw[1]!=path or raw[0] not in ('A','M','D'):raise ValueError('Not a visible file change')
            return git(*args,'--unified=3',*targets)
        files=[kind+'\t'+name for kind,name in zip(raw[::2],raw[1::2]) if kind in ('A','M','D') and r.allowed(name)]
        return dict(files=files[:MAX_FILES],files_truncated=len(files)>MAX_FILES)

def delta(r,args,t):
    project=args.source=='git'
    compare=args.view=='compare'
    try:
        if not args.id or (compare and not args.base):raise ValueError('Expected revision')
        if compare:
            data=(r.extension('branch_graph').compare(r,args.id,args.base,ref=args.ref) if project else
                  archive_delta(r,args.id,args.base))
            data['notice']='' if data['files'] else t('选定范围内没有差异。','No difference in the selected scope.','選取範圍內沒有差異。')
            return data
        raw=(r.extension('branch_graph').diff(r,args.id,[args.file],args.base,ref=args.ref) if project else
             archive_delta(r,args.id,args.base,args.file))
        text=raw[:MAX_TEXT].decode('utf-8','replace')
        return dict(text=text,truncated=len(raw)>MAX_TEXT,notice='')
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
        notice=t('无法读取这段差异。请刷新版本或检查文件范围。','Diff unavailable. Refresh the graph or check the file scope.',
                 '無法讀取差異。請重新整理版本或檢查檔案範圍。')
        if compare:return dict(files=[],files_truncated=False,notice=notice)
        return dict(text='',truncated=False,notice=notice)

def note_warning(t):
    return t('部分本地说明不可用，已跳过。','Some local notes could not be read and were skipped.','部分本機說明無法讀取，已略過。')

def selected_request(r,git,sha,number):
    """Resolve the same retained step index as the graph, inside the capture lock."""
    title=r.extension('events').TITLE
    rows=[]
    selected=None
    n=0
    for raw in git('log','--no-show-signature','--reverse','-z','--format=%H%x09%s','refs/heads/main').decode().split('\0'):
        commit,_,subject=raw.partition('\t')
        if not (match:=title.match(subject)):continue
        source,turn,action=match.groups()
        if source=='baseline':continue
        n+=1
        row=dict(source=source,round=turn,action=action,commit=commit)
        if (number is not None and number==n) or sha==commit:selected=row
        if action=='prompt' or selected is row:rows.append(row)
    if not selected:raise ValueError('Not retained')
    sha=selected['commit']
    catalog=r.extension('adapters')
    target=prompt_links(rows,catalog.names()).get(sha)
    if target:
        if (selected['source']=='codex' and selected['action']=='prompt' and
                r.extension('report').is_suggestion(r,r.relationship(selected['round']))):
            return sha,None
        body=git('log','--no-show-signature','-1','--format=%b',target).decode().strip()
        if body and len(body)<=9000:return sha,(selected['source'],body)
    return sha,None

def local_text(r,args,t):
    """User-initiated reveal of one retained event. No fallback to client logs."""
    try:
        notes=r.extension('milestones')
        if args.view=='guide':return dict(text=notes.guide(r,t),truncated=False,notice='')
        if args.source!='archive':raise ValueError('Invalid selection')
        if args.step is None and not re.fullmatch('[a-f0-9]{40}',args.id):
            return dict(text='',truncated=False,notice=t('请用 --step 指定步骤号，或用 --id 指定完整的 40 位留档编号。',
                'Use --step NUMBER or --id with the full 40-character archive ID.','請用 --step 指定步驟號，或用 --id 指定完整的 40 位留存編號。'))
        names=r.extension('adapters').names()
        lines=[]
        warning=''
        with r.lock('capture.lock'):
            git=r.extension('replay').command(r.GIT,r.HOME/'history.git')
            sha,item=selected_request(r,git,args.id,args.step)
            if item:
                source,body=item
                lines.extend([t('补录需求','Imported request','補錄需求') if source=='request' else
                              t('本轮提示词','Prompt for this turn','本輪提示詞'),body])
            try:items=notes.index(r,sha).get(sha,())
            except (OSError,ValueError):items=[];warning=note_warning(t)
            for note in sorted(items,key=lambda row:row['entry']):
                try:text=notes.read(r,note['entry'])
                except (OSError,ValueError):warning=note_warning(t);continue
                if lines:lines.append('')
                lines.append(note_label(note,t,names))
                if text.get('goal'):lines.append(t('任务　','Goal  ','任務　')+text['goal'])
                lines.extend([t('理由　','Reason  ','理由　')+text['why'],t('验证　','Checks  ','驗證　')+text['check']])
                lines.append(t('由模型自行填写，验证结果以实际测试记录为准。','Self-reported. Refer to recorded checks for verified outcomes.',
                               '由模型自行填寫，驗證結果以實際測試紀錄為準。'))
        if not lines and not warning:raise ValueError('Unavailable')
        if item and not items and not warning:
            warning=t('这一步没有留存模型说明。','No model note was saved for this step.','這一步沒有留存模型說明。')
        return dict(text='\n'.join(lines),truncated=False,notice=warning)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        return dict(text='',truncated=False,notice=t('未找到这一步的本机正文，请刷新时间线。',
             'Local text unavailable for this step. Refresh the timeline.','找不到此步的本機內容，請重新整理時間軸。'))

def main(r,argv):
    parser=argparse.ArgumentParser(prog='timeline',allow_abbrev=False)
    parser.add_argument('view',choices=('archive','agents','git','compare','patch','guide','context'))
    parser.add_argument('--lang',choices=('zh','en','zh-Hant'),default='zh')
    parser.add_argument('--ref',default='')
    parser.add_argument('--source',choices=('archive','git'),default='archive')
    revision=parser.add_mutually_exclusive_group()
    revision.add_argument('--id',default='',help='Full archive or Git object ID')
    revision.add_argument('--step',type=int,help='Show the local prompt or model note for one retained archive step (context only)')
    parser.add_argument('--file',default='')
    parser.add_argument('--base')
    parser.add_argument('--json',action='store_true',help='Return machine-readable data for context --step')
    args=parser.parse_args(argv)
    if args.step is not None and args.view!='context':parser.error('--step requires context')
    t=tr(args.lang)
    if args.view=='archive':data=archive(r,t)
    elif args.view=='agents':data=r.extension('agent_tree').build(r,t)
    elif args.view=='git':data=branches(r,t,args.ref)
    elif args.view in ('guide','context'):data=local_text(r,args,t)
    else:data=delta(r,args,t)
    if args.step is not None and not args.json:
        # Prompts may contain untrusted terminal escape sequences. Keep line breaks only.
        for value in (data['notice'],data['text']):
            if value:print(''.join(c if c.isprintable() or c in '\n\t\u3000' else '\ufffd' for c in value))
    else:print(json.dumps(data,separators=(',',':'),ensure_ascii=False))
