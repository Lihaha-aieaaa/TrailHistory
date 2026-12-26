"""Read-only data for desktop version graphs. No source scans or client log lookups."""
import argparse,json,re,subprocess,time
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
    label=names.get(name) or t('本地','Local','本機')
    if name=='kimi' and role=='kimi-cli':label+=' CLI'
    if name=='kimi' and role=='kimi-app':label+=t(' 桌面',' Desktop',' 桌面')
    if name=='codex' and role=='desktop/IDE':label+=t(' 桌面/IDE',' Desktop/IDE',' 桌面/IDE')
    if name=='codex' and role=='cli':
        label+=' CLI'
        if launcher=='antigravity':label='Antigravity → '+label
    if role=='subagent':label+=t(' 子代理',' subagent',' 子代理')
    return label

def step(n,e,tests,group,t,names):
    info=[]
    if group:info.append(group)
    if e.get('session'):info.append(e['session'])
    if e.get('parent_round'):
        parent=names.get(e.get('parent_agent'))
        if parent:info.append(t('上级 ','Parent ','上層 ')+parent)
    elif e.get('candidate_parent_round') or e.get('candidate_parent_session'):
        info.append(t('上级仅为候选','Possible parent only','上層僅為候選'))
    if e['files']:info.append(t('作者未确认','Author unconfirmed','作者未確認'))
    test=tests.get(n,{})
    tone={'passed':'ok','failed':'bad'}.get(test.get('result'),'warn' if test else '')
    if test and test['evidence']!='observed':
        info.append(t('仅为命令结果','Command result only','僅為指令結果'))
    return dict(n=n,id=e['commit'],source=client(e['source'],e.get('mode'),e.get('local_launcher'),t,names),
                action=t(*ACTIONS[e['action']]) if e['action'] in ACTIONS else t('留档','Recorded','留檔'),
                info=' · '.join(info),result=e.get('result','').split(' · ')[0] or ('exit=?' if test else ''),tone=tone)

def annotations(batch,latest,t,names):
    hints={}
    for e in batch:
        for name,blob in e['blobs'].items():
            facts=[]
            if e['parent']:
                if latest.get(name)==blob:
                    facts.append(t('至今仍已删除','Still deleted','至今仍已刪除') if blob[0]=='000000' else
                                 t('与当前留档完全相同','Matches current archive','與目前留檔完全相同'))
                elif latest[name][0]=='000000':facts.append(t('后来删除','Later deleted','後來刪除'))
                elif blob[0]=='000000':facts.append(t('后来重建','Later restored','後來重建'))
                else:facts.append(t('后来有修改','Changed later','後來有修改'))
            candidate=e.get('candidate_files',{}).get(name) or e.get('candidate_session')
            if candidate:
                facts.append(t('本地候选','Local candidate','本機候選')+' · '+
                             client(candidate['client'],candidate.get('role'),candidate.get('launcher'),t,names)+' · '+candidate['session'])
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
        text.append(t('此版本的完整源码后来再次出现。','This exact tree reappeared later.','此版本的完整原始碼後來再次出現。'))
    return ' '.join(text)

def retained(r):
    with r.lock('capture.lock'):
        events=r.extension('report').history(r,local=True,timeline=True)
    baseline=events.pop(0) if events and events[0]['source']=='baseline' else None
    return baseline,events

def archive(r,t):
    baseline,events=retained(r)
    r.extension('associations').decorate(r,events)
    catalog=r.extension('adapters')
    names=catalog.names()|{'git':'Git'}
    analysis=r.extension('versions').analyze(events,catalog.CLIENTS)
    tasks=r.extension('tasks').analyze(events,analysis['collaboration'])['tasks']
    groups={n:f'T{i:02}' for i,task in enumerate(tasks,1) for n in task['steps']}
    versions=analysis['versions']
    # Include the real baseline as V00 without renumbering the existing exported V01..Vn.
    if baseline:
        versions.insert(0,dict(first=0,last=0,commit=baseline['commit'],tree=baseline['tree'],tests=[]))
    latest={name:blob for e in events for name,blob in e['blobs'].items()}
    rows=[]
    for link in r.extension('version_graph').layout(versions):
        pos=link['number']-1
        node=versions[pos]
        first,last=node['first'],node['last']
        batch=events[first-1:last] if first else []
        first_event=batch[0] if first else baseline
        tests={test['step']:test for test in node['tests']}
        steps=[step(n,e,tests,groups.get(n),t,names) for n,e in enumerate(batch,first)]
        assigned=list(dict.fromkeys(groups[s['n']] for s in steps if s['n'] in groups))
        group=' · '.join(assigned[:2])+(' …' if len(assigned)>2 else '')
        files=[change for e in batch for change in e['files']]
        sha=node['commit']
        summary=[]
        if first:summary.append(f'#{first}'+(f'–{last}' if last>first else ''))
        if tests:summary.append(t(f'{len(tests)} 次验证',f'Checks: {len(tests)}',f'{len(tests)} 次驗證'))
        summary.extend(list(dict.fromkeys(s['source'] for s in steps))[:3])
        caption=title(files,t) if files else (steps[0]['action'] if steps else t('项目起点','Initial snapshot','專案起點'))
        # Only show a narrowly formatted imported version, never raw commit subjects.
        releases=[match[1] for e in batch if e['source']=='git' and
                  (match:=re.match(r'^(v?[0-9]+[.][0-9]+[.][0-9]+|(?:beta|rc)[.][0-9]+)·',e['action']))]
        if releases:caption=releases[0]+' · '+caption
        parent=versions[link['parent']-1]['commit'] if link['parent'] else None
        if baseline:
            for k in ('number','parent','origin','abandoned_by'):
                if link[k] is not None:link[k]-=1
        if link['origin']==0 and link['number']==1:
            # V01 may only contain the first request or check, still on the baseline.
            link.update(origin=None,state='continued' if pos+1<len(versions) else 'current')
        detail=describe(link,t)
        if not first:
            detail=t('选择为比较基准，可查看从起点到任一版本的净变化。',
                     'Set this as the base to compare later versions with the initial tree.',
                     '設為比較基準，可查看從起點到任一版本的淨變更。')
        if not first and baseline['action']=='retained':
            caption=t('清理后保留的起点','Retained baseline','清理後保留的起點')
        if any(e['source']=='note' and e['action']=='boundary' for e in batch):
            caption=t(*ACTIONS['boundary'])
            detail=t('展示保留源码之间的净变化。已移除区间的步骤和单步差异不可用，不计作模型修改。',
                     'Net changes between retained snapshots. The intervening steps and individual diffs are unavailable. No author is implied.',
                     '顯示保留原始碼之間的淨變化。已移除區間的步驟和單步差異無法取得，不計為模型修改。')
        if pos==0 and not baseline:
            link['boundary']=True
            detail=t('较早的历史未保存在本机。','Earlier history is not retained locally.','較早的歷史未保存在本機。')
        if link['origin'] is not None:caption=t('恢复至','Restore','還原至')+' '+version(link['origin'])+' · '+caption
        rows.append(dict(link,id=sha,short=sha[:8],label=version(link['number']),title=caption,group=group,
                         summary=' · '.join(summary),state_text=t(*STATES[link['state']]),time=stamp(first_event['timestamp']),
                         refs=[],parents=[parent] if parent else [],files=files,files_truncated=False,steps=steps,
                         detail=detail,hints=annotations(batch,latest,t,names)))
    return dict(rows=rows,refs=[],current='',available=True,truncated=not bool(baseline))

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

def main(r,argv):
    parser=argparse.ArgumentParser(prog='timeline',allow_abbrev=False)
    parser.add_argument('view',choices=('archive','git','compare','patch'))
    parser.add_argument('--lang',choices=('zh','en','zh-Hant'),default='zh')
    parser.add_argument('--ref',default='')
    parser.add_argument('--source',choices=('archive','git'),default='archive')
    parser.add_argument('--id',default='')
    parser.add_argument('--file',default='')
    parser.add_argument('--base')
    args=parser.parse_args(argv)
    t=tr(args.lang)
    if args.view=='archive':data=archive(r,t)
    elif args.view=='git':data=branches(r,t,args.ref)
    else:data=delta(r,args,t)
    print(json.dumps(data,separators=(',',':')))
