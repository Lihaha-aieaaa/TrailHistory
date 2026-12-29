"""Exercise the packaged hooks and macOS reminder route with an isolated multi-writer project."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json,os,subprocess,sys,tempfile,threading,time

def test(bundle):
    entry=bundle/'Contents/MacOS/TrailHistory'
    src=bundle/'Contents/Resources/TrailHistory'
    python=src/'python/bin/python3.13'
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp).resolve()
        home=root/'local home'
        store=home/'.local/share/trail-history'
        proj=root/'Parallel changes'
        folder=proj/'src'
        folder.mkdir(parents=True)
        sessions=home/'.codex/sessions'
        sessions.mkdir(parents=True)
        env=dict(HOME=str(home),TMPDIR=str(root),PATH='/usr/bin:/bin:/usr/sbin:/sbin',LANG='en_US.UTF-8')
        def run(*cmd,data=None,extra=None):
            p=subprocess.run(cmd,input=json.dumps(data) if data else None,env=env|(extra or {}),
                             cwd=proj,capture_output=True,text=True,timeout=75)
            if p.returncode:raise RuntimeError(f'{p.returncode} {p.stdout[-500:]} {p.stderr[:3000]}')
            return p.stdout
        def cli(*args,**kw):return run(python,'-IB',store/'recorder.py',*args,**kw)
        (folder/'shared.js').write_text('const data = 0;')
        run(python,'-IB',src/'setup.py','install',proj,'--scope','src','--scanner',src/'scanner/gitleaks',
            '--codex','--deepseek','--claude','--no-start')
        (store.parent/'trail-history-model-alerts').write_text(str(int(time.time())-1))
        actors=[]
        def actor(client,sid,**kw):
            def post(event='PostToolUse',extra=None,turn='parallel',**fields):
                data=dict(cwd=str(proj),hook_event_name=event,session_id=sid,turn_id=turn,**kw)
                if event=='UserPromptSubmit':data['prompt']='Check local fixture'
                cli(client,data=data|fields,extra=extra)
            actors.append(post)
            return post
        def codex(sid,source):
            path=sessions/('rollout-local-'+sid+'.jsonl')
            path.write_text(json.dumps(dict(type='session_meta',payload=dict(id=sid,source=source,cwd=str(proj))))+'\n')
            return actor('codex',sid,transcript_path=str(path))
        left=codex('left','cli')
        right=codex('right','cli')
        studio=codex('studio','vscode')
        dsh=actor('deepseek','main-harness',harness_profile='headless')
        claude=actor('claude','claude')
        known=actor('deepseek','already-known',model='deepseek-v4-pro',harness_profile='desktop')
        for main in actors:main('UserPromptSubmit')
        left(tool_name='spawn_agent',tool_response=dict(agent_id='planner'))
        planner=actor('codex','left',agent_id='planner')
        planner('UserPromptSubmit')
        call='exec-00001111-2222-3333-4444-555566667777'
        nested=actor('deepseek','review',harness_profile='headless')
        nested('UserPromptSubmit',extra=dict(CODEX_THREAD_ID='planner',CODEX_TOOL_CALL_ID=call))
        planner(tool_name='Bash',tool_use_id=call)
        leaf=actor('deepseek','leaf',session_origin='subagent',parent_session='review')
        leaf('UserPromptSubmit')
        # Synchronise after writes. A single snapshot may cover several writers.
        barrier=threading.Barrier(len(actors))
        def edit(pair):
            i,post=pair
            for k in range(16):(folder/f'unit-{i}-{k}.js').write_text(f'const index = {16*i+k};')
            with (folder/'shared.js').open('a') as f:f.write(f'\n// writer {i}')
            barrier.wait(timeout=20)
            post(tool_name='Edit',tool_input={'file_path':str(folder/'shared.js')})
            for code in (1,0):post(tool_name='Bash',tool_input=dict(command='pytest'),tool_response=dict(exit_code=code))
        with ThreadPoolExecutor(max_workers=len(actors)) as pool:list(pool.map(edit,enumerate(actors)))
        assert not (store/'hook.issue').exists()
        def report():
            program="""import sys
sys.path.insert(0,sys.argv[1])
import recorder as r
assert r.extension('report').build(r,None,r.HOME,True,running_build=r.build_id())
assert not r.COUNTS['inventories']
"""
            run(python,'-IB','-c',program,store)
            return json.loads((store/'model-reminders.json').read_text())['rows']
        def steps():
            raw=json.loads(cli('timeline','archive'))
            return {s['id']:s for row in raw['rows'] for s in row['steps']}
        batch=report()
        by_id=steps()
        info=[(i['client'],i['role'],i['n']) for i in batch]
        assert len(batch)==8 and len({i['key'] for i in batch})==8,info
        assert sum(i['role']=='child' for i in batch)==3,info
        assert sum(i['client']=='codex' and i['role']=='main' for i in batch)==3,info
        assert all(by_id[i['id']]['model_note']['key']==i['key'] for i in batch),info
        assert all(by_id[i['id']]['model_note'].get('can_session',False)==(i['role']=='main') for i in batch),info
        history=run('/usr/bin/git','--git-dir='+str(store/'history.git'),'ls-tree','-r','--name-only','main')
        assert len(history.splitlines())==145
        for lang in ('zh','zh-Hant','en'):
            (store.parent/'trail-history-language').write_text(lang)
            extra={}
            if os.environ.get('TRAIL_PREVIEWS'):
                extra['TRAIL_BURST_PREVIEW']=str(Path(os.environ['TRAIL_PREVIEWS'])/('burst-'+lang+'.png'))
            result=run(entry,'--check-ui','--timeline','--compact','--exercise-burst',extra=extra)
            assert 'Exact burst sheets OK' in result,result
        left(tool_name='Read',model='gpt-5')
        updated=report()
        assert len(updated)==7
        removed,={i['id'] for i in batch}-{i['id'] for i in updated}
        assert 'model_note' not in steps()[removed]
        assert json.loads(cli('model-note',data=dict(id=removed,value='gpt-5',previous='',session=True)))['status']=='stale'
        assert not (store/'model-notes.json').exists()
        run(python,'-IB',src/'setup.py','uninstall')
        print('9 actors, 145 files, 8 missing turns, 3 native form languages and late receipt OK')

if __name__=='__main__':test(Path(sys.argv[1]).resolve())
