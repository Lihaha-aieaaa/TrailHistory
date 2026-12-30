"""Evidence from the retained index. No scoring, session reads or sharing decisions."""
import argparse,collections,json

FORMAT='trailhistory.quality/1'
GAPS=('request_missing','partial_request','ambiguous_request','patch_omitted','reply_unverified','reference_missing','uncertain_link','reconstructed',
      'interleaved','check_missing','check_uncertain','changed_after_check','partial_capture')
FLAGS=('prompt','source','original_not_reviewed','other_tasks','unassigned','reconstructed')

PROMPTS={
    'stored':('已留存提示词','Prompt saved','已留存提示詞'),
    'masked':('提示词已局部遮盖后留存','Masked prompt saved','提示詞已局部遮蓋後留存'),
    'disabled':('提示词留存已关闭','Prompt capture off','提示詞留存已關閉'),
    'opt_out':('按要求跳过提示词','Skipped by request','依要求略過提示詞'),
    'private':('隐私内容，已跳过提示词','Private content. Prompt skipped','隱私內容，已略過提示詞'),
    'credential':('疑似凭据，已跳过提示词','Possible credentials. Prompt skipped','疑似憑證，已略過提示詞'),
    'context':('含系统信息或图片，已跳过提示词','System context or image. Prompt skipped','含系統資訊或圖片，已略過提示詞'),
    'scanner_unavailable':('扫描器不可用，已跳过提示词','Scanner unavailable. Prompt skipped','掃描器無法使用，已略過提示詞'),
    'child':('子任务未单独留存提示词','No separate child prompt','子工作未單獨留存提示詞'),
    'unavailable':('未收到可留存的提示词','No prompt available to save','未收到可留存的提示詞'),
    'too_long':('提示词过长，已跳过','Prompt too long. Skipped','提示詞過長，已略過')}
PARTIAL=('部分快照','Partial snapshot','部分快照')

def prompt_reason(event):
    reason=event.get('prompt_reason')
    if not isinstance(reason,str) or reason not in PROMPTS:return
    # A retained turn can outlive its original prompt step after cleanup.
    if reason in ('stored','masked') and event['action']!='prompt':return
    return reason

def check_kind(test):
    # Task feedback reports raw command exits even when the version was
    # partially captured. The capture gap separately prevents repair claims.
    if (test['evidence']!='observed' or type(test['exit_code']) is not int
            or test['result'] not in ('passed','failed','unknown')):return 'unclear'
    return 'nonzero' if test['exit_code'] else 'zero'

def assess(events,data,groups):
    checks={t['step']:t for v in data['versions'] for t in v['tests']}
    parented={row['round'] for row in data['collaboration']['rounds'] if row.get('parent')}
    rows=[]
    for task in groups['tasks']:
        requests={};replies={};references={}
        nonzero=[];zero=[];unclear=[];rechecks=[]
        failures={}
        changed=checked=previous=0
        partial=False
        last_exit=None
        for n in task['steps']:
            e=events[n-1]
            if failures and any(events[i]['source']!='background' for i in range(previous,n-1)):failures.clear()
            previous=n
            turn=e['round']
            if e['action']=='prompt':requests[turn]=requests.get(turn,0)+1
            if e.get('reply_observed') is True:replies[turn]=None
            if e.get('original_indexed') is True:references[turn]=None
            if e['files']:changed=n
            # A change is only attributable to this interval if both ends were captured.
            incomplete=e.get('capture')=='partial' or e.get('parent_capture')=='partial'
            partial=partial or incomplete
            gap=e.get('patch_omitted') or incomplete
            if gap:failures.clear()
            test=checks.get(n)
            if not test:continue
            label=test['command']
            # A command *label* may omit arguments. Only expose the pattern, not a verdict.
            if check_kind(test)=='unclear':
                unclear.append(n)
                last_exit=None
                failures.clear()
                continue
            checked=n
            last_exit=test['exit_code']
            if last_exit:
                nonzero.append(n)
                if label and not gap:failures[label]=n
            else:
                zero.append(n)
                failed=failures.pop(label,None)
                if (failed and failed<changed<n and events[failed-1]['tree']!=e['tree']
                        and events[changed-1]['tree']==e['tree']):
                    rechecks.append(dict(failed=failed,changed=changed,passed=n))
        gaps=[];flags=['original_not_reviewed']
        if requests:flags.append('prompt')
        else:gaps.append('request_missing')
        if requests and any(t not in requests and t not in parented for t in task['rounds']):gaps.append('partial_request')
        if any(count>1 for count in requests.values()):gaps.append('ambiguous_request')
        if any(events[n-1].get('patch_omitted') for n in task['steps']):gaps.append('patch_omitted')
        if partial:gaps.append('partial_capture')
        if len(replies)!=len(task['rounds']):gaps.append('reply_unverified')
        if len(references)!=len(task['rounds']):gaps.append('reference_missing')
        if task['uncertain']:gaps.append('uncertain_link')
        if task['kind']=='imported':
            gaps.append('reconstructed')
            flags.append('reconstructed')
        if task['interleaved']:gaps.append('interleaved')
        if not checked:gaps.append('check_missing')
        if unclear:gaps.append('check_uncertain')
        if checked and changed>checked:gaps.append('changed_after_check')
        if changed:flags.append('source')
        if len(groups['tasks'])>1 or groups['hidden']:flags.append('other_tasks')
        if groups['unassigned']:flags.append('unassigned')
        rows.append(dict(id=task['id'],feedback=dict(nonzero=nonzero,zero=zero,unclear=unclear,rechecks=rechecks),
            evidence=dict(requests=list(requests),replies=list(replies),references=list(references),
                          last_exit=last_exit,gaps=gaps),
            privacy=dict(status='manual_review_required',reviewed=False,flags=flags)))
    return dict(format=FORMAT,tasks=rows,unassigned_steps=len(groups['unassigned']),hidden_steps=len(groups['hidden']))

def review_index(r):
    """Read the bounded job index only. Never recover jobs, open copies or verify receipts here."""
    jobs=r.extension('redactions')
    try:
        state=jobs.read(r)
        if state.get('damaged'):return None
        if not state['results'] and not state['job'] and not state['pending']:return {}
        if state.get('generation',0)!=r.extension('share').generation(r):return None
        latest={}
        # Results are newest first. Their status is historical, not evidence about the current files.
        for item in state['results']:
            status=item['state']
            if status in ('sent','ready','blocked','local') and not jobs.valid_folder(item):status='unknown'
            latest.setdefault(item['round'],status)
        for item in state['pending'].values():latest[item['round']]='pending'
        if state['job']:latest[state['job']['round']]='pending'
        return latest
    except (OSError,TypeError,ValueError,RecursionError,AttributeError):return None

def blocked_turns(links):
    """A recorded veto covers the original session, even across multiple task labels."""
    blocked={k for k,row in links.items() if row.get('share_blocked') is True}
    if blocked:
        def identity(row):
            agent,sid=row.get('agent'),row.get('session')
            if isinstance(agent,str) and agent and isinstance(sid,str) and sid:return agent,sid
        sessions={identity(links[k]) for k in blocked}-{None}
        blocked.update(k for k,row in links.items() if identity(row) in sessions)
    return blocked

def review_text(turns,index,withheld,t):
    statuses={
        'ready':('已清洗，待复核','Redaction recorded, awaiting review','已清理，待複核'),
        'local':('已清洗，仅本机','Redacted for local review only','已清理，僅本機'),
        'blocked':('清洗后已拦截','Blocked after redaction','清理後已攔截'),
        'sent':('有私有草稿发送记录','Draft send recorded','有私人草稿傳送記錄'),
        'pending':('清洗尚未完成','Redaction pending','清理尚未完成'),
        'failed':('清洗失败','Redaction failed','清理失敗'),
        'check_sent':('发送状态待核对','Delivery unconfirmed','傳送狀態待核對')}
    if not turns:summary=t('未关联原始会话，清洗状态未知','No original linked. Redaction unknown','未關聯原始對話，清理狀態未知')
    elif index is None:summary=t('清洗记录不可用','Redaction index unavailable','清理記錄無法使用')
    else:
        counts=collections.Counter(t(*statuses.get(index[k],('状态未知','Status unknown','狀態未知')))
                                   for k in turns if k in index)
        summary=' · '.join(f'{key} × {n}' for key,n in counts.items()) or t(
            '未见对应清洗记录','No matching redaction record','未見對應清理記錄')
    note=t('人工复核未确认，未核验发送回执。','Manual review unverified. Delivery receipts unchecked.',
           '人工複核未確認，未核驗傳送回條。')
    if withheld:
        return t('包含已禁止分享的会话。','Sharing blocked for one or more sessions.','包含已禁止分享的對話。')+'\n'+summary+'\n'+note
    return summary+'\n'+note+t('分享前请核对原会话与附件。',' Review the original and attachments before sharing.',
                              '分享前請核對原始對話與附件。')

def call_text(keys,turns,attempts,links,failures,t):
    edges={'call':('跨客户端调用','Cross-client calls','跨用戶端呼叫'),
           'native':('原生子代理','Native subagents','原生子代理'),
           'declared':('指定接力','Declared handoffs','指定接力')}
    pairs=collections.defaultdict(list)
    uncertain=0
    for k in keys:
        row=turns.get(k)
        if not row:continue
        parent=turns.get(row['parent'])
        if parent and row['edge'] in edges:pairs[row['edge']].append(parent['label']+' → '+row['label'])
        elif row['edge']!='root':uncertain+=1
    lines=[]
    for kind,items in pairs.items():
        lines.append(t(*edges[kind])+f' {len(items)}  ·  '+', '.join(items[:3])+(' …' if len(items)>3 else ''))
    if uncertain:lines.append(t('未确认关联','Unconfirmed links','未確認關聯')+f' {uncertain}')
    if not lines:lines.append(t('未见已确认的上下级关系','No confirmed parent links','未見已確認的上下層關係'))
    items=[item for k in keys for item in attempts.get(k,())]
    incomplete=any(links.get(k,{}).get('attempts_truncated') for k in keys)
    if not items:lines.append(t('未见调用回执','No call receipts recorded','未見呼叫回條'))
    else:
        failed=sum(item['state'] in failures for item in items)
        retries=[item for item in items if item['retry_of']]
        succeeded=sum(item['state']=='ok' and item['exit_code']==0 and bool(item['child']) for item in retries)
        lines.append(t('调用失败','Failed calls','呼叫失敗')+f' {failed} · '+
                     t('明确重试','Explicit retries','明確重試')+f' {len(retries)} · '+
                     t('已确认重试成功','Retry successes','已確認重試成功')+f' {succeeded}')
        unknown=sum(item['state'] not in failures and
                    (item['state']!='ok' or item['exit_code']!=0 or not item['child']) for item in items)
        if unknown:lines.append(t('调用结果或子会话未确认','Outcome or child unconfirmed','呼叫結果或子對話未確認')+f' {unknown}')
    if incomplete:lines.append(t('部分调用回执已省略','Some call receipts omitted','部分呼叫回條已省略'))
    return '\n'.join(lines)

def check_text(feedback,gaps,receipts,t):
    lines=[]
    if any(feedback.values()):
        lines.append(' · '.join(t(*label)+f' {len(feedback[key])}' for key,label in (
            ('nonzero',('非零退出','Nonzero exits','非零結束')),('zero',('零退出','Zero exits','零結束')),
            ('unclear',('待核对','Unverified','待核對')))))
        if feedback['nonzero']:
            ids=feedback['nonzero']
            lines.append(t('失败步骤','Failed steps','失敗步驟')+' '+', '.join(f'#{n}' for n in ids[:6])+(' …' if len(ids)>6 else ''))
        cases=feedback['rechecks']
        if cases:
            lines.append(t('同标签复测线索','Same-label rechecks','同標籤複測線索')+f' {len(cases)}  ·  '+
                         ', '.join(f"#{x['failed']} → #{x['changed']} → #{x['passed']}" for x in cases[:3])+
                         (' …' if len(cases)>3 else ''))
            lines.append(t('命令参数和修复效果仍需核对。','Verify the arguments and the fix manually.','指令參數和修正效果仍需核對。'))
    elif not receipts:lines.append(t('未见验证记录','No checks recorded','未見驗證記錄'))
    if receipts:
        lines.append(t('轮次执行回执，未对应到源码版本','Turn receipts, version unverified','輪次執行回條，未對應至原始碼版本')+
                     f' {len(receipts)}  ·  '+', '.join(receipts[:4])+(' …' if len(receipts)>4 else ''))
    if 'changed_after_check' in gaps:
        lines.append(t('验证后源码有变动','Source changed after the check','驗證後原始碼有變動'))
    return '\n'.join(lines)

def replay_text(rows,interleaved,assigned,t):
    lines=[]
    partial=sum(e.get('capture')=='partial' for e in rows)
    base_partial=rows[0].get('parent_capture')=='partial'
    if base_partial:lines.append(t('基线仅部分留档','Partial baseline','基準僅部分留檔'))
    if partial:lines.append(t(*PARTIAL)+f' {partial}/{len(rows)}')
    # An interleaved task can omit a partial predecessor from its own rows.
    if not lines and any(e.get('parent_capture')=='partial' for e in rows):
        lines.append(t('有步骤从部分快照开始','A step starts from a partial snapshot','有步驟從部分快照開始'))
    incomplete=bool(lines)
    if not incomplete:
        if all(e.get('capture')=='complete' for e in rows):
            lines.append(t('范围内快照完整','Snapshots complete within scope','範圍內快照完整'))
        else:lines.append(t('快照完整性未知','Snapshot completeness unknown','快照完整性未知'))
    if not assigned:lines.append(t('未归组，无法判断单任务重放条件','No task grouping to assess replay','未歸組，無法判斷單一工作的重播條件'))
    elif interleaved:lines.append(t('步骤交错，无法单独重放此任务','Interleaved steps prevent isolated replay','步驟交錯，無法單獨重播此工作'))
    elif any(e.get('patch_omitted') for e in rows):lines.append(t('缺少补丁','Missing patches','缺少修補程式'))
    elif not rows[0].get('parent'):lines.append(t('未见更早的基线','No earlier baseline recorded','未見更早的基準'))
    elif incomplete:lines.append(t('仅可重放已留档的源码','Replay covers archived files only','僅可重播已留檔的原始碼'))
    else:lines.append(t('已记录起点和连续步骤','Baseline and contiguous steps recorded','已記錄起點和連續步驟'))
    lines.append(t('重放未核验，运行环境未验证。','Replay unverified. Runtime unverified.','重播未核驗，執行環境未驗證。'))
    return ' · '.join(lines)

def panels(r,events,analysis,groups,turns,attempts,links,t):
    """Local-only presentation keyed by T numbers. A task spanning many versions appears once."""
    result={}
    review=review_index(r) if groups['tasks'] else {}
    blocked=blocked_turns(links)
    failures=r.extension('invocations').FAILURES
    people=r.extension('participants')
    def panel(key,steps,keys,info,interleaved=False):
        rows=[events[n-1] for n in steps]
        sections=[]
        def add(title,text):sections.append(dict(title=t(*title),text=text))
        if info:
            ev=info['evidence']
            total=len(keys)
            source=t('原件索引','Indexed','原件索引')+f" {len(ev['references'])}/{total} · "+t(
                '回复信号','Reply signals','回覆訊號')+f" {len(ev['replies'])}/{total}"
            source+='\n'+t('仅查索引，未打开或核验原会话。','Original unverified. Session contents not read.','僅查索引，未開啟或核驗原始對話。')
            if 'reconstructed' in ev['gaps']:source=t('补录记录','Imported history','補錄記錄')+' · '+source
            add(('原始会话','Original session','原始對話'),source)
            reasons=dict.fromkeys((e['round'],reason) for e in rows if (reason:=prompt_reason(e)))
            counts=collections.Counter(reason for _,reason in reasons)
            prompt=t('有提示词的轮次','Turns with prompts','有提示詞的輪次')+f" {len(ev['requests'])}/{total}"
            for reason,n in counts.items():
                if reason!='stored':prompt+='\n'+t(*PROMPTS[reason])+f' × {n}'
            if not counts and not ev['requests']:
                prompt+=' · '+t('原因未知','Reason unknown','原因未知')
            if 'ambiguous_request' in ev['gaps']:
                prompt+='\n'+t('同轮有多条提示词','Multiple prompts in one turn','同輪有多條提示詞')
            add(('提示词留存','Prompt capture','提示詞留存'),prompt)
            add(('调用关系','Call relationships','呼叫關係'),call_text(keys,turns,attempts,links,failures,t))
            feedback=info['feedback']
            gaps=ev['gaps']
        else:
            add(('原始会话','Original session','原始對話'),t('未关联到任务，无法确认原始会话和调用关系。',
                'No task link. Original session and calls unconfirmed.','未關聯到工作，無法確認原始對話和呼叫關係。'))
            # Unassigned steps can have real exits. There is no basis to connect them as a retry.
            unknown=set(steps)
            feedback=dict(nonzero=[],zero=[],unclear=[],rechecks=[])
            gaps=[]
            for version in analysis['versions']:
                for test in version['tests']:
                    if test['step'] in unknown:feedback[check_kind(test)].append(test['step'])
        receipts=[f"#{n} exit={e['child_exit']}" for n,e in zip(steps,rows) if 'child_exit' in e]
        add(('验证与复测','Checks and rechecks','驗證與複測'),check_text(feedback,gaps,receipts,t))
        add(('离线重放','Offline replay','離線重播'),replay_text(rows,interleaved,bool(info),t))
        withheld=not blocked.isdisjoint(keys)
        add(('隐私复核','Privacy review','隱私複核'),review_text(keys,review,withheld,t))
        heading=key if info else t('全部未关联步骤','Unassigned steps','所有未關聯步驟')+f' {len(steps)}'
        heading+='   ·   '+(t('禁止分享','Sharing blocked','禁止分享') if withheld else
                            t('需人工复核','Manual review needed','需人工複核'))
        if info:
            heading+='   ·   '+t(f'{len(steps)} 步','1 step' if len(steps)==1 else f'{len(steps)} steps',f'{len(steps)} 步')
            spans=people.spans(steps)
            heading+='   ·   '+people.intervals(spans[:3])+(' …' if len(spans)>3 else '')
        result[key]=dict(title=heading,sections=sections)
    assessment=assess(events,analysis,groups)
    for i,(task,info) in enumerate(zip(groups['tasks'],assessment['tasks']),1):
        panel(f'T{i:02}',task['steps'],task['rounds'],info,task['interleaved'])
    if groups['unassigned']:panel('unassigned',groups['unassigned'],[],None)
    return result

def schema():
    def obj(**fields):
        return dict(type='object',properties=fields,required=list(fields),additionalProperties=False)
    def array(item):return dict(type='array',items=item)
    number=dict(type='integer',minimum=1)
    count=dict(type='integer',minimum=0)
    turns=array(dict(type='string',pattern='^[0-9a-f]{10}$'))
    event=obj(failed=number,changed=number,passed=number)
    task=obj(id=dict(type='string',pattern='^(label|session|round|imported)-[a-zA-Z0-9_-]{1,24}$'),
             feedback=obj(nonzero=array(number),zero=array(number),unclear=array(number),rechecks=array(event)),
             evidence=obj(requests=turns,replies=turns,references=turns,last_exit=dict(type=['integer','null']),
                          gaps=array(dict(enum=list(GAPS)))),
             privacy=obj(status=dict(const='manual_review_required'),reviewed=dict(const=False),
                         flags=array(dict(enum=list(FLAGS)))))
    return {'$schema':'https://json-schema.org/draft/2020-12/schema',
            **obj(format=dict(const=FORMAT),tasks=array(task),unassigned_steps=count,hidden_steps=count)}

def export(path,data):
    for name,doc in [('quality.json',data),('quality.schema.json',schema())]:
        (path/name).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def main(r,argv):
    parser=argparse.ArgumentParser(prog='quality',allow_abbrev=False)
    parser.add_argument('--json',action='store_true')
    args=parser.parse_args(argv)
    with r.lock('capture.lock'):events=r.extension('report').history(r)
    data=r.extension('versions').analyze(events,r.extension('adapters').CLIENTS)
    groups=r.extension('tasks').analyze(events,data['collaboration'])
    result=assess(events,data,groups)
    if args.json:return print(json.dumps(result,ensure_ascii=False))
    for task in result['tasks']:
        print(task['id'],'rechecks',len(task['feedback']['rechecks']),'gaps',','.join(task['evidence']['gaps']) or '-',
              'privacy',task['privacy']['status'])
    print('Unassigned',result['unassigned_steps'])
