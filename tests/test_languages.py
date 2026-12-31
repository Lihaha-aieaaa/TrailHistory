"""Language choices are local. They must not translate project data or require a rescan."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import languages

class Languages(unittest.TestCase):
    def test_language_matrix_and_saved_preference(self):
        with tempfile.TemporaryDirectory() as tmp:
            pref=Path(tmp)/'preferences'/'lang'
            self.assertEqual(languages.read(pref),'zh')
            for code,sample in [('zh','打开时间线'),('zh-Hant','開啟時間軸'),('en','Open timeline')]:
                languages.save(pref,code)
                self.assertEqual(languages.read(pref),code)
                self.assertEqual(languages.translate(code,'打开时间线'),sample)
                self.assertEqual(languages.translate(code,'打开时间线.py'),'打开时间线.py')
                self.assertEqual(languages.translate(code,'Codex'),'Codex')
            original=pref.read_bytes()
            with self.assertRaises(ValueError):languages.save(pref,'../other')
            self.assertEqual(pref.read_bytes(),original)
            pref.write_bytes(b'garbage')
            self.assertEqual(languages.read(pref),'zh')

    def test_all_localized_templates_have_the_same_fields(self):
        from string import Formatter
        def fields(s):return sorted(k for _,k,_,_ in Formatter().parse(s) if k is not None)
        for section in (languages.DESKTOP,languages.WEB):
            self.assertGreater(len(section),48)
            for key,(en,tw) in section.items():
                self.assertTrue(en and tw,key)
                self.assertNotRegex(en,r'[一-鿿]')
                self.assertEqual(fields(key),fields(en),key)
                self.assertEqual(fields(key),fields(tw),key)
                self.assertNotIn('<',en+tw)

    def test_storage_alert_respects_other_states_and_uses_the_reported_limit(self):
        import dashboard
        states=dict(paused='已暂停',archived='已归档',attention='需要检查')
        blocked=dict(state='attention',storageBlocked=True)
        self.assertEqual(dashboard.project_status(blocked,states),dashboard.STORAGE_PAUSED)
        self.assertEqual(dashboard.project_status(dict(state='attention'),states),'需要检查')
        for state in ('paused','archived'):
            self.assertEqual(dashboard.project_status(dict(blocked,state=state),states),states[state])
        missing=dict(blocked,rootUnavailable=True)
        self.assertEqual(dashboard.project_status(missing,states),'原项目目录不可用')
        for alert in (dict(issue=True),dict(unread=1)):
            self.assertEqual(dashboard.project_status(dict(missing,protection=alert),states),'请检查文件保护')
        for lang in languages.NAMES:
            def tr(key):return languages.translate(lang,key)
            info=dict(usedBytes=12*1048576+524288,limitMiB=12,storageBlocked=True)
            text=dashboard.storage_summary(info,tr)
            self.assertIn('12.50 MiB',text)
            self.assertIn('12 MiB',text)
            self.assertIn(tr(dashboard.STORAGE_PAUSED),text)
            self.assertIn(tr('重新核对'),text)
            info.update(limitMiB=64,storageBlocked=False)
            self.assertIn(tr('本地存储未达上限。'),dashboard.storage_summary(info,tr))
            info.update(limitMiB=None)
            self.assertEqual(dashboard.storage_summary(info,tr),tr('已用 {used} MiB · 未设本地上限').format(used='12.50'))

    def test_timeline_carries_local_controls_and_escapes_paths(self):
        import recorder as r,report,test_recorder
        case=test_recorder.Pilot()
        case.setUp()
        self.addCleanup(case.doCleanups)
        target=r.ROOT/'pair-lab'/'验证记录.py'
        target.write_bytes(b'x=1')
        r.snapshot('request','local','补录需求·验证记录')
        with patch.object(r,'inventory',side_effect=AssertionError),patch.object(r,'scan',wraps=r.scan) as scan:
            report.build(r,None,r.HOME,auto=True)
            self.assertEqual(scan.call_count,1)
        text=(r.HOME/'latest.html').read_text()
        for item in ('id="language"','zh-Hant','Source versions','驗證紀錄','验证记录.py'):
            self.assertIn(item,text)
        self.assertIn('<b data-value>补录需求·验证记录</b>',text)
        self.assertNotIn('innerHTML',text)
        self.assertNotIn('localStorage',text)
        for target in ('tasks','versions','activity','quality','evidence','steps'):
            self.assertIn(f'href="#{target}"',text)
            self.assertEqual(text.count(f'id="{target}"'),1)
        self.assertIn('prefers-color-scheme:dark',text)
        self.assertIn('class="icon"',text)
        self.assertNotIn('src="http',text)
        self.assertIn('id="reload"',text)
        for key in ('最近一步','最近改动','最近本地验证','最近非零退出','刷新本地报告'):
            for word in (key,*languages.WEB[key]):self.assertIn(word,text)
        for code in ('sessionStorage','setInterval(','fetch(','window.name','location.hash='):
            self.assertNotIn(code,text)

    def test_recent_targets_reuse_local_exit_evidence_and_escaped_files(self):
        import base64,hashlib,quality,tasks,timeline,versions
        event=dict(commit='a'*40,tree='b'*40,source='codex',round='local',action='test',
                   mode='cli',utc='2026-01-01 12:34:56',files=[])
        steps=[dict(event,action='edit',source='custom',files=['A\t<demo>.py']),
               dict(event,result='pytest exit=1'),dict(event,source='kimi',result='pytest exit=2'),
               dict(event,result='pytest exit=0')]
        data=versions.analyze(steps,{'codex','kimi'})
        groups=tasks.analyze(steps,data['collaboration'])
        obj=dict(steps=steps,build='demo',base=None,head='a'*40,complete_range=True,trailhistory_version='test')
        with tempfile.TemporaryDirectory() as tmp:
            timeline.document(Path(tmp),obj,None,False,data,languages,groups,quality.assess(steps,data,groups),'')
            page=(Path(tmp)/'index.html').read_text(encoding='utf-8')
        self.assertNotIn('id="reload"',page)
        self.assertLess(page.index('id="recent"'),page.index('id="tasks"'))
        for name in ('step','change','check','failure'):
            self.assertEqual(page.count(f'id="recent-{name}"'),1)
        self.assertIn('<option value="custom" data-custom>',page)
        self.assertIn('<code class="file">A\t&lt;demo&gt;.py</code>',page)
        self.assertIn('class="check bad" data-jump="2"',page)
        self.assertIn('class="check warn" data-jump="3" data-ref="3" data-failed',page)
        self.assertIn('data-ref="2" data-failed',page)
        self.assertNotIn('data-ref="4" data-failed',page)
        self.assertIn("if(card.hasAttribute('data-failed'))failure=item",page)
        self.assertIn('class="check ok" data-jump="4"',page)
        script=page.split('<script>')[1].split('</script>')[0]
        self.assertNotIn('demo',script)
        self.assertIn('sha256-'+base64.b64encode(hashlib.sha256(script.encode()).digest()).decode(),page)

    def test_local_process_clues_do_not_promote_or_export_parentage(self):
        import timeline,versions
        event=dict(commit='a'*40,tree='b'*40,source='codex',action='shell',mode='cli',files=[],
                   utc='2026-01-01 12:34:56',trace='e'*10,candidate_parent_round='1'*10)
        steps=[dict(event,round='1'*10,source='antigravity',edge='root'),
               dict(event,round='2'*10,confidence='inferred',local_launcher='antigravity',local_role='cli'),
               dict(event,round='3'*10,edge='root',local_role='subagent'),
               dict(event,round='4'*10,confidence='inferred',candidate_parent_round='5'*10,local_launcher='untrusted')]
        data=versions.analyze(steps,{'codex','antigravity'})
        page=timeline.articles(steps,data,dict(tasks=[]),local=True)
        export=timeline.articles(steps,data,dict(tasks=[]))
        for key in ('进程来源','轮次未确认','原生子会话','CLI 主会话','候选上游'):
            self.assertIn(key,page)
            self.assertIn(key,languages.WEB)
        self.assertIn('Antigravity → Codex CLI',page)
        self.assertNotIn('untrusted',page)
        self.assertEqual(page.count('data-jump="1"'),1)
        for text in ('Antigravity → Codex CLI','原生子会话','CLI 主会话','data-jump=','上级轮次'):
            self.assertNotIn(text,export)
        self.assertNotIn('上级轮次',page)
        self.assertEqual([row['parent'] for row in data['collaboration']['rounds']],[None]*4)
        for source,client,show in [('filesystem','codex',True),('filesystem','kimi',False),('manual','codex',False)]:
            change=dict(event,round='local',source=source,files=['M\tfile.py'],local_role='cli',
                        local_launcher='antigravity',candidate_session=dict(client=client,session='2'*12,evidence='file'))
            local=timeline.articles([change],data,dict(tasks=[]),local=True)
            self.assertEqual('候选会话 · CLI 主会话' in local,show)
            self.assertEqual('候选会话 · Antigravity → Codex CLI' in local,show)
            self.assertIn('实际修改作者未确认',local)
            self.assertNotIn('候选会话',timeline.articles([change],data,dict(tasks=[])))
