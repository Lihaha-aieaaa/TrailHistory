"""Finish new main turns via existing local access checks, with no archive scans."""
import hashlib,json,re,sqlite3,time

class Revoked(ValueError):pass

def _eligible(r,link,cfg):
    client=link['agent']
    if (link.get('prompt_reason')!='stored' or not link.get('accepted_prompt')
            or r.extension('lineage').role(link)!='main'
            or client not in r.extension('vault_store').CLIENTS
            or not r.extension('adapters').enabled(client,cfg)
            or any(link.get(k) for k in ('interrupted','pending_call','background_task','bridge_gap',
                                         'end_only','retrospective','candidate_parent_round','candidate_parent_session'))):
        return False
    if client=='codex':
        return (link.get('explicit_turn') is True and r.extension('discussion')._direct(link)
                and bool(re.fullmatch('[a-f0-9]{64}',link['accepted_prompt'])))
    if client=='deepseek' and link.get('local_launcher')!='headless':return False
    # At prompt receipt the transcript may not yet exist. Only the Stop event
    # can satisfy the full client-specific completion and ancestry checks.
    return not link.get('closed') or r.extension('client_dialogue').eligible(r,client,link,cfg)

def _location(r,link):
    adapter=r.extension('trace_sources')
    if link['agent']=='codex':return adapter.location(r,link,link['rollout'])
    if link['agent'] in ('opencode','zcode'):return r.extension('originals').roots(r)[link['agent']]
    return r.extension('client_dialogue')._source(r,link,adapter)

def _identity(r,link):
    path=_location(r,link)
    if not path:raise ValueError()
    stat=r.host.regular_file(path)
    return [stat.st_dev,stat.st_ino]

def arm(r,link,data,received):
    """Only a new prompt receipt can authorize a later Stop, never a retrospective link."""
    vault=r.extension('vault_store')
    cfg=vault.settings(r)
    if link.get('closed') or not cfg.get('automatic') or not _eligible(r,link,r.CFG) or vault.veto(r,data.get('prompt','')):return
    event=data.get('event_ms')
    if link['agent'] in ('kimi','zcode') and type(event) not in (int,float):return
    if event is None:event=received
    since=max(cfg['since'],r.CFG.get('scope_since',0))
    if type(event) not in (int,float) or not since<=event<=received+60000 or received<since:return
    # Certain clients create the journal only after the prompt event.
    if link['agent']!='codex' and not link.get('original'):return
    try:identity=_identity(r,link)
    except FileNotFoundError:identity=None
    access=r.extension('client_access')
    if link['agent']=='deepseek':
        link['backup_bridge_epoch']=access.project_settings(r)[2].get('bridge_epoch','')
    link['backup_scope']=[cfg['epoch'],int(min(event,received)),identity,access.scope_digest(r.CFG)]

def _guard(link):
    keys=('backup_scope','backup_bridge_epoch','agent','round','mode','session','rollout','original','accepted_prompt')
    return hashlib.sha256(json.dumps([link.get(k) for k in keys],sort_keys=True).encode()).hexdigest()

def enqueue(r,link,reply=None):
    """Already under capture.lock. Only identifiers, digests and scheduling metadata enter the queue."""
    v=r.extension('vault_store')
    if not link.get('closed') or not v.exists(r) or not _eligible(r,link,r.CFG):return
    with v.database(r,write=True) as db:
        cfg=v._config(db)
        if not cfg['automatic'] or cfg['epoch']!=link['backup_scope'][0]:return
        if link['agent'] not in ('gemini','claude','codex') or not re.fullmatch('[a-f0-9]{64}',str(reply)):reply=None
        if db.execute('SELECT count(*) FROM jobs').fetchone()[0]>=v.MAX_JOBS:
            db.execute("UPDATE settings SET issue='queue'")
            return
        db.execute('INSERT OR IGNORE INTO jobs VALUES (?,?,0,?,?)',
                   (link['round'],int(time.time())+5,_guard(link),reply))

def _check(r,job,epoch):
    try:
        v=r.extension('vault_store')
        settings=v.settings(r)
        scope=r.extension('client_access')
        cfg=scope.project_settings(r)[2]
        if (not settings.get('automatic') or settings['epoch']!=epoch or not r.scope.active(r)
                or not scope.same_scope(r,cfg) or cfg.get('demo')):raise Revoked()
        link=r.relationship(job['turn'])
        if (_guard(link)!=job['guard'] or not _eligible(r,link,cfg)
                or r.extension('segments').dismissed(r,link['agent'],job['turn'])):raise Revoked()
        stamp,received,identity,project=link['backup_scope']
        resumed=r.read(r.HOME/'resumed.json',{}).get('since',0)
        if (stamp!=epoch or received<settings['since'] or received<=resumed or project!=scope.scope_digest(cfg)
                or link['agent']=='deepseek' and link.get('backup_bridge_epoch')!=cfg.get('bridge_epoch','')
                or not r.extension('prompt_policy').allowed_at(r,received)):raise Revoked()
        r.require_root()
    except (ValueError,TypeError,KeyError):raise Revoked() from None
    if not link.get('closed'):raise OSError('Waiting for committed Stop')
    if identity and identity!=_identity(r,link):raise Revoked()
    return dict(link,backup_reply=job['reply'],backup_since=max(resumed,settings['since'],cfg.get('scope_since',0)))

def _messages(r,link):
    client=r.extension('client_dialogue')
    if link['agent']!='codex':
        return client.read(r,link,None,None).rows
    sid=link['session']
    source=dict(sid=sid,kind='round',alias=r.extension('associations').token(r,'codex',sid),ignored=lambda key:False)
    lower=max(link['time']-30,link['backup_since']/1000)
    def selected(turn):
        token=sid+'|'+turn
        return turn and link['round'] in (r.fingerprint(token),r.fingerprint('codex|'+token))
    rows=r.extension('codex_dialogue').read(r,_location(r,link),source,lower,float('inf'),
                                            backup=True,selected=selected).rows
    if (not rows or rows[0].role!='user' or client.prompt_key(rows[0].text)!=link['accepted_prompt']
            or rows[-1].role!='assistant' or rows[-1].phase=='commentary'
            or link.get('backup_reply') and link['backup_reply']!=client.prompt_key(rows[-1].text)):raise ValueError()
    return rows

def _process(r,job,epoch):
    with r.lock('readers.lock'):
        with r.lock('capture.lock'):link=_check(r,job,epoch)
        rows=_messages(r,link)
        with r.lock('capture.lock'):
            _check(r,job,epoch)
            r.extension('storage').guard(r)
            sid=link['session']
            selection=None
            if link['agent']=='codex':
                sid=r.extension('associations').token(r,'codex',sid)
                selection=r.extension('discussion').selection_digest(rows)
            r.extension('vault_store').seal(r,epoch,link['agent'],sid,link['round'],
                                             [(x.role,x.text) for x in rows],job=job,selection=selection)

def _valid_job(job):
    def token(key,length):
        value=job[key]
        return isinstance(value,str) and len(value)==length and re.fullmatch('[a-f0-9]+',value)
    return (type(job['at'])==int and 0<=job['at']<32503680000 and type(job['tries'])==int and
            0<=job['tries']<=2 and token('turn',10) and token('guard',64) and
            (job['reply'] is None or token('reply',64)))

def run_one(r,now=None):
    v=r.extension('vault_store')
    if not v.exists(r):return 'idle'
    now=int(time.time()) if now is None else now
    with v.database(r) as db:
        cfg=v._config(db)
        job=db.execute("SELECT rowid AS job_id,* FROM jobs WHERE at<=? OR typeof(at)!='integer' "
                       "OR at>=32503680000 ORDER BY at LIMIT 1",(now,)).fetchone()
        if not cfg['automatic'] or not job:return 'idle'
    try:
        if _valid_job(job):
            _process(r,job,cfg['epoch'])
            return 'saved'
        state='unavailable'
    except Revoked:state='skipped'
    except (v.Full,r.extension('storage').QuotaReached):state='full'
    except r.extension('vault_crypto').Missing:state='library'
    except (OSError,RuntimeError,ValueError,LookupError,TypeError,ArithmeticError,AttributeError,sqlite3.Error):
        state='retry' if job['tries']<2 else 'unavailable'
    with v.database(r,write=True) as db:
        if v._config(db)['epoch']!=cfg['epoch']:return 'skipped'
        if state=='retry':
            db.execute('UPDATE jobs SET tries=tries+1,at=? WHERE turn=? AND guard=?',
                       (now+(20,90)[job['tries']],job['turn'],job['guard']))
        else:
            db.execute('DELETE FROM jobs WHERE rowid=? AND turn IS ? AND guard IS ?',
                       (job['job_id'],job['turn'],job['guard']))
            if state!='skipped':db.execute('UPDATE settings SET issue=?',(state,))
    return state

class Worker:
    """One cheap metadata check per existing heartbeat. No new timer or worker thread."""
    def __init__(self,r):
        self.r=r
        self.task=None
        self.stamp=None
        self.next_at=0

    def drain(self):
        deadline=time.monotonic()+.5
        for _ in range(4):
            if run_one(self.r)=='idle' or time.monotonic()>=deadline:break

    def tick(self,jobs):
        r=self.r
        try:
            if self.task:
                if not self.task.done():return
                task,self.task=self.task,None
                task.result()
                if (r.HOME/'backup.issue').exists():r.notice('backup')
            v=r.extension('vault_store')
            if not v.exists(r):return
            info=(r.HOME/v.DB/'store.sqlite').lstat()
            stamp=r.stamp(info)
            if stamp!=self.stamp:
                with v.database(r) as db:
                    self.next_at=db.execute("SELECT min(CASE WHEN typeof(at)='integer' AND at<32503680000 "
                                            "THEN at ELSE 0 END) FROM jobs").fetchone()[0]
                self.stamp=stamp
            if self.next_at is not None and self.next_at<=time.time():
                self.task=jobs.submit(self.drain)
        except Exception:
            if not (r.HOME/'backup.issue').exists():r.notice('backup',ValueError())
