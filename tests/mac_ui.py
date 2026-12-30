"""Run the signed bundle, native menu items and the companion panel against disposable stores."""
import json,os,select,subprocess,sys,tempfile,time
from pathlib import Path

def collaboration_fixture(lang):
    """Include a legacy step, a blank label, and a single selectable context after many files."""
    caption={'zh':'提示词与改动说明','en':'Prompt and change notes','zh-Hant':'提示詞與變更說明'}[lang]
    step=dict(source='Antigravity → Codex CLI',action='Edit',info='Candidate · child session',tone='',result='')
    return json.dumps(dict(id='abc',short='abc',label='V03',group='T02',title='Edit 36 files',
        summary='#2–4 · Antigravity → Codex CLI',state='current',state_text='Current',time='2026-07-12 14:36',
        detail='Check source and role',refs=[],parents=[],files=[f'M\tmodule-{i}.py' for i in range(36)],
        steps=[dict(step,n=2,id='a'),dict(step,n=3,id='b',context='',discussion='round'),dict(step,n=4,id='c',context=caption)],
        hints={},lane=0,lines=[],boundary=False,files_truncated=False,quality=['T01','T02']))

def check_backup_refresh(entry,store,exe,root,env,run):
    """Hold one native window open across a daily deadline and an actual fifth session."""
    with subprocess.Popen([entry,'--check-ui','--exercise-backups'],env=env,cwd=root,stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as app:
        try:
            output=b''
            deadline=time.monotonic()+70
            while b'Backup clock OK' not in output:
                assert select.select([app.stdout],[],[],max(0,deadline-time.monotonic()))[0],output
                chunk=os.read(app.stdout.fileno(),4096)
                assert chunk,output
                output+=chunk
            run(exe,'-IB','-c',"""import sys
sys.path.insert(0,sys.argv[1])
import recorder as r
v=r.extension('vault_store')
v.configure(r,remind='count')
epoch=v.settings(r)['epoch']
for i in range(4):
    v.seal(r,epoch,'kimi','added-'+str(i),'turn',[('user','Test?'),('assistant','Done')])
""",store)
            output+=app.communicate(b'refresh\n',timeout=70)[0]
            assert app.returncode==0 and b'Backup count OK' in output,output
            assert output.count(b'CLI status')==2 and output.count(b'Native window')==1,output
        finally:
            if app.poll() is None:app.kill()

def check_tree(entry,store,exe,primary,root,env,run):
    """Real project hooks, including a read-only sibling and a not-yet-observed child."""
    def send(agent='codex',sid='owner',event='UserPromptSubmit',launcher=None,**more):
        data=dict(session_id=sid,turn_id='one',cwd=str(primary),hook_event_name=event,**more)
        if event=='UserPromptSubmit':data.setdefault('prompt','Verify the route planner.')
        subprocess.run([exe,'-IB',store/'recorder.py',agent],input=json.dumps(data),text=True,
                       env=env|(launcher or {}),cwd=root,timeout=15,check=True,capture_output=True)
        assert not (store/'hook.issue').exists()
    def spawn(key,**kw):
        send(event='PostToolUse',tool_name='spawn_agent',tool_response=dict(agent_id=key),**kw)
    send(model='gpt-5.4')
    spawn('planner')
    send(agent_id='planner',model='gpt-5.4-mini')
    call='exec-00001111-2222-3333-4444-555566667777'
    send('deepseek','reviewer',launcher=dict(CODEX_THREAD_ID='planner',CODEX_TOOL_CALL_ID=call),model='deepseek-flash')
    send(event='PostToolUse',agent_id='planner',tool_name='Bash',tool_use_id=call)
    child=dict(session_origin='subagent',parent_session='reviewer',model='deepseek-v4-pro')
    send('deepseek','worker',**child)
    (primary/'main.js').write_text('const value = 21;')
    send('deepseek','worker','PostToolUse',tool_name='edit',**child)
    def check(sid,code,**kw):
        send('deepseek',sid,'PostToolUse',tool_name='Bash',tool_input=dict(command='pytest'),
             tool_response=dict(exit_code=code),**kw)
    check('reviewer',1)
    check('worker',0,**child)
    send('deepseek','worker','Stop',**child)
    send('deepseek','reviewer','Stop')
    send(event='Stop',agent_id='planner')
    spawn('reader')
    send(event='PostToolUse',agent_id='reader',model='gpt-5.4-mini',tool_name='Read')
    send(event='Stop',agent_id='reader',last_assistant_message='Do not copy This.')
    spawn('second-reader')
    data=json.loads(run(exe,'-IB',store/'recorder.py','--project','default','timeline','agents'))
    assert data['counts']['ended']==4 and data['counts']['pending']==1,data['counts']
    assert [row['lane'] for row in data['rows']]==[0,1,2,3,1,1]
    assert 'Do not copy This.' not in str(data)
    leaf=data['rows'][3]
    assert leaf['intervals']==[[8,9],[11,11]],leaf['intervals']
    for lang in ('zh','en','zh-Hant'):
        (store.parent/'trail-history-language').write_text(lang)
        env['TRAIL_THEME']='dark' if lang=='en' else 'light'
        if os.environ.get('TRAIL_PREVIEWS'):
            env['TRAIL_UI_PREVIEW']=str(Path(os.environ['TRAIL_PREVIEWS'])/('agents-'+lang+'.png'))
        env['TRAIL_TEST_QUERY']={'zh':'#8–11 子代理 验证通过','en':'#8-11 subagent passed','zh-Hant':'#8–11 子代理 驗證通過'}[lang]
        result=run(entry,'--check-ui','--timeline','--agents','--exercise-agents')
        assert 'Graph agents nodes 6 lanes 4' in result and 'ok true' in result,result
        env.pop('TRAIL_UI_PREVIEW',None)
        result=run(entry,'--check-ui','--timeline','--agents','--compact','--jump-version')
        assert 'Graph archive' in result and 'ok true' in result,result
        if os.environ.get('TRAIL_PREVIEWS'):
            env['TRAIL_UI_PREVIEW']=str(Path(os.environ['TRAIL_PREVIEWS'])/('participants-'+lang+'.png'))
        result=run(entry,'--check-ui','--timeline')
        assert 'Graph archive' in result and 'ok true' in result,result
        env.pop('TRAIL_UI_PREVIEW',None)
        if os.environ.get('TRAIL_PREVIEWS'):
            env['TRAIL_UI_PREVIEW']=str(Path(os.environ['TRAIL_PREVIEWS'])/('quality-'+lang+'.png'))
        result=run(entry,'--check-ui','--timeline','--compact','--exercise-quality')
        assert 'Session diagnostics OK' in result and 'ok true' in result,result
        env.pop('TRAIL_UI_PREVIEW',None)
        if lang=='zh':
            result=run(entry,'--check-ui','--timeline','--compact','--exercise-quality','--legacy-scroller')
            assert 'Session diagnostics OK' in result and 'ok true' in result,result
        result=run(entry,'--check-ui','--timeline','--compact','--jump-agent')
        assert 'Graph agents' in result and 'ok true' in result,result
    env.pop('TRAIL_TEST_QUERY')
    for sid in ('paper','canvas'):
        send('deepseek',sid,prompt='Update the example')
        (primary/'main.js').write_text(f'const value = {len(sid)};')
        send('deepseek',sid,'PostToolUse',tool_name='edit')
    for lang in ('zh','zh-Hant','en'):
        (store.parent/'trail-history-language').write_text(lang)
        if os.environ.get('TRAIL_PREVIEWS'):
            env['TRAIL_LABEL_PREVIEW']=str(Path(os.environ['TRAIL_PREVIEWS'])/('label-'+lang+'.png'))
            env['TRAIL_UI_PREVIEW']=str(Path(os.environ['TRAIL_PREVIEWS'])/('missing-'+lang+'.png'))
        result=run(entry,'--check-ui','--timeline','--compact','--exercise-labels')
        assert 'Native model picker' in result,result
        env.pop('TRAIL_UI_PREVIEW',None)
        env.pop('TRAIL_LABEL_PREVIEW',None)

def main(bundle):
    subprocess.run(['/usr/bin/codesign','--verify','--strict',bundle],check=True)
    entry=bundle/'Contents/MacOS/TrailHistory'
    src=bundle/'Contents/Resources/TrailHistory'
    exe=src/'python/bin/python3.13'
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp).resolve()
        repo=Path(__file__).resolve().parents[1]
        test=root/'reminder-preferences'
        subprocess.run(['/usr/bin/xcrun','swiftc','-swift-version','5',repo/'MacLocalFiles.swift',repo/'MacReminderPreference.swift',
                        repo/'tests/mac_reminders.swift','-o',test],check=True)
        subprocess.run([test],check=True)
        home=root/'sample desktop'
        home.mkdir()
        env=dict(HOME=str(home),TMPDIR=str(root),PATH='/usr/bin:/bin:/usr/sbin:/sbin',LANG='en_US.UTF-8')
        def run(*args,ok=True):
            proc=subprocess.run(args,env=env,cwd=root,capture_output=True,text=True,timeout=70)
            if ok!=(proc.returncode==0):
                flags=' '.join(args[1:]) if args[:2]==(entry,'--check-ui') else 'command'
                raise RuntimeError(f'{flags} exited {proc.returncode}\n{proc.stdout[-900:]}\n{proc.stderr[-900:]}')
            return proc.stdout
        first=run(entry,'--check-ui')
        assert 'projects 0' in first and 'system status item absent' in first,first
        assert 'Recovery 打开加密备份… true' in first,first
        assert not (home/'.local/share/trail-history-model-alerts').exists()
        store=home/'.local/share/trail-history'
        run(exe,'-IB',src/'launcher.py','--recover','--check-panel')
        assert not store.exists()
        primary=root/'Hiking Simulator'
        primary.mkdir()
        (primary/'main.js').write_text('const value = 12;')
        run(exe,'-IB',src/'setup.py','install',primary,'--scope','main.js','--scanner',src/'scanner/gitleaks','--codex','--deepseek','--no-start')
        # Resolve the system verifier through the actual embedded Python.
        # Invalid input must be rejected before any OS authentication dialog.
        probe="import runpy,sys; m=runpy.run_path(sys.argv[1]);print(m['backend']());print(m['_mac_helper']())"
        assert run(exe,'-IB','-c',probe,store/'owner_check.py').splitlines()==['LocalAuthentication',str(entry)]
        subprocess.run(['/usr/bin/codesign','--verify','--strict','--ignore-resources',
                        '-R=identifier "org.trailhistory.desktop"',entry],check=True)
        run(entry,'--verify-owner','not-an-operation','zh',ok=False)
        second=root/('TrailHistory · '+('length check '*8).strip())
        second.mkdir()
        (second/'demo.py').write_text('n=1')
        def cli(*args):return run(exe,'-IB',store/'recorder.py',*args)
        cli('projects','add','second',second,'--scope','demo.py','--codex')
        cli('--project','second','pause')
        # A partial standard installation must offer the bundled repair panel
        # without asking the installed recorder to load any of its modules.
        maintenance=store/'maintenance'
        maintenance.touch(exist_ok=False)
        recovery=run(entry,'--check-ui','--compact')
        assert 'Maintenance 检查并修复…' in recovery and 'CLI status' not in recovery,recovery
        assert 'projects 0 submenus 0' in recovery and maintenance.exists(),recovery
        assert 'Recovery 打开加密备份… true' in recovery,recovery
        # A torn settings file must not route to first-run setup or a trace
        # shortcut. Only the complete package can explain the pending state.
        settings=store/'settings.json'
        saved=settings.read_bytes()
        settings.write_bytes(b'{')
        run(exe,'-IB',src/'launcher.py','--mac-panel',store.name,'default','--traces','--check-panel')
        run(exe,'-IB',src/'launcher.py','--recover','--check-panel')
        assert maintenance.exists() and settings.read_bytes()==b'{'
        maintenance.unlink()
        damaged=run(entry,'--check-ui',ok=False)
        assert 'Recovery 打开加密备份… true' in damaged,damaged
        settings.write_bytes(saved)
        run(exe,'-IB','-c',"""import secrets,sys,time
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
import recorder as r
v=r.extension('vault_store')
with patch.object(time,'time',return_value=time.time()-90000):
    v.create(r,secrets.token_hex(20),approved=True,automatic=True)
    v.seal(r,v.settings(r)['epoch'],'kimi','test-session','turn',[('user','Test?'),('assistant','Done')])
""",store)
        # Record a real detour and a return. Build a separate local Git chain without networking.
        def commit():
            run('/usr/bin/git','-C',primary,'add','--','main.js')
            run('/usr/bin/git','-C',primary,'-c','user.name=Example','-c','user.email=test@localhost',
                'commit','-qm','Fixture')
        run('/usr/bin/git','-C',primary,'init','-qb','main')
        commit()
        for value in (13,14,13,15):
            (primary/'main.js').write_text(f'const value = {value};')
            cli('--project','default','capture')
            commit()
        run('/usr/bin/git','-C',primary,'branch','experiment','HEAD~2')
        result=run(entry,'--check-ui','--timeline','--exercise','--patch')
        assert 'nodes 5 lanes 2' in result and 'compared true patch true ok true' in result,result
        result=run(entry,'--check-ui','--timeline','--switch','--exercise','--patch')
        assert 'Graph git nodes 5' in result and 'compared true patch true ok true' in result,result
        env['TRAIL_TEST_PROJECT']='second'
        assert 'nodes 0' in run(entry,'--check-ui','--timeline','--git','--check-empty')
        env.pop('TRAIL_TEST_PROJECT')
        for lang in ('en','zh-Hant','zh'):
            (store.parent/'trail-history-language').write_text(lang)
            if os.environ.get('TRAIL_PREVIEWS'):
                env['TRAIL_UI_PREVIEW']=str(Path(os.environ['TRAIL_PREVIEWS'])/('mac-'+lang+'.png'))
            output=run(entry,'--check-ui')
            assert 'projects 2 submenus 2' in output,output
            assert 'reminder controls true' in output,output
            due={'en':'Review due','zh':'清洗提醒','zh-Hant':'清理提醒'}[lang]
            assert 'Backup menu '+due+' · 1 true' in output,output
            env.pop('TRAIL_UI_PREVIEW',None)
            env['TRAIL_THEME']='dark' if lang=='en' else 'light'
            # The paused sibling keeps its own state. Refresh never rechecks usage.
            flags=[folder/'storage.issue' for folder in (store,store/'projects/second')]
            for flag in flags:flag.touch(exist_ok=False)
            compact=run(entry,'--check-ui','--compact')
            assert '630 x 378' in compact and 'layout true' in compact,compact
            warning={'en':'Local storage limit reached Source capture paused','zh':'本地存储达上限 源码留档已暂停',
                     'zh-Hant':'本機儲存達上限 原始碼留檔已暫停'}[lang]
            assert compact.count('Storage warning')==1 and warning in compact,compact
            for flag in flags:flag.unlink()
            graph=run(entry,'--check-ui','--timeline','--compact')
            assert 'Graph archive nodes 5 lanes 2' in graph and 'ok true' in graph,graph
            env['TRAIL_UI_FIXTURE']=collaboration_fixture(lang)
            controls=run(entry,'--check-ui','--timeline','--compact','--collaboration')
            assert 'Collaboration controls OK' in controls,controls
            env.pop('TRAIL_UI_FIXTURE')
        env.pop('TRAIL_UI_PREVIEW',None)
        check_backup_refresh(entry,store,exe,root,env,run)
        run(exe,'-IB',src/'launcher.py','--mac-panel',store.name,'second','--check-panel')
        run(exe,'-IB',src/'launcher.py','--mac-panel',store.name,'second','--protected','--check-panel')
        run(exe,'-IB',src/'launcher.py','--mac-panel',store.name,'second','--traces','--check-panel')
        run(exe,'-IB',src/'launcher.py','--mac-panel',store.name,'second','--backups','--check-panel')
        assert not (store/'projects/second/share').exists()
        check_tree(entry,store,exe,primary,root,env,run)
        # A real metadata link, deliberately missing the original. Opening a
        # shortcut may prepare the buttons, never load any conversation.
        sid='discussion-fixture'
        record=dict(session_id=sid,turn_id='review',cwd=str(primary),hook_event_name='UserPromptSubmit',
                    prompt='Review the synthetic project',transcript_path=str(home/'.codex/sessions'/f'rollout-demo-{sid}.jsonl'))
        subprocess.run([exe,'-IB',store/'recorder.py','codex'],input=json.dumps(record),text=True,
                       env=env,cwd=root,timeout=20,check=True,capture_output=True)
        rows=json.loads(cli('--project','default','timeline','archive'))['rows']
        sha=next(s['id'] for row in rows for s in row['steps'] if s.get('discussion')=='round')
        run(exe,'-IB',src/'launcher.py','--mac-panel',store.name,'default','--discussion',sha,'--check-panel')
        assert not (store/'discussion.json').exists()
        cli('projects','archive','second')
        assert 'projects 2 submenus 1' in run(entry,'--check-ui')
        # An explicitly selected legacy store is resolved by name only.
        marker=store.parent/'trail-history-desktop-store'
        marker.write_text('../outside')
        run(entry,'--check-ui',ok=False)
        marker.write_text('custom-recorder')
        old=store.with_name('custom-recorder')
        store.rename(old)
        assert 'projects 2 submenus 1' in run(entry,'--check-ui')
        (old/'maintenance').touch(exist_ok=False)
        for lang,label in [('zh','重新检查'),('zh-Hant','重新檢查'),('en','Check again')]:
            (old.parent/'trail-history-language').write_text(lang)
            recovery=run(entry,'--check-ui')
            assert 'Maintenance '+label in recovery and 'CLI status' not in recovery,recovery
            assert 'projects 0 submenus 0' in recovery and (old/'maintenance').exists()
        run(exe,'-IB',src/'launcher.py','--mac-panel',old.name,'default','--check-panel')
        run(exe,'-IB',src/'launcher.py','--mac-panel',old.name,'default','--protected','--check-panel')
        assert not store.exists() and (old/'maintenance').read_bytes()==b''
        (old/'maintenance').unlink()
        assert 'projects 2 submenus 1' in run(entry,'--check-ui')
        run(exe,'-IB',src/'launcher.py','--mac-panel',old.name,'default','--check-panel')
        old.rename(store)
        marker.unlink()
        assert json.loads((store/'settings.json').read_text())['manual']
        run(exe,'-IB',src/'setup.py','uninstall')
        assert 'projects 0' in run(entry,'--check-ui')
        print('Native app, compact layout, languages, project submenus, archived filtering, custom profile and manager OK')

if __name__=='__main__':main(Path(sys.argv[1]).resolve())
