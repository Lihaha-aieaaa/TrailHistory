"""One self-contained offline view. Project strings are escaped markup, never program text."""
import base64,hashlib,html,json

esc=html.escape
NAMES={'external':'外部工具','codex':'Codex','deepseek':'DeepSeek','claude':'Claude','kimi':'Kimi','zcode':'ZCode','gemini':'Gemini',
       'antigravity':'Antigravity','filesystem':'文件监听','other':'其他任务','manual':'手动',
       'git':'Git 补录','note':'说明','request':'需求补录','backup':'历史备份'}
ACTIONS={'delegation-pending':'上游未确认','prompt':'收到需求','subagent':'子代理事件','test':'验证',
         'edit':'编辑','shell':'终端改动','change':'文件变化','checkpoint':'检查点','gap':'其他任务 · 已隐藏'}
EDGES={'root':'主会话','unknown':'角色未确认','call':'跨模型调用','native':'原生子代理','declared':'指定接力',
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
    return (f'<button class="check {state}" data-jump="{n}" data-ref="{n}">'
            f'<span><strong data-value>{esc(test["command"] or "验证命令")}</strong>　<code>{tag}</code></span>'
            f'<b>{OUTCOME[test["result"]]}</b><small>#{n:02} · {label(test["source"])} · {BASIS[test["evidence"]]}</small></button>')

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
    actors=list(dict.fromkeys(e['source'] for e in events if not e.get('unconfirmed')))
    if not actors:return '<p class="empty">暂无可显示的步骤。</p>'
    order={key:i for i,key in enumerate(actors)}
    parts.append(f'<div class="matrix" style="--steps:{len(events)}">')
    parts.append('<span class="corner">采集顺序 →</span>')
    for n,e in enumerate(events,1):
        parts.append(f'<span class="axis" data-ref="{n}" style="grid-column:{n+1};grid-row:1">{n:02}</span>')
    for agent,row in order.items():
        parts.append(f'<button class="lane" data-agent="{esc(agent)}" style="grid-row:{row+2}">{label(agent)}</button>')
    for n,e in enumerate(events,1):
        if e.get('unconfirmed'):continue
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
    for i,v in enumerate(data['versions'],1):
        tags=' · 补录' if v['reconstructed'] else ''
        if v['uncertain_steps']:tags+=' · 有缺口'
        runs=[] if v['uncertain_steps'] else data['actions'].get(v['tree'],[])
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

def diagnostics(data):
    gaps=dict(request_missing='没有留存需求',reply_unverified='部分回复未知',reference_missing='缺少原件索引',
              uncertain_link='关联待核对',reconstructed='补录',interleaved='有交错步骤',
              check_missing='缺少明确退出码',check_uncertain='有不确定结果',changed_after_check='验证后又修改了源码')
    flags=dict(prompt='需求原文',source='源码和补丁',other_tasks='其他任务',unassigned='未关联步骤',reconstructed='补录来源')
    rows=data['tasks']
    patterns=sum(len(t['feedback']['rechecks']) for t in rows)
    pending=sum(bool(t['evidence']['gaps']) for t in rows)
    def block(key,a,b,c):
        return (f'<div class="dimensions" data-quality="{esc(key)}"'+(' hidden' if key else '')+'>'
                f'<div><b>反馈线索</b>{a}</div><div><b>证据完整度</b>{b}</div>'
                f'<div><b>隐私复核</b>{c}</div></div>')
    panels=[block('',f'{patterns} 组失败后复测','有待核对项的任务 · '+str(pending),
                  '需人工检查原会话与附件')]
    for task in rows:
        info=task['feedback'];ev=task['evidence']
        checks=''.join(f'<code>#{n["failed"]} → #{n["changed"]} → #{n["passed"]}</code>' for n in info['rechecks'])
        counts=f'非零退出 {len(info["nonzero"])} · 零退出 {len(info["zero"])} · 待核对 {len(info["unclear"])}'
        evidence=f'需求记录 {len(ev["requests"])} · 回复信号 {len(ev["replies"])} · 原件索引 {len(ev["references"])}'
        gaps_text=' · '.join(gaps[k] for k in ev['gaps']) or '已有各项信号，内容待核对'
        review=' · '.join(flags[k] for k in task['privacy']['flags'] if k in flags)
        panels.append(block(task['id'],counts+checks,evidence+f'<small>{gaps_text}</small>',
                            f'需人工检查原会话与附件<small>{review}</small>'))
    return ('<section class="panel" id="quality"><h2>会话诊断</h2>'
            '<p class="muted">仅随任务选择变化。复测指同标签命令非零退出、源码变化、再零退出，参数和修复效果仍需核对。</p>'
            +''.join(panels)+'<p id="no-quality" hidden>没有可归组的会话证据</p>'
            '<small>回复只记录是否收到信号。未读取原会话，未判定可以公开。</small></section>')

def articles(events,data,task_data):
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
        kind='test' if e['action']=='test' else ('agent' if edge in ('call','native','declared') else 'hint' if edge in ('candidate','unresolved') else 'other')
        changed=' data-change' if e['files'] else ''
        source=esc(e['source'])
        task_id=esc(selected.get(n,'hidden' if e.get('unconfirmed') else 'unassigned'))
        parts.append(f'<article id="s{n}" tabindex="-1" data-step="{n}" data-task="{task_id}" data-kind="{kind}" data-version="{version}" data-source="{source}"{changed}>'
                     f'<div><small>#{n:02} · V{version:02}　{esc(e["utc"])}</small><h3>{label(e["source"])}　<span class="role">{mode}</span></h3>')
        if e.get('session'):parts.append(f'<small>会话 {esc(e["session"])}</small>')
        if e.get('trace'):parts.append(f'<small>协作链 {esc(e["trace"])}</small>')
        if turn and turn['parent']:parts.append(f'<small>上级轮次 {esc(turn["parent"])}</small>')
        parts.append(f'</div><div><b{original}>{esc(action)}</b>　<code>{e["commit"][:12]} · {esc(e["round"])}</code>')
        if e.get('task'):parts.append('<p>任务　<code>'+esc(e['task'])+'</code></p>')
        if e.get('result'):
            parts.append('<p><code>'+esc(e['result'])+'</code></p>')
            if e['files']:parts.append('<p>同时观察到源码变化，测试对应版本待核对。</p>')
        if e['files']:parts.append('<p class="muted">仅记录触发来源 · 实际修改作者未确认</p>')
        for f in e['files']:parts.append('<p><code>'+esc(f)+'</code></p>')
        if e.get('patch_omitted'):parts.append('<p>与其他任务共用文件，已省略包含上下文的补丁。</p>')
        if e.get('patch'):parts.append(f'<a href="{esc(e["patch"])}">查看这一步的补丁 ↗</a>')
        parts.append('</div></article>')
        if fold and n==end:parts.append('</details>')
    return ''.join(parts)

STYLE="""
*{box-sizing:border-box}html{color-scheme:light;scroll-padding:84px}
body{margin:0;color:#193936;background:#f2f5f2;font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif}
main{max-width:1250px;margin:auto;padding:25px 4vw 90px}a{color:#086d60}
h1,h2,h3,p{margin:0}h1{font-size:clamp(25px,3.4vw,38px);letter-spacing:-.035em;margin:.3em 0 .2em}
h2{font-size:19px;letter-spacing:-.02em}h3{font-size:15px}small,.muted,.empty{color:#576d68;font-size:13px}
small{display:block}code,.num,.axis,.segment,.kicker{font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:.015em}
code{overflow-wrap:anywhere;color:#496961}header,.panel,article,.toolbar{border:1px solid #dce6e0;border-radius:15px;background:white}
header,.panel,article{padding:21px 24px;margin-bottom:14px}header{background:#113f39;color:white;border-color:#113f39;padding:25px 28px}
header small,header code,header a{color:#d1e9de}header nav{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;align-items:center}
header nav>div{display:flex;flex-wrap:wrap;gap:6px 15px;min-width:0}
.kicker{color:#95e0bf;letter-spacing:.08em;font-weight:650}.icon{display:inline-block;vertical-align:middle;margin-right:9px}
.metrics{display:grid;grid-template-columns:repeat(4,1fr);margin:20px 0 10px;border-top:1px solid #ffffff36;padding-top:16px;gap:10px}
.metrics b{font-size:27px;display:block;font-weight:580;line-height:1.25}.metrics span{color:#cfe4dc;font-size:13px}
button,select,input{font:inherit;color:inherit;background:white;border:1px solid #cbdad3;border-radius:8px;min-width:0;padding:7px 10px;max-width:100%}
button,summary,select{cursor:pointer}button:hover,summary:hover{background:#e2f2eb}button:focus-visible,article:focus,select:focus-visible,input:focus-visible{outline:3px solid #12a380;outline-offset:2px}
.toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:12px;margin-bottom:14px;position:sticky;top:6px;z-index:4;box-shadow:0 3px 8px #18363108}
#language{color:#163a34;background:#eaf4ef;font-size:14px}
.toolbar select,.toolbar input,.toolbar label,.toolbar button{font-size:14px}.toolbar label{white-space:nowrap;display:flex;align-items:center}
#version{max-width:275px}#query{flex:1;min-width:145px}.toolbar input[type=checkbox]{accent-color:#116b5d}
.task-strip{display:flex;gap:10px;overflow:auto;margin:12px 0 2px;padding:2px 1px 8px}
.task-strip:empty{display:none}.task-card{text-align:left;flex:0 0 auto;display:grid;gap:4px;padding:12px 15px;font-size:14px;max-width:345px;overflow-wrap:anywhere}
.task-card span{font-size:13px;color:#2b6958}.task-card[aria-pressed=true]{border-color:#0c6758;box-shadow:inset 0 0 0 1px #0c6758;background:#edf7f2}
#task{max-width:min(265px,100%)}.row{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}.row+.muted{margin-top:6px}
.strip{display:flex;gap:5px;overflow:auto;padding:7px 3px 10px;margin-top:8px}
.ok{--tone:#0f8063}.warn{--tone:#b5771b}.bad{--tone:#c75037}.blank{--tone:#aebdb6}
.segment{flex:1 0 42px;min-height:36px;padding:6px;border-radius:6px;border:1px solid #d9e5df;border-bottom:5px solid var(--tone)}
.segment[aria-pressed=true]{background:#183e38;color:white}
.legend{display:flex;flex-wrap:wrap;gap:13px;font-size:12px;color:#506863}
.legend span:not(.shape):before{content:"";display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--tone);margin-right:5px}
.matrix{margin:14px 0 5px;display:grid;overflow:auto;grid-template-columns:115px repeat(var(--steps),29px);grid-auto-rows:34px;align-items:center;padding-bottom:6px;background:repeating-linear-gradient(to bottom,#f6f9f7 0,#f6f9f7 33px,#dbe5e0 33px,#dbe5e0 34px);border-radius:9px}
.matrix::-webkit-scrollbar,.strip::-webkit-scrollbar{height:7px}.matrix::-webkit-scrollbar-thumb,.strip::-webkit-scrollbar-thumb{background:#b6c9bf;border-radius:4px}
.lane,.corner{position:sticky;left:0;z-index:2;border:0;background:#ebf2ee;border-radius:0;height:33px;padding:6px 9px;font-size:13px;text-align:left;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;grid-column:1}
.corner,.axis{font-size:12px;color:#557067}.axis{text-align:center}
.dot{height:22px;width:25px;place-self:center;background:none;display:grid;place-items:center;padding:0;border:0}
.dot:before{content:"";height:10px;width:10px;border-radius:50%;background:#819991}
.dot.edit:before{height:14px;width:14px;border-radius:4px;background:#0c836b}
.dot.test:before{transform:rotate(45deg);border-radius:2px;background:#6552a5}.dot.test.edit:before{border:2px solid #0c836b}
.dot:hover,.lane:hover{background:#c7e4d7}.dim{opacity:.16}
#relations{max-height:235px;overflow:auto}.link{display:flex;gap:6px 16px;justify-content:space-between;align-items:center;flex-wrap:wrap;border-top:1px solid #e3ebe7;padding:9px 0;font-size:14px;overflow-wrap:anywhere}
.link .num{padding:2px 6px;margin:2px;color:#146153}.jump{padding:2px 5px;border:0;background:#eef5ef}
.badge{background:#eef2ef;border-radius:5px;padding:3px 6px;font-size:12px;color:#51675e}.candidate,.unresolved{background:#fff1d6;color:#855917}.call,.native,.declared{background:#ddf1e8;color:#096752}
.arrow{margin:0 7px;color:#497868}
#checks{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:13px;max-height:345px;overflow:auto}
.batch{padding-top:12px}.check{display:grid;grid-template-columns:1fr auto;gap:4px 7px;align-items:center;text-align:left;border:1px solid #dfe8e2;border-left:4px solid var(--tone);border-radius:8px;padding:10px 12px;margin-top:6px;width:100%;overflow-wrap:anywhere;font-size:14px}
.check b{color:var(--tone);font-size:13px}.check small{grid-column:1/-1}.check code{white-space:nowrap}
.empty{margin-top:12px}.steps-head{padding:10px 3px 12px}article{display:grid;grid-template-columns:minmax(185px,30%) minmax(0,1fr);gap:12px;overflow-wrap:anywhere;padding:16px 20px;border-left:4px solid #d6e2dc;margin-bottom:8px}
article[data-change]{border-left-color:#1f816f}article small{font:12px/1.65 ui-monospace,monospace}article h3{margin:4px 0}.role{font-size:13px;font-weight:450}article code{font-size:13px}article p{margin-top:4px}
summary{background:#dcebe2;padding:12px;border-radius:9px;margin-bottom:9px}footer{margin-top:20px;overflow-wrap:anywhere}
.dimensions{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));gap:9px;margin-top:12px}
.dimensions>div{padding:14px 16px;border-radius:9px;background:#f3f7f5;font-size:14px;overflow-wrap:anywhere}
.dimensions>div:last-child{background:#fff7e7}.dimensions b{display:block;margin-bottom:5px}
.dimensions code{display:block;margin-top:4px}
[hidden]{display:none!important}
@media(max-width:780px){.toolbar{position:static}.metrics{grid-template-columns:1fr 1fr}main{padding:12px 10px 60px}.panel,header,article{padding:15px}article{display:block}article>div+div{margin-top:10px}#version{width:100%;max-width:100%}.toolbar select{max-width:100%}.toolbar #client{flex:1}html{scroll-padding:14px}.matrix{grid-template-columns:94px repeat(var(--steps),29px)}}
"""

SCRIPT=r"""
'use strict';
const $=id=>document.getElementById(id);
const elements=selector=>Array.from(document.querySelectorAll(selector));
const steps=elements('article'),versions=elements('.segment'),refs=elements('[data-ref]');
const controls=['query','changes','version','client','kind','task'];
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
  for(const [node,key,original] of labels)node[key]=original.replace(pattern,localize);
  texts=steps.map(el=>el.textContent.toLowerCase());
  update();
}
const initial=new URLSearchParams(location.hash.slice(1)).get('lang');
if(['en','zh-Hant','zh'].includes(initial))language.value=initial;
language.addEventListener('change',applyLanguage);

function update(){
  const q=$('query').value.trim().toLowerCase(), v=$('version').value, c=$('client').value, k=$('kind').value;
  const task=$('task').value;
  const changed=$('changes').checked, visible=new Set(), included=new Set();
  steps.forEach((item,i)=>{
    const show=(!task||item.dataset.task===task)&&(!changed||item.hasAttribute('data-change'))&&(!v||item.dataset.version===v)
       &&(!c||item.dataset.source===c)&&(!q||texts[i].includes(q))&&(!k||item.dataset.kind===k);
    item.hidden=!show;
    if(show){visible.add(item.dataset.step);included.add(item.dataset.version)}
  });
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
  for(const btn of elements('[data-task-select]'))btn.setAttribute('aria-pressed',String(btn.dataset.taskSelect===task));
  for(const bar of versions)bar.setAttribute('aria-pressed',String(bar.dataset.select===v));
  $('checks').scrollTop=0;
  const relations=$('relations');
  if(relations)relations.scrollTop=0;
  $('no-checks').hidden=!!document.querySelector('.batch:not([hidden])');
  $('no-steps').hidden=visible.size>0;
  $('total').textContent=visible.size+' / '+steps.length+' '+localize('步');
  $('overview').textContent=included.size+' '+localize('个版本')+' · '+visible.size+' '+localize('步');
  const selected=versions.find(el=>el.dataset.select===v);
  if(selected){
    const strip=selected.parentElement;
    strip.scrollLeft=selected.offsetLeft-strip.offsetLeft-strip.clientWidth/2+selected.clientWidth/2;
  }
  const first=Array.from(visible)[0],matrix=document.querySelector('.matrix');
  if(matrix){
    const cell=matrix.querySelector('.dot[data-ref="'+first+'"]');
    matrix.scrollLeft=cell?Math.max(0,cell.offsetLeft-matrix.offsetLeft-142):0;
  }
}
function reset(){for(const key of controls){const el=$(key);if(el.type==='checkbox')el.checked=false;else el.value=''}update()}
for(const key of controls)$(key).addEventListener(key==='query'?'input':'change',update);
$('clear').addEventListener('click',reset);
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

def document(path,obj,group,auto,data,languages,task_data,assessment):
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
        notice='含完整受监控基线源码和补丁，请勿直接公开。解压后运行 python3 -I replay.py 逐步核验。运行环境和素材未打包。'
    omissions='' if obj['complete_range'] else '<p>部分历史缺失或含其他任务，无法完整重放。</p>'
    options,strip=version_select(data)
    task_choice,task_cards=task_controls(task_data)
    sources=''.join(f'<option value="{esc(a)}">{label(a)}</option>' for a in actors)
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
<header><nav><span class="kicker"><svg class="icon" width="25" height="25" viewBox="0 0 25 25" aria-hidden="true"><path d="M2 19L9 6l4 8 4-6 6 11H2z" stroke="currentColor" fill="none" stroke-width="2" stroke-linejoin="round"/></svg>TrailHistory v{esc(obj["trailhistory_version"])}</span>{links}{selector}</nav>
<h1>{title}</h1><small>{len(events)} 个步骤　·　{code} 步源码改动　·　按采集顺序排列，时间为 UTC</small>
<div class="metrics"><div><b>{stats['versions']}</b><span>源码版本</span></div>
<div><b>{stats['multiple_clients']}</b><span>有多客户端活动的版本</span></div>
<div><b>{tests}</b><span>本地验证尝试</span></div>
<div><b>{runners}</b><span>匹配的 Actions 运行记录</span></div></div>
<small>{notice}</small>{omissions}</header>
<div class="toolbar" aria-label="筛选步骤">{task_choice}{options}<select id="client" aria-label="客户端"><option value="">全部来源</option>{sources}</select>
<select id="kind" aria-label="事件类型"><option value="">全部事件</option><option value="test">验证</option><option value="agent">子代理与接力</option><option value="hint">待核对关系</option></select>
<input type="search" id="query" autocomplete="off" placeholder="搜索文件、会话或命令" aria-label="筛选">
<label><input type="checkbox" id="changes">只看改动</label><button id="clear">重置</button></div>
<section class="panel" id="tasks"><div class="row"><h2>任务时间线</h2><span class="muted">{len(task_data['tasks'])} 个任务 · {len(task_data['unassigned'])} 步未关联</span></div>
<p class="muted">按同一会话的协作链、已确认接力或指定任务归组。候选单列，交错步骤不并入。筛选只改变显示，文件仍含完整报告。</p>
<div class="task-strip">{task_cards}</div></section>
<section class="panel"><div class="row"><h2>源码版本</h2><span id="overview" class="muted" aria-live="polite"></span></div>
<p class="muted">相邻且源码树相同的步骤归为一版。点击版本可联动筛选，再次点击取消。</p>{strip}
<div class="legend"><span class="ok">有成功记录</span><span class="bad">有失败记录</span><span class="warn">待核对</span><span class="blank">无结果</span></div></section>
{diagnostics(assessment)}
<section class="panel" id="activity"><div class="row"><h2>协作轨迹</h2><div class="legend"><span class="shape" style="color:#0c7361">■ 源码改动</span><span class="shape" style="color:#6552a5">◆ 验证</span><span class="blank">其他事件</span></div></div>
<p class="muted">点来源筛选，点标记跳到对应步骤。先后顺序和同文件活动不证明委派关系或实际作者。</p>
{activity(events,data)}</section>
<section class="panel" id="evidence"><div class="row"><h2>验证记录</h2><span class="muted">全项目本地退出　成功 {stats['passed']}　失败 {stats['failed']}　未知或受阻 {latest_checks}</span></div>
<p class="muted">{stats['changes_without_result']} 个改动版本缺少单独的本地测试退出结果。退出码只反映命令结束状态。CI 单独按完整源码树匹配，无法确认运行环境或每个检查的覆盖范围。</p>
{checks(data['versions'],data['actions'])}</section>
<div class="row steps-head"><h2>步骤明细</h2><span id="total" class="muted" aria-live="polite"></span></div>
<p id="no-steps" class="empty" hidden>{'没有符合筛选条件的步骤。' if events else '尚无记录。请修改并保存一个纳入留档的源文件，稍后刷新。'}</p>
{articles(events,data,task_data)}
<footer><small>BUILD {esc(obj['build'])}　·　仅供本地核对</small>
<small>起点 <code>{esc(obj['base'] or '本地历史已截短')}</code>　终点 <code>{esc(obj['head'])}</code></small></footer>
</main><script>{script}</script></body></html>'''
    (path/'index.html').write_text(page,encoding='utf-8',newline='\n')
