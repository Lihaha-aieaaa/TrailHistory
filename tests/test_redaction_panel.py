"""Privacy-review handoff is deliberately smaller than any local review document."""
import json,unittest
import recorder as r

class LargeReviews(unittest.TestCase):
    def test_pages_preserve_full_unicode_text_and_locate_original_line(self):
        api=r.extension('redaction_panel')
        rows=['line '+str(i)+' '+('中🧭'*(i%240))+'\n' for i in range(7800)]
        rows[499]='AB'*30000+'\n'
        rows[-1]=rows[-1].rstrip()
        body=''.join(rows)
        pages=api.Document(body)
        self.assertGreater(len(pages),3)
        self.assertEqual(''.join(pages.text(i) for i in range(len(pages))),body)
        for n in [1,12,499,500,501,6543,len(rows)]:
            page,offset=pages.locate(n)
            start=pages.starts[page]+len(''.join(pages.text(page).splitlines(True)[:offset-1]))
            self.assertEqual(body[start:start+len(rows[n-1])],rows[n-1])
        for n in (-1,0,len(rows)+1):
            with self.assertRaises(ValueError):pages.locate(n)
        self.assertEqual(len(api.Document('line\n')),1)
        self.assertEqual(api.Document('').text(0),'')
    def test_page_ranges_are_bounded_even_for_a_single_huge_line(self):
        api=r.extension('redaction_panel')
        pages=api.Document('a'*(api.PAGE_CHARS*4+123)+'\nlast\n')
        self.assertTrue(all(len(pages.text(i))<=api.PAGE_CHARS for i in range(len(pages))))
        self.assertEqual(pages.locate(1),(0,1))
        huge=api.Document('first\n'+'🧭'*67000+'\nlast')
        self.assertEqual(''.join(huge.text(i) for i in range(len(huge))),huge.body)
        self.assertTrue(all(len(huge.text(i))<=1024+6 for i in range(len(huge))))
        self.assertEqual(huge.text(huge.locate(2)[0])[:2],'🧭🧭')
        i,row=huge.locate(3)
        self.assertEqual(huge.text(i).splitlines()[row-1],'last')
        page,offset=pages.locate(2)
        self.assertEqual(pages.text(page).splitlines()[offset-1],'last')

class Progress(unittest.TestCase):
    def test_all_states_have_a_localized_label_and_no_tk_dependency(self):
        import languages
        panel=r.extension('redaction_panel')
        jobs=r.extension('redactions')
        self.assertEqual(set(jobs.BUSY),set(panel.PHASE))
        for value in (*panel.PHASE.values(),*panel.RESULT.values(),*panel.MODES):
            self.assertIn(value,languages.DESKTOP)
        for state in [*panel.RESULT,'new-code']:
            result=panel.progress(dict(job=None,results=[dict(state=state)]),str)
            self.assertTrue(result)
        msg=panel.progress(dict(job=dict(started=0,phase='cleaning',size=350625446,percent=80)),str)
        self.assertIn('80%',msg)
        self.assertIn('334.4 MiB',msg)

class Handoff(unittest.TestCase):
    def test_copy_contains_only_bounded_synthetic_ids_and_counts(self):
        api=r.extension('privacy_search')
        index=api.Index()
        index.add('src/SomeUser778899.py',2,'user')
        index.add('src/SomeUser778899.py',3,'assistant')
        index.add('src/目录/内部名字.py',4,'tool')
        index.correlate(api.Index())
        advice=r.extension('review_advice')
        reader=r.extension('review_reader')
        view=reader.Reader('{"type":"session"}',{},'{}')
        def hints(info):
            return advice.offer(advice.candidates(reader,view,'{}',index),info)
        handoff=hints(dict(unsure=[2],gap_lines=[3],user=1,assistant=1,blocked=[],unsafe='do-not-forward'))
        self.assertIn('D1',{row['id'] for row in handoff['items']})
        self.assertTrue(any('digits' in item['flags'] for item in handoff['items']))
        content=json.dumps(handoff,ensure_ascii=False)
        for hidden in ('SomeUser','778899','.py','内部名字','src','do-not-forward','assistant','session_id','trace.review.json'):
            self.assertNotIn(hidden,content)
        self.assertRaises(ValueError,hints,dict(blocked=[1]))
        for i in range(600):index.add_path(f'item{i}.js',i+1,'user')
        report=hints(dict(blocked=[]))
        self.assertLessEqual(len(report['items']),100)
        self.assertTrue(report['truncated'])
