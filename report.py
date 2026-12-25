"""Offline project history and optional per-step patches for local review."""
import json,re,html,time,os,subprocess,tempfile,platform
from pathlib import Path

def history(r):
    corrections=r.read(r.HOME/'verified-results.json',{})
    rows=r.git('-c','core.quotepath=false','log','--reverse','--format=%x1e%H %P%x09%T%x09%at%x09%s%x1f%b%x1d','--name-status','--no-renames','main').split('\x1e')
    events=[];links={}
    for row in rows:
        if not row.strip():continue
        headline,_,body=row.strip().partition('\x1f')
        header=headline.strip()
        message,_,changes=body.partition('\x1d')
        files=changes.splitlines()
        ids,tree,ts,subject=header.split('\t',3)
        sha,*parent=ids.split()
        match=re.match(r'^\[([a-z][a-z0-9_-]{0,31}) ([a-f0-9]{10}|local)\] (\S+)(.*)',subject)
        if not match:continue
        if match[1]=="baseline":continue
        source,turn,action,details=match.groups()
        if turn not in links:links[turn]=r.relationship(turn)
        link=links[turn]
        label=link.get('group','')
        metadata=dict(commit=sha,parent=parent[0] if parent else None,tree=tree,
                utc=time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime(int(ts))),
                source=source,trigger=source,timestamp=int(ts),round=turn,session=r.fingerprint(link['session']) if link.get('session') else None,
                mode=link.get('mode','unknown'),parent_session=r.fingerprint(link['parent']) if link.get('parent') else None,
                call_id=link.get('call_id'),confidence=link.get('confidence'),candidate_parent_round=link.get('candidate_parent_round'),
                candidate_parent_session=link.get('candidate_parent_session'),task=label,trace=link.get('trace'),edge=link.get('edge'),depth=link.get('depth',0),
                parent_agent=link.get('parent_agent') or None,parent_round=link.get('parent_round') or None,action=action,files=[f for f in files if re.match(r"^[AMD]\t",f)] if parent else [])
        if action=='test':
            # Older test commits store the exit code only in the body if files also changed.
            result=details.split(' | ')[0].strip()
            if 'exit=' not in result:
                result=next((f for f in message.splitlines() if 'exit=' in f and '\t' not in f),'exit=?')
            if corrections.get(sha)=='sandbox_unavailable':
                metadata['recorded_result']=result
                result=result.split(' exit=')[0]+' · 沙箱启动或授权受阻，未执行测试'
                metadata['verification']='sandbox_unavailable'
            elif 'tool_error=1' in result:
                metadata['verification']='tool_error'
                result+=' · 工具错误，未确认测试执行'
            metadata['result']=result
        metadata['attribution']='unknown' if metadata['files'] else 'not_applicable'
        events.append(metadata)
    return events

def diff(r,*args):
    return subprocess.check_output([r.GIT,'--git-dir='+str(r.HOME/'history.git'),'-c','core.hooksPath='+os.devnull,'-c','core.autocrlf=false',
            'diff','--no-ext-diff','--no-textconv','--binary','--full-index','--no-renames',*args],
            env=r.host.environment()|{'HOME':str(r.HOME),'GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1','GIT_ATTR_NOSYSTEM':'1'},
            timeout=90)

def baseline(r,path,obj):
    if not obj['complete_range']:
        raise ValueError('A retained baseline and contiguous range are required. No partial package was written.')
    base=obj['base']
    obj['base_tree']=r.git('rev-parse',base+'^{tree}')
    empty=r.git('hash-object','-t','tree','--stdin',stdin=b'')
    (path/'base.patch').write_bytes(diff(r,empty,base,'--'))
    locks={'package-lock.json','yarn.lock','pnpm-lock.yaml','uv.lock','requirements.txt','Cargo.lock'}
    def lockfiles(rev):
        return [p for p in r.git('-c','core.quotepath=false','ls-tree','-r','--name-only',rev).splitlines() if Path(p).name in locks]
    info=dict(export_host=dict(system=platform.system(),system_version=platform.release(),arch=platform.machine(),
              python=platform.python_version(),git=r.execute([r.GIT,'--version'])),
              baseline_locks=lockfiles(base),final_locks=lockfiles(obj['head']),
              omitted=['Untracked assets, private settings, installed dependencies and external services'],
              notice='Export host only. Runtime and test reproducibility are unverified.')
    (path/'environment.json').write_text(json.dumps(info,indent=2)+'\n')
    (path/'replay.py').write_bytes(Path(__file__).with_name('replay.py').read_bytes())
    license_file=Path(__file__).with_name('LICENSE')
    if license_file.exists():(path/'LICENSE-TrailHistory').write_bytes(license_file.read_bytes())
    obj.update(source_replay=True,notice='Contains tracked baseline sources and patches. No full conversations or runtime environment.')

def build(r,group,out,auto=False,standalone=False):
    if group and not re.fullmatch('[a-zA-Z0-9_-]{1,24}',group):raise ValueError('invalid task')
    # Pin the bare object store against compaction for exports. Capture only
    # needs to be locked while reading the index of commits.
    with r.lock('capture.lock' if auto else 'push.lock'):
        r.extension('storage').guard(r)
        if auto:
            events=history(r)
        else:
            with r.lock('capture.lock'):events=history(r)
        if group:
            trace=next((e['trace'] for e in events if e['round']==group and e['trace']),group)
            def included(e):return e['task']==group or e['round']==group or e['trace']==trace
            found=[i for i,e in enumerate(events) if included(e)]
            if not found:raise ValueError('no matching task in retained history')
            events=events[found[0]:found[-1]+1]
            for e in events:e['unconfirmed']=not included(e)
        if not events and not auto:raise ValueError('no events yet')
        versions=r.extension('versions')
        data=versions.analyze(events,r.extension('adapters').CLIENTS)
        info=dict(build=r.build_id(),analysis=data['summary'])
        if auto:
            with tempfile.TemporaryDirectory(dir=r.HOME) as tmp:
                path=Path(tmp)
                obj=dict(trailhistory_version=r.VERSION,steps=events,base=events[0]['parent'] if events else None,head=r.head(),
                         complete_range=not (r.HOME/'history.git/shallow').exists())
                obj.update(info)
                document(path,obj,None,True,data)
                r.scan(path)
                os.replace(path/'index.html',r.HOME/'latest.html')
                return obj['head']
        out.mkdir(mode=0o700,parents=True,exist_ok=True)
        dest=out/((group or 'project')+'-'+events[-1]['commit'][:10]+('-v6-'+info['build']+'-'+str(r.read(r.HOME/'graph.json',{}).get('revision',0))+('-source' if standalone else '')))
        if dest.exists():
            if standalone:r.extension('replay').verify(dest,executable=r.GIT)
            print(dest/'index.html')
            return dest
        with tempfile.TemporaryDirectory(dir=out) as temp:
            path=Path(temp)/'review';path.mkdir()
            for n,e in enumerate(events,1):
                if not e['parent']:continue
                args=[e['parent'],e['commit'],'--']
                if not e['files'] or e.get('unconfirmed'):continue
                # Preserve bytes and trailing whitespace for replay.
                patch_bytes=diff(r,*args)
                name=f'{n:03d}-{e["commit"][:9]}.patch'
                (path/name).write_bytes(patch_bytes)
                e['patch']=name
            obj=dict(trailhistory_version=r.VERSION,format=1,base=events[0]['parent'],head=events[-1]['commit'],steps=events,
                     complete_range=bool(events[0]['parent']) and not any(e.get('unconfirmed') for e in events),
                     notice='Project step index only. Original agent traces and source baseline are not included.')
            obj.update(format=3,source_replay=False,environment_verified=False)
            obj.update(info)
            versions.export(path,data)
            if standalone:baseline(r,path,obj)
            (path/'timeline.json').write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            document(path,obj,group,data=data)
            if standalone:
                replay=r.extension('replay')
                checks={f.name:replay.digest(f) for f in path.iterdir()}
                (path/'SHA256.json').write_text(json.dumps(checks,sort_keys=True,indent=2)+'\n')
                replay.verify(path,executable=r.GIT)
            r.scan(path)
            path.rename(dest)
        print(dest/'index.html')
        return dest

def forest(rows,trace):
    """Preserve sibling order and group children even if events interleave."""
    selected={e['round']:e for e in rows if e.get('trace')==trace}
    children={}
    for key,e in selected.items():
        p=e.get('parent_round')
        children.setdefault(p if p in selected else None,[]).append(key)
    stack=list(reversed(children.get(None,[])))
    seen=set()
    while stack:
        key=stack.pop()
        if key in seen:continue
        seen.add(key)
        e=selected[key]
        label={'call':'跨模型调用 '+(e.get('call_id') or ''),'native':'原生子代理','declared':'指定接力',
               'root':'主会话','unresolved':'上游未确认'}.get(e.get('edge'),'未确认')
        if e.get('confidence')=='inferred':
            hint='轮次 '+e['candidate_parent_round'] if e.get('candidate_parent_round') else '会话 '+(e.get('candidate_parent_session') or '?')
            label+=' · 候选上游'+hint+'（未合并）'
        yield e,label
        stack.extend(reversed(children.get(key,[])))

def graph(events):
    esc=html.escape
    traces=list(dict.fromkeys(e['trace'] for e in events if e.get('trace')))
    if not traces:return ''
    parts=['<section class="chains"><h2>协作关系</h2>']
    for trace in reversed(traces):
        parts.append(f'<div class="chain"><b>协作链　{esc(trace)}</b>')
        for e,label in forest(events,trace):
            parent=e.get('parent_round')
            upstream=' ← '+esc(parent) if parent else ''
            parts.append(f'<p style="padding-left:{min(9,e["depth"])*1.25}em">{"↳ " if parent else ""}<strong>{esc(e["trigger"])}</strong> · {esc(label)}　<code>{esc(e["round"])}{upstream}</code></p>')
        parts.append('</div>')
    return ''.join(parts)+'</section>'


def document(path,obj,group,auto=False,data=None):
    esc=html.escape
    events=obj['steps']
    title=esc(group or '项目修改历史')
    code=sum(bool(e.get('files')) for e in events)
    sessions=len({e['session'] for e in events if e['session']})
    tests=sum(e['action']=='test' for e in events)
    parts=['''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>项目留档</title><style>
body{font:16px/1.65 system-ui;background:#f6f6f1;color:#173934;margin:0 auto;padding:4vw;max-width:1080px}h1{font-size:2.3rem;letter-spacing:-1px;margin:.3em 0}h2{margin:1.4em 0 .6em;font-size:1.2rem}small,code{font:13px/1.6 ui-monospace,monospace;overflow-wrap:anywhere}a{color:#006f66}header,article{padding:22px;background:white;border-radius:12px;margin-bottom:10px}article{border-left:4px solid #348875;display:grid;grid-template-columns:minmax(160px,24%) 1fr;gap:15px}article.bad{border-color:#c66034}article.note{border-color:#9bada8}b{font-size:17px}p{margin:.4em 0}.muted{color:#586f69}input{padding:10px 14px;border-radius:7px;border:1px solid #9bada8;max-width:90%}.chain{border-left:4px solid #246a60;padding:14px 20px;margin-bottom:12px;background:#fff;border-radius:10px}.chain p{overflow-wrap:anywhere}details{margin-bottom:12px}summary{padding:12px;background:#deebe3;cursor:pointer;border-radius:8px}article[hidden],details[hidden]{display:none}@media(max-width:640px){article{display:block}}
header{overflow-wrap:anywhere}
</style><body>''',f'<header><small>TrailHistory v{esc(obj["trailhistory_version"])}　/　UTC</small><h1>{title}</h1><b>{len(events)} 步　 ·　 {sessions} 个会话　 ·　 {code} 步代码变化　 ·　 {tests} 次验证尝试</b>',
        f'<p class="muted">起点 <code>{obj["base"] or "本地历史已截短"}</code><br>终点 <code>{obj["head"]}</code></p>',
        '<p>按顺序对照会话短编号和每一步的改动。不含原始对话及起点源码。导出分享前请复核改动。</p>']
    if obj.get('source_replay'):
        parts[-1]='<p>含完整受监控基线源码和逐步补丁。解压后执行 <code>python3 -I replay.py</code> 核验每一步。未打包运行环境、素材或对话。请勿直接公开。</p>'
    if not obj['complete_range']:parts.append('<p>部分历史缺失或有归属不明的步骤，不能直接完整重放。</p>')
    if not auto:
        parts.append('<a href="timeline.json">步骤 JSON</a>　<a href="versions.json">版本 JSON</a>　<a href="versions.schema.json">Schema</a>　<a href="versions.csv">下载 CSV</a>')
    parts.append('</header>')
    if data:
        stats=data['summary']
        parts.append(f"""<section class="chain"><small>BUILD {esc(obj['build'])} · SOURCE VERSIONS</small>
<h2>{stats['versions']} 个源码版本　·　{stats['multiple_clients']} 个有多客户端活动</h2>
<p>测试退出成功 {stats['passed']}　失败 {stats['failed']}　未知 {stats['unknown']}　受阻或工具错误 {stats['sandbox_unavailable']+stats['tool_error']}</p>
<p>{stats['changes_without_result']} 个改动版本缺少单独的测试退出结果。</p>
<p class="muted">连续相同的源码树归为一版。客户端仅代表触发来源，不能证明作者或委派关系。测试按采集时的版本展示，无法证明运行全程源码一致。仅统计选中范围的步骤。</p>
<select id="version" aria-label="源码版本" style="max-width:100%;padding:9px" onchange="filterSteps()"><option value="">全部版本</option>""")
        for v in data['versions']:
            labels=','.join(v['clients']) or '未识别客户端'
            tags=(' · 补录' if v['reconstructed'] else '')+(' · 部分步骤待核对' if v['uncertain_steps'] else '')
            parts.append(f"""<option value="{v['first']},{v['last']}">步骤 {v['first']}–{v['last']} · {v['tree'][:10]} · {esc(labels)} · {len(v['files'])} 文件 · {len(v['tests'])} 次测试{tags}</option>""")
        parts.append('</select></section>')
    parts.append(graph(events))
    parts.append("""<h2>按提交顺序浏览（采集时间）</h2><p><input type="search" id="query" placeholder="筛选会话、来源或文件" aria-label="筛选" oninput="filterSteps()">　<label><input type="checkbox" id="changes" onchange="filterSteps()"> 只看源码改动</label></p>
<script>
function filterSteps(){
 const query=document.getElementById('query').value.toLowerCase();
 const changes=document.getElementById('changes').checked;
 const selection=document.getElementById('version')?.value || '';
 const [start,end]=selection.split(',').map(Number);
 document.querySelectorAll('article').forEach((item,i)=>{
   item.hidden=(changes && !item.hasAttribute("data-change")) || !!(selection && (i+1<start || i+1>end)) || !item.textContent.toLowerCase().includes(query);
 });
 for(const block of document.querySelectorAll('details')){
   block.open=!!(selection || query || changes);
   block.hidden=!block.querySelector('article:not([hidden])');
   block.querySelector('summary').hidden=block.open;
 }
}
</script>""")
    def run_key(e):
        if (e['round']!='local' and e['files'] and not e.get('unconfirmed')
                and e['action'] in ('edit','shell','tool','checkpoint')):
            return e['trigger'],e['round']
    end=0;fold=False
    for n,e in enumerate(events,1):
        if n>end:
            key=run_key(e)
            end=n
            while key and end<len(events) and run_key(events[end])==key:end+=1
            fold=end>n
            if fold:
                count=len({f.split('\t',1)[-1] for item in events[n-1:end] for f in item['files']})
                parts.append(f'<details><summary>{esc(key[0])} 触发 · 轮次 {esc(key[1])} · {end-n+1} 步连续改动 · {count} 个文件 · 作者未确认</summary>')
        label={'delegation-pending':'上游未确认','prompt':'收到需求','subagent':'派出子代理','test':'测试','edit':'编辑','shell':'终端改动','change':'文件变化'}.get(e['action'],e['action'])
        if e.get('confidence')=='inferred' and e['action']=='subagent':label='旧版推断，未确认委派'
        mode={'subagent':'子代理','terminal-child':'跨模型子代理','unresolved':'上游未确认','declared-child':'指定接力','harness':'主会话','cli':'命令行','kimi-app':'桌面','kimi-cli':'命令行','app-cli':'应用或命令行','unknown':'未确认'}.get(e['mode'],e['mode'])
        result=e.get('result','')
        style='bad' if e.get('verification') or re.search(r'exit=(?!0\b)',result) else 'note' if not result and not e['files'] else ''
        changed=' data-change' if e['files'] else ''
        parts.append(f'<article class="{style}"{changed}><div><small>{n:02d} · {esc(e["utc"])}</small><br><b>{esc(e["source"])}　{esc(mode)}</b><br><code>{esc(e["session"] or "—")}</code>')
        if e.get('trace'):parts.append(f'<br><small>协作链 {esc(e["trace"])} · 第 {e["depth"]+1} 层</small>')
        if e.get('parent_round'):parts.append(f'<br><small>来自 {esc(e["parent_agent"] or "")} · {esc(e["parent_round"])}</small>')
        if e['parent_session']:parts.append(f'<br><small>父会话 {esc(e["parent_session"])}</small>')
        parts.append(f'</div><div><b>{esc(label)}</b>　<code>{e["commit"][:12]} · {esc(e["round"])}</code>')
        if e['task']:parts.append('<p>任务　<code>'+esc(e['task'])+'</code></p>')
        if e.get('unconfirmed'):parts.append('<p>同期其他步骤，归属待核对</p>')
        if result:
            parts.append('<p><code>'+esc(result)+'</code></p>')
            if e['files']:parts.append('<p>同时观察到源码变化，测试对应版本待核对。</p>')
        if e['files']:parts.append('<p class="muted">上方为触发来源 · 实际修改作者未确认</p>')
        for f in e['files']:parts.append('<p><code>'+esc(f)+'</code></p>')
        if e.get('patch'):parts.append(f'<a href="{e["patch"]}">查看这一步的补丁</a>')
        parts.append('</div></article>')
        if fold and n==end:parts.append('</details>')
    if not events:
        parts.append('<p class="muted">尚无记录。请修改并保存一个纳入留档的源文件，稍后刷新。</p>')
    (path/'index.html').write_text(''.join(parts)+'</body></html>',encoding='utf-8')
