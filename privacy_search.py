"""Scoped, read-only views for agents. Never serialize matched text or filenames."""
import re
from collections import Counter

# Path *shapes*, not a list of names considered private. Archives use actual Git
# paths. In a cleaned trace, quoted paths may include spaces and non-Latin names.
PATH=re.compile(r"""["'“‘「]([^"'“”‘’「」\r\n]{1,480}\.[\w+-]{1,16})["'”’」]|(?<![\w./\\-])([\w.@~+/\\-]{1,480}\.[\w+-]{1,16})(?![\w/\\-])""")
STANDALONE=re.compile(r'(?:[a-zA-Z]:)?[\w.@~+/\\-]+(?: [\w.@~+/\\-]+)*\.[\w+-]{1,16}')
MAX_ITEMS=500
MAX_POSITIONS=24

class Index:
    def __init__(self):
        self.items={}
        self.truncated=False
        self.unavailable=0

    def record(self,kind,value,n,role):
        if not value or value in ('.','..'):return
        if len(value)>240 or not value.isprintable():
            self.unavailable+=1
            return
        key=(kind,value)
        item=self.items.get(key)
        if item is None:
            if len(self.items)>=MAX_ITEMS:
                self.truncated=True
                return
            flags=[]
            if not value.isascii():flags.append('non_ascii')
            if re.search(r'\d{3}',value):flags.append('digits')
            if ' ' in value:flags.append('spaces')
            if '@' in value:flags.append('at_sign')
            if len(value)>40:flags.append('long')
            if value.startswith('.'):flags.append('hidden')
            item=dict(id=('F' if kind=='filename' else 'D')+str(len(self.items)+1),
                      kind=kind,flags=flags,count=0,positions=[],roles=[],more=False)
            self.items[key]=item
        item['count']+=1
        if role not in item['roles']:item['roles'].append(role)
        if n not in item['positions']:
            if len(item['positions'])<MAX_POSITIONS:item['positions'].append(n)
            else:item['more']=True

    def add_path(self,path,n,role):
        parts=path.replace('\\','/').split('/')
        for part in parts[:-1]:
            if part.endswith(':') or (part.startswith('[') and part.endswith(']')):continue
            self.record('directory',part,n,role)
        self.record('filename',parts[-1],n,role)

    def add(self,text,n,role):
        if '.' not in text:return
        if len(text)<=480 and ('/' in text or '\\' in text) and STANDALONE.fullmatch(text):
            # A command like "pytest src/test.py" must not create a directory named "pytest src".
            if ' ' in text.replace('\\','/').partition('/')[0]:
                text=text.split(' ',1)[1]
            return self.add_path(text,n,role)
        for m in PATH.finditer(text):
            path=m[1] or m[2]
            if path.rsplit('.',1)[1].isdigit():continue
            self.add_path(path,n,role)

    def archive(self,r,events,steps):
        for n in steps:
            for change in events[n-1]['files']:
                _,sep,name=change.partition('\t')
                if not sep or not r.allowed(name):
                    self.unavailable+=1
                    continue
                self.add_path(name,n,'archive')

    def correlate(self,archive):
        # A name match can span unrelated folders. Never assert file identity.
        for key,item in self.items.items():
            row=archive.items.get(key)
            item['candidate_steps']=row['positions'] if row else []
            item['more_candidates']=bool(row and row['more'])

    def public(self,kind=None,pick=()):
        # IDs are local positions, not hashes of private names. Never accept a
        # literal probe (which would turn a read-only report into a guessing oracle).
        chosen=[i for i in self.items.values() if (not kind or i['kind']==kind) and (not pick or i['id'] in pick)]
        if pick and len(chosen)!=len(set(pick)):raise ValueError('Unknown local item')
        return dict(items=chosen,truncated=self.truncated,unavailable=self.unavailable,
                    counts=dict(Counter(i['kind'] for i in self.items.values())))

def archive_for_review(r,events,scope):
    archive=Index()
    if scope:
        steps=sorted(scope['selected_round_steps']+scope['other_round_steps'])
        archive.archive(r,events,steps)
        archive.model_refs=r.extension('draft_models').refs(events,steps)
    return archive

def history(r):
    with r.host.locked(r.HOME/'capture.lock',timeout=5):
        if (r.HOME/'reset.json').exists():raise ValueError('Busy')
        return r.extension('report').history(r)

def prompt_audit(r,lo,hi):
    """Read only selected prompt bodies. No links, test messages or original sessions."""
    if (r.HOME/'reset.json').exists() or (r.HOME/'maintenance').exists():raise ValueError('Busy')
    archive=r.extension('segments')
    _,rows=archive.history(r)
    if hi>len(rows):raise ValueError('Unknown step')
    selected={n:rows[n-1] for n in range(lo,hi+1) if rows[n-1].action=='prompt'}
    messages=archive._messages(r,selected.values())
    policy=r.extension('prompt_policy')
    items=[]
    for n,row in selected.items():
        title,_,body=messages[row.sha].partition('\n\n')
        text=body.removesuffix('\n')
        veto=policy.refusal(text)
        _,reason=policy.candidate(r,text,veto=veto)
        flags=[]
        if veto=='record':flags.append('record_refused')
        if veto=='share' or 'scope=local_only' in title.split():flags.append('share_refused')
        if reason=='masked':flags.append('mask_required')
        elif reason in ('credential','private'):flags.append('high_risk')
        elif reason not in ('stored','opt_out'):flags.append('unavailable')
        if 'record_refused' in flags:advice='review_retention'
        elif 'share_refused' in flags or 'high_risk' in flags:advice='keep_local'
        elif 'mask_required' in flags:advice='review_masking'
        else:advice='review_locally'
        items.append(dict(step=n,flags=flags or ['no_match'],advice=advice))
    return dict(format='trailhistory.privacy/1',basis='archive_prompts',read_only=True,
                session_reviewed=False,external_scan=False,sharing_verified=False,items=items,
                non_prompt_steps=[n for n in range(lo,hi+1) if n not in selected])

def open_review(r,name,*,recheck=False,allow_blocked=False):
    """Read the existing copy. Only an explicit external recheck needs the source digest."""
    share=r.extension('share')
    link,folder=share.local_review(r,name)
    index=Index()
    if recheck:summary=share.recheck_local(r,link,folder,index=index)
    else:summary=share.inspect_copy(r,link,folder,index=index,allow_blocked=allow_blocked)
    if summary.get('superseded'):return link,folder,summary,index,None,Index()
    events=history(r) if (r.HOME/'history.git').is_dir() else []
    scopes=share.coverage(r,events,[link])
    scope=scopes[0] if scopes else None
    archive=archive_for_review(r,events,scope)
    return link,folder,summary,index,scope,archive

def search(r,a):
    common=dict(format='trailhistory.privacy/1',read_only=True,session_reviewed=False)
    if a.review is not None:
        link,_,summary,index,scope,archive=open_review(r,a.review)
        index.correlate(archive)
        # File digests bind the private UI only. Keep them out of agent-facing output.
        public={k:v for k,v in summary.items() if k not in ('report_sha256','reviewed_sha256')}
        common.update(basis='review',agent=link['agent'],trace=public,coverage=scope,scope='whole_session',
                      archive_incomplete=not scope or bool(archive.unavailable or archive.truncated))
    else:
        index=Index()
        events=history(r)
        if a.task is not None:
            tasks=r.extension('tasks')
            chosen=sorted(tasks.select(tasks.from_events(r,events),task_id=a.task))
        else:
            if not 0<a.step<=len(events):raise ValueError('Unknown step')
            chosen=[a.step]
        index.archive(r,events,chosen)
        common.update(basis='archive',steps=chosen)
    return dict(common,**index.public(a.kind,a.pick))

def numbers(steps,limit=12):
    return ' '.join('#'+str(n) for n in steps[:limit])+(' …' if len(steps)>limit else '') if steps else '—'

SKIPPED={'withheld':'会话已排除提示词记录或分享','open':'会话尚未结束','index_only':'仅有项目索引','disabled':'客户端未授权',
         'background':'包含后台子任务，无法独立还原主会话',
         'branch':'分支缺少独立原件','unbound':'缺少可信的原件定位','incomplete':'缺少开始或结束事件',
         'ambiguous':'无法确定最新轮次'}

def exclusions(r,skipped,tr=str):
    names=r.extension('adapters').names()
    return [names[agent]+'  ·  '+'   '.join(tr(SKIPPED[key])+' × '+str(n) for key,n in sorted(counts.items()))
            for agent,counts in sorted(skipped.items())]

def evidence(row,tr=str):
    """Use the same limits and evidence labels for the terminal and desktop."""
    if not row:return [tr('没有足够的留档证据。')]
    lines=[tr('此轮步骤')+'  '+numbers(row['selected_round_steps']),
           tr('同一会话其他步骤')+'  '+numbers(row['other_round_steps'])]
    tests=row.get('check_steps',[])
    if tests:
        def label(t):
            code=t['exit_code']
            result='#'+str(t['step'])+' exit='+('?' if code is None else str(code))
            if t['evidence']!='observed' or t['result'] not in ('passed','failed'):
                result+=' ('+t['evidence']+', '+t['result']+')'
            return result
        lines.append(tr('验证记录')+'  '+('…  ' if len(tests)>4 else '')+'  →  '.join(map(label,tests[-4:])))
    elif not row['checks']:lines.append(tr('未找到验证记录。'))
    if row['changed_after_check']:
        lines.append(tr('验证之后还有改动，未见复测。')+'  '+numbers(row['edits_after_check']))
    if related:=row.get('related'):
        for role,name in (('parent','上级轮次'),('child','子代理轮次')):
            targets=[x['agent']+' '+x['round'] for x in related if x['relation']==role]
            if targets:lines.append(tr(name)+'  '+' · '.join(targets[:3])+(' …' if len(targets)>3 else ''))
        lines.append(tr('只发送选中会话。请在备注中说明协作分工，其他会话需单独复核。'))
    return lines

def describe(r,info):
    basis=info['basis']
    if basis=='archive_prompts':
        print('仅检查所选步骤已留档的提示词。未读原始会话，未运行外部扫描，未修改或上传。')
        flags={'record_refused':'拒绝记录','share_refused':'拒绝分享','mask_required':'需遮盖',
               'high_risk':'高风险','unavailable':'无法判断','no_match':'未命中规则'}
        advice={'review_retention':'请本人核对是否保留','keep_local':'请勿分享',
                'review_masking':'请本人核对遮盖范围','review_locally':'请本人在本机复核'}
        for row in info['items']:
            print('#'+str(row['step']),'、'.join(flags[f] for f in row['flags']),'·',advice[row['advice']])
        if info['non_prompt_steps']:print('没有独立提示词的步骤',numbers(info['non_prompt_steps'],50))
        print('未覆盖未留档内容，检查结果不代表可以分享。')
        return
    if basis=='archive_only':
        print('仅检查项目目录规则与留档索引，未读原始会话，未上传。')
        print('项目被排除，跳过会话。' if info['excluded'] else
              '项目在允许范围内，具体会话需另行核对。' if info['permitted'] else '项目未获允许，跳过会话。')
        print('按客户端列出待核对的完整会话',len(info['candidates']))
        covered={row['round'] for row in info['sessions']}
        for row in info['candidates']:
            if row['round'] not in covered:print(row['agent'],row['round'],'· 未找到关联步骤')
        for row in info['sessions']:
            print(row['agent'],'轮次',row['round'],'· 改动',row['changes'],'· 验证',row['checks'])
            print(*evidence(row),sep='\n')
        for line in exclusions(r,info['skipped']):print('未列入',line)
        return
    if basis=='review':
        trace=info['trace']
        scope=info['coverage']
        print('待本人复核整份无图会话 · 未上传。以下为本项目留档，原会话可能包含其他内容。')
        print(*evidence(scope),sep='\n')
        if scope:print('提示词步骤',numbers(scope['prompt_steps']),'  改动步骤',numbers(scope['edit_steps']))
        print('副本中提示词 {user} 条，文字回复 {assistant} 条，工具配对 {pairs} 组，未配对 {unmatched} 项。'.format(**trace))
        if not trace['reply_after_request']:print('最后一条提示词后缺少文字回复。')
        elif not trace['reply_after_tools']:print('最后一次工具调用后缺少文字回复。')
        if trace['gap_lines']:print('记录缺口 · 副本行',numbers(trace['gap_lines']))
        print('待核对',trace['unsure_count'],'项 · 副本行',numbers(trace['unsure']))
        if info['archive_incomplete']:print('留档对照不完整。')
        print('代号只在本份副本内有效，同名只表示可能有关。')
    else:print('仅检查留档名称 · 未读会话，未上传。代号只在本次范围内有效。步骤',numbers(info['steps']))
    labels={'spaces':'含空格','digits':'连续数字','non_ascii':'非 ASCII','hidden':'点开头','long':'较长','at_sign':'含 @'}
    for item in info['items']:
        where=('副本行' if basis=='review' else '留档步骤')+' '+numbers(item['positions'],MAX_POSITIONS)
        if item['more']:where+=' …'
        if item.get('candidate_steps'):
            where+=' · 同名候选步骤 '+numbers(item['candidate_steps'],MAX_POSITIONS)+(' …' if item['more_candidates'] else '')
        flags='、'.join(labels[k] for k in item['flags'])
        print(item['id'],'文件' if item['kind']=='filename' else '目录','×'+str(item['count']),where,flags)
    if info['truncated'] or info['unavailable']:print('列表未覆盖全部内容，仍需逐行检查。')
    if basis=='review':
        print('下一步请在本机复核窗口检查全文和疑点，在「额外遮盖」中核对代号。')
        if scope and scope['context_steps']:
            print('仅限本人本机查看提示词和说明，每轮列出最后一次改动或一条输入。')
            print('下方为标准安装命令。如果入口不同，沿用刚才的启动入口，只复制从 --project 开始的部分。')
            prefix=r.extension('projects').command_prefix(r)
            for n in scope['context_steps']:print(prefix,'timeline context --step',n)
