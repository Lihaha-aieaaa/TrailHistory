"""Small, explicitly submitted change notes. No chat reader, Git writes or network."""
import hashlib,json,os,re,sys
from pathlib import Path,PurePosixPath

FOLDER='milestones'
LIMIT=3
MAX_BYTES=4096
NAME=re.compile(r'([a-f0-9]{40})\.([a-z]{1,16})\.(main|subagent|unknown)\.([a-z0-9.\[\]-]{1,48})\.([a-f0-9]{16})\.json')
ROLES=('main','subagent','unknown')

def guide(r,t):
    project=r.HOME.name if r.HOME.parent==r.BASE/'projects' else 'default'
    if not re.fullmatch('[a-z][a-z0-9_-]{0,31}',project):raise ValueError('Invalid project')
    # The old per-user installation uses a different command. Never interpolate
    # an absolute path, a client-provided string or any archived data.
    cmd='trail-history'
    if not r.host.WINDOWS and r.BASE.name!=cmd and re.fullmatch('[a-z][a-z0-9-]{0,31}',r.BASE.name):
        entry=Path.home()/'.local/bin'/r.BASE.name
        if entry.is_symlink() and entry.resolve()==r.BASE/'recorder.py':cmd=r.BASE.name
    suffix=' --project '+project+' milestone'
    example=json.dumps(dict(file='src/example.py',client='unknown',role='unknown',model='unknown',
        goal=t('任务摘要','Brief goal','任務摘要'),why=t('问题与修改理由','Problem and reason for the change','問題與修改理由'),
        check=t('实测结果或未测项','Observed result or untested scope','實測結果或未測項')),ensure_ascii=False,separators=(',',':'))
    if r.host.WINDOWS:
        sample=("& {\n$OutputEncoding = [Text.UTF8Encoding]::new($false)\n@'\n"+example+
                "\n'@ | & \"$HOME/.local/bin/"+cmd+".cmd\""+suffix+"\n}")
    else:sample='"$HOME/.local/bin/'+cmd+'"'+suffix+" <<'TRAIL'\n"+example+"\nTRAIL"
    clients='/'.join(k for k in r.extension('adapters').names() if k!='external')
    return '\n'.join([
        t('请用 TrailHistory 在本项目留下简短的本机改动说明。只在关键取舍、改变方案或完成验证时写一次，普通编辑和逐文件修改跳过。每项任务通常 1–3 次。',
          'Use TrailHistory for a short local note only at a significant decision, change of plan or final verification. Skip routine edits. Usually 1–3 notes per task.',
          '請用 TrailHistory 在此專案留下簡短的本機修改說明。只在關鍵取捨、改變方案或完成驗證時寫一次，略過例行編輯。每項任務通常 1–3 次。'),
        t('在项目根目录用终端执行下方模板，替换 JSON 各值。file 填本次实际改过且已留档的一个相对文件路径，用 /。只记自己完成的部分，主代理和子代理分别填写。',
          'Run this template from the project root in a terminal. Replace the JSON values. Use / in the relative path of one file you changed and that has been recorded. Each agent reports only its own contribution.',
          '在專案根目錄用終端執行下方範本，替換 JSON 各值。file 填一個本次實際修改且已留存的相對檔案路徑，用 /。主代理和子代理各自只記自己完成的部分。'),
        'client = '+clients+'/unknown · role = main/subagent/unknown',
        t('model 只填已知的模型 ID，不确定用 unknown。goal 转述目标，why 说明理由，check 只写实际结果和未测项。合计不超过 360 字。不要附原对话、源码、日志、个人资料、凭据或内部推理。',
          'Use a known model ID or unknown. Summarize the goal, reason and actual checks or gaps in up to 360 characters. Omit original messages, code, logs, personal details, credentials and private reasoning.',
          'model 只填已知的模型 ID，不確定用 unknown。goal 轉述目標，why 說明理由，check 只寫實際結果和未測項。合計不超過 360 字。省略對話原文、原始碼、日誌、個資、憑證和內部推理。'),
        sample,
        t('若并发修改同一文件且无法确定版本，跳过。命令不可用、已暂停或被拒绝时简要报告，不强制留档、不更改权限、不上传、不清理。',
          'Skip ambiguous same-file edits. If unavailable, paused or rejected, say so briefly. Do not force capture, change permissions, upload or delete.',
          '若同一檔案同時被修改且無法確定版本，略過。指令無法使用、暫停或遭拒時簡要回報，不強制留存、不更改權限、不上傳、不清理。')])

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
    if not r.prompt_text('\n'.join(text.values())):raise ValueError('Rejected by local privacy check')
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
