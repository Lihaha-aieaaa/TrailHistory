"""Real bundled Python, GUI, encrypted archive and isolated account. No real owner prompt."""
import importlib.util,os,secrets,subprocess,sys,tempfile,time
from pathlib import Path
from unittest.mock import patch

def load(src,name):
    spec=importlib.util.spec_from_file_location(name,src/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
    return module

def test(src,home):
    import tkinter as tk
    from tkinter import filedialog,messagebox,simpledialog
    project=home.parent/'Demo project'
    project.mkdir()
    (project/'demo.py').write_text('value = True')
    scanner=src/'scanner'/('gitleaks.exe' if os.name=='nt' else 'gitleaks')
    subprocess.run([sys.executable,'-IB',src/'setup.py','install',project,'--scope','demo.py','--scanner',scanner,'--no-start'],
                   cwd=project,check=True,capture_output=True)
    app=load(src,'launcher')
    r=app.desktop_runtime()
    v=r.extension('vault_store')
    win=tk.Tk()
    win.attributes('-alpha',0)
    app.dashboard.theme(win,app.local_module('artwork'))
    from tkinter import ttk
    skin=ttk.Style(win)
    # The installed theme must use one palette for occupied and empty areas.
    assert skin.lookup('Treeview','background')==skin.lookup('Paper.TFrame','background')
    assert skin.lookup('Treeview','fieldbackground')==skin.lookup('Treeview','background')
    assert skin.lookup('Treeview','foreground')==skin.lookup('TLabel','foreground')
    assert skin.lookup('Treeview','background',('selected',))!=skin.lookup('Treeview','background')
    errors=[]
    win.report_callback_exception=lambda *error:errors.append(error[1])
    win.update()
    out=home/'copy.thbackup'
    phrase=secrets.token_hex(22)
    def wait(w):
        deadline=time.monotonic()+10
        while w.winfo_exists() and getattr(w,'busy',False) and time.monotonic()<deadline:
            win.update()
            time.sleep(.03)
        win.update()
        assert not errors and not w.busy,errors
    def press(panel,name):
        widget=getattr(panel,name)
        assert widget.winfo_ismapped() and widget.instate(['!disabled']),name
        widget.invoke()
        wait(panel)
    def select(panel):
        uid=panel.table.get_children()[0]
        panel.table.selection_set(uid)
        win.update()
    with patch.object(app,'desktop_runtime',return_value=r),patch.object(r.extension('owner_check'),'verify',return_value=False) as owner,\
         patch.object(simpledialog,'askstring',return_value=phrase),patch.object(messagebox,'askyesno',return_value=False) as approve,\
         patch.object(messagebox,'showerror') as problem,patch.object(messagebox,'showinfo'),\
         patch.object(filedialog,'askopenfilename',return_value=str(out)),patch.object(filedialog,'asksaveasfilename',return_value=str(out)):
        panel=app.backups_panel(win,'default','zh')
        wait(panel)
        assert not v.exists(r)
        panel.automatic.invoke()
        press(panel,'apply')
        assert not v.exists(r)
        approve.return_value=True
        press(panel,'apply')
        if not v.exists(r):
            assert not panel.auto.get()
            panel.automatic.invoke()
            press(panel,'apply')
        assert v.status(r)['state']=='auto'
        phrase1='Do a private parser check'
        answer='A1234 在 工程\u00a0组 👩\u200d💻'
        with patch.object(v.time,'time',return_value=time.time()-v.DAY-30):
            uid=v.seal(r,v.settings(r)['epoch'],'kimi','client-session','t1',[['user',phrase1],['assistant',answer]])
        assert v.entries(r)[0]['uid']==uid
        press(panel,'refresh')
        select(panel)
        assert phrase1 not in panel.text.get('1.0','end')
        press(panel,'read')
        assert phrase1 in panel.text.get('1.0','end')
        press(panel,'hide')
        assert phrase1 not in panel.text.get('1.0','end')
        press(panel,'save')
        assert out.exists() and phrase1.encode() not in out.read_bytes()
        stale=app.backups_panel(win,'default','en')
        wait(stale)
        panel.remind.current(2)
        press(panel,'apply')
        stale.automatic.invoke()
        press(stale,'apply')
        assert 'changed' in stale.status.get()
        assert v.status(r)['state']=='auto' and v.status(r)['remind']=='never'
        press(stale,'refresh')
        assert stale.auto.get() and stale.remind.current()==2
        # Reopening a previously reviewed, day-old item should immediately
        # reactivate the review reminder if the user masks it again.
        panel.remind.current(0)
        press(panel,'apply')
        assert panel.later.instate(['!disabled'])
        select(panel)
        select(stale)
        press(stale,'remove')
        owner.assert_called_once()
        assert v.status(r)['total']==1
        assert panel.review.instate(['disabled'])
        press(panel,'read')
        press(panel,'review')
        select(panel)
        assert panel.table.set(uid,'review')=='已复核'
        assert panel.later.instate(['disabled'])
        press(panel,'read')
        first=panel.text.search('A1234','1.0')
        assert first
        panel.text.tag_add('sel',first,first+' + 5 chars')
        press(panel,'mask')
        assert '[REDACTED] 在' in panel.text.get('1.0','end')
        assert panel.table.set(uid,'review')=='待复核'
        assert v.status(r)['waiting']==1 and v.status(r)['due']
        assert panel.later.instate(['!disabled'])
        assert v.restore(r,uid,phrase)['rows'][1][1]==answer.replace('A1234','[REDACTED]')
        panel.text.tag_add('sel','2.0','2.2')
        press(panel,'mask')
        assert '[REDACTED] a private' in panel.text.get('1.0','end')
        owner.return_value=True
        press(stale,'remove')
        assert 'changed' in stale.status.get() and v.status(r)['total']==1
        press(stale,'open_file')
        assert phrase1 in stale.text.get('1.0','end')
        for name in ('save','review','mask','remove'):assert getattr(stale,name).instate(['disabled'])
        stale.destroy()
        win.update()
        press(panel,'review')
        assert v.status(r)['waiting']==0
        panel.automatic.invoke()
        press(panel,'apply')
        assert v.status(r)['state']=='manual'
        panel.destroy()
        win.update()
        for locale in ('zh','zh-Hant','en'):
            panel=app.backups_panel(win,'default',locale)
            wait(panel)
            panel.geometry('800x540')
            win.update()
            for name in ('save','apply','read','remove','open_file','refresh'):
                w=getattr(panel,name)
                assert w.winfo_ismapped(),name
                assert w.winfo_rootx()+w.winfo_width()<=panel.winfo_rootx()+panel.winfo_width()+1,(locale,name)
            select(panel)
            press(panel,'read')
            assert '[REDACTED]' in panel.text.get('1.0','end')
            if locale=='en':
                press(panel,'remove')
                assert not v.entries(r) and out.exists()
            panel.destroy()
            win.update()
        # No store, settings, project, source or account in this recovery context.
        project.rename(project.with_name('gone'))
        r.HOME.rename(r.HOME.with_name('prior'))
        panel=app.recovery_panel(win,'en')
        wait(panel)
        press(panel,'open_file')
        assert phrase1 in panel.text.get('1.0','end') and not r.HOME.exists()
        assert not problem.call_count,problem.call_args
        panel.destroy()
    win.destroy()
    assert not errors,errors

if __name__=='__main__':
    src=Path(sys.argv[1]).resolve()
    if len(sys.argv)==2:
        binary=src/('python/python.exe' if os.name=='nt' else 'python/bin/python3.13')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            home=root/'trial account'
            home.mkdir()
            env={k:v for k,v in os.environ.items() if k in ('PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','LANG','DISPLAY','XAUTHORITY')}
            env.update(HOME=str(home),USERPROFILE=str(home),TEMP=str(root),TMP=str(root),TMPDIR=str(root),
                       APPDATA=str(home/'AppData/Roaming'),XDG_CONFIG_HOME=str(home/'.config'),XDG_DATA_HOME=str(home/'.local/share'))
            subprocess.run([binary,'-IB',Path(__file__).resolve(),src,home],env=env,check=True,timeout=90)
    else:
        assert Path.home()==Path(sys.argv[2])
        test(src,Path.home())
        print('Desktop consent, automatic mode, review, encrypted export and first-launch recovery passed')
