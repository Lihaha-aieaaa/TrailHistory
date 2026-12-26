"""Source-tree evidence and graph drawing across the same version sequence."""
import copy,unittest
import version_graph,versions

def history(trees):
    return [dict(tree=tree,first=n,last=n,uncertain_steps=[]) for n,tree in enumerate(trees,1)]

class VersionGraph(unittest.TestCase):
    def test_linear_keeps_each_version_once_without_modifying_analysis(self):
        self.assertEqual(version_graph.layout([]),[])
        data=history(['a'*39+c for c in '123'])
        data[0].update(clients=['codex'],tests=[dict(result='failed')])
        data[1].update(clients=['antigravity'],reconstructed=True)
        original=copy.deepcopy(data)
        rows=version_graph.layout(data)
        self.assertEqual(data,original)
        self.assertEqual([(r['number'],r['parent'],r['state']) for r in rows],
                         [(3,2,'current'),(2,1,'continued'),(1,None,'continued')])
        self.assertEqual([r['lines'] for r in rows],[[[0,0,0]],[[0,0,0]],[]])
        self.assertTrue(all(r['lane']==0 and not r['boundary'] and r['origin'] is None
                            and r['abandoned_by'] is None for r in rows))

    def test_exact_restore_is_a_fork_from_the_previous_matching_tree(self):
        rows=version_graph.layout(history('ABCBD'))
        self.assertEqual([(r['number'],r['parent'],r['state'],r['origin'],r['abandoned_by']) for r in rows],
            [(5,4,'current',None,None),(4,2,'restored',2,None),(3,2,'reverted',None,4),
             (2,1,'continued',None,None),(1,None,'continued',None,None)])
        self.assertEqual([r['lane'] for r in rows],[0,0,1,0,0])
        self.assertEqual([r['lines'] for r in rows],
                         [[[0,0,0]],[[0,0,0]],[[0,0,0],[1,0,1]],[[0,0,0]],[]])
        latest=version_graph.layout(history('BAB'))
        self.assertEqual((latest[0]['state'],latest[0]['origin']),('current',1))
        self.assertEqual(latest[1]['abandoned_by'],3)

    def test_return_to_a_previous_side_tree_is_reuse_without_a_merge(self):
        by_id={r['number']:r for r in version_graph.layout(history('ABCABDE'))}
        reused=by_id[2]
        self.assertEqual((reused['state'],reused['abandoned_by']),('repeat',None))
        self.assertEqual((by_id[3]['state'],by_id[3]['abandoned_by']),('reverted',4))
        self.assertEqual((by_id[5]['origin'],by_id[5]['parent']),(2,4))
        self.assertEqual((by_id[4]['origin'],by_id[4]['parent']),(1,1))
        self.assertEqual([by_id[i]['lane'] for i in (1,2,3,4,5,6,7)],[0,1,1,0,0,0,0])

    def test_nested_rollbacks_preserve_the_first_step_that_removed_each_version(self):
        rows=version_graph.layout(history('ABCDCBA'))
        self.assertEqual([r['lane'] for r in rows],[0,1,2,3,2,1,0])
        self.assertEqual([r['parent'] for r in rows],[1,2,3,3,2,1,None])
        self.assertEqual([r['origin'] for r in rows],[1,2,3,None,None,None,None])
        self.assertEqual([r['abandoned_by'] for r in rows],[None,7,6,5,6,7,None])
        self.assertEqual(rows[3]['lines'],[[0,0,0],[1,1,1],[2,2,2],[3,2,3]])

    def test_separate_restorations_use_the_latest_live_occurrence(self):
        rows=version_graph.layout(history('ABCBDBE'))
        self.assertEqual([r['origin'] for r in rows],[None,4,None,2,None,None,None])
        self.assertEqual([r['lane'] for r in rows],[0,0,1,0,1,0,0])
        self.assertEqual([r['abandoned_by'] for r in rows],[None,None,6,None,4,None,None])

    def test_reusing_a_tree_after_nested_rollbacks_marks_all_old_occurrences(self):
        by_id={r['number']:r for r in version_graph.layout(history('ABCBAB'))}
        for number in (2,4):
            self.assertEqual(by_id[number]['state'],'repeat')
            self.assertIsNone(by_id[number]['abandoned_by'])
        self.assertEqual((by_id[6]['state'],by_id[6]['origin'],by_id[6]['parent']),('current',4,5))
        self.assertEqual(by_id[3]['abandoned_by'],4)

    def test_filtered_step_in_a_group_is_a_break_on_both_sides(self):
        events=[dict(tree=t,commit=str(i),action='edit',source='codex',files=[],unconfirmed=i==4)
                for i,t in enumerate('ABCCAD',1)]
        data=versions.analyze(events,{'codex'})['versions']
        self.assertEqual(data[2]['uncertain_steps'],[4])
        rows=version_graph.layout(data)
        self.assertEqual([r['parent'] for r in rows],[4,None,None,1,None])
        self.assertEqual([r['boundary'] for r in rows],[False,False,True,False,False])
        self.assertEqual(rows[2]['state'],'unknown')
        self.assertEqual([r['lines'] for r in rows[1:3]],[[],[]])
        self.assertTrue(all(r['origin'] is None and r['abandoned_by'] is None for r in rows))
        data[-1]['unconfirmed']=True
        self.assertEqual(version_graph.layout(data)[0]['state'],'unknown')

    def test_long_history_uses_no_recursive_walk_or_growing_lane_per_restore(self):
        rows=version_graph.layout(history(['A','B']*5000))
        self.assertEqual(len(rows),10000)
        self.assertLessEqual(max(r['lane'] for r in rows),1)
        self.assertEqual(rows[0]['origin'],9998)
        self.assertEqual(rows[-1]['lines'],[])

    def test_every_drawn_path_ends_at_its_parent_without_touching_another_node(self):
        rows=version_graph.layout(history('ABCDCEBFAGCBCHGD'))[::-1]
        for index,row in enumerate(rows):
            if row['parent'] is None:
                self.assertEqual(row['lines'],[])
                continue
            lane=row['lane']
            for pos in range(index,row['parent']-1,-1):
                segment,=[s for s in rows[pos]['lines'] if s[0]==lane]
                self.assertEqual(segment[2],row['lane'])
                lane=segment[1]
                self.assertEqual(lane==rows[pos-1]['lane'],pos==row['parent'])
