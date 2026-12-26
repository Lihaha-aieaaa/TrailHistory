"""Run the signed bundle, native menu items and the companion panel against disposable stores."""
import json,os,subprocess,sys,tempfile
from pathlib import Path

def collaboration_fixture(lang):
    """Include a legacy step, a blank label, and a single selectable context after many files."""
    caption={'zh':'提示词与改动说明','en':'Prompt and change notes','zh-Hant':'提示詞與變更說明'}[lang]
    step=dict(source='Antigravity → Codex CLI',action='Edit',info='Candidate · child session',tone='',result='')
    return json.dumps(dict(id='abc',short='abc',label='V03',group='T02',title='Edit 36 files',
        summary='#2–4 · Antigravity → Codex CLI',state='current',state_text='Current',time='2026-07-12 14:36',
        detail='Check source and role',refs=[],parents=[],files=[f'M\tmodule-{i}.py' for i in range(36)],
        steps=[dict(step,n=2,id='a'),dict(step,n=3,id='b',context=''),dict(step,n=4,id='c',context=caption)],
        hints={},lane=0,lines=[],boundary=False,files_truncated=False))

def main(bundle):
    subprocess.run(['/usr/bin/codesign','--verify','--strict',bundle],check=True)
    entry=bundle/'Contents/MacOS/TrailHistory'
    src=bundle/'Contents/Resources/TrailHistory'
    exe=src/'python/bin/python3.13'
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp).resolve()
        home=root/'sample desktop'
        home.mkdir()
        env=dict(HOME=str(home),TMPDIR=str(root),PATH='/usr/bin:/bin:/usr/sbin:/sbin',LANG='en_US.UTF-8')
        def run(*args,ok=True):
            proc=subprocess.run(args,env=env,cwd=root,capture_output=True,text=True,timeout=70)
            if ok!=(proc.returncode==0):raise RuntimeError((proc.stdout+proc.stderr)[-900:])
            return proc.stdout
        assert 'projects 0' in run(entry,'--check-ui')
        store=home/'.local/share/trail-history'
        primary=root/'Hiking Simulator'
        primary.mkdir()
        (primary/'main.js').write_text('const value = 12;')
        run(exe,'-IB',src/'setup.py','install',primary,'--scope','main.js','--scanner',src/'scanner/gitleaks','--no-start')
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
            env.pop('TRAIL_UI_PREVIEW',None)
            env['TRAIL_THEME']='dark' if lang=='en' else 'light'
            compact=run(entry,'--check-ui','--compact')
            assert '630 x 378' in compact and 'layout true' in compact,compact
            graph=run(entry,'--check-ui','--timeline','--compact')
            assert 'Graph archive nodes 5 lanes 2' in graph and 'ok true' in graph,graph
            env['TRAIL_UI_FIXTURE']=collaboration_fixture(lang)
            controls=run(entry,'--check-ui','--timeline','--compact','--collaboration')
            assert 'Collaboration controls OK' in controls,controls
            env.pop('TRAIL_UI_FIXTURE')
        env.pop('TRAIL_UI_PREVIEW',None)
        run(exe,'-IB',src/'launcher.py','--mac-panel',store.name,'second','--check-panel')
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
        run(exe,'-IB',src/'launcher.py','--mac-panel',old.name,'default','--check-panel')
        old.rename(store)
        marker.unlink()
        assert json.loads((store/'settings.json').read_text())['manual']
        run(exe,'-IB',src/'setup.py','uninstall')
        assert 'projects 0' in run(entry,'--check-ui')
        print('Native app, compact layout, languages, project submenus, archived filtering, custom profile and manager OK')

if __name__=='__main__':main(Path(sys.argv[1]).resolve())
