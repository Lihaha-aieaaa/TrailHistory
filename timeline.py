"""One self-contained offline view. Project strings are escaped markup, never program text."""
import base64,hashlib,html,json

esc=html.escape
NAMES={'external':'外部工具','codex':'Codex','deepseek':'DeepSeek','claude':'Claude','kimi':'Kimi','zcode':'ZCode','gemini':'Gemini',
       'background':'Codex 后台',
       'opencode':'OpenCode','antigravity':'Antigravity','filesystem':'文件监听','other':'其他任务','manual':'手动',
       'git':'Git 补录','note':'说明','request':'需求补录','backup':'历史备份'}
ACTIONS={'boundary':'清理衔接点','delegation-pending':'上游未确认','prompt':'收到需求','subagent':'子代理事件','test':'验证',
         'suggestion':'后台跟进建议',
         'edit':'编辑','shell':'终端改动','change':'文件变化','checkpoint':'检查点','gap':'其他任务 · 已隐藏'}
EDGES={'root':'主会话','unknown':'角色未确认','call':'跨客户端调用','native':'原生子代理','declared':'指定接力',
       'candidate':'候选上游 · 未合并','unresolved':'上游未确认'}
OUTCOME={'passed':'退出成功','failed':'退出失败','unknown':'结果未知','tool_error':'工具错误','sandbox_unavailable':'沙箱受阻',
         'success':'CI 成功','failure':'CI 失败','timed_out':'CI 超时','cancelled':'CI 取消','skipped':'CI 跳过',
         'neutral':'CI 中立','action_required':'CI 需处理','stale':'CI 过期','startup_failure':'CI 未启动'}
BASIS={'reported':'工具自报 · 未确认执行','observed':'结束时观察到此版','concurrent_change':'同时有改动 · 待核对',
       'delayed':'延迟送达 · 待核对','compound':'复合命令 · 仅外层退出码'}
TONES={'success':'ok','passed':'ok','failure':'bad','failed':'bad','timed_out':'bad','startup_failure':'bad'}

def label(source):return esc(NAMES.get(source,source))

def item_state(check):
    if check['evidence']!='observed':return 'warn'
    return TONES.get(check['result'],'warn')

def check_card(test):
    n=test['step']
    state=item_state(test)
    code=test['exit_code']
    tag='exit '+str(code) if code is not None else 'exit ?'
    basis=BASIS[test['evidence']]
    if code is not None and test['result']=='unknown' and test['evidence']=='observed':basis='待核对'
    failed=' data-failed' if test['result']=='failed' else ''
    return (f'<button class="check {state}" data-jump="{n}" data-ref="{n}"{failed}>'
            f'<span><strong data-value>{esc(test["command"] or "验证命令")}</strong>　<code>{tag}</code></span>'
            f'<b>{OUTCOME[test["result"]]}</b><small>#{n:02} · {label(test["source"])} · {basis}</small></button>')

def checks(versions,actions):
    parts=['<div id="checks">']
    for number,v in reversed(list(enumerate(versions,1))):
        ci=[run for run in actions.get(v['tree'],[]) if number==run['versions'][-1]]
        if not (v['tests'] or ci):continue
        parts.append(f'<div class="batch" data-v="{number}"><h3>V{number:02}　<code>{v["tree"][:10]}</code></h3>')
        parts.extend(check_card(t) for t in v['tests'])
        for run in ci:
            state=TONES.get(run['result'],'warn')
            ids=','.join(map(str,run['versions']))
            names=' / '.join(f'V{i:02}' for i in run['versions'])
            parts.append(f'<div class="check {state} ci" data-versions="{ids}"><span>GitHub Actions</span><b>{OUTCOME[run["result"]]}</b>'
                         f'<small>{names} · 同一源码树 · 运行 {run["run_ref"][:8]} · 尝试 {run["attempt"]}</small></div>')
        parts.append('</div>')
    parts.append('</div><p class="empty" hidden id="no-checks">当前范围暂无可关联的验证记录。</p>')
    return ''.join(parts)

def step_pills(steps):
    return ''.join(f'<button class="num" data-jump="{n}" data-ref="{n}">#{n:02}</button>' for n in steps)

def connections(graph):
    turns={x['round']:x for x in graph['rounds']}
    rows=[]
    for row in graph['rounds']:
        parent=turns.get(row['parent'])
        edge=row['edge']
        if not parent and edge in ('root','unknown'):continue
        before=''
        if parent:
            before=f'<button class="jump" data-jump="{parent["steps"][0]}">{label(parent["source"])} <code>{parent["round"][:6]}</code></button><span class="arrow">→</span>'
        rows.append(f'<div class="link" data-refs="{",".join(map(str,row["steps"]))}"><div>{before}<b>{label(row["source"])}</b> '
                    f'<code>{row["round"][:6]}</code>　<span class="badge {edge}">{EDGES[edge]}</span></div>'
                    f'<div>{step_pills(row["steps"])}</div></div>')
    if not rows:rows.append('<p class="empty">没有可确认的接力或候选关系。</p>')
    for row in graph['overlap']:
        rows.append(f'<div class="link" data-refs="{",".join(map(str,row["steps"]))}"><div><code>{esc(row["file"])}</code> · '
                    + ' / '.join(map(label,row['clients']))+'　<span class="badge">同文件 · 作者未确认</span></div>'
                    f'<div>{step_pills(row["steps"])}</div></div>')
    return ''.join(rows)

def activity(events,data):
    graph=data['collaboration']
    parts=[]
    actors=list(dict.fromkeys(e['source'] for e in events if not e.get('unconfirmed') and e['source']!='background'))
    if not actors:return '<p class="empty">暂无可显示的步骤。</p>'
    order={key:i for i,key in enumerate(actors)}
    parts.append(f'<div class="matrix" style="--steps:{len(events)}">')
    parts.append('<span class="corner">采集顺序 →</span>')
    for n,e in enumerate(events,1):
        parts.append(f'<span class="axis" data-ref="{n}" style="grid-column:{n+1};grid-row:1">{n:02}</span>')
    for agent,row in order.items():
        parts.append(f'<button class="lane" data-agent="{esc(agent)}" style="grid-row:{row+2}">{label(agent)}</button>')
    for n,e in enumerate(events,1):
        if e.get('unconfirmed') or e['source']=='background':continue
        row=order[e['source']]
        desc=ACTIONS.get(e['action'],'其他事件')
        cells='edit' if e['files'] else 'event'
        if e['action']=='test':cells+=' test'
        title=f'#{n:02} · {label(e["source"])} · {esc(desc)} · {len(e["files"])} 个文件'
        parts.append(f'<button class="dot {cells}" style="grid-column:{n+1};grid-row:{row+2}" data-ref="{n}" data-jump="{n}" '
                     f'aria-label="{title}" title="{title}"></button>')
    parts.append('</div><div id="relations">'+connections(graph)+'</div>')
    return ''.join(parts)

def version_select(data):
    options=['<option value="">全部版本</option>']
    bars=[]
    ci={n:runs for runs in data['actions'].values() if runs for n in runs[0]['versions']}
    for i,v in enumerate(data['versions'],1):
        tags=' · 补录' if v['reconstructed'] else ''
        if v['uncertain_steps']:tags+=' · 有缺口'
        runs=ci.get(i,[])
        tones={item_state(x) for x in v['tests']}|{TONES.get(x['result'],'warn') for x in runs}
        tone=next((t for t in ('bad','warn','ok') if t in tones),'blank')
        status={'bad':'有失败','ok':'有成功记录','warn':'待核对','blank':'无结果'}[tone]
        title=f'V{i:02} · 步骤 {v["first"]}–{v["last"]} · {v["tree"][:10]} · {status}{tags}'
        options.append(f'<option value="{i}">{title}</option>')
        bars.append(f'<button class="segment {tone}" data-select="{i}" title="{title}" aria-label="{title}" aria-pressed="false">V{i:02}</button>')
    return ('<select id="version" aria-label="源码版本">'+''.join(options)+'</select>',
            '<div class="strip" aria-label="选择版本">'+''.join(bars)+'</div>')

def task_controls(data):
    labels={'session':'会话任务','round':'独立轮次','label':'指定任务','imported':'补录条目'}
    items=['<option value="">全部任务</option>']
    summary=[]
    for i,task in enumerate(data['tasks'],1):
        tag=esc(task['id'])
        clients=' / '.join(label(c) for c in task['clients'])
        state=(' · 交错' if task['interleaved'] else '')+(' · 待核对' if task['uncertain'] else '')
        name=labels[task['kind']]+' '+(esc(task['id'][6:]) if task['kind']=='label' else f'T{i:02}')
        items.append(f'<option value="{tag}">{name} · {clients or "补录"} · {len(task["steps"])} 步{state}</option>')
        summary.append(f'<button class="task-card" data-task-select="{tag}" aria-pressed="false">'
                       f'<b>{name}</b><span>{clients or "补录"}{state}</span>'
                       f'<small>#{task["steps"][0]:02}–#{task["steps"][-1]:02} · {task["changes"]} 步源码改动 · {task["tests"]} 次验证</small>'
                       f'<code>{tag}</code></button>')
    if data['unassigned']:items.append(f'<option value="unassigned">未关联 · {len(data["unassigned"])} 步</option>')
    if data['hidden']:items.append(f'<option value="hidden">其他任务 · 已隐藏 · {len(data["hidden"])} 步</option>')
    select='<select id="task" aria-label="任务">'+''.join(items)+'</select>'
    return select,''.join(summary)

def diagnostics(data,obj,tasks,graph):
    gaps=dict(partial_request='部分主轮次缺少提示词',ambiguous_request='同轮多条提示词',patch_omitted='已省略共享文件补丁',
              request_missing='没有留存需求',reply_unverified='部分回复未知',reference_missing='缺少原件索引',
              uncertain_link='关联待核对',reconstructed='补录',interleaved='有交错步骤',
              check_missing='缺少明确退出码',check_uncertain='有不确定结果',changed_after_check='验证后又修改了源码',
              partial_capture='部分快照')
    flags=dict(prompt='需求原文',source='源码和补丁',other_tasks='其他任务',unassigned='未关联步骤',reconstructed='补录来源')
    rows=data['tasks']
    patterns=sum(len(t['feedback']['rechecks']) for t in rows)
    pending=sum(bool(t['evidence']['gaps']) for t in rows)
    turns={row['round']:row for row in graph['rounds']}
    def block(key,a,b,c,keys):
        linked=sum(bool(turns[k]['parent']) for k in keys if k in turns)
        uncertain=sum(turns[k]['edge'] in ('candidate','unresolved','unknown') for k in keys if k in turns)
        return (f'<div class="dimensions" data-quality="{esc(key)}"'+(' hidden' if key else '')+'>'
                f'<div><b>反馈线索</b>{a}</div><div><b>证据完整度</b>{b}</div>'
                f'<div><b>调用关系</b>已确认关联 {linked} · 关联待核对 {uncertain}<small>本报告不含调用重试回执。</small></div>'
                f'<div><b>隐私复核</b>{c}</div></div>')
    indexed=sum(len(task['evidence']['references']) for task in rows)
    failed=sum(len(task['feedback']['nonzero']) for task in rows)
    panels=[block('',f'非零退出 {failed} · {patterns} 组失败后复测',
                  f'原件索引 {indexed}<small>有待核对项的任务 · {pending}</small>',
                  '需人工检查原会话与附件',turns)]
    for task,group in zip(rows,tasks['tasks']):
        info=task['feedback'];ev=task['evidence']
        checks=''.join(f'<code>#{n["failed"]} → #{n["changed"]} → #{n["passed"]}</code>' for n in info['rechecks'])
        counts=f'非零退出 {len(info["nonzero"])} · 零退出 {len(info["zero"])} · 待核对 {len(info["unclear"])}'
        evidence=f'需求记录 {len(ev["requests"])} · 回复信号 {len(ev["replies"])} · 原件索引 {len(ev["references"])}'
        gaps_text=' · '.join(gaps[k] for k in ev['gaps']) or '已有各项信号，内容待核对'
        review=' · '.join(flags[k] for k in task['privacy']['flags'] if k in flags)
        panels.append(block(task['id'],counts+checks,evidence+f'<small>{gaps_text}</small>',
                            f'需人工检查原会话与附件<small>{review}</small>',group['rounds']))
    package='已包含受监控源码与补丁' if obj.get('source_replay') else '未包含重放包'
    if obj.get('base_capture')=='partial':package+=' · 基线仅部分留档'
    partial=len(obj.get('partial_steps',()))
    if partial:package+=f' · 部分快照 {partial}'
    return ('<section class="panel" id="quality"><h2>会话诊断</h2>'
            '<p class="muted">仅随任务选择变化。复测指同标签命令非零退出、源码变化、再零退出，参数和修复效果仍需核对。</p>'
            +''.join(panels)+'<p id="no-quality" hidden>没有可归组的会话证据</p>'
            f'<p><b>离线重放</b> · {package} · 运行环境未验证</p>'
            '<small>未核验原件。回复只记录是否收到信号。未读取原会话，未判定可以公开。</small></section>')

def articles(events,data,task_data,*,local=False):
    selected={n:t['id'] for t in task_data['tasks'] for n in t['steps']}
    turns={t['round']:t for t in data['collaboration']['rounds']}
    parts=[]
    def run_key(e):
        if (e['round']!='local' and e['files'] and not e.get('unconfirmed')
                and e['action'] in ('edit','shell','tool','checkpoint')):
            return e['trigger'],e['round']
    end=0;fold=False
    version=0
    for n,e in enumerate(events,1):
        if n==1 or e['tree']!=events[n-2]['tree']:version+=1
        if n>end:
            key=run_key(e)
            end=n
            while key and end<len(events) and run_key(events[end])==key:end+=1
            fold=end>n
            if fold:
                count=len({f.split('\t',1)[-1] for item in events[n-1:end] for f in item['files']})
                parts.append(f'<details><summary>{label(key[0])} 触发 · 轮次 {esc(key[1])} · {end-n+1} 步连续改动 · {count} 个文件 · 作者未确认</summary>')
        original='' if e['action'] in ACTIONS else ' data-value'
        action=ACTIONS.get(e['action'],e['action'])
        turn=turns.get(e['round'])
        mode=EDGES[turn['edge']] if turn else '触发来源'
        if e['mode']=='subagent' and mode in ('角色未确认','上游未确认'):mode='子代理 · 上游未确认'
        edge=turn['edge'] if turn else ''
        if e['action']=='delegation-pending' and edge in ('call','native'):action=ACTIONS['subagent']
        kind='test' if e['action']=='test' else ('agent' if edge in ('call','native','declared') else 'hint' if edge in ('candidate','unresolved') else 'other')
        candidate=e.get('candidate_session') if local else None
        conflict=local and e.get('candidate_conflict')
        file_hints=e.get('candidate_files',{}) if local else {}
        if candidate or conflict or file_hints:kind='hint'
        changed=' data-change' if e['files'] else ''
        source=esc(e['source'])
        task_id=esc(selected.get(n,'hidden' if e.get('unconfirmed') else 'unassigned'))
        if source=='background':task_id='background'
        parts.append(f'<article id="s{n}" tabindex="-1" data-step="{n}" data-task="{task_id}" data-kind="{kind}" data-version="{version}" data-source="{source}"{changed}>'
                     f'<div><small>#{n:02} · V{version:02}　<time>{esc(e["utc"])}</time></small><h3>{label(e["source"])}　<span class="role">{mode}</span></h3>')
        if e.get('session'):parts.append(f'<small>会话 {esc(e["session"])}</small>')
        if candidate:
            reason={'patch':'补丁内容重合','file':'文件路径相符','directory':'工作目录相符'}[candidate['evidence']]
            parts.append(f'<small class="badge candidate">本地候选 · {label(candidate["client"])} <code>{esc(candidate["session"])}</code> · {reason}</small>')
        elif conflict:parts.append('<small class="badge candidate">多个候选会话，未确定关联</small>')
        possible=source=='filesystem' and candidate and candidate['client']=='codex'
        if local and (source=='codex' or possible):
            prefix='候选会话 · ' if possible else ''
            role={'cli':'CLI 主会话','subagent':'原生子会话'}.get(e.get('local_role'))
            if role:parts.append(f'<small>{prefix}{role}</small>')
            if e.get('local_launcher')=='antigravity':
                parts.append(f'<small class="badge candidate">{prefix}Antigravity → Codex CLI · 进程来源 · 轮次未确认</small>')
        if local and edge=='candidate':
            upstream=turns.get(e.get('candidate_parent_round'))
            if upstream and upstream is not turn:
                first=upstream['steps'][0]
                parts.append(f'<button class="jump badge candidate" data-jump="{first}">候选上游 · {label(upstream["source"])} #{first:02} ↗</button>')
        if e.get('trace'):parts.append(f'<small>协作链 {esc(e["trace"])}</small>')
        if turn and turn['parent']:parts.append(f'<small>上级轮次 {esc(turn["parent"])}</small>')
        parts.append(f'</div><div><b{original}>{esc(action)}</b>　<code>{e["commit"][:12]} · {esc(e["round"])}</code>')
        if e.get('task'):parts.append('<p>任务　<code>'+esc(e['task'])+'</code></p>')
        if e.get('bulk_removed'):parts.append(f'<p class="warn">批量删除 · {int(e["bulk_removed"])} 个文件已删除或移出记录范围</p>')
        if e.get('moved_count'):parts.append(f'<p>疑似移动 · {int(e["moved_count"])} 个文件内容和权限相同</p>')
        if e.get('capture')=='partial':parts.append('<p class="warn">部分快照</p>')
        elif e.get('parent_capture')=='partial':parts.append('<p class="warn">上一步仅部分留档</p>')
        if e.get('result'):
            parts.append('<p><code>'+esc(e['result'])+'</code></p>')
            if e['files']:parts.append('<p>同时观察到源码变化，测试对应版本待核对。</p>')
        if e['files']:parts.append('<p class="muted">仅记录触发来源 · 实际修改作者未确认</p>')
        for f in e['files']:
            parts.append('<p><code class="file">'+esc(f)+'</code></p>')
            name=f.partition('\t')[2]
            if name not in file_hints:continue
            hint=file_hints[name]
            if hint is None:
                parts.append('<small class="badge candidate">多个候选会话，未确定关联</small>')
                continue
            text=[label(hint['client']),'<code>'+esc(hint['session'])+'</code>']
            role={'cli':'CLI 主会话','subagent':'原生子会话'}.get(hint.get('role'))
            if role:text.append(role)
            if hint.get('launcher')=='antigravity':text.append('Antigravity → Codex CLI · 进程来源 · 轮次未确认')
            parts.append('<small class="badge candidate">本地候选 · '+' · '.join(text)+' · 补丁内容重合</small>')
        if e.get('patch_omitted'):parts.append('<p>与其他任务共用文件，已省略包含上下文的补丁。</p>')
        if e.get('patch'):parts.append(f'<a href="{esc(e["patch"])}">查看这一步的补丁 ↗</a>')
        parts.append('</div></article>')
        if fold and n==end:parts.append('</details>')
    return ''.join(parts)

STYLE="""
*{box-sizing:border-box}
:root{color-scheme:light dark;scroll-padding:118px;--bg:#eff3fa;--surface:white;--ink:#172946;--muted:#51627c;--line:#dce4f1;--rail:#f4f7fc;--selected:#e4edff;--link:#2352a3;--mint:#096c63;--purple:#6655a5;--highlight:#fff4dc;--warning:#815310;--good:#dbf5ec;--shadow:0 2px 4px #132a4c07}
@media (prefers-color-scheme:dark){
:root{--bg:#161d2c;--surface:#202a3f;--ink:#eef3fc;--muted:#b1c1db;--line:#35445e;--rail:#192337;--selected:#284571;--link:#a4c6ff;--mint:#6ce0c3;--purple:#bfa8ff;--highlight:#42351f;--warning:#ffce7f;--good:#16423f;--shadow:none}
}
body{margin:0;color:var(--ink);background:var(--bg);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif}
main{max-width:1320px;margin:auto;padding:24px clamp(12px,4vw,52px) 90px}
a{color:var(--link);text-underline-offset:3px}h1,h2,h3,p{margin:0}
h1{font-size:clamp(25px,3vw,34px);letter-spacing:-.025em;margin:.2em 0 .1em;overflow-wrap:anywhere}
h2{font-size:19px;letter-spacing:-.02em}h3{font-size:15px}small,.muted,.empty{color:var(--muted);font-size:13px}
small{display:block}code,.num,.axis,.segment{font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:.015em}
code{overflow-wrap:anywhere;color:var(--muted)}
header,.panel,article,.toolbar{border:1px solid var(--line);border-radius:16px;background:var(--surface);box-shadow:var(--shadow)}
.panel,article{padding:21px 24px;margin-bottom:14px}
header{position:relative;isolation:isolate;overflow:hidden;background:linear-gradient(113deg,#18213e,#2b4071);color:white;border:0;padding:18px 28px 22px}
.trail{position:absolute;pointer-events:none;right:10%;top:0;height:155px;width:220px;opacity:.12;z-index:-1}
header small,header code,header a{color:#d8e4fc}header nav{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;align-items:center}
header .warn{color:#ffdb93;margin:10px 0 0}article p.warn{color:var(--warning);font-weight:600}
header nav>div{display:flex;flex-wrap:wrap;gap:6px 15px;min-width:0;font-size:13px}
.kicker{display:flex;align-items:center;color:white;font-weight:650;letter-spacing:.02em}.icon{width:40px;height:40px;margin:-4px 7px -4px -5px}
.metrics{display:grid;grid-template-columns:repeat(4,1fr);margin:12px 0 9px;border-top:1px solid #ffffff36;padding-top:10px;gap:10px}
.metrics b{font-size:26px;display:block;font-weight:600;line-height:1.25;font-variant-numeric:tabular-nums}.metrics span{color:#dde6fc;font-size:13px}
.shortcuts{display:flex;gap:6px;overflow-x:auto;padding:9px 0}
.shortcuts a,.steps-head a,.matches{white-space:nowrap;display:block;font-size:14px;font-weight:550;padding:6px 12px;border-radius:8px;text-decoration:none}
.shortcuts a{color:var(--muted)}.shortcuts a:last-child{margin-left:auto;color:var(--link)}
button,select,input{font:inherit;color:inherit;background:var(--surface);border:1px solid var(--line);border-radius:8px;min-width:0;padding:7px 10px;max-width:100%}
button,summary,select{cursor:pointer}button:hover,summary:hover,.shortcuts a:hover,.steps-head a:hover{background:var(--selected)}
:focus-visible,article:focus{outline:3px solid #579be4;outline-offset:2px}
.toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:12px;margin-bottom:14px;position:sticky;top:6px;z-index:4;box-shadow:0 4px 14px #101e3910}
#language,#reload{color:white;background:#354e7c;border-color:#ffffff48;font-size:14px;color-scheme:dark}
#reload{margin-left:auto}#reload:hover{background:#456093}
#recent{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px}
#recent button{flex:1 1 220px;text-align:left;padding:10px 14px;border-radius:12px;box-shadow:var(--shadow);font-size:14px}
#recent small{display:flex;align-items:center;gap:6px}#recent small:before{content:"";background:var(--tone,var(--link));width:8px;height:8px;border-radius:2px}
#recent code{margin-left:auto;color:var(--tone,var(--link));white-space:nowrap}
#recent b{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;margin-top:3px;font-weight:580;font-variant-numeric:tabular-nums}
#recent .empty{margin:0 10px}
@media(max-width:780px){
.metrics>div{display:flex;align-items:center;gap:8px}.metrics span{line-height:1.35}
#recent button{padding:8px 10px;font-size:13px}
#recent small{font-size:12px;gap:4px}#recent small:before{width:6px;height:6px;flex:none}
}
@media(min-width:370px) and (max-width:780px){
#recent button{flex-basis:calc(50% - 4px)}
#recent b{white-space:normal;overflow-wrap:anywhere;line-height:1.35;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2}
}
.toolbar select,.toolbar input,.toolbar label,.toolbar button{font-size:14px}.toolbar label{white-space:nowrap;display:flex;align-items:center}
.toolbar select{flex:1 1 120px}#version{max-width:220px}#query{flex:1.6 1 180px;min-width:130px;background:var(--rail)}
.toolbar input[type=checkbox]{accent-color:#2458ac}.matches{background:#2952aa;color:white;min-width:94px;text-align:center}.matches:hover{background:#163d87}
.task-strip{display:flex;gap:10px;overflow:auto;margin:12px 0 2px;padding:2px 1px 8px}
.task-strip:empty{display:none}.task-card{text-align:left;flex:0 0 auto;display:grid;gap:4px;padding:12px 15px;font-size:14px;max-width:min(345px,96%);overflow-wrap:anywhere}
.task-card span{font-size:13px;color:var(--mint)}.task-card[aria-pressed=true]{border-color:var(--link);box-shadow:inset 0 0 0 1px var(--link);background:var(--selected)}
#task{max-width:min(265px,100%)}.row{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}.row+.muted{margin-top:6px}
.strip{display:flex;gap:5px;overflow:auto;padding:7px 3px 10px;margin-top:8px}
.shape.edit{color:var(--mint)}.shape.test{color:var(--purple)}
.ok{--tone:var(--mint)}.warn{--tone:var(--warning)}.bad{--tone:#b6423d}
@media (prefers-color-scheme:dark){.bad{--tone:#ff998d}}
.blank{--tone:#aebdb6}
.segment{flex:1 0 42px;min-height:36px;padding:6px;border-radius:6px;border:1px solid var(--line);border-bottom:5px solid var(--tone)}
.segment[aria-pressed=true]{background:#2952aa;color:white}
.legend{display:flex;flex-wrap:wrap;gap:13px;font-size:12px;color:var(--muted)}
.legend span:not(.shape):before{content:"";display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--tone);margin-right:5px}
.matrix{margin:14px 0 5px;display:grid;overflow:auto;grid-template-columns:115px repeat(var(--steps),29px);grid-auto-rows:34px;align-items:center;padding-bottom:6px;background:repeating-linear-gradient(to bottom,var(--rail) 0,var(--rail) 33px,var(--line) 33px,var(--line) 34px);border-radius:9px}
.matrix::-webkit-scrollbar,.strip::-webkit-scrollbar{height:7px}.matrix::-webkit-scrollbar-thumb,.strip::-webkit-scrollbar-thumb{background:#b6c9bf;border-radius:4px}
.lane,.corner{position:sticky;left:0;z-index:2;border:0;background:var(--rail);border-radius:0;height:33px;padding:6px 9px;font-size:13px;text-align:left;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;grid-column:1}
.corner,.axis{font-size:12px;color:var(--muted)}.axis{text-align:center}
.dot{height:22px;width:25px;place-self:center;background:none;display:grid;place-items:center;padding:0;border:0}
.dot:before{content:"";height:10px;width:10px;border-radius:50%;background:#819991}
.dot.edit:before{height:14px;width:14px;border-radius:4px;background:var(--mint)}
.dot.test:before{transform:rotate(45deg);border-radius:2px;background:var(--purple)}.dot.test.edit:before{border:2px solid var(--mint)}
.dot:hover,.lane:hover{background:var(--selected)}.dim{opacity:.16}
#relations{max-height:235px;overflow:auto}.link{display:flex;gap:6px 16px;justify-content:space-between;align-items:center;flex-wrap:wrap;border-top:1px solid var(--line);padding:9px 0;font-size:14px;overflow-wrap:anywhere}
.link .num{padding:2px 6px;margin:2px;color:var(--link)}.jump{padding:2px 5px;border:0;background:var(--selected)}
.badge{background:var(--rail);border-radius:5px;padding:3px 6px;font-size:12px;color:var(--muted)}.candidate code{color:inherit}.candidate,.unresolved{background:var(--highlight);color:var(--warning)}.call,.native,.declared{background:var(--good);color:var(--mint)}
.arrow{margin:0 7px;color:var(--muted)}
#checks{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:13px;max-height:345px;overflow:auto}
.batch{padding-top:12px}.check{display:grid;grid-template-columns:1fr auto;gap:4px 7px;align-items:center;text-align:left;border:1px solid var(--line);border-left:4px solid var(--tone);border-radius:8px;padding:10px 12px;margin-top:6px;width:100%;overflow-wrap:anywhere;font-size:14px}
.check b{color:var(--tone);font-size:13px}.check small{grid-column:1/-1}.check code{white-space:nowrap}
.empty{margin-top:12px}.steps-head{padding:10px 3px 12px}article{display:grid;grid-template-columns:minmax(185px,30%) minmax(0,1fr);gap:12px;overflow-wrap:anywhere;padding:16px 20px;border-left:4px solid var(--line);margin-bottom:8px}
article[data-change]{border-left-color:var(--mint)}article small{font:12px/1.65 ui-monospace,monospace}article h3{margin:4px 0}.role{font-size:13px;font-weight:450}article code{font-size:13px}article p{margin-top:4px}
summary{background:var(--selected);padding:12px;border-radius:9px;margin-bottom:9px}footer{margin-top:20px;overflow-wrap:anywhere}
.dimensions{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px;margin-top:12px}
@media(max-width:1080px){.dimensions{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:560px){.dimensions{grid-template-columns:1fr}}
.dimensions>div{padding:14px 16px;border-radius:9px;background:var(--rail);font-size:14px;overflow-wrap:anywhere}
.dimensions>div:last-child{background:var(--highlight)}.dimensions b{display:block;margin-bottom:5px}
.dimensions code{display:block;margin-top:4px}
[hidden]{display:none!important}
@media(max-width:1080px){.toolbar{position:static}html{scroll-padding:14px}}
@media(max-width:780px){.toolbar label{flex:1 1 90px}.toolbar select{flex:1 1 calc(50% - 6px)}#query{flex:1 1 100%}.metrics{grid-template-columns:1fr 1fr}main{padding:12px 10px 60px}.panel,header,article{padding:15px}article{display:block}article>div+div{margin-top:10px}#version{width:100%;max-width:100%}.toolbar select{max-width:100%}.shortcuts{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:2px}.shortcuts a,.shortcuts a:last-child{font-size:13px;margin:0;padding:6px 2px;white-space:normal;text-align:center}.trail{display:none}.matrix{grid-template-columns:94px repeat(var(--steps),29px)}}
"""

SCRIPT=r"""
'use strict';
const $=id=>document.getElementById(id);
const elements=selector=>Array.from(document.querySelectorAll(selector));
const steps=elements('article'),versions=elements('.segment'),refs=elements('[data-ref]');
const controls=['query','changes','version','client','kind','task'];
const checks=new Map(elements('button.check').map(el=>[el.dataset.ref,el]));
let texts=[];
const catalogs=__WORDS__;
const language=$('language');
const localeIndex=()=>['en','zh-Hant'].indexOf(language.value);
const localize=key=>localeIndex()<0?key:catalogs[key][localeIndex()];
const labels=[];
const pattern=new RegExp(Object.keys(catalogs).sort((a,b)=>b.length-a.length).map(k=>k.replace(/[.*+?^\x24{}()|[\]\\]/g,'\\$&')).join('|'),'gu');
function capture(node,key){
  const original=node[key];
  if(/[\u3400-\u9fff]/u.test(original))labels.push([node,key,original]);
}
const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
while(walker.nextNode()){
  const node=walker.currentNode;
  if(!node.parentElement.closest('code,script,style,[data-value],#language'))capture(node,'nodeValue');
}
capture(document.querySelector('title').firstChild,'nodeValue');
for(const el of elements('[title],[aria-label],[placeholder]')){
  for(const a of ['title','aria-label','placeholder'])if(el.hasAttribute(a))capture(el.getAttributeNode(a),'value');
}
function applyLanguage(){
  document.documentElement.lang=language.value;
  for(const [node,key,original] of labels){
    const value=original.replace(pattern,localize);
    node[key]=language.value==='en'?value.replace(/\b1 (task|check|step|source change|unassigned step|file)s\b/g,'1 $1'):value;
  }
  texts=steps.map(el=>el.textContent.toLowerCase());
  update();
}
const initial=new URLSearchParams(location.hash.slice(1)).get('lang');
if(['en','zh-Hant','zh'].includes(initial))language.value=initial;
language.addEventListener('change',applyLanguage);

// Carry only built-in choices across a manual reload of the live local report.
// Never persist search terms, task IDs, changing version numbers or custom clients.
if($('reload')&&location.protocol==='file:'){
  const saved=history.state?.trailFilters;
  if(saved){
    try{history.replaceState(null,'')}catch{}
    for(const key of ['language','client','kind']){
      if(Array.from($(key).options).some(o=>o.value===saved[key]&&!o.hasAttribute('data-custom')))$(key).value=saved[key];
    }
    $('changes').checked=saved.changes===true;
  }
  $('reload').hidden=false;
  $('reload').addEventListener('click',()=>{
    const client=$('client').selectedOptions[0];
    const trailFilters={language:language.value,client:client&&!client.hasAttribute('data-custom')?client.value:'',
                        kind:$('kind').value,changes:$('changes').checked};
    for(const key of ['query','task','version'])$(key).value='';
    $('client').value=trailFilters.client;
    try{history.replaceState({trailFilters},'')}catch{}
    location.reload();
  });
}

function showRecent(name,step,detail='',tone=''){
  const button=$('recent-'+name);
  button.hidden=!step;
  if(!step){delete button.dataset.jump;return}
  button.dataset.jump=step.dataset.step;
  button.className=tone;
  button.querySelector('code').textContent='#'+step.dataset.step.padStart(2,'0')+' ↗';
  button.querySelector('b').textContent=detail;
  button.title=detail;
}
function recent(latest,change,check,failure){
  $('recent-empty').hidden=!!latest;
  showRecent('step',latest,latest&&latest.querySelector('time').textContent+' · '+latest.querySelector('b').textContent);
  const files=change&&change.querySelectorAll('.file');
  showRecent('change',change,files&&files[0].textContent+(files.length>1?' +'+(files.length-1):''),'ok');
  for(const [name,step] of [['check',check],['failure',failure!==check&&failure]]){
    if(!step){showRecent(name,null);continue}
    const card=checks.get(step.dataset.step);
    const warn=card.classList.contains('warn');
    showRecent(name,step,(warn?localize('待核对')+' · ':'')+card.querySelector('span').textContent,
               warn?'warn':card.classList.contains('bad')?'bad':'ok');
  }
}
function update(){
  const q=$('query').value.trim().toLowerCase(), v=$('version').value, c=$('client').value, k=$('kind').value;
  const task=$('task').value;
  const changed=$('changes').checked, visible=new Set(), included=new Set();
  let latest,change,check,failure;
  steps.forEach((item,i)=>{
    const show=(!task||item.dataset.task===task)&&(!changed||item.hasAttribute('data-change'))&&(!v||item.dataset.version===v)
       &&(!c||item.dataset.source===c)&&(!q||texts[i].includes(q))&&(!k||item.dataset.kind===k);
    item.hidden=!show;
    if(!show)return;
    visible.add(item.dataset.step);included.add(item.dataset.version);
    latest=item;
    if(item.hasAttribute('data-change'))change=item;
    const card=checks.get(item.dataset.step);
    if(card){
      check=item;
      if(card.hasAttribute('data-failed'))failure=item;
    }
  });
  recent(latest,change,check,failure);
  for(const block of elements('details')){
    block.open=Boolean(task||v||q||changed||c||k);
    block.hidden=!block.querySelector('article:not([hidden])');
    block.querySelector('summary').hidden=block.open;
  }
  for(const item of refs){
    const show=visible.has(item.dataset.ref);
    if(item.matches('.dot,.axis')){
      item.classList.toggle('dim',!show);
      if(item.matches('.dot'))item.disabled=!show;
    }else item.hidden=!show;
  }
  for(const item of elements('.link'))item.hidden=!item.dataset.refs.split(',').some(n=>visible.has(n));
  for(const group of elements('.batch')){
    for(const card of group.querySelectorAll('.ci')){
      card.hidden=Boolean((v&&!card.dataset.versions.split(',').includes(v))||c||changed||k||q||task);
    }
    group.querySelector('h3').hidden=Boolean(v&&group.dataset.v!==v);
    group.hidden=!group.querySelector('.check:not([hidden])');
  }
  for(const panel of elements('[data-quality]'))panel.hidden=panel.dataset.quality!==task;
  $('no-quality').hidden=!task||!!document.querySelector('[data-quality]:not([hidden])');
  const activeTask=task||latest?.dataset.task;
  for(const btn of elements('[data-task-select]')){
    btn.setAttribute('aria-pressed',String(btn.dataset.taskSelect===task));
    if(btn.dataset.taskSelect===activeTask)centerInStrip(btn);
  }
  for(const bar of versions)bar.setAttribute('aria-pressed',String(bar.dataset.select===v));
  $('checks').scrollTop=0;
  const relations=$('relations');
  if(relations)relations.scrollTop=0;
  $('no-checks').hidden=!!document.querySelector('.batch:not([hidden])');
  $('no-steps').hidden=visible.size>0;
  $('total').textContent=visible.size+' / '+steps.length+' '+localize('步');
  const count=(n,key)=>n+' '+(language.value==='en'&&n===1?localize(key).replace(/s$/,''):localize(key));
  $('overview').textContent=count(included.size,'个版本')+' · '+count(visible.size,'步');
  const selected=versions.find(el=>el.dataset.select===(v||latest?.dataset.version));
  if(selected)centerInStrip(selected);
  const matrix=document.querySelector('.matrix');
  if(matrix){
    const cell=matrix.querySelector('.axis[data-ref="'+latest?.dataset.step+'"]');
    matrix.scrollLeft=cell?Math.max(0,cell.offsetLeft-matrix.offsetLeft-matrix.clientWidth+58):0;
  }
}
function centerInStrip(item){
  const strip=item.parentElement;
  strip.scrollLeft=item.offsetLeft-strip.offsetLeft-strip.clientWidth/2+item.clientWidth/2;
}
function reset(){for(const key of controls){const el=$(key);if(el.type==='checkbox')el.checked=false;else el.value=''}update()}
for(const key of controls)$(key).addEventListener(key==='query'?'input':'change',update);
$('clear').addEventListener('click',reset);
$('query').addEventListener('keydown',e=>{
  if(e.key==='Enter'&&!e.isComposing&&!$('recent-step').hidden)$('recent-step').click();
});
document.addEventListener('click',e=>{
  const el=e.target.closest('button');
  if(!el)return;
  const {jump,agent,select,taskSelect}=el.dataset;
  if(taskSelect){$('task').value=$('task').value===taskSelect?'':taskSelect;update()}
  if(jump){
    const step=$('s'+jump);
    if(!step)return;
    if(step.hidden)reset();
    const block=step.closest('details');if(block)block.open=true;
    step.focus({preventScroll:true});step.scrollIntoView({block:'center'});
  }
  if(select){$('version').value=$('version').value===select?'':select;update()}
  if(agent){$('client').value=$('client').value===agent?'':agent;update()}
});
applyLanguage();
"""

def document(path,obj,group,auto,data,languages,task_data,assessment,mark):
    events=obj['steps'];stats=data['summary']
    actors=list(dict.fromkeys(e['source'] for e in events if not e.get('unconfirmed')))
    title=esc(group or '项目修改历史')
    code=sum(bool(e['files']) for e in events)
    tests=sum(e['action']=='test' for e in events)
    runners=sum(len(rows) for rows in data['actions'].values())
    links=''
    if not auto:
        links='<div>'+''.join(f'<a href="{name}">{tag}</a>' for name,tag in [
            ('timeline.json','步骤 JSON'),('tasks.json','任务 JSON'),('quality.json','诊断 JSON'),('versions.json','版本 JSON'),('versions.schema.json','Schema'),
            ('versions.csv','版本 CSV'),('checks.csv','验证 CSV')])+'</div>'
    notice='仅含记录范围内的事件索引和变动信息。分享前请检查路径与补丁。'
    if obj.get('source_replay'):
        notice='含已留档的基线源码和补丁，请勿直接公开。解压后运行 python3 -I replay.py 逐步核验。运行环境和素材未打包。'
    omissions='' if obj['complete_range'] else '<p>部分历史缺失或含其他任务，无法完整重放。</p>'
    if obj.get('capture')=='partial':
        gaps=['基线仅部分留档'] if obj.get('base_capture')=='partial' else []
        partial=obj.get('partial_steps',[])
        if partial:gaps.append('部分快照 '+', '.join(f'#{n}' for n in partial[:12])+(' …' if len(partial)>12 else ''))
        warning=' · '.join(gaps)
        omissions+=f'<p class="warn"><b>{warning}</b>　部分文件可能缺失或保留旧版。'
        if obj.get('source_replay'):omissions+='仅可重放已留档的源码。'
        omissions+='</p>'
    if obj.get('first_archive_step'):
        omitted=[str(n) for n,e in enumerate(events,obj['first_archive_step']) if e.get('patch_omitted')]
        hidden=sum(bool(e.get('unconfirmed')) for e in events)
        omissions+=f'<p>报告 #1 对应留档步骤 #{obj["first_archive_step"]} · 隐藏步骤 {hidden}</p>'
        if omitted:omissions+='<p>已省略共享文件补丁 · 留档步骤 #'+', #'.join(omitted)+'</p>'
    if obj.get('retained_start'):
        omissions+='<p>从最早保留的快照开始重放。第 0 步与第 1 步源码相同，更早的差异不在本机。</p>'
    if obj.get('history_trimmed'):
        omissions+='<p>部分本地记录已清理。只重放保留的源码状态，原始会话未改动。</p>'
    options,strip=version_select(data)
    task_choice,task_cards=task_controls(task_data)
    sources=''.join(f'<option value="{esc(a)}"'+('' if a in NAMES else ' data-custom')+f'>{label(a)}</option>' for a in actors)
    reload_button='<button hidden id="reload" title="刷新会清空搜索、任务和版本筛选。">↻ 刷新本地报告</button>' if auto else ''
    recent=''.join(f'<button hidden id="recent-{name}"><small>{title_text}<code></code></small><b></b></button>'
                   for name,title_text in [('step','最近一步'),('change','最近改动'),('check','最近本地验证'),('failure','最近非零退出')])
    empty='没有符合筛选条件的步骤。' if events else '尚无记录。请修改并保存一个纳入留档的源文件，稍后刷新。'
    latest_checks=stats['sandbox_unavailable']+stats['tool_error']+stats['unknown']
    # Only static application labels are script input. No paths, commands or project event data.
    words=json.dumps(languages.WEB,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    script=SCRIPT.replace('__WORDS__',words)
    key=base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    selector='<select id="language" aria-label="语言">'+''.join(
        f'<option value="{code}">{esc(name)}</option>' for code,name in languages.NAMES.items())+'</select>'
    page=f'''<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{key}'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · TrailHistory</title><style>{STYLE}</style></head><body><main>
<header><svg class="trail" viewBox="0 0 220 155" aria-hidden="true"><path d="M12 162V120H78V86H154V36H108V-6" stroke="#aed2ff" fill="none" stroke-width="7"/><path fill="#5fe8cc" d="M68 110h20v20H68zM145 28h18v18h-18z"/><path fill="#ffc246" d="M98 0h20v12H98z"/></svg>
<nav><span class="kicker">{mark}TrailHistory v{esc(obj["trailhistory_version"])}</span>{links}{reload_button}{selector}</nav>
<h1>{title}</h1><small>{len(events)} 个步骤　·　{code} 步源码改动　·　按采集顺序排列，时间为 UTC</small>
<div class="metrics"><div><b>{stats['versions']}</b><span>源码版本</span></div>
<div><b>{stats['multiple_clients']}</b><span>有多客户端活动的版本</span></div>
<div><b>{tests}</b><span>本地验证尝试</span></div>
<div><b>{runners}</b><span>匹配的 Actions 运行记录</span></div></div>
<small>{notice}</small>{omissions}</header>
<nav class="shortcuts"><a href="#tasks">任务时间线</a><a href="#versions">源码版本</a><a href="#quality">会话诊断</a><a href="#activity">协作轨迹</a><a href="#evidence">验证记录</a><a href="#steps">步骤明细 ↓</a></nav>
<div class="toolbar" aria-label="筛选步骤">{task_choice}{options}<select id="client" aria-label="客户端"><option value="">全部来源</option>{sources}</select>
<select id="kind" aria-label="事件类型"><option value="">全部事件</option><option value="test">验证</option><option value="agent">子代理与接力</option><option value="hint">待核对关系</option></select>
<input type="search" id="query" autocomplete="off" placeholder="搜索文件、会话或命令" aria-label="筛选" title="按回车跳到最近匹配的步骤">
<label><input type="checkbox" id="changes">只看改动</label><button id="clear">重置</button><a href="#steps" class="matches" aria-label="步骤明细" title="步骤明细" id="total" aria-live="polite"></a></div>
<section id="recent" aria-label="最近动态">{recent}<p id="recent-empty" class="empty" hidden>{empty}</p></section>
<section class="panel" id="tasks"><div class="row"><h2>任务时间线</h2><span class="muted">{len(task_data['tasks'])} 个任务 · {len(task_data['unassigned'])} 步未关联</span></div>
<p class="muted">按同一会话的协作链、已确认接力或指定任务归组。候选单列，交错步骤不并入。筛选只改变显示，文件仍含完整报告。</p>
<div class="task-strip">{task_cards}</div></section>
<section class="panel" id="versions"><div class="row"><h2>源码版本</h2><span id="overview" class="muted" aria-live="polite"></span></div>
<p class="muted">相邻且源码树相同的步骤归为一版。点击版本可联动筛选，再次点击取消。</p>{strip}
<div class="legend"><span class="ok">有成功记录</span><span class="bad">有失败记录</span><span class="warn">待核对</span><span class="blank">无结果</span></div></section>
{diagnostics(assessment,obj,task_data,data['collaboration'])}
<section class="panel" id="activity"><div class="row"><h2>协作轨迹</h2><div class="legend"><span class="shape edit">■ 源码改动</span><span class="shape test">◆ 验证</span><span class="blank">其他事件</span></div></div>
<p class="muted">点来源筛选，点标记跳到对应步骤。先后顺序和同文件活动不证明委派关系或实际作者。</p>
{activity(events,data)}</section>
<section class="panel" id="evidence"><div class="row"><h2>验证记录</h2><span class="muted">全项目本地退出　成功 {stats['passed']}　失败 {stats['failed']}　未知或受阻 {latest_checks}</span></div>
<p class="muted">{stats['changes_without_result']} 个改动版本缺少单独的本地测试退出结果。退出码只反映命令结束状态。CI 单独按完整源码树匹配，无法确认运行环境或每个检查的覆盖范围。</p>
{checks(data['versions'],data['actions'])}</section>
<div class="row steps-head" id="steps"><h2>步骤明细</h2><a href="#tasks">↑ 任务时间线</a></div>
<p id="no-steps" class="empty" hidden>{empty}</p>
{articles(events,data,task_data,local=auto)}
<footer><small>BUILD {esc(obj['build'])}　·　仅供本地核对</small>
<small>起点 <code>{esc(obj['base'] or '本地历史已截短')}</code>　终点 <code>{esc(obj['head'])}</code></small></footer>
</main><script>{script}</script></body></html>'''
    (path/'index.html').write_text(page,encoding='utf-8',newline='\n')
