"""Optional, user-reviewed notes for one source session. Never edit a trace."""
from typing import NamedTuple

LIMIT=4000
STALE='型号说明已改变或撤回，请重新选择。'

class Choice(NamedTuple):
    text:str
    commits:tuple  # Local verification only. Never put these IDs in the notes.
    project:str

def refs(events,steps):
    return tuple((e['commit'],e['round'],e['action']) for n in steps
                 if (e:=events[n-1]).get('commit') and not e.get('unconfirmed') and not e.get('retrospective'))

def _project(r,link,rows,saved,*,selected=None):
    catalog=r.extension('adapters')
    labels=r.extension('model_notes')
    client=link['agent']
    lookup={}
    groups={}
    # A later single-step correction cancels the scope of a whole-turn label.
    # Other turns and projects do not invalidate the selection.
    turns={}
    for sha,turn,_ in rows:
        if sha in saved:turns.setdefault(turn,[]).append(saved[sha])
    for sha,turn,action in rows:
        if selected is not None and sha not in selected:continue
        current=r.relationship(turn,cache=lookup)
        # Compare the full local identifiers. A trace, launcher, time window or
        # shortened session digest is never sufficient to include another agent.
        if (not labels.eligible(current,client,action) or current['session']!=link['session']
                or current.get('share_blocked') or current.get('bridge_gap')):continue
        exact=catalog.step_model(current,sha)
        receipt=exact or catalog.turn_model(current)
        value=catalog.model(receipt)
        if value:
            source='client'
            scope='step' if exact else 'turn'
        elif sha in saved:
            entry=saved[sha]
            value=labels.anchor(entry)
            source='user'
            scope='step'
            if labels.consistent(turns[turn]):
                if labels.scope(entry)=='turn' and labels.reusable(current,catalog):scope='turn'
                if labels.scope(entry)=='session' and labels.session_key(current,catalog):scope='session preference'
            if receipt:scope+=', '+{'multiple':'mixed reports','partial':'partial report','filtered':'filtered report'}[receipt]
        else:continue
        mode=catalog.environment(client,current)
        role=r.extension('lineage').role(current)
        if role not in ('main','child'):role='role unknown'
        label={'cli':'CLI','kimi-cli':'CLI','desktop':'desktop','kimi-app':'desktop',
               'desktop/IDE':'desktop/IDE'}.get(mode,'environment unknown')
        text=f'{catalog.CLIENTS[client].title} / {label} / {role} / {value} ({source}, {scope})'
        groups.setdefault(text,[]).append(sha)
    projects=r.extension('projects')
    key=projects.project_key(projects.project_name(r),r.ROOT)
    return tuple(Choice(text,tuple(ids),key) for text,ids in groups.items())

def options(r,link,rows=None):
    """Reuse the open review's event index. CLI requests build one on demand."""
    if rows is None:
        if not (r.HOME/'history.git').is_dir():return ()
        events=r.extension('privacy_search').history(r)
        rows=refs(events,(n for n,e in enumerate(events,1) if e['source']==link['agent']
                         and e.get('session')==r.fingerprint(link['session'])))
    if not rows:return ()
    with r.host.locked(r.HOME/'capture.lock',timeout=5):
        if (r.HOME/'reset.json').exists():raise ValueError(STALE)
        return _project(r,link,rows,r.extension('model_notes').read(r))

def verify(r,link,choices):
    """Under capture.lock, recheck only selected immutable commit headers and live labels."""
    labels=r.extension('model_notes')
    ids=[sha for item in choices for sha in item.commits]
    if (not ids or len(ids)!=len(set(ids)) or len(choices)!=len({item.text for item in choices})
            or any(not labels.SHA.fullmatch(sha) for sha in ids) or (r.HOME/'reset.json').exists()):
        raise ValueError(STALE)
    saved=labels.read(r)
    selected=set(ids)
    # Resolve sibling corrections only for a selected turn-wide label. The
    # remaining workflow reads no diff, file body, prompt or client transcript.
    if any(isinstance(saved.get(sha),dict) for sha in ids):
        ids.extend(other for other in saved if other not in selected)
    log=r.git('log','--no-walk=unsorted','--no-show-signature','--format=%H%x09%s','--stdin',
              stdin=('\n'.join(ids)+'\n').encode())
    title=r.extension('events').TITLE
    rows=[]
    for line in log.splitlines():
        sha,_,subject=line.partition('\t')
        match=title.match(subject)
        if not match or match[1]!=link['agent']:
            if sha in selected:raise ValueError(STALE)
            continue
        rows.append((sha,match[2],match[3]))
    if _project(r,link,rows,saved,selected=selected)!=choices:raise ValueError(STALE)

def compose(notes,choices):
    if not choices:return notes
    return notes+' | Models for selected steps | '+' | '.join(item.text for item in choices)

def choose(r,link):
    items=options(r,link)
    if not items:raise ValueError('该会话暂无可附加的型号说明。')
    print('仅限本会话。user 为本人补填，client 为客户端上报。所选内容将随备注发送。')
    for n,item in enumerate(items,1):print(n,item.text)
    selected=input('输入编号，多个用空格分隔。回车不附加 > ').split()
    indices={str(n) for n in range(1,len(items)+1)}
    if not set(selected)<=indices:raise ValueError('无效的型号说明编号')
    return tuple(item for n,item in enumerate(items,1) if str(n) in selected)
