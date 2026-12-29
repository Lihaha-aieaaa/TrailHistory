"""Local version participants from already authorized metadata. No log or file I/O."""
import collections,re

LABELS={
    'main':('主对话','Main session','主對話'),
    'child':('子代理','Subagent','子代理'),
    'declared':('指定接力','Handoff','指定接力'),
    'candidate':('文件线索','File evidence','檔案線索'),
    'reported':('模型自述','Self-report','模型自述'),
    'unknown':('角色未确认','Role unknown','角色未確認')}
WORK={
    'start':('接收任务','Received task','收到任務'),
    'child':('开始协作','Joined','開始協作'),
    'edit':('编辑','Edit','編輯'),
    'shell':('执行命令','Command','執行指令'),
    'save':('记录变动','Captured changes','記錄變動'),
    'receipt':('本轮执行回执','Turn execution receipt','本輪執行回條'),
    'passed':('✓ 验证通过','✓ Passed','✓ 驗證通過'),
    'failed':('✕ 验证失败','✕ Failed','✕ 驗證失敗'),
    'test':('验证未确认','Check unverified','驗證未確認'),
    'note':('补充说明','Added note','補充說明'),
    'other':('活动','Activity','動態')}

def spans(values):
    result=[]
    for n in values:
        if result and n==result[-1][1]+1:result[-1][1]=n
        else:result.append([n,n])
    return result

def intervals(items):
    return '  '.join(f'#{a}' if a==b else f'#{a}–{b}' for a,b in items)

def coverage(patches,total):
    """Count file changes (including repeated paths), never agents or lines."""
    if not patches:return 'path'
    return 'patch' if patches==total else 'partial'

def work(e,test):
    if 'child_exit' in e:return 'receipt'
    if test:
        return test['result'] if test['result'] in ('passed','failed') else 'test'
    if e['action']=='prompt':return 'start'
    if e['action'] in ('subagent','delegation-pending'):return 'child'
    if e['action'] in ('edit','shell'):return e['action']
    return 'save' if e['files'] else 'other'

def projection(analysis,events,role):
    """Number retained turns by first step, independently of sort order and folding."""
    turns={}
    for item in analysis['collaboration']['rounds']:
        if any(events[n-1].get('retrospective') or events[n-1]['source']!=item['source'] for n in item['steps']):continue
        if re.fullmatch('[0-9a-f]{10}',item['round']):
            turns[item['round']]=dict(item,label=f'A{len(turns)+1:02}')
    parents={row['parent'] for row in turns.values() if row['parent'] and row['edge'] in ('native','call')}
    for turn in turns.values():
        first=events[turn['steps'][0]-1]
        turn['role']=role(dict(first,edge=turn['edge']),parents)
    return turns

def files_hint(paths,t):
    """Only names already visible on this step. Do not imply a per-file author."""
    if not paths:return ''
    if len(paths)>1:return t(f'本步 {len(paths)} 个文件',f'{len(paths)} files in step',f'本步 {len(paths)} 個檔案')
    name=paths[0].rsplit('/',1)[-1]
    return name if len(name)<=42 else name[:23]+'…'+name[-16:]

def roster(turns,notes,t,names,model_label,client,check_labels):
    """Bind immutable display inputs once, then aggregate each version separately."""
    def identity(source,mode,launcher,model):
        prefix=client(source,mode if mode not in ('subagent','terminal-child','declared-child') else None,launcher,t,names)
        return prefix+' · '+model_label(model,t)

    def describe(batch,first,tests):
        rows={}
        def add(n,kind,title,evidence,activity,ident='',separate='',label='',detail='',proof=''):
            row=rows.setdefault((kind,title,ident,separate,label),dict(title=title,role=kind,id=ident,
                role_text=label or t(*LABELS[kind]),label=turns[ident]['label'] if ident else '',facts=[],jobs=collections.defaultdict(list)))
            if proof:
                row['coverage']=proof if row.get('coverage',proof)==proof else 'partial'
            if evidence and evidence not in row['facts']:row['facts'].append(evidence)
            numbers=row['jobs'][activity,detail]
            if not numbers or n!=numbers[-1]:numbers.append(n)
        for n,e in enumerate(batch,first):
            source=e['source']
            key=e['round']
            paths=[f[2:] for f in e['files']]
            hints=e.get('candidate_files',{})
            if len(paths)==1 and e.get('candidate_session'):hints={paths[0]:e['candidate_session']}
            claims=notes.get(e['commit'],[])
            if source in ('note','request','backup','git','baseline'):continue
            if not e.get('unconfirmed') and source in names and source!='external':
                turn=turns.get(key)
                tag=key if turn and turn['source']==source else ''
                kind=turn['role'] if tag else 'unknown'
                title=identity(source,e.get('client_mode') or e.get('mode'),e.get('local_launcher'),e.get('step_model') or e.get('reported_model'))
                note=e.get('model_note')
                if note and not note['reported'] and (value:=note['value'] or note.get('inherited')):
                    kind_text=t('本机补填','Local label','本機補填') if note['value'] else t('本轮沿用','Turn label','本輪沿用')
                    title=identity(source,e.get('client_mode') or e.get('mode'),e.get('local_launcher'),value)+' · '+kind_text
                evidence=t('工具触发，可能合并其他改动','Tool trigger. Edits may overlap.','工具觸發，可能合併其他改動') if e['files'] else ''
                if e.get('edge')=='unresolved':evidence=t('上级未核实','Parent unverified','上層未核實')
                elif e.get('confidence')=='inferred':evidence=t('仅有候选上级','Possible parent only','僅有候選上層')
                if e.get('step_model') and e.get('reported_model') in ('multiple','partial'):
                    evidence=' · '.join(filter(None,(t('本步上报','Step report','本步回報'),evidence)))
                test=tests.get(n)
                detail=', '.join(check_labels(test['command'])) if test else files_hint(paths,t)
                if 'child_exit' in e:detail=e['child_command']+' exit='+str(e['child_exit'])
                if test and test['evidence']!='observed':
                    notice=t('仅为命令结果','Command result only','僅為指令結果')
                    evidence=' · '.join(filter(None,(evidence,notice)))
                add(n,kind,title,evidence,work(e,test),tag,detail=detail)
            elif not (any(hints.values()) or claims) and paths and source=='filesystem':
                conflict=e.get('candidate_conflict') or None in e.get('candidate_files',{}).values()
                evidence=t('多条线索冲突','Conflicting evidence','多條線索衝突') if conflict else t('缺少可核对的工具回执','No verified tool receipt','缺少可核對的工具回條')
                add(n,'unknown',t('文件监听','File watcher','檔案監看'),evidence,'save',detail=files_hint(paths,t))
            groups=collections.defaultdict(list)
            for name,hint in hints.items():
                if not hint:continue
                child=hint.get('role')=='subagent'
                main=hint.get('user_thread') and hint.get('role')=='desktop/IDE'
                kind='child' if child else 'main' if main else 'candidate'
                if hint.get('bound') and not hint.get('model'):
                    title=client(hint['client'],hint.get('role'),hint.get('launcher'),t,names)
                else:title=identity(hint['client'],hint.get('role'),hint.get('launcher'),hint.get('model'))
                groups[hint['session'],kind,title,hint['evidence'],hint.get('model_candidate')].append(name)
            for (session,kind,title,why,candidate),matched in groups.items():
                proof=coverage(len(matched) if why=='patch' else 0,len(paths))
                if why=='patch':
                    match=t('补丁匹配','Patch match','補丁相符')
                    basis=t('路径与新增内容相符','Path and added lines match','路徑與新增內容相符')
                else:
                    match=t('仅路径候选','Path only','僅路徑候選')
                    basis=t('未核对内容','Content not verified','未核對內容')
                evidence=match+f" {len(matched)}/{len(paths)} · "+basis
                if candidate:evidence+=' · '+t('本轮候选型号','Candidate model for turn','本輪候選型號')
                add(n,'candidate',title,evidence,'save',separate=session,label=t(*LABELS[kind]),
                    detail=files_hint(matched,t),proof=proof)
            for claim in claims:
                title=names.get(claim['client'],t('未标客户端','Unspecified client','未標用戶端'))
                title+=' · '+model_label(claim['model'] if claim['model']!='unknown' else '',t)
                label={'subagent':'child','main':'main'}.get(claim['role'],'reported')
                add(n,'reported',title,t('模型自行标注','Self-reported','模型自行標註'),'note',label=t(*LABELS[label]))
        for row in rows.values():
            row['evidence']=' · '.join(row.pop('facts'))
            parts=[]
            for (action,detail),nums in row.pop('jobs').items():
                ranges=spans(nums)
                label=t(*WORK[action])+' '+intervals(ranges[:3])+(' …' if len(ranges)>3 else '')
                parts.append(label+('  '+detail if detail else ''))
            row['work']='  ·  '.join(parts)
        return list(rows.values())
    return describe
