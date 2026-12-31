"""File monitoring and batching, independent of CLI parsing."""
import os,contextlib,time

def render(r,report,build):
    # Piggyback on a pending local page. No extra timer, watcher, or idle Git work.
    if (r.HOME/'association.json').is_file():
        try:
            r.extension('associations').refresh(r)
            r.notice('association')
        except Exception as exc:r.notice('association',exc)
    revision=r.cached(r.HOME/'graph.json',{}).get('revision')
    return report.build(r,None,r.HOME,True,running_build=build),revision

def run(r,tick=None):
    # Drain jobs and close old descriptors before binding fresh module globals.
    # The controller keeps watch.lock, its PID and all unrelated workers.
    while True:
        cfg=watch(r,tick)
        if cfg is None:return
        projects=r.extension('projects')
        r=projects.bind(r,projects.project_name(r),cfg)

def watch(r,tick):
    import concurrent.futures
    policy=r.BASE/('settings.json' if r.HOME==r.BASE else 'projects.json')
    policy_stamp=None
    build=r.build_id()
    package_build=r.package_build()
    r.COUNTS.update(dict.fromkeys(r.COUNTS,0))
    pending=None;retry=0;delay=0;pushes=0;unsynced_at=None
    sources=source_stamp=None
    marker=r.HOME/'sources.enabled'
    poll_at=0;poll_delay=4
    report=r.extension('report')
    storage=r.extension('storage')
    limited=False
    protected=r.extension('file_guard').Observer(r)
    backups=r.extension('vault_jobs').Worker(r)
    bound=r.extension('bound_archive').Worker(r)
    page=None;rendered=None;retry_page=0;revision=None
    def keep_partial(items):
        nonlocal blocked
        blocked=items
    # Drain pending report and push work before releasing the process watch lock.
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as jobs, r.extension('watch_backend').open_watcher(r) as (register,wait,files):
        audit=beat=redact_at=0
        interval=3
        watching=False;observed=None;dirty_at=None;due=None;blocked=None
        while True:
            if tick and not tick():return
            now=time.monotonic()
            if pending and pending.done():
                err=pending.exception()
                r.notice('push',err)
                delay=min(900,delay*2 or 30) if err else 0
                retry=now+delay;pending=None
            if page and page.done():
                error=page.exception()
                if not isinstance(error,storage.QuotaReached):
                    r.notice('report',error)
                    if error:retry_page=now+60
                    else:rendered,revision=page.result()
                page=None
            active=not ((r.HOME/'paused').exists() or os.path.lexists(r.BASE/'maintenance'))
            last=None
            if active and (r.HOME==r.BASE or r.HOME.parent==r.BASE/'projects'):
                try:
                    info=policy.lstat()
                    stamp=info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns
                    if stamp!=policy_stamp:
                        cfg=r.scope.changed(r)
                        if cfg:return cfg
                        policy_stamp=stamp
                except (OSError,ValueError) as exc:
                    r.notice('watch',exc)
                    wait(1)
                    continue
            if active:
                try:protected.tick(now)
                except Exception:
                    # An unreadable private record must never stop source capture.
                    r.notice('guard-watch',ValueError())
                # Keep protecting user-selected files. Reuse the heartbeat and the
                # usage cache, never walk the archive for every editor notification.
                if (not limited or now>=beat) and (limited or storage.blocked(r)):
                    try:
                        with r.lock('capture.lock'):
                            try:storage.guard(r)
                            except storage.QuotaReached:
                                limited=True
                                if r.REPO:last=r.reconcile()
                            else:
                                limited=False
                                audit=poll_at=retry_page=0
                                observed=None
                    except Exception as exc:
                        limited=True
                        r.notice('watch',exc)
                    if limited:dirty_at=due=None
            if active and not limited:
                checked=False
                try:
                    retry_blocked=blocked is not None and due is not None and now>=due
                    if retry_blocked or (now>=audit and (due is None or now<due)):
                        with r.lock('capture.lock'):
                            r.scope.require_current(r)
                            items=r.inventory()
                            watching=register(items)
                        checked=True
                        # A slow filesystem must still get the full idle interval.
                        now=time.monotonic()
                        if blocked==items:
                            dirty_at=due=None
                        elif blocked is not None or (r.HOME/'capture.issue').is_file():
                            # Includes a revert to the last committed tree. Clear the warning
                            # only after a successful capture, including a verified no-op.
                            if due is None:dirty_at=now;due=now+(2 if watching else 3.1)
                        elif ((observed is None and r.inventory_scope_pending())
                              or (observed!=items or watching) and items!=r.saved_inventory()):
                            if dirty_at is None:dirty_at=now
                            due=min(now+(2 if watching else 3.1),dirty_at+20)
                        observed=items
                        if due is not None:interval=3
                        audit=now+(60 if watching else interval)
                        if due is None:interval=min(15,interval*2)
                    # Reuse the heartbeat and capture schedule, even for a previously disabled reader.
                    capture_due=due is not None and now>=due
                    if now>=beat or capture_due:
                        try:
                            info=marker.lstat()
                            stamp=info.st_ino,info.st_mtime_ns,info.st_size
                        except FileNotFoundError:stamp=None
                        if stamp!=source_stamp:
                            source_stamp=stamp
                            poll_at=0;poll_delay=4
                            if stamp is None:sources=None
                    if source_stamp and (now>=poll_at or capture_due):
                        try:
                            if sources is None:sources=r.extension('sources').Reader(r)
                            changed=sources.poll()
                            poll_delay=4 if changed or due is not None else min(30,poll_delay*2)
                            r.notice('sources')
                        except storage.QuotaReached:raise
                        except Exception as exc:
                            sources=None
                            r.notice('sources',exc)
                        now=time.monotonic()
                        poll_at=now+poll_delay
                    if due is not None and now>=due:
                        interval=3
                        # Keep the full observed selection in memory for notifications.
                        # files.json holds only the approved subset; never enumerate again here.
                        blocked=None
                        if sources:sources.capture(on_partial=keep_partial)
                        else:r.snapshot('filesystem','local','change',on_partial=keep_partial)
                        with r.lock('capture.lock'):
                            r.scope.require_current(r)
                            observed=blocked if blocked is not None else (r.saved_inventory() or {})
                            watching=register(observed)
                        checked=True
                        now=time.monotonic()
                        audit=now+(60 if watching else 3)
                        dirty_at=due=None
                    with r.lock('capture.lock'):last=r.reconcile()
                    # A quiet tick proves nothing about a previously missing root.
                    if checked:r.notice('watch')
                except storage.QuotaReached:
                    limited=True
                    dirty_at=due=None
                    beat=0
                except r.SourceBlocked as exc:
                    # Keep the exact rejected metadata in memory. A notification alone
                    # must not reread a whole rejected batch every few seconds.
                    blocked=observed=exc.inventory
                    dirty_at=due=None
                    audit=time.monotonic()
                    last=None
                except Exception as exc:
                    r.notice('watch',exc)
                    now=time.monotonic()
                    audit=now+5
                    if due is not None:due=now+5
                    last=None
            # A file created and removed across a crash can leave the
            # old inventory identical to disk, even with no new events.
            # Reconcile before rendering or syncing the interrupted head.
            if last and last.get('recovered'):
                if not limited and due is None and blocked is None:
                    dirty_at=now;due=now+(2 if watching else 3.1)
            elif last:
                age=max(0,time.time()-last['time'])
                if not limited and not page and now>=retry_page and age>=5:
                    if last['head']!=rendered or r.cached(r.HOME/'graph.json',{}).get('revision')!=revision:
                        page=jobs.submit(render,r,report,build)
                if r.REPO:
                    if last['head']==r.synced():unsynced_at=None
                    elif unsynced_at is None:unsynced_at=now
                    if not pending and now>=retry and unsynced_at is not None and ((age>=8 and due is None) or now-unsynced_at>=90):
                        pending=jobs.submit(r.sync);pushes+=1;unsynced_at=None;beat=0
            now=time.monotonic()
            if now>=beat:
                if active and not limited:
                    backups.tick(jobs)
                    bound.tick(jobs)
                if active and not limited and now>=redact_at and due is None:
                    redact_at=now+60
                    if (r.HOME/'redactions.json').is_file():
                        try:
                            r.extension('redactions').tick(r)
                            if (r.HOME/'redactions.issue').exists():r.notice('redactions')
                        except Exception:
                            if not (r.HOME/'redactions.issue').exists():r.notice('redactions',ValueError())
                with contextlib.suppress(OSError):
                    r.write(r.HOME/'heartbeat.json',dict(time=time.time(),monitored=len(files),
                        mode='kqueue' if watching else 'poll',counts=r.COUNTS.copy(),pushes=pushes,version=r.VERSION,
                        pid=os.getpid(),build=build,package_build=package_build))
                beat=now+10
            now=time.monotonic()
            timeout=3 if watching else 1
            if due is not None and due>now:timeout=min(timeout,due-now)
            events=wait(timeout)
            if events and active and not limited:
                now=time.monotonic()
                if dirty_at is None:dirty_at=now
                due=min(now+2,dirty_at+20)
