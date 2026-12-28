"""Small, explicitly submitted change notes. No chat reader, Git writes or network."""
import hashlib,json,os,re,sys
from pathlib import Path,PurePosixPath

FOLDER='milestones'
LIMIT=3
MAX_BYTES=4096
NAME=re.compile(r'([a-f0-9]{40})\.([a-z]{1,16})\.(main|subagent|unknown)\.([a-z0-9.\[\]-]{1,48})\.([a-f0-9]{16})\.json')
ROLES=('main','subagent','unknown')

def guide(r,t):
    prefix=r.extension('projects').command_prefix(r)+' milestone'
    example=json.dumps(dict(file='src/example.py',client='unknown',role='unknown',model='unknown',
        goal=t('本次要求','Requested outcome','本次要求'),
        why=t('观察到的问题和实际改动','Observed problem and change','觀察到的問題和實際修改'),
        check=t('验证命令、结果和未测项','Command, result and gaps','驗證指令、結果和未測項')),ensure_ascii=False,separators=(',',':'))
    if r.host.WINDOWS:
        sample=("& {\n$OutputEncoding = [Text.UTF8Encoding]::new($false)\n@'\n"+example+
                "\n'@ | "+prefix+"\n}")
    else:sample=prefix+" <<'TRAIL'\n"+example+"\nTRAIL"
    clients='/'.join(r.extension('adapters').names())
    return '\n'.join([
        t('先确认任务目标和验收方式。最后一次修改后运行相关检查。用 TrailHistory 按任务写一条本机说明，改变方案时可加一条。只读调查跳过。',
          'Confirm the goal and acceptance criteria. Run relevant checks after the last edit. Leave one local TrailHistory note at the end, plus another only for a key change of plan. Skip routine edits and read-only work.',
          '先確認目標和驗收方式。最後一次修改後執行相關驗證。用 TrailHistory 按任務留一則本機說明，關鍵轉折時可再寫。唯讀調查略過。'),
        t('在项目根目录替换下方 JSON 示例值再执行。file 用自己改过、已留档且版本明确的一个文件的相对路径，用 / 分隔。多人改同一文件且版本不明时跳过。',
          'Replace the JSON values and run from the project root. For file use one recorded file you changed, relative to the root, with / separators. Skip ambiguous concurrent edits.',
          '在專案根目錄替換下方 JSON 範例值再執行。file 選自己修改、已留存且版本明確的一個檔案，使用以 / 分隔的相對路徑。多人修改同一檔案且版本不明時略過。'),
        t('主模型和子代理各记自己的工作。client 填实际执行的客户端，model 只填已知的公开型号。无法确认的字段用 unknown。',
          'Each agent reports its own work. Use the executing client and only a known public model ID. Use unknown for uncertain fields.',
          '主模型與子代理各記自己的工作。client 填實際執行的用戶端，model 只填已知的公開型號。不確定的欄位填 unknown。'),
        'client = '+clients+'/unknown · role = main/subagent/unknown',
        t('goal 转述要求，why 写问题和改法，check 写实跑命令、结果和未测项。失败后重试要保留前后结果，不猜退出码。三项合计最多 360 字。省略原话、源码、日志、个人资料、凭据和内部推理。',
          'Summarize goal, why and check in 360 characters total. Include the observed issue, fix, actual command, result and gaps. Keep failures and retries. Never guess exit codes. Omit quotes, code, logs, personal details, credentials and private reasoning.',
          'goal 轉述要求，why 寫問題和改法，check 寫實際指令、結果和未測項。失敗後重試須保留前後結果，不猜退出碼。三項合計最多 360 字。省略原話、原始碼、日誌、個資、憑證和內部推理。'),
        sample,
        t('stored=true 表示已写入，duplicate=true 表示已有。不可用或被拒时说未写入，不改用其他文件。本指令只授权写本机说明。读取旧对话、改权限、上传和清理均在授权范围外。',
          'stored=true means saved, duplicate=true means already present. Report no write if unavailable or rejected. Never switch files, read past chats, change permissions, upload or delete.',
          'stored=true 表示已寫入，duplicate=true 表示已有。無法使用或遭拒時說明未寫入，不改用其他檔案。本指令只授權寫本機說明。讀取舊對話、變更權限、上傳與清理均在授權範圍外。'),
        t('回复用户时说清交付、实测和缺口、留档状态（有回执则附 id 前 8 位）。根据本次证据给一条可操作的改进建议，说明下次如何验证。没有依据就不猜。',
          'Report the change, checks, gaps and note status to the user. Include the first 8 characters of the receipt id if available. Suggest one improvement grounded in this run and a way to verify it. Do not speculate.',
          '回覆使用者時說明交付、實測和缺口、留存狀態（有回執則附 id 前 8 碼）。根據本次證據給一項可行的改進建議，說明下次如何驗證。沒有依據就不猜。')])

def folder(r,sha=None):
    d=r.HOME/FOLDER
    if sha:
        if not re.fullmatch('[0-9a-f]{40}',sha):raise ValueError('Invalid note step')
        d=folder(r)/sha[:2]
    if r.host.linked(d) or d.resolve()!=d or (d.exists() and not d.is_dir()):
        raise ValueError('Invalid local notes directory')
    return d

def identity(r,client,role,model):
    return (isinstance(client,str) and (client=='unknown' or client in r.extension('adapters').names())
            and role in ROLES and (model=='unknown' or bool(r.extension('adapters').model(model))))

def entries(r,sha=None):
    root=folder(r)
    if not root.exists():return
    if sha:groups=[folder(r,sha)]
    else:
        groups=[]
        for p in root.iterdir():
            if not re.fullmatch('[a-f0-9]{2}',p.name) or r.host.linked(p) or not p.is_dir():
                raise ValueError('Unexpected notes directory')
            groups.append(p)
    for d in groups:
        if not d.exists():continue
        with os.scandir(d) as items:
            for entry in items:
                if sha and not entry.name.startswith(sha+'.'):continue
                m=NAME.fullmatch(entry.name)
                if not m and entry.name.startswith('.'):
                    # A crash may have left the atomic writer's temporary file.
                    if entry.name.endswith('.new') and entry.is_file(follow_symlinks=False):continue
                if not m or m[1][:2]!=d.name or not entry.is_file(follow_symlinks=False):
                    raise ValueError('Unexpected local note')
                yield m

def index(r,sha=None):
    """Only read filenames. A submission or detail view touches one bucket."""
    result={}
    for m in entries(r,sha):
        if not identity(r,*m.groups()[1:4]):continue
        rows=result.setdefault(m[1],[])
        if len(rows)<LIMIT:rows.append(dict(client=m[2],role=m[3],model=m[4],entry=m[0]))
    return result

def clean_fields(data):
    if not isinstance(data,dict) or not {'why','check'}<=data.keys()<= {'why','check','goal'}:
        raise ValueError('Expected a reason and a check')
    if not all(isinstance(v,str) and v.strip() and v.isprintable() and not re.search(r'https?://|www\.|[~]/|(?:^|\s)/\S+|[A-Za-z]:[\\/]',v,re.I)
               for v in data.values()) or sum(map(len,data.values()))>360:
        raise ValueError('Use short plain-text values, 360 characters total')
    return {k:v.strip() for k,v in data.items()}

def parse(r,stream):
    def unique(items):
        obj=dict(items)
        if len(obj)!=len(items):raise ValueError('Duplicate field')
        return obj
    payload=stream.read(MAX_BYTES+1)
    if len(payload)>MAX_BYTES:raise ValueError('Note too long')
    try:data=json.loads(payload.decode('utf-8-sig'),object_pairs_hook=unique)
    except (ValueError,RecursionError):raise ValueError('Expected a single UTF-8 JSON object') from None
    if not isinstance(data,dict):raise ValueError('Expected an object')
    name=data.pop('file',None)
    if (not isinstance(name,str) or not name or not name.isprintable() or len(name)>512 or PurePosixPath(name).as_posix()!=name
            or '\\' in name or any(c in name for c in '*?') or not r.allowed(name) or r.BLOCK.search(name)):raise ValueError('File outside project selection')
    client,role,model=(data.pop(k,'unknown') for k in ('client','role','model'))
    if not identity(r,client,role,model):raise ValueError('Use a standard client, role and model ID or unknown')
    expected=data.pop('id',None)
    if expected is not None and not (isinstance(expected,str) and re.fullmatch('[a-f0-9]{40}',expected)):
        raise ValueError('Invalid step')
    return name,client,role,model,expected,clean_fields(data)

def target(r,name,expected):
    """Resolve only this file, not a possibly unrelated latest project commit."""
    p=r.ROOT/name
    stat=r.host.regular_file(p)
    if stat.st_size>1024*1024:raise ValueError('File too large')
    with r.host.open_source(p,expected=stat) as f:body=f.read(1024*1024+1)
    blob=hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest()
    raw=r.git('--literal-pathspecs','log','-1','--no-show-signature','--format=%H%x00%P%x00%s',
              '--raw','-z','--no-abbrev','--no-renames','--no-ext-diff','--no-textconv','main','--',name)
    parts=raw.removesuffix('\0').split('\0')
    if len(parts)!=5:raise ValueError('No matching retained file change')
    sha,parent,title,line,actual=parts
    fields=line.split()
    if (not re.fullmatch('[a-f0-9]{40}',sha) or not re.fullmatch('[a-f0-9]{40}',parent)
            or title.startswith(('[baseline ','[note ')) or actual!=name or len(fields)!=5
            or fields[-1] not in ('A','M') or fields[1]!=('100755' if stat.st_mode&0o111 else '100644')
            or fields[3]!=blob or (expected and sha!=expected) or not same_file(r,p,stat)):
        raise ValueError('File not yet captured or step changed. Do not attach to another version.')
    return sha,stat

def same_file(r,p,before):
    s=r.host.regular_file(p)
    return os.path.samestat(s,before) and (s.st_mtime_ns,s.st_ctime_ns,s.st_size,s.st_mode)==(before.st_mtime_ns,before.st_ctime_ns,before.st_size,before.st_mode)

def submit(r,stream,cwd):
    def active():
        if (not r.accepts_directory(cwd) or not r.scope.active(r) or
                any((r.HOME/k).exists() for k in ('capture.issue','storage.issue','reset.json'))):
            raise ValueError('Use the selected active project, with no pending capture errors')
    active()
    name,client,role,model,expected,text=parse(r,stream)
    body=json.dumps(text,ensure_ascii=False,sort_keys=True).encode()
    digest=hashlib.sha256(body).hexdigest()[:16]
    # Never hold a capture lock while running the privacy filter. Pin the
    # step before scanning and recheck under lock in case a writer intervenes.
    with r.lock('capture.lock'):
        active()
        sha,stat=target(r,name,expected)
        filename=f'{sha}.{client}.{role}.{model}.{digest}.json'
        dest=folder(r,sha)/filename
        notes=index(r,sha).get(sha,[])
        if any(n['entry']==filename for n in notes):
            if read(r,filename)!=text:raise ValueError('Inconsistent note')
            return dict(id=sha,stored=False,duplicate=True)
        if len(notes)>=LIMIT:raise ValueError('Step already has three notes')
        r.extension('storage').guard(r)
        generation=(r.HOME/'history.git').stat()
    checked='\n'.join(text.values())
    if r.prompt_text(checked)!=checked:raise ValueError('Rejected by local privacy check')
    with r.lock('capture.lock'):
        active()
        if (not os.path.samestat(generation,(r.HOME/'history.git').stat()) or
                not same_file(r,r.ROOT/name,stat)):raise ValueError('Project or file changed')
        root=folder(r)
        root.mkdir(mode=0o700,exist_ok=True)
        d=folder(r,sha)
        d.mkdir(mode=0o700,exist_ok=True)
        if len(index(r,sha).get(sha,[]))>=LIMIT and not dest.exists():raise ValueError('Step already has three notes')
        if dest.exists() or r.host.linked(dest):
            if read(r,filename)!=text:raise ValueError('Inconsistent note')
            return dict(id=sha,stored=False,duplicate=True)
        # r.write uses the same JSON encoding used to compute the digest.
        # Refresh the root stamp so a pending deletion review becomes stale.
        r.write(dest,text)
        os.utime(root,None)
        return dict(id=sha,stored=True,duplicate=False)

def read(r,filename):
    m=NAME.fullmatch(filename)
    if not m or not identity(r,*m.groups()[1:4]):raise ValueError('Invalid note')
    with r.host.open_source(folder(r,m[1])/filename) as f:body=f.read(MAX_BYTES+1)
    if len(body)>MAX_BYTES or hashlib.sha256(body).hexdigest()[:16]!=m[5]:raise ValueError('Invalid content')
    return clean_fields(json.loads(body.decode('utf-8')))

def retain(r,stage,mapping):
    """Run only inside the owner-approved local removal transaction."""
    for m in entries(r):
        if m[1] not in mapping:continue
        content=read(r,m[0])
        sha=mapping[m[1]]
        out=stage/FOLDER/sha[:2]
        out.mkdir(mode=0o700,parents=True,exist_ok=True)
        r.write(out/(sha+m[0][40:]),content)

def main(r,argv):
    if argv:raise ValueError('Pipe one JSON note to milestone on stdin. Use timeline guide for a template.')
    try:
        print(json.dumps(submit(r,sys.stdin.buffer,Path.cwd())))
    except (OSError,RuntimeError,ValueError,UnicodeError):
        raise ValueError('Note not saved. Check the selected project, file version, privacy and field limits.') from None
