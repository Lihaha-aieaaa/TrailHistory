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

def contrast(window,first,second):
    def light(color):
        rgb=[v/65535 for v in window.winfo_rgb(color)]
        linear=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in rgb]
        return sum(w*v for w,v in zip((.2126,.7152,.0722),linear))
    low,high=sorted((light(first),light(second)))
    return (high+.05)/(low+.05)

def check_colors(win,skin,palette):
    paper=skin.lookup('Treeview','background')
    if palette!='native':assert paper==('#20293b' if palette=='dark' else '#ffffff'),(palette,paper)
    for widget,field,states in [('Treeview','background',('','selected','background','disabled')),
                                ('TEntry','fieldbackground',('','readonly','disabled')),
                                ('TCombobox','fieldbackground',('readonly','disabled')),
                                ('Meta.TLabel','background',('',))]:
        for mode in states:
            state=(mode,) if mode else ()
            fg=skin.lookup(widget,'foreground',state)
            bg=skin.lookup(widget,field,state)
            assert contrast(win,fg,bg)>=4.5,(palette,widget,mode,fg,bg)
            if widget=='Treeview' and mode in ('selected','background'):
                assert contrast(win,paper,bg)>=3,(palette,paper,bg)

def test(src,home,palette):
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
    from tkinter import ttk
    skin=ttk.Style(win)
    # Vary only this isolated Tk interpreter's starting colors, never the OS.
    if palette!='native':
        dark=palette=='dark'
        skin.configure('TLabel',foreground='white' if dark else 'black')
        skin.configure('TFrame',background='black' if dark else 'white')
    app.dashboard.theme(win,app.local_module('artwork'))
    check_colors(win,skin,palette)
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
    def exercise_tabs(locale):
        def walk(widget):
            for child in widget.winfo_children():
                yield child
                yield from walk(child)
        coverage=r.extension('coverage_panel')
        original=coverage.snapshot
        def populated(*args):
            rows,groups,stats,data=original(*args)
            data.update(mode='related',follow=True,ready=True,paused=False,revision='synthetic',alias='demo',
                        items=[dict(time=123456,group='demo',count=2,hits=[],status='pending',aborted=False)])
            stats['discussions']['pending']=1
            return rows,groups,stats,data
        with patch.object(coverage,'snapshot',populated):
            panel=coverage.open_panel(win,r,locale,lambda:None)
            panel.geometry('800x540')
            wait(panel)
        for i in range(4):
            panel.book.select(i)
            win.update()
            page=panel.book.nametowidget(panel.book.select())
            widgets=list(walk(page))
            assert widgets,(locale,i)
            for w in widgets:
                if isinstance(w,ttk.Button) and w.winfo_manager():
                    assert w.winfo_ismapped(),(locale,i,w.cget('text'))
                    assert w.winfo_height()>=w.winfo_reqheight()-2,(locale,i,w.cget('text'),'height')
                    assert w.winfo_width()>=w.winfo_reqwidth()-4,(locale,i,w.cget('text'),w.winfo_width(),w.winfo_reqwidth())
                if isinstance(w,tk.Text):
                    assert contrast(win,w.cget('foreground'),w.cget('background'))>=4.5
                if isinstance(w,ttk.Treeview):
                    assert w.winfo_height()>=50,(locale,i,w.winfo_height())
                    if i in (0,1):assert w.get_children() and w.bbox(w.get_children()[0])
            if i==1:
                archive_tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
                archive_tree.selection_set('0')
                win.update()
                preview=next(w for w in widgets if isinstance(w,ttk.Button) and
                             w.cget('text') in ('预览待确认片段…','預覽待確認片段…','Preview pending…'))
                assert preview.instate(['!disabled'])
            if i==3:
                pub=r.extension('publication')
                first='1234567890-firstcopy'
                second='1234567890-othercopy'
                with patch.object(pub,'review_names',return_value=[first,second]),patch.object(pub,'read',return_value={}),\
                     patch.object(pub,'check',side_effect=AssertionError) as network:
                    offline=next(w for w in widgets if isinstance(w,ttk.Button) and
                                 any(k in w.cget('text') for k in ('离线','離線','offline')))
                    offline.invoke()
                    assert offline.instate(['disabled'])
                    archive_tree.selection_remove('0')
                    wait(panel)
                    assert preview.instate(['disabled'])
                    turn,folder=[w for w in widgets if isinstance(w,ttk.Combobox)]
                    assert turn.get()=='1234567890' and not folder.get()
                    folder.current(1)
                    folder.event_generate('<<ComboboxSelected>>')
                    win.update()
                    assert folder.get()==second
                    network.assert_not_called()
        panel.destroy()
        win.update()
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
        assert panel.placeholder.winfo_ismapped() and panel.read.instate(['disabled'])
        assert contrast(win,panel.text.cget('fg'),panel.text.cget('bg'))>=4.5
        assert contrast(win,panel.text.cget('selectforeground'),panel.text.cget('selectbackground'))>=4.5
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
        assert panel.placeholder.winfo_ismapped() and panel.read.instate(['disabled'])
        table=panel.table
        x,y,width,height=table.bbox(uid,'time')
        assert height>0 and width>0 and table.identify_row(y+height//2)==uid
        for event in ('<ButtonPress-1>','<ButtonRelease-1>'):
            table.event_generate(event,x=x+width//2,y=y+height//2)
        win.update()
        assert table.selection()==(uid,) and panel.read.instate(['!disabled'])
        assert '已选中' in panel.placeholder.cget('text')
        assert phrase1 not in panel.text.get('1.0','end')
        table.focus_force()
        win.update()
        table.event_generate('<Return>')
        wait(panel)
        assert not panel.placeholder.winfo_ismapped()
        assert phrase1 in panel.text.get('1.0','end')
        press(panel,'hide')
        assert panel.placeholder.winfo_ismapped()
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
        before=approve.call_count
        press(panel,'mask')
        assert '选中' in panel.status.get() and approve.call_count==before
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
            if palette=='dark':exercise_tabs(locale)
            panel=app.backups_panel(win,'default',locale)
            wait(panel)
            panel.geometry('800x540')
            win.update()
            assert panel.table.bbox(uid) and panel.text.winfo_height()>=40
            for name in ('save','apply','read','remove','open_file','refresh','review','mask','later','hide'):
                w=getattr(panel,name)
                assert w.winfo_ismapped(),name
                assert w.winfo_width()>=w.winfo_reqwidth()-4,(locale,name,w.winfo_width(),w.winfo_reqwidth())
                assert w.winfo_rooty()+w.winfo_height()<=panel.winfo_rooty()+panel.winfo_height()+1,(locale,name)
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

def main():
    src=Path(sys.argv[1]).resolve()
    if len(sys.argv)==2:
        binary=src/('python/python.exe' if os.name=='nt' else 'python/bin/python3.13')
        for palette in ('native','dark','light'):
            with tempfile.TemporaryDirectory() as tmp:
                run(binary,src,Path(tmp).resolve(),palette)
    else:
        assert Path.home()==Path(sys.argv[2])
        test(src,Path.home(),sys.argv[3])
        print('Desktop consent, automatic mode, review, encrypted export and first-launch recovery passed',sys.argv[3])

def run(binary,src,root,palette):
    home=root/'trial account'
    home.mkdir()
    env={k:v for k,v in os.environ.items() if k in ('PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','LANG','DISPLAY','XAUTHORITY')}
    env.update(HOME=str(home),USERPROFILE=str(home),TEMP=str(root),TMP=str(root),TMPDIR=str(root),
               APPDATA=str(home/'AppData/Roaming'),XDG_CONFIG_HOME=str(home/'.config'),XDG_DATA_HOME=str(home/'.local/share'))
    subprocess.run([binary,'-IB',Path(__file__).resolve(),src,home,palette],env=env,check=True,timeout=90)

if __name__=='__main__':main()
