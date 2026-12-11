"""1.4.1 的范围、依赖与恢复回归；仅使用离线合成夹具。"""
import copy
from pathlib import Path
import unittest
from unittest import mock
import test_feature_delivery as fixtures

H = fixtures.H


class FeatureDeliveryPatchTests(unittest.TestCase):
    setUp = fixtures.FeatureDeliveryTests.setUp
    input_file = fixtures.FeatureDeliveryTests.input_file
    feature = fixtures.FeatureDeliveryTests.feature
    dependency = fixtures.FeatureDeliveryTests.dependency
    record_input = fixtures.FeatureDeliveryTests.record_input
    revised_input = fixtures.FeatureDeliveryTests.revised_input

    def check(self, parity, manifest=None):
        return H.contract('delivery').validate_scope(manifest or self.case.read('manifest'),
            self.case.read('evidence'), parity, H.delivery_api())

    def designs(self):
        c = self.feature(ui=True)
        return c.read('manifest'), c.read('parity')

    def second_design(self, manifest):
        source = copy.deepcopy(manifest['delivery_input']['sources'][-1])
        source.update(id='DESIGN-2', node_id='12:2', locator='design://fixture/12:2')
        manifest['delivery_input']['sources'].append(source)
        return source

    def test_two_included_designs_cannot_share_one_actual_baseline(self):
        m, p = self.designs()
        self.second_design(m)
        p['delivery_scope']['input_sha256'] = H.contract('delivery').digest(m['delivery_input'])
        p['delivery_scope']['designs'].append({'id':'D-2','source_id':'DESIGN-2','locator':'12:2',
                                              'disposition':'include','state_ids':['live']})
        self.assertTrue(self.check(p, m))
        self.case.write('manifest',m);self.case.write('parity',p)
        result = H.evaluate(str(self.case.run_dir))
        self.assertFalse(result.gates['scope_approved'])
        self.assertFalse(result.gates['ui_prototype_approved'])

    def test_included_design_cannot_use_valid_android_capture_instead(self):
        m, p = self.designs()
        state = p['ui_scope']['states'][0]
        frame = next(row for row in self.case.read('evidence')['items'] if row['id']=='E-FRAME-LIVE')['sources'][0]
        state['baseline']={'kind':'android_capture','artifact':{k:frame[k] for k in ('path','sha256')}}
        state['android_timestamp']=frame['timestamp']
        self.assertEqual([],H.contract('delivery').validate_baseline(state,m,self.case.read('evidence'),H.delivery_api()))
        self.assertTrue(self.check(p,m))

    def test_excluded_design_cannot_remain_a_baseline(self):
        m,p=self.designs()
        p['delivery_scope']['designs'][0].update(disposition='exclude',basis='不在范围')
        self.assertTrue(self.check(p,m))

    def test_design_state_requires_its_own_mapping(self):
        m,p=self.designs()
        other=copy.deepcopy(p['ui_scope']['states'][0]);other['id']='other'
        p['ui_scope']['states'].append(other)
        self.assertTrue(self.check(p,m))
        p['delivery_scope']['designs'][0]['state_ids'].append('other')
        self.assertEqual([],self.check(p,m))

    def test_multiple_design_states_accept_their_exact_baselines(self):
        m,p=self.designs();source=self.second_design(m)
        state=copy.deepcopy(p['ui_scope']['states'][0]);state['id']='other'
        state['baseline']={'kind':'design_frame','source_id':source['id'],'node_id':source['node_id'],'artifact':source['artifact']}
        p['ui_scope']['states'].append(state)
        p['delivery_scope']['input_sha256']=H.contract('delivery').digest(m['delivery_input'])
        p['delivery_scope']['designs'].append({'id':'D-2','source_id':'DESIGN-2','locator':'12:2',
                                              'disposition':'include','state_ids':['other']})
        self.assertEqual([],self.check(p,m))

    def test_node_and_artifact_must_match_at_scope_confirmation(self):
        m,p=self.designs()
        for field,value in [('node_id','wrong'),('artifact',{'path':'wrong','sha256':'0'*64})]:
            with self.subTest(field=field):
                changed=copy.deepcopy(p);changed['ui_scope']['states'][0]['baseline'][field]=value
                self.assertTrue(self.check(changed,m))

    def optional_branch(self, action='defer'):
        self.feature()
        p=self.case.read('parity')
        p['delivery_scope']['dependencies']=[
            self.dependency(required=False,action=action,fallback_behavior='直接显示发送结果',requires=['SDK']),
            self.dependency(id='SDK',action='defer')]
        return p

    def test_deferred_optional_branch_and_exclusive_sdk_allow_scope(self):
        p=self.optional_branch()
        self.assertEqual([],self.check(p))
        self.case.write('parity',p);self.case.approve_scope_fixture()
        result=H.evaluate(str(self.case.run_dir))
        self.assertTrue(result.gates['scope_approved'],result.as_dict())

    def test_blocked_optional_branch_with_fallback_does_not_require_sdk(self):
        self.assertEqual([],self.check(self.optional_branch('blocked')))

    def test_inactive_branch_propagates_through_multiple_levels(self):
        p=self.optional_branch();p['delivery_scope']['dependencies'][1]['requires']=['CORE']
        p['delivery_scope']['dependencies'].append(self.dependency(id='CORE',action='blocked'))
        self.assertEqual([],self.check(p))

    def enable_parent(self,p,parent):
        parent.update(action='migrate',prerequisite_acceptance_ids=['A-PANEL'])
        item=copy.deepcopy(p['items'][0]);item.update(id='P-PANEL',acceptance_ids=['A-PANEL'])
        p['items'].append(item)

    def test_selected_optional_enhancement_requires_sdk(self):
        p=self.optional_branch();self.enable_parent(p,p['delivery_scope']['dependencies'][0])
        issues=self.check(p);self.assertTrue(any('SDK 必要前置' in msg for _,msg in issues),issues)

    def test_shared_sdk_still_required_by_an_enabled_parent(self):
        p=self.optional_branch();parent=self.dependency(id='SEND',requires=['SDK'])
        self.enable_parent(p,parent);p['delivery_scope']['dependencies'].append(parent)
        issues=self.check(p);self.assertTrue(any('SDK 必要前置' in msg for _,msg in issues),issues)

    def test_sdk_directly_needed_by_same_acceptance_cannot_be_deferred(self):
        p=self.optional_branch();p['delivery_scope']['dependencies'][1]['direct_consumer_acceptance_ids']=['A-001']
        issues=self.check(p);self.assertTrue(any('SDK 必要前置' in msg for _,msg in issues),issues)

    def test_root_direct_consumers_cannot_be_erased(self):
        p=self.optional_branch();p['delivery_scope']['dependencies'][0].update(required=True,direct_consumer_acceptance_ids=[])
        self.assertTrue(self.check(p))

    def test_inactive_branch_still_rejects_unknown_missing_reference_and_cycle(self):
        p=self.optional_branch()
        for change in ({'coverage_status':'unknown'},{'requires':['MISSING']},{'requires':['DEP-1']}):
            with self.subTest(change=change):
                changed=copy.deepcopy(p);changed['delivery_scope']['dependencies'][1].update(change)
                self.assertTrue(self.check(changed))

    def test_recovery_rechecks_both_revisions_before_writing_any_current_file(self):
        for interrupted_key in ('manifest','parity'):
            for revision in (1,2):
                for mutation in ('tamper','delete'):
                    with self.subTest(interrupted_key=interrupted_key,revision=revision,mutation=mutation):
                        # 各故障使用独立 run，避免前次成功修订掩盖恢复路径。
                        f=fixtures.FeatureDeliveryTests();f.setUp()
                        try:
                            c=f.feature();old=c.read('manifest')['delivery_input'];candidate=f.revised_input()
                            real_write=H.atomic_json_write
                            def interrupted(path,value):
                                if Path(path).resolve()==(c.run_dir/H.ARTIFACTS[interrupted_key]).resolve():
                                    raise OSError('测试注入的写入中断')
                                return real_write(path,value)
                            with mock.patch.object(H,'atomic_json_write',side_effect=interrupted):
                                with self.assertRaises(OSError):f.record_input(candidate)
                            before={key:(c.run_dir/name).read_bytes() for key,name in H.ARTIFACTS.items()}
                            source=(old if revision==1 else candidate)['sources'][0]['artifact']
                            path=Path(source['path']);original=path.read_bytes()
                            if mutation=='delete':path.unlink()
                            else:path.write_text('被覆盖的原始资料')
                            with self.assertRaisesRegex(H.HarnessError,'原始归档不可用'):f.record_input(candidate)
                            self.assertEqual(before,{key:(c.run_dir/name).read_bytes() for key,name in H.ARTIFACTS.items()})
                            self.assertIn('operation_in_doubt',f.codes())
                            path.write_bytes(original)
                            self.assertEqual(0,f.record_input(candidate))
                            self.assertEqual(0,f.record_input(candidate))
                            self.assertEqual(1,len(c.read('manifest')['delivery_history']))
                            self.assertNotIn('operation_in_doubt',f.codes())
                        finally:f.doCleanups()

    def test_first_registration_can_recover_from_empty_before_manifest(self):
        self.feature();candidate=copy.deepcopy(self.case.read('manifest')['delivery_input'])
        m=self.case.read('manifest');m['delivery_input']=H.contract('delivery').input_template();self.case.write('manifest',m)
        self.assertEqual(0,self.record_input(candidate,invalidate=False))


if __name__=='__main__':unittest.main()
