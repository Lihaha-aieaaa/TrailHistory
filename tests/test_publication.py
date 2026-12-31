"""Synthetic trace fixtures. TLS transport never contacts CommonTraces."""
import contextlib,gzip,hashlib,io,json,os,unittest
from unittest.mock import patch
import recorder as r,test_safety

MESSAGES=[dict(role='user',content='Fix example'),
          dict(role='assistant',content='',toolCalls=[dict(id='one',function=dict(name='run',arguments='{}'))]),
          dict(role='tool',toolCallId='one',content='ok'),dict(role='assistant',content='Fixed example')]

def trace(messages=MESSAGES,**kw):
    header=dict(type='session',harness='codex',id='sample',model='model')|kw
    return b''.join((json.dumps(row)+'\n').encode() for row in [header,*[dict(type='message',message=m) for m in messages]])

class Response(io.BytesIO):
    status=200
    length=0
    def getheader(self,key,default):return default

class Publication(unittest.TestCase):
    def setUp(self):
        c=self.case=test_safety.Share()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.pub=r.extension('publication')
        self.public=r.extension('public_trace')
        self.share=r.extension('share')
        self.export=r.extension('collaboration_export')
        self.key=c.link['round']
        self.folder=c.folder
        self.clean=c.folder/'trace.cleaned.jsonl'
        self.clean.write_bytes(trace())
        state=self.share.receipt(r,c.folder)
        state['hashes'][1]=self.share.digest(self.clean)
        r.write(c.folder/'checks.json',state)
        self.calls=[]
        self.remote=trace(id='fresh',name='server title')
        self.sha=hashlib.sha256(json.dumps(MESSAGES,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        self.path='/traces/'+self.sha[:2]+'/'+self.sha+'.jsonl.gz'
        self.src=self.public.FILES+self.path
        self.item='example'
        self.code=200
        def get(host,timeout):
            owner=self
            class Connection:
                def request(self,method,path,headers):
                    owner.assertEqual(method,'GET')
                    owner.assertEqual(set(headers),{'Accept-Encoding','Cache-Control'})
                    owner.calls.append((host,path))
                def getresponse(self):
                    if host=='commontraces.org':
                        response=Response(('<div id="trace" data-kind="trace" data-src="'+owner.src+
                                '" data-dl="/item/'+owner.item+'.jsonl"></div>').encode())
                        response.status=owner.code
                        return response
                    owner.assertEqual(host,'files.commontraces.org')
                    return Response(gzip.compress(owner.remote))
                def close(self):pass
            return Connection()
        for guard in [patch.object(self.public.http.client,'HTTPSConnection',get),
                      patch.object(self.share,'cli',c.fake)]:
            guard.start()
            self.addCleanup(guard.stop)
    def link(self,item='example',**kw):return self.pub.check(r,self.key,item,**kw)[0]
    def entry(self):return self.pub.read(r)[self.folder.name]
    def attempt(self):
        self.share.draft(r,self.case.link,self.folder,self.case.meta,lambda prompt:'DRAFT '+prompt.split()[-2])
    def test_private_draft_is_not_a_public_id_no_automatic_fetch(self):
        self.attempt()
        self.assertEqual(self.entry()['status'],'draft')
        self.assertFalse(self.entry()['linked'])
        self.assertEqual(len(r.extension('sent_reviews').list_sent(r)),1)
        self.assertFalse(self.export.collect(r)[0]['nodes'])
        self.assertFalse(self.calls)
        self.assertEqual(self.link(None),'verified')
        self.assertTrue(self.entry()['linked'])
        with self.assertRaises(ValueError):self.attempt()
        self.assertEqual(len(self.case.sent),1)
    def test_external_exact_session_title_rewrite_repeat_detach(self):
        self.assertEqual(self.link('https://commontraces.org/item/example.jsonl'),'verified')
        self.assertEqual(self.calls,[('commontraces.org','/item/example'),('files.commontraces.org',self.path)])
        self.assertEqual(self.link(),'verified')
        self.assertEqual(len(self.pub.read(r)),1)
        with self.assertRaises(ValueError):self.link('another')
        with self.assertRaises(ValueError):self.attempt()
        self.assertFalse((self.folder/'draft.sent').exists())
        self.assertEqual(self.link(None,detach=True),'detached')
        self.assertNotIn('"example"',(r.HOME/self.pub.FILE).read_text())
        self.assertFalse(self.case.sent)
    def test_wrong_id_private_redirect_and_unrelated_content(self):
        # Keep the userinfo case without embedding an email-shaped literal in source.
        host='commontraces.org'
        for bad in ('../1',f'http://{host}/item/x',f'https://{host}.evil/item/x',
                    f'https://user@{host}/item/x','a/x','example?session=xyz','x#more',''):
            with self.assertRaises(ValueError):self.link(bad)
        self.assertFalse(self.calls)
        self.assertEqual(self.link('wrong'),'unavailable')
        self.code=302
        self.assertEqual(self.link(),'unavailable')
        self.code=200
        self.src='https://example.invalid'+self.path
        self.assertEqual(self.link(),'unavailable')
        self.src=self.public.FILES+'/traces/00/'+'0'*64+'.jsonl.gz'
        self.assertEqual(self.link(),'unmatched')
        self.assertTrue(all(host=='commontraces.org' for host,_ in self.calls))
        self.assertFalse(self.pub.read(r))
    def test_changed_tool_id_role_model_and_removed_trace(self):
        self.assertEqual(self.link(),'verified')
        for body in (trace().replace(b'one',b'two'),trace().replace(b'"user"',b'"system"'),
                     trace(model='wrong'),trace(list(reversed(MESSAGES)))):
            self.remote=body
            self.assertEqual(self.link(),'unmatched')
            self.assertEqual(self.entry()['status'],'unmatched')
        self.code=404
        self.assertEqual(self.link(None),'unavailable')
        self.assertFalse(self.case.sent)
    def test_no_wrong_scope_or_late_revocation(self):
        self.case.allowed=False
        with self.assertRaises(ValueError):self.link()
        self.assertFalse(self.calls)
        self.case.allowed=True
        def revoke(*args):
            (r.HOME/'prompts.disabled').touch()
            return 'verified'
        with patch.object(self.public,'verify',revoke),self.assertRaises(ValueError):self.link()
        self.assertFalse(self.pub.read(r))
    def test_local_picker_reads_names_only_in_this_project(self):
        folder=self.case.folder
        for name in ('bad-path','0000000000-second'):
            (folder.parent/name).mkdir()
        (folder.parent/'bad-path'/'checks.json').write_text('ignored')
        (folder.parent/'0000000000-second'/'local.json').write_text('local only')
        with patch.object(r.host,'read_stable',side_effect=AssertionError),patch.object(r,'open_rollout',side_effect=AssertionError):
            self.assertEqual(self.pub.review_names(r),[folder.name])
            self.assertEqual(self.pub.review_names(r,'0000000000'),[])
            self.assertEqual(self.pub.review_names(r,include_local=True),['0000000000-second',folder.name])
        self.assertFalse(self.calls)
    def test_malformed_response_limits_duplicate_fields_and_local_change(self):
        for body in (b'{}',trace().replace(b'"one"',b'"one","id":"two"',1),trace()+b' '*1024):
            self.remote=body
            self.assertEqual(self.link(),'unavailable')
        self.remote=b'a'*4096
        with self.assertRaises(ValueError):self.public._get('files.commontraces.org',self.path,2048)
        self.clean.write_bytes(trace(model='new'))
        with self.assertRaises(ValueError):self.link()
    def test_concurrent_detach_cannot_be_reversed_by_old_verification(self):
        self.link()
        def unlink(*args):
            self.link(None,detach=True)
            return 'verified'
        with patch.object(self.public,'verify',unlink),self.assertRaises(ValueError):self.link()
        self.assertEqual(self.entry()['status'],'detached')
    def test_project_receipt_not_portable_and_no_original_or_upload(self):
        with patch.object(r,'open_rollout',side_effect=AssertionError):
            result=io.StringIO()
            with contextlib.redirect_stdout(result):self.share.main(r,[self.key,'--link-public','example'])
            self.assertEqual(json.loads(result.getvalue()),{'status':'verified'})
        with patch.object(r,'ROOT',r.ROOT/'changed'),self.assertRaises(ValueError):self.pub.read(r)
        self.assertFalse(self.case.sent)
    def history(self,project,*,local,links):
        link=project.relationship(self.key)
        links[self.key]=link
        return [dict(round=self.key,session=r.fingerprint(link['session']),source='codex',
                     action='prompt',files=['M\tprivate-name.py'],task='',tree='a'*40,commit='b'*40)]
    def test_batch_preview_export_and_bundle_are_scoped_and_reverified(self):
        self.attempt()
        report=r.extension('report')
        with patch.object(report,'history',side_effect=self.history):
            graph,checks=self.export.collect(r,refresh=True)
            self.assertEqual(checks,{'verified':1})
            self.assertEqual(graph['nodes'][0]['trace_id'],self.item)
            base=r.ROOT.parent
            for target in [r.HOME/'report.json',r.ROOT/'report.json']:
                with self.assertRaises(ValueError):self.export.collect(r,out=target)
            target=base/'out'
            self.export.collect(r,out=target,bundle=True)
            self.assertEqual({x.name for x in target.iterdir()},{'manifest.json','schemas','README.md'})
            content=(target/'manifest.json').read_text()
            for field in ('private-name',self.key,self.folder.name,'Fixed example','a'*40,str(r.ROOT)):
                self.assertNotIn(field,content)
            self.assertEqual(json.loads(content),graph)
            second=base/'graph.json'
            self.export.collect(r,out=second)
            self.assertEqual(json.loads(second.read_bytes()),graph)
            with self.assertRaises(ValueError):self.export.collect(r,out=second)
            self.code=404
            with self.assertRaises(ValueError):self.export.collect(r,out=base/'blocked.json')
            self.assertFalse((base/'blocked.json').exists())
            self.assertEqual(self.entry()['status'],'unavailable')
            self.assertEqual(len(self.case.sent),1)
    def test_status_does_not_probe_or_print_private_draft_ids(self):
        self.attempt()
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf):self.export.main(r,['--status'])
        self.assertNotIn(self.item,buf.getvalue())
        self.assertFalse(self.calls)
        self.assertEqual(json.loads(buf.getvalue())['last_checks'][0]['status'],'draft')
    def test_explicit_multi_copy_choice_and_cancel(self):
        other=self.share.prepare(r,r.HOME/'share',self.case.source,self.key)
        with self.assertRaises(ValueError):self.link()
        with self.assertRaises(ValueError):self.link(name='../'+other.name)
        self.link(name=self.folder.name)
        with self.assertRaises(InterruptedError):self.export.collect(r,cancel=lambda:True)
        self.assertEqual(len(self.calls),2)
    def test_same_session_only_when_proven_and_no_retroactive_optout(self):
        anchor=dict(self.case.link,rollout='rollout-abc.jsonl')
        prior=dict(anchor,round='a'*10,time=12344)
        links={self.key:anchor,prior['round']:prior}
        def turns():return self.export._verified(r,links,[(self.item,dict(link=anchor))])
        self.assertEqual(set(turns()),set(links))
        prior.update(rollout='rollout-changed-abc.jsonl')
        self.assertEqual(set(turns()),{self.key})
        prior.update(share_blocked=True)
        self.assertFalse(turns())

    def test_ambiguous_public_identity_never_uses_last_writer(self):
        anchor=dict(self.case.link,rollout='rollout-abc.jsonl')
        other=dict(anchor,round='b'*10,session='another')
        links={self.key:anchor,other['round']:other}
        for trace,link in [('second',anchor),(self.item,other)]:
            pairs=[(self.item,dict(link=anchor)),(trace,dict(link=link))]
            for order in [pairs,pairs[::-1]]:self.assertFalse(self.export._verified(r,links,order))
    def test_unlink_after_copy_lost(self):
        self.link()
        self.folder.rename(self.folder.with_name('missing'))
        self.assertEqual(self.link(None,detach=True),'detached')
        self.assertFalse(self.entry()['remote_id'])
    def test_remote_check_cannot_outlive_local_access(self):
        def revoked(*args):
            self.case.allowed=False
            return 'verified'
        with patch.object(self.public,'verify',revoked),self.assertRaises(ValueError):self.link()
        self.assertFalse(self.pub.read(r))
    def test_export_rejects_changed_history(self):
        self.link()
        target=r.ROOT.parent/'changed.json'
        def changed(*args,**kwargs):
            r.write(r.HOME/'model-notes.json',{})
            return self.history(*args,**kwargs)
        with patch.object(r.extension('report'),'history',changed),self.assertRaises(ValueError):
            self.export.collect(r,out=target)
        self.assertFalse(target.exists())
    def test_real_local_history_and_receipt_through_cli(self):
        self.link()
        r.execute([r.GIT,'init','--bare','--template=','-b','main',str(r.HOME/'history.git')])
        tree=r.git('mktree',stdin=b'')
        sha=r.git('commit-tree',tree,stdin=f'[codex {self.key}] prompt'.encode())
        r.git('update-ref','refs/heads/main',sha)
        buf=io.StringIO()
        with patch.object(r,'open_rollout',side_effect=AssertionError),contextlib.redirect_stdout(buf):
            r.command(['collaboration','--preview'])
        manifest=json.loads(buf.getvalue())
        self.assertEqual([n['trace_id'] for n in manifest['nodes']],[self.item])
        self.assertNotIn(sha,buf.getvalue())
        self.assertFalse(self.case.sent)

    def test_committed_privacy_and_session_conflicts_override_local_index(self):
        self.link()
        r.execute([r.GIT,'init','--bare','--template=','-b','main',str(r.HOME/'history.git')])
        tree=r.git('mktree',stdin=b'')
        sid=r.fingerprint(self.case.link['session'])
        for detail,visible in [
                ('prompt cli session='+sid,True),
                ('test pytest exit=37 | cli session='+r.fingerprint('other'),False),
                ('prompt cli session='+sid+' scope=local_only',False),
                ('subagent cli session='+sid+' parent=bad from=bbbbbbbbbb',False),
                ('edit src/session=not-a-label.py | cli session='+sid,True)]:
            with self.subTest(action=detail.split()[0]):
                sha=r.git('commit-tree',tree,stdin=f'[codex {self.key}] {detail}'.encode())
                r.git('update-ref','refs/heads/main',sha)
                calls=len(self.calls)
                graph,_=self.export.collect(r)
                self.assertEqual(len(self.calls)-calls,2 if visible else 0)
                self.assertEqual(bool(graph['nodes']),visible)
                if not visible:self.assertFalse(graph['checks'])
