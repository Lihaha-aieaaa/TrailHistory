"""Read-only CLI projections."""
import json,re,subprocess,time
from pathlib import Path

def list_traces(r,group=None,external=False):
    from collections import Counter
    sessions={}
    numbers={};cache={}
    if external and r.extension('share').executable():
        try:
            rows=list(r.extension('share').rows(r))
        except (RuntimeError,OSError,ValueError,subprocess.TimeoutExpired):
            rows=[]
            print('CommonTraces offline; showing local links only')
        for row in rows:
            if row.get('harness')!='codex':continue
            path=Path(row['path'])
            if not path.resolve().is_relative_to(r.SESSIONS):continue
            sid=path.stem[-36:]
            if not re.fullmatch('[a-f0-9-]{36}',sid):continue
            numbers[sid]=row['n'] if sid not in numbers else '-'
    for file in sorted((r.HOME/'links').glob('*.json')):
        link=r.relationship(file.stem,cache=cache)
        if not link or not link.get('session'):continue
        sid=link['session']
        entry=sessions.setdefault((link['agent'],sid),dict(mode=link.get('mode','harness' if link['agent']=='deepseek' else 'unknown'),parent=link.get('parent',''),n=numbers.get(sid,'-') if link['agent']=='codex' else '-',agent=link['agent'],links=[]))
        if link.get('parent'):
            entry.update(mode=link['mode'],parent=link['parent'])
        entry['links'].append((file.stem,link))
    children=Counter((v['agent'],v['parent']) for v in sessions.values() if v['parent'])
    print('CommonTraces | runtime | entry | session key | child count | round / declared role / task')
    for (agent,sid),v in sessions.items():
        if v['mode']=='subagent' and not v['links']:continue
        links=[f"{key}/{entry.get('role') or '-'}/{entry.get('group') or '-'}" for key,entry in v['links']
               if group is None or group in (entry.get('group'),entry.get('trace'))]
        if group and not links:continue
        print(v['n'],v['agent'],v['mode']+(' ← '+r.fingerprint(v['parent']) if v['parent'] else ''),r.fingerprint(sid),children[agent,sid],', '.join(links) or '-',sep=' | ')

def tree(r,key=None):
    rows=r.extension('report').history(r)
    links={e['round']:e for e in rows if e.get('trace')}
    if not links:return '暂无协作记录'
    if not key:key=next(e['trace'] for e in reversed(rows) if e.get('trace'))
    trace=links.get(key,{}).get('trace',key)
    lines=[]
    for e,edge in r.extension('report').forest(rows,trace):
        token=e['round']
        parent=e['parent_round']
        lines.append('  '*e['depth']+f"{e['trigger']} · {edge} · {token}"+(' ← '+parent if parent else ''))
    return ('协作链 '+trace+'\n'+'\n'.join(lines)) if lines else '本地近期历史中未找到协作链'

def collaboration(r,key=None):
    """Show all retained project events by default. Only filter on an explicit task."""
    events=[]
    for row in r.extension('report').history(r):
        task=row['round']
        link=row
        changes=row['files']
        files=[s.split('\t',1)[1] for s in changes]
        detail=row.get('result','')
        tests=re.findall(r'(?:^| )([\w./-]+\.(?:cjs|mjs|js|ts|gd|py))(?= |$)',detail)
        events.append(dict(sha=row['commit'][:9],ts=row['timestamp'],agent=row['trigger'],task=task,action=row['action'],
            detail=detail,changes=changes,refs=set(files+tests),link=link))
    if not events:return '暂无协作记录'
    match=next((e['link'] for e in reversed(events) if e['task']==key),{})
    group=match.get('task') or key
    selected={e['task'] for e in events if not key or e['link'].get('task')==group or (e['link'].get('trace') or e['task'])==(match.get('trace') or key) or e['task']==key}
    if not selected:return '本地保留的历史中没有匹配的任务'
    # Resolve untagged parent/child relationships in either direction.
    for _ in range(len(events)):
        n=len(selected)
        for e in events:
            parent=e['link'].get('parent_round')
            if parent and (parent in selected or e['task'] in selected):selected.update((parent,e['task']))
        if len(selected)==n:break
    related=[e for e in events if e['task'] in selected]
    files=set().union(*(e['refs'] for e in related))
    lines=[f"任务 {group} · 本地 Git 时间线" if key else "项目修改时间线"]
    if (r.HOME/'history.git/shallow').exists():
        lines.append('本地仅保留近期提交，起点差异及更早记录请查 GitHub。')
    if (r.HOME/'paused').exists() or (r.HOME/'capture.issue').exists():
        lines.append('留档暂停或采集受阻，当前记录可能不完整。')
    actors=[];pending=0
    for e in events:
        included=e['task'] in selected
        if not included:
            if not (files & e['refs']) or not related[0]['ts']-3600<=e['ts']<=related[-1]['ts']+3600:continue
            pending+=1
        link=e['link']
        mode=link.get('mode','unknown')
        kind={'subagent':'子代理','terminal-child':'跨模型子代理','unresolved':'上游未确认','declared-child':'指定接力','side':'侧聊','rewind':'回退','unknown':'未确认'}.get(mode,'主会话')
        actor=e['agent']+' '+kind
        if included and actor not in actors:actors.append(actor)
        if link.get('session'):actor+=' '+link['session']
        if link.get('parent_session'):actor+=' ← '+link['parent_session']
        if link.get('confidence')=='inferred':actor+='【候选上游，未合并】'
        mark='' if included else '【同文件，归属待核对】'
        if e['changes']:mark+='【触发来源，作者未确认】'
        stamp=time.strftime('%m-%d %H:%M:%S',time.localtime(e['ts']))
        changed=', '.join(s.replace('\t',' ',1) for s in e['changes'])
        note=' · '.join(filter(None,[e['detail'],changed]))
        lines.append(f"{stamp} {e['sha']} {mark}{actor} · {e['action']} {note}".rstrip())
    lines.append('参与记录：'+'、'.join(actors)+f"。共 {len(related)} 步，另有 {pending} 步待核对。")
    if key and (len(actors)>1 or pending):
        lines.append('分享提示：单条会话可能缺少其他参与者的修改，建议在 notes 中说明分工并核对相关提交。')
    return '\n'.join(lines)
