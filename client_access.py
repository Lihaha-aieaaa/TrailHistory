"""Per-project consent, reader cutoffs and client settings. No client parsers or UI."""
import hashlib,json,secrets
from contextlib import contextmanager

def readers(r,home=None):
    """Per-reader activation cutoffs. The old empty opt-in marker enabled both."""
    marker=(home or r.HOME)/'sources.enabled'
    try:info=r.host.regular_file(marker)
    except FileNotFoundError:return {}
    catalog=r.extension('adapters')
    if not info.st_size:return dict.fromkeys(catalog.LEGACY_READERS,0)
    if info.st_size>256:raise ValueError('Invalid reader settings')
    with r.host.open_source(marker,expected=info) as f:data=json.loads(f.read(257))
    if not isinstance(data,dict) or any(k not in catalog.readers() or type(t) is not int or t<0 for k,t in data.items()):
        raise ValueError('Invalid reader settings')
    return data

def select_readers(r,previous,names):
    import time
    wanted=set(names).intersection(r.extension('adapters').readers())
    if wanted==previous.keys():return
    marker=r.HOME/'sources.enabled'
    if not wanted:return marker.unlink(missing_ok=True)
    now=int(time.time()*1000)
    r.write(marker,{k:previous.get(k,now) for k in wanted})

def initial_readers(r,args):
    select_readers(r,{},r.extension('adapters').requested_readers(args))

SCOPE_FIELDS=('scope','scope_types','excluded_files','extensions','include_top','extra','demo','codex')

def scope_digest(cfg):
    fields=[cfg.get(k) for k in SCOPE_FIELDS]
    if 'scope_revision' in cfg:fields.append(cfg['scope_revision'])
    value=json.dumps(fields,sort_keys=True)
    return hashlib.sha256(value.encode()).hexdigest()

def same_scope(r,cfg):
    return cfg.get('root')==str(r.ROOT) and all(cfg.get(k)==r.CFG.get(k) for k in (*SCOPE_FIELDS,'scope_revision'))

def project_settings(r,*,allow_archived=False):
    # Earlier installations also wrote an explicit home for the main project.
    path=r.BASE/('projects.json' if r.HOME!=r.BASE else 'settings.json')
    with r.host.open_source(path) as f:settings=json.load(f)
    if not isinstance(settings,dict):raise ValueError('Invalid project settings')
    cfg=settings.get(r.HOME.name,{}) if r.HOME!=r.BASE else settings
    if (not isinstance(cfg,dict) or cfg.get('archived') and not allow_archived or cfg.get('root')!=r.CFG.get('root')
            or cfg.get('identity')!=r.CFG.get('identity') and not ('identity' not in r.CFG and cfg.get('scope_revision'))):
        raise ValueError('Project settings changed')
    return path,settings,cfg

@contextmanager
def permission(r,kind,*,event=None):
    """Finish in-flight reads before an opt-out returns, including a hook waiting on stdin."""
    catalog=r.extension('adapters')
    # Hold the reader barrier for a whole event, never while waiting on stdin.
    # Cleanup uses the same lock so it cannot split a tool call across archives.
    with r.lock('readers.lock'):
        if catalog.CLIENTS[kind].bridge and not catalog.enabled(kind,r.CFG):
            yield False
            return
        cfg=r.scope.require_current(r)
        if kind not in catalog.optional():
            allowed=catalog.enabled(kind,r.CFG)
            # A shell can inherit a now-revoked bridge. Consult the project
            # setting under the same barrier as a direct bridge event, only
            # for a possible cross-client start or child completion.
            upstream=(event or {}).get('_upstream')
            if (allowed and upstream in catalog.CLIENTS and catalog.CLIENTS[upstream].bridge
                    and (event.get('_launcher') or event.get('hook_event_name')=='Stop')
                    and not (catalog.enabled(upstream,r.CFG) and catalog.enabled(upstream,cfg or project_settings(r)[2]))):
                # Drop only the relationship. The child retains its own
                # permission and no other event sees a mutated configuration.
                event.update(_upstream='',_launcher='',_call='',_bridge_revoked=True)
            yield allowed
        elif catalog.CLIENTS[kind].bridge:
            yield catalog.enabled(kind,cfg or project_settings(r)[2])
        else:yield kind in readers(r)

def clients(r,argv):
    import argparse
    catalog=r.extension('adapters')
    if not argv:return status(r)
    if argv==['--check']:return print(json.dumps(r.extension('client_check').check(r)))
    parser=argparse.ArgumentParser(prog='clients',allow_abbrev=False)
    for option in ('--enable','--disable'):
        parser.add_argument(option,choices=catalog.optional(),action='append',default=[])
    args=parser.parse_args(argv)
    on,off=set(args.enable),set(args.disable)
    if on&off:parser.error('Do not enable and disable the same client')
    with r.host.locked(r.BASE/'setup.lock'),r.host.locked(r.BASE/'projects.lock'),r.lock('readers.lock'):
        if any((r.BASE/name).exists() for name in ('maintenance','uninstalled')):
            raise ValueError('Inactive installation')
        path,settings,cfg=project_settings(r)
        if on:
            st=r.ROOT.stat()
            if (not r.ROOT.is_dir() or r.ROOT.resolve()!=r.ROOT or
                    ('identity' in cfg and cfg['identity']!=[st.st_dev,st.st_ino])):raise ValueError('Root replaced')
        previous=readers(r)
        updates={k:k in on for k in on|off if catalog.CLIENTS[k].bridge}
        changed=any(cfg.get(k) is not value for k,value in updates.items())
        if changed:
            if any(not value for value in updates.values()):updates['bridge_epoch']=secrets.token_hex(16)
            cfg=cfg|updates
            r.write(path,settings|{r.HOME.name:cfg} if r.HOME!=r.BASE else cfg)
        try:select_readers(r,previous,(previous.keys()|on)-off)
        except Exception:
            if changed:r.write(path,settings)
            raise
        r.CFG.update(updates)
    status(r)

def status(r):
    """Only use project diagnostics. No client subprocesses or transcript reads."""
    import time
    beat=r.diagnostic(r.HOME/'heartbeat.json')
    state=r.worker_state(beat,r.package_build())
    if (r.HOME/'paused').exists():health='已暂停'
    elif beat is None:health='心跳记录损坏，请查看 status'
    elif state=='offline':health='无近期心跳'
    elif state=='attention' or beat.get('build')!=r.build_id():health='后台版本与本机文件不一致'
    else:health='运行中'
    print('项目监听',health)
    catalog=r.extension('adapters')
    hooks,extra=catalog.selected(r.CFG,readers(r))
    for key in catalog.hooks()+catalog.optional():
        for label,_ in catalog.surfaces(key):
            if key not in hooks and key not in extra:
                state='未启用'
            elif (r.HOME/(label+'.issue')).exists() or (event:=r.diagnostic(r.HOME/(label+'.seen'))) is None:
                state='读取异常，请查看 status'
            elif event:
                state='最后收到 '+time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(event['time']))
            else:state='尚无事件'
            print(label,state)
    if any(r.HOME.glob('*.issue')):print('存在诊断信息，请查看 status')
    print('事件时间仅代表曾收到信号。请用时间线核对实际提示词和测试结果。')
