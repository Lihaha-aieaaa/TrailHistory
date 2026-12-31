#!/opt/homebrew/bin/python3 -IB
"""Local, source-only history for one project. Never execute commands from hook input."""
import argparse, contextlib, hashlib, json, os, re, stat
import subprocess, sys, tempfile, time
import importlib.util
from pathlib import Path

VERSION='1.0.0-rc.11'
RUNTIME=('recorder.py','capture.py','prompt_policy.py','adapters.py','client_access.py','client_check.py','calls.py','invocations.py','projects.py','hooks.py','watch_backend.py','monitor.py','events.py','lineage.py','launches.py','views.py','sources.py','report.py','replay.py','share.py','trace_sources.py','trace_input.py','session_store.py','opencode_plugin.py','opencode_trace.py','zcode_trace.py','harness_trace.py','kimi_trace.py','sent_reviews.py','redactions.py','redaction_panel.py','review_reader.py','review_advice.py','review_batch.py','privacy.py','privacy_search.py','trace_review.py','storage.py','bridge.mjs','gitleaks.toml','host.py','startup.py','login.py','update.py','remote.py','connections.py','versions.py','cleanup.py','segments.py','file_guard.py','file_restore.py','file_guard_panel.py','owner_check.py','removal_panel.py','scope.py','actions.py','timeline.py','languages.py','tasks.py','dashboard.py','quality.py','originals.py','codex_dialogue.py','client_dialogue.py','discussion.py','vault_crypto.py','vault_store.py','vault_jobs.py','vault_panel.py','discussion_panel.py','protocol.py','associations.py','patch_match.py','turn_evidence.py','process_origin.py','launcher.py','artwork.py','milestones.py','model_notes.py','draft_models.py','agent_tree.py','participants.py','version_view.py','version_graph.py','branch_graph.py','desktop_timeline.py','health.py','health_panel.py','task_index.py','task_panel.py','coverage_panel.py','bound_archive.py','bound_codex.py','scope_update.py','public_trace.py','publication.py','collaboration_graph.py','collaboration_export.py','project_controls.py')
BASE=Path(__file__).resolve().parent
_modules={}

def context():
    return sys.modules[__name__]

def extension(name):
    if name in _modules:return _modules[name]
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().with_name(name+'.py'))
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _modules[name]=mod
    return mod

# This stdin-only tool does not initialize a project, read preferences or load clients.
if __name__=='__main__' and sys.argv[1:2]==['mask-tool']:
    try:sys.exit(extension('review_batch').main(sys.argv[2:]))
    except ValueError as error:raise SystemExit(str(error)) from None

host=extension('host')
scope=extension('scope')
COUNTS=dict(inventories=0,source_reads=0,source_bytes=0,source_scans=0,snapshots=0)

CFG=globals().get('project_config') or json.loads((BASE/'settings.json').read_text(encoding='utf-8'))
HOME=Path(CFG.get('home',BASE))
ROOT=Path(CFG['root'])
REPO=CFG['repo']
REPO_ID=CFG['repo_id']
GH=CFG['gh']
URL='https://github.com/'+REPO+'.git' if REPO else 'local-only'
SCANNER=Path(CFG['scanner'])
GIT=CFG.get('git') or host.git_exe()
SCOPE=set(CFG['scope'])
EXTENSIONS=scope.extra_suffixes(CFG)
EXTRA=set(CFG.get('extra',[]))
SKIP={'addons','dist','build','node_modules','vendor','preview','cache','logs','archive','backups',
      'agent_memory','private','secrets','credentials','saves','screenshots','exports','tmp','temp'}
SUFFIX={'.js','.mjs','.cjs','.ts','.tsx','.jsx','.css','.gd','.gdshader','.gdshaderinc','.tscn',
        '.tres','.py','.command','.sh','.h','.c','.cpp','.swift','.rs','.go','.cs','.gdextension'}
SPECIAL={'package.json','package-lock.json','pnpm-lock.yaml','yarn.lock','requirements.txt','uv.lock',
         'pyproject.toml','project.godot','tsconfig.json','Cargo.toml','Cargo.lock','Info.plist'}
BADNAME=re.compile(r'(?i)(?:^|[./_-])(?:secrets?|passwords?|token|api[_-]?key|credentials?|personal|private|auth|users?|session|id_rsa|cookies?|config\.local|backup|dump|history|chat|transcript)(?:[./_-]|$)|[\x00-\x1f:@\\]|(?:隐私|私人|学号|密码|心理课|通讯录|聊天记录)')
BLOCK=re.compile(r'(?i)(?:/Users/|/home/|/private/var/folders/|[A-Z]:\\Users\\|-----BEGIN [^\n]*PRIVATE KEY|\b(?:gh[pousr]_|github_pat_|sk-)[a-zA-Z0-9_-]{12,}|\bAKIA[A-Z0-9]{16}|\bbearer\s+[a-z0-9_.-]{8,}|(?:api[_-]?key|access[_-]?token|password|secret|private[_-]?key)["\x27]?\s*[:=]\s*["\x27]?[^\s"\x27]{5,}|[a-z0-9_.+-]{1,64}@[a-z0-9.-]+\.[a-z]{2,}|\b1[3-9]\d{9}\b|身份证|学号|心理课|个人信息|手机号|[A-Za-z0-9+/]{300}|\x00)')
# Only explicitly selected repository metadata, never arbitrary dotfiles.
def repo_file(rel,extra=None):
    return rel in (EXTRA if extra is None else extra) and (rel in ('.gitignore','.gitattributes') or
        re.fullmatch(r'\.github/workflows/[a-zA-Z0-9_-]+\.ya?ml',rel))
def allowed(rel,*,cfg=None):
    # Preview and project summaries use the same policy without rebinding a recorder.
    if cfg is None:cfg,names,extra,optional=CFG,SCOPE,EXTRA,EXTENSIONS
    else:names,extra,optional=cfg.get('scope_types',cfg['scope']),cfg.get('extra',()),cfg.get('extensions',())
    p=Path(rel)
    if p.is_absolute() or not p.parts or '..' in p.parts or BADNAME.search(rel):return False
    if cfg.get('excluded_files') and scope.excluded(cfg,p):return False
    kind=cfg.get('scope_types',{}).get(p.parts[0])
    if kind and kind!=('file' if len(p.parts)==1 else 'directory'):return False
    if p.parts[0] in names and repo_file(rel,extra):return True
    if any(x.startswith('.') or x.lower() in SKIP or x.lower().endswith(('.app','.framework','.bundle')) for x in p.parts):return False
    if (len(p.parts)>1 or not cfg.get('include_top')) and p.parts[0] not in names:return False
    if p.parts[0] in names and p.suffix.lower() in optional:return True
    if p.suffix=='.html':return p.name=='index.html' or rel in extra or (len(p.parts)>1 and p.name.isascii())
    return p.suffix in SUFFIX or p.name in SPECIAL or rel in extra or p.name.endswith(('.gd.uid','.gdshader.uid'))

def accepts_directory(folder):
    return scope.directory(context(),folder)

def stamp(st):return [st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_mode,st.st_ino]

def require_root():
    try:root=ROOT.lstat()
    except FileNotFoundError:raise RuntimeError('project not accessible or wrong root') from None
    if not stat.S_ISDIR(root.st_mode) or host.linked_info(root) or ROOT.resolve()!=ROOT or not all((ROOT/n).is_file() for n in CFG.get('markers',[])):raise RuntimeError('project not accessible or wrong root')
    if 'identity' in CFG and (root.st_dev,root.st_ino)!=tuple(CFG['identity']):
        raise RuntimeError('project directory replaced')

def inventory():
    COUNTS['inventories']+=1
    require_root()
    items={}
    for w,files in scope.folders(context()):
        for n in files:
            p=w/n;r=p.relative_to(ROOT).as_posix()
            if not allowed(r):continue
            st=p.lstat()
            if host.linked_info(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>1024*1024:raise RuntimeError('unsafe link or oversized source: '+r)
            items[r]=stamp(st)
    if sum(x[0] for x in items.values())>32*1024**2:raise RuntimeError('source size limit')
    return items

def write(path,data):
    tmp=path.with_name(f'.{path.name}.{os.getpid()}.{time.monotonic_ns()}.new')
    try:
        with tmp.open('x',encoding='utf-8') as stream:
            stream.write(json.dumps(data,ensure_ascii=False,sort_keys=True))
        host.status_io(path,os.replace,tmp,path)
    except FileExistsError:raise
    except BaseException:
        with contextlib.suppress(OSError):tmp.unlink()
        raise
def read(path,default=None):
    return json.loads(host.status_io(path,path.read_text,encoding='utf-8')) if path.is_file() else default

def cached(path,default=None):
    """Read only replaceable local indexes. Policy, receipts and originals use strict readers."""
    try:
        if host.linked(path):return default
        value=read(path)
        if isinstance(value,dict):return value
    except (OSError,ValueError,RecursionError):pass
    return default

def diagnostic(path):
    """Missing is normal ({}). Damaged diagnostics (None) must not hide other records."""
    row=cached(path)
    if row is None:return None if os.path.lexists(path) else {}
    stamp=row.get('time')
    if type(stamp) not in (int,float) or not 0<stamp<32503680000:return None
    if path.name=='heartbeat.json':
        counts=row.get('counts',{})
        if not isinstance(counts,dict) or any(type(v)!=int or v<0 for v in counts.values()):return None
        if any(not isinstance(row.get(k,''),str) for k in ('version','build','mode')):return None
    return row

def worker_state(beat,package_build):
    if beat is None:return 'attention'
    if not 0<=time.time()-beat.get('time',0)<16:return 'offline'
    if beat.get('version')!=VERSION or beat.get('package_build')!=package_build:return 'attention'
    return 'running'

def inventory_scope_pending():
    revision=CFG.get('scope_revision')
    return revision and cached(HOME/'inventory-scope.json',{}).get('revision')!=revision

def saved_inventory():
    items=cached(HOME/'files.json')
    if items is not None and all(isinstance(v,list) and len(v)==5 and
            all(type(x)==int for x in v) for v in items.values()):
        # Revocation freezes the last approved blob in history. A missing selected
        # file still counts as a deletion, an inactive path never does.
        if CFG.get('scope_revision'):return {name:v for name,v in items.items() if allowed(name)}
        return items
    return None

class SourceBlocked(RuntimeError):
    """A deterministic privacy rejection. Retry only after the selection changes."""
    inventory=None
    paths=None

def rejection_key(items):
    # Never persist paths or source contents from a rejected batch.
    values=[items,CFG.get('reviewed_lines'),VERSION,package_build()]
    return hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()

def execute(argv,cwd=None,timeout=60,stdin=None,*,index=None):
    env=host.environment()
    if index is not None:env['GIT_INDEX_FILE']=str(index)
    env.update(GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1',GIT_ATTR_NOSYSTEM='1',GIT_TERMINAL_PROMPT='0',
               GH_PROMPT_DISABLED='1',GH_NO_UPDATE_NOTIFIER='1',GH_HOST='github.com',LC_ALL='en_US.UTF-8')
    p=subprocess.run(argv,cwd=cwd or HOME,capture_output=True,input=stdin,env=env,timeout=timeout)
    if p.returncode:
        if p.returncode==23 and argv[0]==str(SCANNER) and '--exit-code=23' in argv:
            error=SourceBlocked('Source scanner found a sensitive pattern')
            if '--report-path=-' in argv:
                error.paths=extension('capture').findings(p.stdout,Path(argv[-1]))
            raise error
        err=p.stderr.decode(errors='replace').lower()
        info=[k for k in ('authentication','permission denied','not found','not permitted','could not resolve','failed to connect','rejected','denied','non-fast-forward','unable to access','shallow','timed out','403','401','404','certificate','lock','index','not a git') if k in err]
        raise RuntimeError(f'{Path(argv[0]).name} exit {p.returncode} '+','.join(info))
    text=p.stdout.decode()
    # NUL-delimited Git names can start with whitespace.
    return text if '-z' in argv else text.strip()

def account_rule():
    name=Path.home().name
    if not name:return None
    # Short login names such as "li" occur inside everyday identifiers.
    # Keep detecting whole tokens, filename segments and absolute home paths.
    if name.isascii() and name.isalnum() and len(name)<=4:
        return re.compile(r'(?<![a-z0-9])'+re.escape(name)+r'(?![a-z0-9])',re.I)
    return re.compile(re.escape(name),re.I)

def source_matches(rel,text):
    # Local secondary projects may pin reviewed detector literals and test fixtures.
    # The registry lives outside the source tree. Never exempt a file or a prompt.
    approved=CFG.get('reviewed_lines',{}).get(rel,())
    if REPO or HOME==BASE:approved=()
    for m in BLOCK.finditer(text):
        if not approved:
            yield m
            continue
        start=text.rfind('\n',0,m.start())+1
        end=text.find('\n',m.start())
        if end<0:end=len(text)
        if m.end()>end or hashlib.sha256(text[start:end].encode()).hexdigest() not in approved:
            yield m

def blocked_source(rel,text):
    return next(source_matches(rel,text),None) is not None

def read_selected(rel,st):
    # Use the selected inventory only. Reject replaced files even if their size did not change.
    path=ROOT/rel
    info=host.regular_file(path)
    if stamp(info)!=st:raise RuntimeError('source changed')
    b=host.read_stable(path,info,1024*1024)
    COUNTS['source_reads']+=1
    COUNTS['source_bytes']+=len(b)
    return b

def scan(out):
    # No rejected prompt text or transient prompt file on disk, even on a crash.
    stream=isinstance(out,bytes)
    args=[str(SCANNER),'stdin' if stream else 'dir','--redact','--no-banner','--exit-code=23',
          '--ignore-gitleaks-allow','--config',str(Path(__file__).resolve().with_name('gitleaks.toml'))]
    if not stream:args.extend(('--report-format=json','--report-path=-',str(out)))
    result=execute(args,timeout=40,stdin=out if stream else None)
    if not stream and result!='[]':raise RuntimeError('Unexpected scanner response')

def git(*args,repo=None,stdin=None,timeout=60,index=None):
    return execute([GIT,'--git-dir='+str(repo or HOME/'history.git'),
        '-c','core.hooksPath='+os.devnull,'-c','core.autocrlf=false','-c','gc.auto=0','-c','core.precomposeunicode=false',
        '-c','user.name=Trail History','-c','user.email=history@localhost',
        '-c','credential.helper=', '-c',extension('remote').helper(GH) if GH else 'credential.helper=',
        '-c','http.followRedirects=false',*args],timeout=timeout,stdin=stdin,index=index)

@contextlib.contextmanager
def lock(name):
    with host.locked(HOME/name):
        if name=='capture.lock' and (HOME/'reset.json').exists():
            extension('cleanup').recover(context())
        yield

def head():
    return git('rev-parse','--verify','refs/heads/main')
def reconcile():
    """With capture.lock held, recover the derived cursor after interrupted ref updates."""
    ref=HOME/'history.git/refs/heads/main'
    try:target=ref.read_text(encoding='utf-8').strip()
    except FileNotFoundError:
        # Shallow compaction may pack the main ref. Stay subprocess-free while idle.
        try:
            refs=(HOME/'history.git/packed-refs').read_text(encoding='utf-8').splitlines()
            target=next(line.split()[0] for line in refs if line.endswith(' refs/heads/main'))
        except (FileNotFoundError,StopIteration):target=head()
    if not re.fullmatch('[a-f0-9]{40}',target):target=head()
    last=cached(HOME/'last.json',{})
    if last.get('head')!=target or type(last.get('time'))!=int or not 0<=last['time']<32503680000:
        stamp,title=git('log','-1','--format=%at%x09%s',target).split('\t',1)
        m=re.match(r'^\[(\w+) [^]]+\] (\w+)',title)
        tool,step=m.groups() if m else ('unknown','recovered')
        # The ref can advance before *either* derived file is written. A cursor
        # repair is not evidence that files.json describes that tree.
        last=dict(head=target,time=int(stamp),tool=tool,step=step,count=None,recovered=True,partial=extension("capture").partial(title))
        write(HOME/'last.json',last)
    return last

def synced():
    value=cached(HOME/'sync.json',{}).get('head')
    if isinstance(value,str) and re.fullmatch('[0-9a-f]{40}',value):return value
def fingerprint(value):
    return extension('lineage').key(value)

SESSIONS=Path.home()/'.codex/sessions'

def command_status(data):
    return extension('events').command_status(data,open_rollout,extension('adapters').execution_error)

def prompt_text(text):
    policy=extension('prompt_policy')
    return policy.screened(context(),*policy.candidate(context(),text))[0]

@contextlib.contextmanager
def open_rollout(path,sid=None):
    path=Path(path)
    check=extension('originals')
    if not path.is_relative_to(SESSIONS) or not check.relative_path(path.relative_to(SESSIONS).as_posix()):
        raise ValueError('Invalid session path')
    if sid and (not check.ID.fullmatch(sid) or not check.valid('codex',path,sid)):raise ValueError('Session mismatch')
    with host.open_source(path) as f:
        yield f

def origin(path,sid=None):
    try:
        if not path:return 'unknown',''
        with open_rollout(path,sid) as f:
            meta=json.loads(f.readline(2*1024**2))['payload']
        if not isinstance(meta,dict) or (sid and meta.get('id',sid)!=sid):return 'unknown',''
        if 'cwd' in meta and not accepts_directory(meta['cwd']):return 'unknown',''
        return extension('adapters').codex_origin(meta)
    except (OSError,ValueError,TypeError,KeyError):pass
    return 'unknown',''

def tags(text):
    # A declared role is optional and distinct from the runtime that executed the task.
    role=re.match(r'^\[(GPT|ChatGPT|Codex|Claude|DeepSeek|Kimi|GLM|ZCode|Gemini|Antigravity|OpenCode)\]\s*',text,re.I)
    group=re.match(r'^\[任务[:：]([a-zA-Z0-9_-]{1,24})\]',text[role.end() if role else 0:])
    return (role[1].lower() if role else '',group[1] if group else '')

def record_model(kind,sid,task,model,*,activity=False):
    # Late evidence may enrich an existing link only. Maintain the raw
    # record, not an expanded lineage lookup that could persist inferred fields.
    adapters=extension('adapters')
    if model not in ('multiple','filtered') and not adapters.model(model):
        if not activity:return
        model=None
    path=HOME/'links'/(task+'.json')
    with lock('capture.lock'):
        existing=relationship(task)
        if not existing or existing.get('agent')!=kind or existing.get('session')!=sid:return
        confirmed=activity and adapters.suggestion_candidate(existing)
        if confirmed or adapters.model_change(existing,model):
            current=read(path)
            if confirmed:current['prompt_evidence']=existing['prompt_evidence']=True
            adapters.merge_model(current,model)
            write(path,current)
            adapters.merge_model(existing,model)
            if confirmed:write(HOME/'graph.json',dict(revision=time.time_ns()))
        return existing

def round_link(kind,task,data,start):
    received=time.time_ns()//1_000_000 if start else None
    sid=data.get('session_id','')
    if task=='local' or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',sid):return {}
    directory=HOME/'links'
    active=HOME/'current'
    path=directory/(task+'.json')
    existing=relationship(task)
    adapters=extension('adapters')
    model=adapters.observation(data)
    if existing:
        if existing.get('agent')!=kind or existing.get('session')!=sid:return None
        # Old suggestions were stored as prompts. A late tool or a retry with
        # an original is evidence even when no snapshot or new prompt follows.
        activity=adapters.suggestion_candidate(existing) and (not start or not adapters.codex_suggestion(data,data.get('prompt') or ''))
        if activity or adapters.model_change(existing,model):
            existing=record_model(kind,sid,task,model,activity=activity)
            if not existing:return None
        if not start:return existing
    # A late tool receipt or stop must not recreate a fully dismissed turn.
    if ((start or not existing) and data.get('turn_id') not in (None,'') and (HOME/'trimmed.json').exists()
            and extension('segments').dismissed(context(),kind,task)):
        return None
    spec=adapters.CLIENTS[kind]
    mode,parent=adapters.identity(kind,data,lambda path:origin(path,sid))
    native=mode=='subagent'
    raw=data.get('prompt') if isinstance(data.get('prompt'),str) else ''
    if (kind=='codex' and start and not existing and mode=='unknown' and adapters.codex_suggestion(data,raw)
            and not os.path.lexists(active/fingerprint(kind+'|'+sid))):
        # A one-shot desktop suggestion has no user turn. Never advance a
        # cursor, arm a backup, scan a source tree or overwrite a model hint.
        return None
    policy=extension('prompt_policy')
    text,reason,repeat,blocked='',None,None,False
    manual=None
    child=native
    upstream=data.get('_upstream',spec.launcher)
    if upstream and (upstream not in adapters.CLIENTS or not adapters.enabled(upstream,CFG)):
        upstream=''
    calls=extension('calls')
    # Only an explicit invocation ID suppresses a pending delegation. A shell
    # or command candidate never displaces an ordinary independent prompt.
    cid=(calls.identifier(upstream,data.get('_launcher'),data.get('_call'))
         if start and not native and mode not in ('side','rewind') else '')
    inherited=cid and calls.inherited(context(),cid,kind,sid,task)
    if start:
        result=policy.prepare(context(),raw,data,existing,native or (cid and not inherited) or raw.strip().startswith('[接力'))
        if result is None:return None
        text,reason,repeat,blocked=result
        if reason=='child' and not native and (not cid or inherited):
            handoff=re.match(r'^\[接力[:：]([0-9a-f]{10})\]',raw.strip())
            manual=handoff[1] if handoff else ''
            child=True
    launcher=adapters.harness_profile(kind,data.get('_profile'))
    if (start and not child and not existing and kind=='codex' and mode=='cli'
            and CFG.get('antigravity') and adapters.enabled('codex',CFG)):
        launcher=extension('process_origin').launcher()
    matched=''
    if reason=='stored' and not blocked and spec.prompt_match and mode in ('kimi-cli','app-cli'):
        # Missing or malformed optional evidence must not block prompt capture.
        try:matched=extension('launches').launch_parent(context(),kind,text,data.get('event_ms'))
        except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:notice('launches',exc)
    with lock('capture.lock'):
        extension('storage').guard(context())
        directory.mkdir(mode=0o700,exist_ok=True)
        active.mkdir(mode=0o700,exist_ok=True)
        existing=relationship(task)
        if inherited:
            # A conflicting receipt may have invalidated the edge while the scanner ran.
            if calls.inherited(context(),cid,kind,sid,task):cid=upstream=''
            else:text,reason,repeat,matched,manual,child='','child',None,'',None,False
        if start and reason!='disabled' and not policy.allowed_at(context(),received):
            text,reason,repeat,blocked,matched,manual,child='','disabled',None,True,'',None,native
        if repeat and existing.get('accepted_prompt')==repeat and (not blocked or existing.get('share_blocked')):return None
        if existing and (not start or existing.get('parent_round') or existing.get('edge')=='unresolved'):
            if blocked and not existing.get('share_blocked'):
                existing['share_blocked']=True
                write(path,dict(read(path),share_blocked=True))
                policy.restrict_session(context(),existing)
            return existing
        if blocked and text and not REPO and HOME==BASE:
            # A hook may have started before first-time remote binding.
            if extension('client_access').project_settings(context())[2].get('repo'):
                text,reason,repeat,matched='','opt_out',None,''
        role,group=tags(text)
        cursor=active/fingerprint(kind+'|'+sid)
        # A whole original includes previous turns. Keep only a sticky veto on
        # the existing project/session cursor, never the text that triggered it.
        native_round=data.get('_native_round')
        if kind=='opencode' and native:
            # A session ID alone never pins a task to a parent turn, even on the first observed round.
            turn=data.get('_parent_turn')
            native_round=turn_key(kind,parent,turn) if turn and parent else ''
        relation=extension('lineage').resolve(HOME,kind,sid,task,mode,parent,manual,data.get('_launcher'),
                                             matched,group,not (raw and not text),upstream,native_round)
        link=dict(agent=kind,session=sid,role=role,round=task,time=int(time.time()),**relation)
        blocked=bool(blocked or existing.get('share_blocked') or link.get('share_blocked'))
        if (kind not in ('gemini','antigravity') and data.get('turn_id') not in (None,'','None')
                and not data.get('_generated_turn') and not existing):link['explicit_turn']=True
        if blocked:link['share_blocked']=True
        if reason:link['prompt_reason']=reason
        if not existing and data.get('hook_event_name') in ('Stop','Interrupt'):link['end_only']=True
        for field in ('reported_model','model_filtered','model_steps','bridge_gap','attempts','attempts_truncated'):
            if field in existing:link[field]=existing[field]
        adapters.merge_model(link,model)
        if launcher:link['local_launcher']=launcher
        edge=link['edge']
        link.update(extension('originals').reference(context(),kind,data))
        if cid:link['pending_call']=cid
        write(path,link)
        if kind=='codex' and edge=='unresolved' and data.get('agent_id'):
            calls.observe(context(),'spawn:'+sid,'child',task)
            link=relationship(task)
            edge=link['edge']
        if cid:
            calls.observe(context(),cid,'child',task,launcher=data.get('_launcher'))
            link=relationship(task)
            edge=link['edge']
            if edge=='call':child=True
            blocked=blocked or link.get('share_blocked',False)
        if not link.get('end_only'):
            write(cursor,dict(round=task,share_blocked=True) if blocked else dict(round=task))
        if text or ((child or cid) and not existing):
            previous=reconcile()
            base=previous['head']
            action='prompt' if text else ('delegation-pending' if edge=='unresolved' or (cid and not child) else 'subagent')
            limit=' scope=local_only' if blocked and text and not REPO else ''
            partial=extension('capture').suffix(context(),previous)
            message=f'[{kind} {task}] {action} {link_label(link)}{limit}{partial}\n\n{text}\n'
            commit=git('commit-tree',base+'^{tree}','-p',base,stdin=message.encode())
            git('update-ref','refs/heads/main',commit,base)
            last=dict(head=commit,tool=kind,step=action,count=0,time=int(time.time()),partial=bool(partial))
            if previous.get('recovered'):last['recovered']=True
            write(HOME/'last.json',last)
            if text and repeat:
                link['accepted_prompt']=repeat
                # A supplied launcher/path or existing cursor may not otherwise
                # survive normalization. Never reclassify that prompt later.
                if kind=='codex' and repeat==adapters.CODEX_SUGGESTION:link['prompt_evidence']=True
                if not existing and (HOME/'discussion-backups').is_dir():
                    try:extension('vault_jobs').arm(context(),link,data,received)
                    except Exception:notice('backup',ValueError())
            if model:adapters.remember_step(link,commit,model)
            if model or (text and repeat):write(path,link)
        if start and not child:
            write(HOME/'prompt.json',dict(time=int(time.time()),task=task,stored=bool(text),reason=reason))
    return link

def relationship(task,cache=None):
    return extension('lineage').lookup(HOME,task,cache=cache)

def tree(key=None):return extension('views').tree(context(),key)
def collaboration(key=None):return extension('views').collaboration(context(),key)
def list_traces(group=None,external=False):return extension('views').list_traces(context(),group,external)

def link_label(link):
    if not link:return ''
    mode=link.get('mode','unknown')
    parent=link.get('parent','')
    fields=[mode,'session='+fingerprint(link['session'])]
    if parent:fields.append('parent='+fingerprint(parent))
    for key,tag in [('trace','trace'),('edge','edge'),('parent_round','from'),('call_id','call'),('role','role'),('group','task')]:
        if link.get(key):fields.append(tag+'='+link[key])
    return ' '.join(fields)

def turn_entry(kind,sid,turn):
    # Preserve historical round IDs while disambiguating two clients sharing an ID.
    if not sid:return 'local',{}
    token=sid+'|'+str(turn)
    task=fingerprint(token)
    previous=cached(HOME/'links'/(task+'.json'),{})
    if previous.get('agent',kind)!=kind:
        task=fingerprint(kind+'|'+token)
        previous=cached(HOME/'links'/(task+'.json'),{})
    return task,previous

def turn_key(kind,sid,turn):
    return turn_entry(kind,sid,turn)[0]

def event(kind,data):
    task=data.get('_round') if kind in ('gemini','antigravity') else None
    if not task:task=turn_key(kind,str(data.get('session_id','')),data.get('turn_id',''))
    action,details=extension('events').describe(kind,data,valid_test_path,open_rollout,extension('adapters').execution_error)
    return kind,task,action,details

def valid_test_path(path):
    return allowed(path) and not BLOCK.search(path) and (ROOT/path).is_file()

def remember_model_step(kind,task,commit,selection):
    """Caller holds capture.lock. Use raw state so late hooks retain concurrent facts."""
    if not selection or not re.fullmatch('[0-9a-f]{10}',task):return
    path=HOME/'links'/(task+'.json')
    current=extension('lineage').cursor(path)
    if current.get('agent')==kind and current.get('round')==task:
        if extension('adapters').remember_step(current,commit,selection):write(path,current)

def snapshot(kind,task,action,details='',label='',metadata_only=False,*,initial=None,trigger=None,on_partial=None,selection=''):
    with lock('capture.lock'):
        if kind!='baseline':scope.require_current(context())
        if kind!='baseline' and any(os.path.lexists(BASE/k) for k in ('maintenance','uninstalled')):raise RuntimeError('Installation in progress')
        path=HOME/'history.git'
        if not path.exists():
            if kind!='baseline':raise RuntimeError('baseline missing')
            # A partially initialized bare repository cannot be distinguished
            # from a damaged archive. Publish only a complete, empty repo.
            with tempfile.TemporaryDirectory(dir=HOME) as staging:
                fresh=Path(staging)/'history.git'
                execute([GIT,'init','--bare','--template=','-b','main',str(fresh)])
                fresh.rename(path)
        inventory_path=HOME/'files.json'
        if host.linked(inventory_path):raise ValueError('Linked inventory')
        warning=HOME/'capture.issue'
        rejected=os.path.lexists(warning)
        capture=extension('capture')
        marker={}
        if rejected:
            host.regular_file(warning)
            marker=cached(warning,{})
            if metadata_only:raise SourceBlocked('source review pending')
        if metadata_only:
            if not inventory_path.is_file():raise RuntimeError('missing inventory')
            prev={}
        else:prev=saved_inventory()
        last=reconcile() if prev is not None or kind!='baseline' else {}
        base=last.get('head')
        if metadata_only and last.get('partial'):raise SourceBlocked('source review pending')
        key=marker.get('rejected')
        damaged=rejected and not (isinstance(key,str) and re.fullmatch('[0-9a-f]{64}',key))
        repair=bool(base and (prev is None or last.get('recovered') or damaged))
        rescope=bool(base and not metadata_only and inventory_scope_pending())
        def save_inventory(items):
            write(inventory_path,items)
            # Publish this cursor last. A crash can only require another reconciliation.
            if rescope:write(HOME/'inventory-scope.json',dict(revision=CFG['scope_revision']))
        if repair or rescope:
            if metadata_only:raise RuntimeError('inventory recovery pending')
            if inventory_path.exists():host.regular_file(inventory_path)
            # A newly selected folder can be empty while its frozen HEAD still contains
            # files. Recover their names once, retaining valid stamps for unchanged peers.
            names=git('ls-tree','-r','--name-only','-z',base).split('\0')
            stamps={} if repair else prev
            prev={name:stamps.get(name) for name in names if name and allowed(name)}
            if not CFG.get('scope_revision') and len(prev)!=sum(bool(name) for name in names):
                raise RuntimeError('Archive scope needs review')
        if initial is not None and (base or kind!='baseline'):raise ValueError('Unexpected initial inventory')
        if prev is None:prev={}
        now=prev if metadata_only else (initial if initial is not None else inventory())
        if rejected and not repair and not rescope and not damaged and key==rejection_key(now):
            # All workers and hooks share this check while holding capture.lock.
            # A passing test must not be attached to a stale, pre-rejection tree.
            err=SourceBlocked('sensitive pattern in selected source')
            err.inventory=now
            raise err
        delta=[n for n,v in now.items() if prev.get(n)!=v]
        removed=prev.keys()-now.keys()
        # A selected but still empty source directory needs one baseline tree.
        refresh=bool(delta or removed) or initial is not None or repair
        recovered=last.get('partial') and not metadata_only
        if rescope and not refresh:save_inventory(now)
        if not refresh and action!='test' and not recovered:
            if rejected:notice('capture')
            return
        extension('storage').guard(context())
        held=set()
        if refresh:
            if rejected and not repair:held=capture.known(context(),marker,now,delta)
            try:tree,paths=capture.tree(context(),base,now,delta,removed,held)
            except SourceBlocked as exc:
                exc.inventory=now
                with contextlib.suppress(OSError):
                    write(warning,capture.warning(context(),now,problem=str(exc)))
                raise
            accepted=capture.inventory(prev,now,held)
            if held:
                issue=capture.warning(context(),now,held)
                # Never install a skip key before the safe peer changes are committed.
                if paths:write(warning,dict(time=issue['time'],problem='capture in progress'))
                else:
                    if base and (prev!=accepted or rescope):save_inventory(accepted)
                    if last.pop('recovered',None):write(HOME/'last.json',last)
                    write(warning,issue)
                    exc=SourceBlocked(issue['problem'])
                    exc.inventory=now
                    raise exc
            if base and not paths and action!='test' and not recovered:
                save_inventory(accepted)
                if last.pop('recovered',None):write(HOME/'last.json',last)
                if rejected:notice('capture')
                return
            if trigger and paths:
                event_info=trigger(paths)
                if event_info:kind,task,action,details,label=event_info
        else:
            # A test or a resolved partial snapshot can reference the existing tree.
            tree,paths=base+'^{tree}',[]
        if held and action=='test':
            # A test of the working tree did not verify this subset.
            action,details='change',''
        if recovered and not paths and action!='test':
            kind,task,action,details,label='filesystem','local','checkpoint','',''
        if paths and action in ('stop','start'):action='checkpoint'
        examples=', '.join(paths[:2])[:100]
        title=f'[{kind} {task}] {action} '+(details if action=='test' else examples)
        if paths and base:label=(label+' attribution=unknown').strip()
        if len(paths)>2:title+=f' (+{len(paths)-2})'
        if label:title+=' | '+label
        if held:title+=capture.PARTIAL
        text=title+'\n\n'+details+'\n'
        account=account_rule()
        # Generated client/action names can coincide with a login such as
        # "local" or "test". Only fixed test labels and numeric results are
        # exempt here. File paths, task labels and free text are still checked.
        if BLOCK.search(text) or (account and account.search(examples+'\n'+label)):
            raise RuntimeError('unsafe metadata')
        if account and account.search(details) and (action!='test' or
                extension('events').safe_result(details,lambda name:False)!=details):
            raise RuntimeError('unsafe metadata')
        commit=git('commit-tree',tree,*(['-p',base] if base else []),stdin=text.encode())
        if removed:require_root()  # Losing the whole project is not a deletion.
        git('update-ref','refs/heads/main',commit,base or '0'*40)
        if refresh:save_inventory(accepted)
        write(HOME/'last.json',dict(head=commit,tool=kind,step=action,count=len(paths),time=int(time.time()),partial=bool(held)))
        if held:
            write(warning,issue)
            if on_partial:on_partial(now)
        elif rejected:notice('capture')
        COUNTS['snapshots']+=1
        if selection:remember_model_step(kind,task,commit,selection)
        return commit

def private():
    if not REPO:raise RuntimeError('local only')
    info=json.loads(execute([GH,'api','repos/'+REPO,'--hostname','github.com'],timeout=25))
    extension('remote').verify(info,REPO,REPO_ID)

def sync(force=False):
    with lock('push.lock'):
        with lock('capture.lock'):
            target=head()
            if synced()==target and not force:return
        private()
        if (HOME/'paused').exists() or os.path.lexists(BASE/'maintenance'):return
        if synced()!=target:git('push',URL,target+':refs/heads/main',timeout=100)
        remote=git('ls-remote','--refs',URL,'refs/heads/main').split()
        if not remote or remote[0]!=target:raise RuntimeError('remote head mismatch')
        with lock('capture.lock'):
            write(HOME/'sync.json',{'head':target,'time':int(time.time())})
        print('synced',target[:12],flush=True)

def notice(where,msg=None):
    try:_notice(where,msg)
    except OSError:pass  # A full disk or FD table must not kill the watcher.

def _notice(where,msg=None):
    path=HOME/(where+'.issue')
    if msg is None:
        path.unlink(missing_ok=True);return
    # Only store local diagnostics, never tool input.
    safe=str(msg)[:170] if isinstance(msg,RuntimeError) else type(msg).__name__
    write(path,dict(time=int(time.time()),problem=safe))

def mark_bridge_gap(sid,turn):
    # A loader may stop in the middle of a turn. Mark only a confirmed local
    # link, never advance a cursor, resurrect a removed turn or touch the tree.
    if not isinstance(sid,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',sid):return
    if not isinstance(turn,str) or not re.fullmatch(r'[0-9]{1,16}',turn):return
    with lock('capture.lock'):
        task=turn_key('deepseek',sid,turn)
        path=HOME/'links'/(task+'.json')
        if not path.is_file() or path.resolve()!=path:return
        link=read(path)
        if (link.get('agent')!='deepseek' or link.get('session')!=sid or link.get('round')!=task
                or link.get('closed') or link.get('bridge_gap')):return
        write(path,dict(link,bridge_gap=True))
        write(HOME/'graph.json',dict(revision=time.time_ns()))

def record(kind,data,metadata_only=False):
    if (HOME/'paused').exists() or os.path.lexists(BASE/'maintenance') or kind not in extension('adapters').CLIENTS:return
    if 'identity' in CFG and [ROOT.stat().st_dev,ROOT.stat().st_ino]!=CFG['identity']:return
    # A manually protected document may be outside the source file types.
    # Only the guard receives its exact target. Normal capture rules still apply.
    if (data.get('hook_event_name')=='PostToolUse' and not metadata_only
            and str(data.get('tool_name','')).lower() in extension('associations').TOOLS
            and (HOME/'file-guard').is_dir() and scope.directory(context(),data.get('cwd'))):
        extension('file_guard').check_tool(context(),kind,data)
    if not scope.accepts(context(),data):return
    if data.get('hook_event_name')=='BridgeGap':
        if kind=='deepseek':mark_bridge_gap(data.get('session_id'),data.get('turn_id'))
        return
    try:
        storage=extension('storage')
        if storage.blocked(context()):storage.guard(context())
        if (data.get('hook_event_name') in (None,'PostToolUse') and
                str(data.get('tool_name','')).lower() in ('read','read_file','glob','grep','list_dir','list_files','view_image')):
            # Most reads need no work. A native child may only ever read:
            # register its first scoped turn without scanning or snapshotting files.
            adapters=extension('adapters')
            sid=data.get('session_id')
            model=adapters.observation(data)
            child=(kind=='codex' and data.get('agent_id') and data.get('_shared_session')
                   and sid==adapters.child_key(data['_shared_session'],data['agent_id']))
            if (child or model or kind=='codex') and isinstance(sid,str) and sid:
                task=data.get('_round') if kind in ('gemini','antigravity') else None
                if task:existing=relationship(task)
                elif child or data.get('turn_id') not in (None,''):
                    task,existing=turn_entry(kind,sid,'' if data.get('turn_id') is None else data['turn_id'])
                else:return
                if not existing and child:round_link(kind,task,data,True)
                elif existing and (adapters.model_change(existing,model) or adapters.suggestion_candidate(existing)):
                    record_model(kind,sid,task,model,activity=True)
            return
        e=event(kind,data)
        link=round_link(kind,e[1],data,e[2]=='start')
        if link is None:return  # duplicate, dismissed turn or client housekeeping
        child_check=None
        if link and extension('adapters').CLIENTS[kind].rollout and data.get('hook_event_name') in ('PostToolUse','Stop'):
            calls=extension('calls')
            if (data.get('hook_event_name')=='Stop' and link.get('rollout')
                    and (link.get('parent_agent')=='deepseek' or link.get('pending_call'))
                    and 'transcript_path' in data and (not isinstance(link['rollout'],str)
                    or data['transcript_path']!=str(SESSIONS/link['rollout']))):return
            if data.get('_spawned'):
                with lock('capture.lock'):calls.observe(context(),'spawn:'+data['_spawned'],'parent',e[1])
            else:child_check=calls.complete(context(),link,data)
        if link and data.get('hook_event_name') in ('PreToolUse','PostToolUse'):
            calls=extension('calls')
            sid=extension('adapters').launch_session(kind,data,link)
            cid=calls.identifier(kind,sid,data.get('tool_use_id'))
            if cid and (data.get('hook_event_name')=='PreToolUse' or e[2] in ('test','shell')):
                attempt=extension('invocations').receipt(extension('adapters'),kind,data,sid,calls.identifier) if data.get('invocation') else None
                with lock('capture.lock'):
                    finished=calls.observe(context(),cid,'parent',e[1],attempt=attempt)
                if finished:calls.reconcile_child(context(),finished,e[1],cid)
        if data.get('hook_event_name')=='PreToolUse':
            if link:extension('launches').note_launch(context(),e[1],(data.get('tool_input') or {}).get('command'))
            return
        if link and e[2]=='stop':
            with lock('capture.lock'):
                current=relationship(e[1])
                if not current or current.get('session')!=link.get('session'):return
                closed=dict(current,closed=True)
                if (child_check and not current.get('closed') and current.get('edge')=='call'
                        and current.get('call_id')==link.get('call_id') and current.get('rollout')==link.get('rollout')):
                    closed['child_check']=child_check
                if data.get('hook_event_name')=='Interrupt':closed['interrupted']=True
                if kind=='opencode' and data.get('_background_task'):closed['background_task']=True
                reply=data.get('last_assistant_message')
                if (data.get('_reply_observed') is True or (kind=='codex' and isinstance(reply,str) and reply.strip())) and not closed.get('reply_observed'):
                    closed['reply_observed']=True
                    write(HOME/'graph.json',dict(revision=time.time_ns()))
                # A durable queue entry must come before the marker that deduplicates Stop.
                if closed.get('backup_scope') and not current.get('closed'):
                    try:
                        digest=data.get('_reply_digest')
                        if not digest and kind=='codex' and isinstance(reply,str) and reply.strip():
                            digest=extension('client_dialogue').prompt_key(reply)
                        extension('vault_jobs').enqueue(context(),closed,digest)
                    except Exception:notice('backup',ValueError())
                if closed!=current:write(HOME/'links'/(e[1]+'.json'),closed)
            if kind=='codex' and not current.get('closed') and (HOME/'redactions.json').is_file():
                try:extension('redactions').closed(context(),closed)
                except Exception:notice('redactions',ValueError())
        # Readers record their own source timestamp and Kimi surface once in Reader.emit.
        if not metadata_only:
            now=time.time()
            seen=dict(time=now,occurred=now,action=e[2],mode=(link or {}).get('mode'))
            if profile:=extension('adapters').harness_profile(kind,data.get('_profile')):seen['profile']=profile
            write(HOME/(kind+'.seen'),seen)
        if metadata_only:
            if e[2]=='test':snapshot(*e,label=link_label(link),metadata_only=True)
            # The polling adapter tracks its own heartbeat, even for batched edits.
            elif e[2]=='edit':return (*e,link_label(link)) if link else None
        elif e[2]=='start':snapshot('filesystem','local','change')
        else:
            fresh=snapshot(*e,label=link_label(link),selection=extension('adapters').observation(data) if link else '')
            if not fresh and e[2]=='edit':
                try:extension('associations').hook(context(),kind,data,turn=e[1])
                except Exception as exc:notice('association',exc)
        notice('hook')
    except (SourceBlocked,storage.QuotaReached):pass  # A shared marker already explains why capture is blocked.
    except Exception as exc:notice('hook',exc)

def package_build():
    return cached(BASE/'manifest.json',{}).get('build')

def build_id():
    h=hashlib.sha256()
    for name in RUNTIME:
        h.update((BASE/name).read_bytes())
    return h.hexdigest()[:16]

def watch():
    extension('monitor').run(context())

def main():
    host.cli_stdio()
    os.umask(0o077)
    extension('projects').dispatch(context(),sys.argv[1:])

def command(argv):
    if len(argv)==2 and argv[0]=='redaction-worker':return extension('redactions').run(context(),argv[1])
    if argv[:1] in (['adapters'],['ingest']):return extension('protocol').main(context(),argv)
    if argv[:1]==['prompts']:
        parser=argparse.ArgumentParser(prog='prompts',allow_abbrev=False,description='Set local prompt recording for one project.')
        switch=parser.add_mutually_exclusive_group()
        switch.add_argument('--on',action='store_true')
        switch.add_argument('--off',action='store_true')
        return extension('projects').prompts(context(),parser.parse_args(argv[1:]))
    if argv[:1]==['collaboration']:return extension('collaboration_export').main(context(),argv[1:])
    if argv[:1]==['coverage']:return extension('coverage_panel').main(context(),argv[1:])
    if argv[:1]==['clients']:return extension('client_access').clients(context(),argv[1:])
    if argv==['model-note']:return extension('model_notes').main(context(),sys.stdin.buffer)
    if argv[:1]==['milestone']:return extension('milestones').main(context(),argv[1:])
    if argv[:1]==['tree']:return extension('agent_tree').main(context(),argv[1:])
    if argv[:1]==['timeline']:return extension('version_view').main(context(),argv[1:])
    if argv[:1]==['analyze']:return extension('versions').main(context(),argv[1:])
    if argv[:1] in (['share'],['privacy'],['storage'],['cleanup'],['actions'],['tasks'],['quality'],['originals'],['associations']):return extension(argv[0]).main(context(),argv[1:])
    parser=argparse.ArgumentParser(description='项目源码历史',formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='选择项目  ·  启动入口后、子命令前可加 --project NAME。default 为默认项目。\n'
               '未指定时按所在目录匹配。例  --project default privacy --plan\n\n'
               '协作说明  ·  在已登记的项目根目录执行\n'
               '  timeline guide                 查看本项目的模型提示词和命令模板（JSON 的 text 字段）\n'
               '  milestone                      从标准输入读取一条 JSON 说明，仅写本机\n\n'
               '本地复核  ·  只读，不上传\n'
               '  privacy --review REVIEW_ID    用已有复核代号查整份无图副本和验证缺口\n'
               '  privacy --plan                查目录规则与会话范围，不读取原始会话\n'
               '  privacy --step N              查指定步骤的文件名特征，不显示真实名称\n'
               '  privacy --prompts --step N    只查已选留档提示词的风险类别，不显示正文\n'
               '  mask-tool schema              独立工具的 JSON 约定和示例，不读取项目\n'
               '  tree --find "#20–26 子代理 验证"   按实际步骤和调用关系检索\n'
               '  timeline context --step N     仅限本人在本机查看留存的提示词和模型说明')
    parser.add_argument('action',nargs='?',default='status',choices=['start','stop','status','clients','prompts','sync','pause','resume','log','watch','projects','capture','diff','trace','traces','collab','collaboration','tree','report','share','privacy','storage','analyze','cleanup','actions','tasks','quality','originals','adapters','ingest','associations','timeline','milestone'])
    parser.add_argument('sha',nargs='?')
    parser.add_argument('--out')
    parser.add_argument('--standalone',action='store_true',help='include archived baseline sources and patches for offline verification')
    parser.add_argument('--commontraces',action='store_true',help='look up Codex numbers for registered sessions only')
    parser.add_argument('--preview',action='store_true',help='inspect report coverage without writing a package')
    parser.add_argument('--task',help='report only the selected task ID from tasks')
    args=parser.parse_args(argv)
    if args.commontraces and args.action!='traces':parser.error('--commontraces requires traces')
    if args.task is not None and (args.action!='report' or not args.task):parser.error('--task requires report and a task ID')
    if args.standalone and args.action!='report':parser.error('--standalone requires report')
    if args.preview:
        if args.action!='report' or args.out:parser.error('--preview requires report without --out')
        return print(json.dumps(extension('report').preview(context(),args.sha,args.task)))
    if args.action in ('start','stop'):
        if BASE!=HOME:raise ValueError('Run start/stop on the default installation')
        with host.locked(BASE/'setup.lock',timeout=2):
            if args.action=='stop':
                extension('file_guard').before_shutdown(context())
                if os.path.lexists(BASE/'maintenance'):
                    state=extension('update').pending(BASE,host)
                    if state and state['op']=='upgrade' and state['restart']:
                        write(BASE/'maintenance',dict(state,restart=False))
            elif os.path.lexists(BASE/'maintenance') or os.path.lexists(BASE/'uninstalled'):
                raise ValueError('Installation unavailable')
            return host.background(context(),args.action)
    if args.action=='watch':
        if (HOME/'uninstalled').exists():raise ValueError('Restore this installation first')
        if not (HOME/'history.git').exists() and (HOME/'previous.git').is_dir():
            (HOME/'previous.git').rename(HOME/'history.git')
        with host.locked(HOME/'watch.lock',timeout=0),contextlib.closing(extension('projects').Workers(context())) as workers:
            extension('monitor').run(context(),workers.tick)
    elif args.action in ('pause','resume'):
        with host.locked(BASE/'projects.lock',timeout=2),lock('readers.lock'),lock('capture.lock'):
            if args.action=='pause':
                extension('file_guard').ensure_cancellable(HOME)
                write(HOME/'paused','manual')
            elif (HOME/'paused').exists():
                write(HOME/'resumed.json',{'since':int(time.time()*1000)})
                (HOME/'paused').unlink(missing_ok=True)
        print(args.action+'d')
    elif args.action=='status':
        last=cached(HOME/'last.json',{})
        print('TrailHistory',VERSION,'build',package_build() or '-','runtime',build_id())
        limited=extension('storage').blocked(context())
        print('Paused' if (HOME/'paused').exists() or limited else 'Enabled',URL)
        if limited:print('Storage threshold reached. Check storage or export to another directory.')
        print('HEAD',head()[:12],'verified remote',(synced() or '-')[:12],'files',len(saved_inventory() or {}))
        print('Last step',last.get('tool'),last.get('step'),last.get('count'),'changed files')
        guard=extension('file_guard').summary(HOME)
        if any(guard.values()):print('Protected files',guard['watching'],'unread',guard['unread'],'issue',guard['issue'])
        catalog=extension('adapters')
        receipts=[k+'.seen' for key in catalog.hooks()+catalog.optional() for k,_ in catalog.surfaces(key)]
        issues=[k+'.issue' for key in catalog.readers() for k,_ in catalog.surfaces(key)]
        for f in ('heartbeat.json',*receipts,'watch.issue','projects.issue','launches.issue','storage.issue',
                  'report.issue','sources.issue',*issues,'prompt.json','capture.issue','hook.issue','push.issue'):
            val=diagnostic(HOME/f)
            if val is None:print(f,'invalid diagnostic')
            elif val:print(f,time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(val['time'])),{k:v for k,v in val.items() if k!='time'})
    elif args.action=='log':print(git('-c','core.quotepath=false','log','-20','--format=%h %as %s','--stat','main'))
    elif args.action=='traces':list_traces(args.sha,args.commontraces)
    elif args.action=='report':extension('report').build(sys.modules[__name__],args.sha,Path(args.out) if args.out else HOME/'reports',standalone=args.standalone,task_id=args.task)
    elif args.action=='collab':print(collaboration(args.sha))
    elif args.action=='trace':
        if not re.fullmatch('[a-f0-9]{10}',args.sha or ''):parser.error('provide a 10-character task ID')
        link=relationship(args.sha)
        if extension('report').is_suggestion(context(),link):
            print('Codex 后台跟进建议 · 原始留档已保留')
            return
        if link: print('Local session',link['agent'],link['session'])
        print(git('log','--reverse','--fixed-strings','--grep= '+args.sha+']','--format=%h %s%n%b','--stat','main'))
    elif args.action=='diff':
        if not re.fullmatch('[a-f0-9]{7,40}',args.sha or ''):parser.error('provide a commit ID')
        print(git('-c','core.quotepath=false','show','--no-ext-diff','--no-textconv',args.sha,'--'))
    elif args.action in ('sync','capture'):
        if (HOME/'paused').exists():raise RuntimeError('paused')
        snapshot('manual','local','checkpoint')
        if args.action=='sync':sync(force=True);notice('push')
if __name__=='__main__':
    try:main()
    except ValueError as error:raise SystemExit(str(error))
