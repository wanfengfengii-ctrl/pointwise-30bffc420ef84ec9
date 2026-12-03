"""测光轮（LIGHT.md 台面演练 A–E）与接口契约回归。"""
import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from materials.bootstrap import initialize_catalog
from materials.catalog import Catalog
from proof.editions import ProofStore, parse_choices
from teaching.light import LightConflict, parse_lamps, parse_reference, plan_light_round
from tests.lab import LabCase

SAMPLE_PATH = Path(__file__).resolve().parents[1] / 'samples' / 'light.json'
LIGHT = json.loads(SAMPLE_PATH.read_text(encoding='utf-8'))
CASES = {case['id']: case for case in LIGHT['cases']}


class LightPlanOracleTests(unittest.TestCase):
    """直接核对开轮可行性核算与 LIGHT.md 的 A–E 手算结论。"""

    def setUp(self):
        self.temp = TemporaryDirectory(prefix='light-plan-')
        self.db = sqlite3.connect(Path(self.temp.name) / 't.sqlite3')
        initialize_catalog(self.db)
        self.catalog = Catalog(self.db)
        self.proofs = ProofStore(self.db, self.catalog)
        self.proofs.create_schema()

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def proof_for(self, case, *, left=None, right=None, left_baseline=None, right_baseline=None):
        return self.proofs.create_proof(
            left if left is not None else case['left'],
            right if right is not None else case['right'],
            left_baseline if left_baseline is not None else case['left_baseline'],
            right_baseline if right_baseline is not None else case['right_baseline'],
            LIGHT['target'],
        )

    def plan(self, proof, case, *, left=None, right=None):
        lamps = parse_lamps({'lamps': case['lamps']})
        reference = parse_reference({'reference': case['reference']})
        left_ids = parse_choices(left if left is not None else case['left'])
        right_ids = parse_choices(right if right is not None else case['right'])
        return plan_light_round(proof, left_ids, right_ids, lamps, reference)

    def test_a_reference_channel_two(self):
        plan = self.plan(self.proof_for(CASES['A']), CASES['A'])
        self.assertEqual(plan.mode, 'reference')
        self.assertEqual(plan.ref_channel, 2)

    def test_b_assembled_channel_zero(self):
        plan = self.plan(self.proof_for(CASES['B']), CASES['B'])
        self.assertEqual(plan.mode, 'assembled')
        self.assertIsNone(plan.ref_channel)
        self.assertEqual(plan.asm_channels[('L1', 'R1')], (0,))

    def test_c_either_mode_reference_lowest_channel(self):
        plan = self.plan(self.proof_for(CASES['C']), CASES['C'])
        self.assertEqual(plan.mode, 'reference')
        self.assertEqual(plan.ref_channel, 0)
        self.assertEqual(plan.asm_channels[('L1', 'R1')], (0,))

    def test_d_no_solution(self):
        with self.assertRaises(LightConflict):
            self.plan(self.proof_for(CASES['D']), CASES['D'])

    def test_e_per_combo_channels(self):
        plan = self.plan(self.proof_for(CASES['E']), CASES['E'])
        self.assertEqual(plan.mode, 'assembled')
        self.assertEqual(plan.asm_channels[('L0', 'R1')], (0,))
        self.assertEqual(plan.asm_channels[('L1', 'R1')], (1,))

    def test_a_extended_both_left_choices_still_reference_two(self):
        case = CASES['A']
        proof = self.proof_for(case, left=['L0', 'L1'], right=['R1'],
                               left_baseline='L0', right_baseline='R1')
        plan = self.plan(proof, case, left=['L0', 'L1'], right=['R1'])
        self.assertEqual(plan.mode, 'reference')
        self.assertEqual(plan.ref_channel, 2)


class LightDrillTests(LabCase):
    def open_case(self, cid, *, left=None, right=None):
        case = CASES[cid]
        proof = self.result(self.lab.call('teaching', '/proofs', {
            'left': case['left'], 'right': case['right'],
            'left_baseline': case['left_baseline'], 'right_baseline': case['right_baseline'],
            'target': LIGHT['target'],
        }), 201)
        payload = {
            'proof_id': proof['proof_id'],
            'left': left if left is not None else case['left'],
            'right': right if right is not None else case['right'],
            'lamps': case['lamps'], 'reference': case['reference'],
        }
        return proof, self.lab.call('teaching', '/light-rounds', payload)

    def reading(self, rid, payload, expect=200):
        return self.result(
            self.lab.call('teaching', f'/rounds/{rid}/light-reading', payload), expect
        )

    def check(self, rid, left_request, right_request, expect=200):
        return self.result(self.lab.call('teaching', f'/rounds/{rid}/light-check', {
            'left_request': left_request, 'right_request': right_request,
        }), expect)

    def finish(self, rid, left_request, right_request):
        return self.result(self.lab.call('teaching', f'/rounds/{rid}/finish', {
            'left_request': left_request, 'right_request': right_request,
        }, form=True), 200)

    def deliver(self, rid, expect=200):
        return self.result(self.lab.call('teaching', f'/rounds/{rid}/deliver', {}), expect)

    def test_home_page_has_light_form(self):
        home = self.lab.call('teaching', '/', html=True)
        self.assertEqual(home.status, 200)
        for text in ('开测光轮', '/light-rounds', 'lamp0_name', 'lamp3_c2', 'ref0'):
            self.assertIn(text, home.text())

    def test_a_reference_pass_and_second_round_fail_with_bc(self):
        _proof, reply = self.open_case('A')
        opened = self.result(reply, 201)
        rid = opened['round_id']
        block = opened['light']
        self.assertEqual(block['mode'], 'reference')
        self.assertEqual(block['channel'], 2)
        self.assertEqual(block['measurement'],
                         {'round_id': rid, 'object': 'reference', 'channel': 2})
        self.assertIn('submit_reference_reading', block['actions'])
        self.assertTrue(block['blockers'])
        page_html = self.lab.call('teaching', f'/rounds/{rid}', html=True)
        self.assertEqual(page_html.status, 200)
        self.assertIn('data-mode="reference"', page_html.text())
        self.assertIn(f'action="/rounds/{rid}/light-reading"', page_html.text())
        self.assertIn('name="channel" value="2"', page_html.text())
        self.assertIn('同一通道 2', page_html.text())
        # 读数前工位未领页，补送被挡。
        self.assertEqual(self.lab.call('left', f'/bench/left/rounds/{rid}').status, 404)
        blocked = self.deliver(rid, 409)
        self.assertIn('有效', blocked['error'])

        first = {'round_id': rid, 'object': 'reference', 'channel': 2,
                 'request_id': 'A-READ-96', 'value': 96}
        got = self.reading(rid, first)
        self.assertEqual(got['status'], 'valid')
        self.assertEqual(got['reading']['possible_lamps'], ['A'])
        # 同号同参复领原读数。
        replay = self.reading(rid, dict(first))
        self.assertEqual(replay['reading'], got['reading'])
        # 同号改值 → 409，不新增读数。
        self.result(self.lab.call('teaching', f'/rounds/{rid}/light-reading',
                                  {**first, 'value': 97}), 409)
        # 有效读数后发页，L1/R1 签达标。
        delivered = self.deliver(rid)
        self.assertEqual(delivered['undelivered'], [])
        self.mount('left', rid, 'L1', 'A-L1')
        self.mount('right', rid, 'R1', 'A-R1')
        record = self.finish(rid, 'A-L1', 'A-R1')
        self.assertEqual(record['kind'], 'light')
        self.assertTrue(record['light']['meets_target'])
        self.assertEqual(record['light']['possible_lamps'], ['A'])
        self.assertEqual(record['light']['colors']['A'], [59, 52, 64])
        self.assertEqual(record['light']['object'], 'reference')
        self.assertEqual(record['light']['channel'], 2)
        self.assertEqual(record['left_receipt']['card_id'], 'L1')
        self.assertEqual(record['right_receipt']['card_id'], 'R1')
        readback = self.result(
            self.lab.call('teaching', f"/records/{record['record_id']}"), 200)
        self.assertEqual(readback, record)
        record_html = self.lab.call('teaching', f"/records/{record['record_id']}", html=True)
        self.assertEqual(record_html.status, 200)
        self.assertIn('达标', record_html.text())
        self.assertIn('A-L1', record_html.text())
        page = self.lab.call('teaching', f'/rounds/{rid}', html=True)
        self.assertEqual(page.status, 200)
        for text in ('采用方式', '装前测参照', '可办动作', '当前可办动作与挡办原因'):
            self.assertIn(text, page.text())

        # 另开同样一轮读 97：B、C 相符且共同未达标。
        _p2, reply2 = self.open_case('A')
        rid2 = self.result(reply2, 201)['round_id']
        got2 = self.reading(rid2, {'round_id': rid2, 'object': 'reference', 'channel': 2,
                                  'request_id': 'A2-READ-97', 'value': 97})
        self.assertEqual(got2['reading']['possible_lamps'], ['B', 'C'])
        self.deliver(rid2)
        self.mount('left', rid2, 'L1', 'A2-L1')
        self.mount('right', rid2, 'R1', 'A2-R1')
        record2 = self.finish(rid2, 'A2-L1', 'A2-R1')
        self.assertFalse(record2['light']['meets_target'])
        self.assertEqual(record2['light']['possible_lamps'], ['B', 'C'])
        self.assertEqual(record2['light']['conclusions'], {'B': False, 'C': False})
        html2 = self.lab.call('teaching', f"/records/{record2['record_id']}", html=True).text()
        self.assertIn('未达标', html2)
        self.assertIn('B', html2)
        self.assertIn('C', html2)

    def test_a_anomaly_consumes_round_and_blocks_everything(self):
        _p, reply = self.open_case('A')
        rid = self.result(reply, 201)['round_id']
        anomaly_payload = {'round_id': rid, 'object': 'reference', 'channel': 2,
                           'request_id': 'A-ANOM-95', 'value': 95}
        got = self.reading(rid, anomaly_payload)
        self.assertEqual(got['status'], 'instrument_anomaly')
        self.assertEqual(got['reading']['possible_lamps'], [])
        view = self.result(self.lab.call('teaching', f'/rounds/{rid}'), 200)
        self.assertEqual(view['light']['phase'], 'instrument_anomaly')
        self.assertIn('仪表异常', view['light']['blockers'][0])
        self.result(self.lab.call('teaching', f'/rounds/{rid}/deliver', {}), 409)
        self.result(self.lab.call('teaching', f'/rounds/{rid}/finish', {
            'left_request': 'whatever-L', 'right_request': 'whatever-R',
        }, form=True), 409)
        # 异常已用去本轮读数：新号不能再测。
        self.result(self.lab.call('teaching', f'/rounds/{rid}/light-reading',
                                  {**anomaly_payload, 'request_id': 'A-ANOM-AGAIN',
                                   'value': 96}), 409)
        # 原号原参仍可复领异常读数。
        replay = self.reading(rid, dict(anomaly_payload))
        self.assertEqual(replay['reading']['status'], 'instrument_anomaly')

    def test_a_wrong_channel_and_cross_round_request_id(self):
        _p, reply = self.open_case('A')
        rid = self.result(reply, 201)['round_id']
        bad = self.result(self.lab.call('teaching', f'/rounds/{rid}/light-reading', {
            'round_id': rid, 'object': 'reference', 'channel': 0,
            'request_id': 'A-BAD-CH', 'value': 1,
        }), 409)
        self.assertIn('通道 2', bad['error'])

        # 先在第一轮合法收读，再把同一读数请求号沿用到新一轮。
        self.reading(rid, {'round_id': rid, 'object': 'reference', 'channel': 2,
                           'request_id': 'CROSS-READ', 'value': 96})
        _p2, reply2 = self.open_case('A')
        rid2 = self.result(reply2, 201)['round_id']
        cross = self.result(self.lab.call('teaching', f'/rounds/{rid2}/light-reading', {
            'round_id': rid2, 'object': 'reference', 'channel': 2,
            'request_id': 'CROSS-READ', 'value': 96,
        }), 409)
        self.assertIn('串轮', cross['error'])

    def test_a_extended_proof_allows_non_baseline_l1(self):
        case = CASES['A']
        proof = self.result(self.lab.call('teaching', '/proofs', {
            'left': ['L0', 'L1'], 'right': ['R1'],
            'left_baseline': 'L0', 'right_baseline': 'R1',
            'target': LIGHT['target'],
        }), 201)
        opened = self.result(self.lab.call('teaching', '/light-rounds', {
            'proof_id': proof['proof_id'], 'left': ['L0', 'L1'], 'right': ['R1'],
            'lamps': case['lamps'], 'reference': case['reference'],
        }), 201)
        rid = opened['round_id']
        self.assertEqual(opened['light']['mode'], 'reference')
        self.assertEqual(opened['light']['channel'], 2)
        self.reading(rid, {'round_id': rid, 'object': 'reference', 'channel': 2,
                           'request_id': 'AX-READ', 'value': 96})
        self.deliver(rid)
        self.assertEqual(self.lab.form('left', rid).choices, ('L0', 'L1'))
        self.mount('left', rid, 'L1', 'AX-L1')  # 实装非基准片
        self.mount('right', rid, 'R1', 'AX-R1')
        record = self.finish(rid, 'AX-L1', 'AX-R1')
        self.assertTrue(record['light']['meets_target'])
        self.assertEqual(record['light']['possible_lamps'], ['A'])

    def test_b_assembled_flow_channel_zero(self):
        _p, reply = self.open_case('B')
        opened = self.result(reply, 201)
        rid = opened['round_id']
        block = opened['light']
        self.assertEqual(block['mode'], 'assembled')
        self.assertIsNone(block['channel'])
        self.assertIsNone(block['measurement'])
        self.assertIn('submit_assembled_check', block['actions'])
        # 合框轮先发页，两工位均可领页。
        self.assertEqual(self.lab.form('left', rid).choices, ('L1',))
        self.assertEqual(self.lab.form('right', rid).choices, ('R1',))
        # 核执前的轮次页给出核验表单与缺依据原因。
        check_page = self.lab.call('teaching', f'/rounds/{rid}', html=True)
        self.assertEqual(check_page.status, 200)
        self.assertIn('data-mode="assembled"', check_page.text())
        self.assertIn(f'action="/rounds/{rid}/light-check"', check_page.text())
        self.assertIn('两份原执齐备前', check_page.text())
        # 两执未齐：核验无资格。
        missing = self.check(rid, 'B-NO-L', 'B-NO-R', 409)
        self.assertIn('尚无该号实装原执', missing['error'])
        # 提前提交合框读数同样被挡。
        self.result(self.lab.call('teaching', f'/rounds/{rid}/light-reading', {
            'round_id': rid, 'object': 'assembled', 'channel': 0,
            'request_id': 'B-EARLY', 'value': 53,
            'left_request': 'B-NO-L', 'right_request': 'B-NO-R',
        }), 409)
        self.mount('left', rid, 'L1', 'B-L1')
        self.mount('right', rid, 'R1', 'B-R1')
        measurement = self.check(rid, 'B-L1', 'B-R1')['measurement']
        self.assertEqual(measurement, {
            'round_id': rid, 'object': 'assembled', 'channel': 0,
            'left_request': 'B-L1', 'right_request': 'B-R1',
        })
        # 查询不消耗仪表机会，重复核验同通道。
        self.assertEqual(self.check(rid, 'B-L1', 'B-R1')['measurement']['channel'], 0)
        qualified_page = self.lab.call('teaching', f'/rounds/{rid}', html=True)
        self.assertIn(f'action="/rounds/{rid}/light-reading"', qualified_page.text())
        self.assertIn('name="channel" value="0"', qualified_page.text())
        self.assertIn('name="left_request" value="B-L1"', qualified_page.text())
        self.assertIn('name="right_request" value="B-R1"', qualified_page.text())
        got = self.reading(rid, {
            'round_id': rid, 'object': 'assembled', 'channel': 0,
            'request_id': 'B-READ', 'value': 53,
            'left_request': 'B-L1', 'right_request': 'B-R1',
        })
        self.assertEqual(got['reading']['possible_lamps'], ['A'])
        record = self.finish(rid, 'B-L1', 'B-R1')
        self.assertTrue(record['light']['meets_target'])
        self.assertEqual(record['light']['possible_lamps'], ['A'])
        self.assertEqual(record['light']['colors']['A'], [53, 52, 67])

    def test_c_form_opens_reference_channel_zero(self):
        case = CASES['C']
        proof = self.result(self.lab.call('teaching', '/proofs', {
            'left': case['left'], 'right': case['right'],
            'left_baseline': case['left_baseline'], 'right_baseline': case['right_baseline'],
            'target': LIGHT['target'],
        }), 201)
        fields = {
            'proof_id': str(proof['proof_id']), 'left': 'L1', 'right': 'R1',
            'ref0': '1', 'ref1': '1', 'ref2': '100',
            'lamp0_name': 'A', 'lamp0_c0': '100', 'lamp0_c1': '100', 'lamp0_c2': '96',
            'lamp1_name': 'B', 'lamp1_c0': '60', 'lamp1_c1': '100', 'lamp1_c2': '97',
        }
        opened = self.result(self.lab.call('teaching', '/light-rounds', fields, form=True), 201)
        rid = opened['round_id']
        self.assertEqual(opened['light']['mode'], 'reference')
        self.assertEqual(opened['light']['channel'], 0)
        got = self.reading(rid, {'round_id': rid, 'object': 'reference', 'channel': 0,
                                 'request_id': 'C-READ-1', 'value': 1})
        self.assertEqual(got['reading']['possible_lamps'], ['A'])
        self.deliver(rid)
        self.mount('left', rid, 'L1', 'C-L1')
        self.mount('right', rid, 'R1', 'C-R1')
        record = self.finish(rid, 'C-L1', 'C-R1')
        self.assertTrue(record['light']['meets_target'])

    def test_d_no_solution_409_and_no_pages(self):
        _proof, reply = self.open_case('D')
        error = self.result(reply, 409)
        self.assertIn('无解', error['error'])
        self.assertEqual(self.lab.count('teaching', 'rounds'), 0)
        self.assertEqual(self.lab.count('teaching', 'page_offers'), 0)
        self.assertEqual(self.lab.count('teaching', 'light_rounds'), 0)
        self.assertEqual(self.lab.call('left', '/bench/left/rounds/1').status, 404)
        self.assertEqual(self.lab.call('teaching', '/rounds/1').status, 404)

    def test_e_two_rounds_two_combos_channels_and_cross_round_rejection(self):
        _p1, reply1 = self.open_case('E')
        rid1 = self.result(reply1, 201)['round_id']
        self.assertEqual(self.result(self.lab.call('teaching', f'/rounds/{rid1}'), 200)
                         ['light']['mode'], 'assembled')
        self.mount('left', rid1, 'L0', 'E1-L0')
        self.mount('right', rid1, 'R1', 'E1-R1')
        m1 = self.check(rid1, 'E1-L0', 'E1-R1')['measurement']
        self.assertEqual(m1['channel'], 0)
        got1 = self.reading(rid1, {
            'round_id': rid1, 'object': 'assembled', 'channel': 0,
            'request_id': 'E1-READ-45', 'value': 45,
            'left_request': 'E1-L0', 'right_request': 'E1-R1',
        })
        self.assertEqual(got1['reading']['possible_lamps'], ['A', 'C'])
        record1 = self.finish(rid1, 'E1-L0', 'E1-R1')
        self.assertTrue(record1['light']['meets_target'])
        self.assertEqual(record1['light']['possible_lamps'], ['A', 'C'])

        _p2, reply2 = self.open_case('E')
        rid2 = self.result(reply2, 201)['round_id']
        self.mount('left', rid2, 'L1', 'E2-L1')
        self.mount('right', rid2, 'R1', 'E2-R1')
        m2 = self.check(rid2, 'E2-L1', 'E2-R1')['measurement']
        self.assertEqual(m2['channel'], 1)
        got2 = self.reading(rid2, {
            'round_id': rid2, 'object': 'assembled', 'channel': 1,
            'request_id': 'E2-READ-52', 'value': 52,
            'left_request': 'E2-L1', 'right_request': 'E2-R1',
        })
        self.assertEqual(got2['reading']['possible_lamps'], ['A', 'B'])
        record2 = self.finish(rid2, 'E2-L1', 'E2-R1')
        self.assertTrue(record2['light']['meets_target'])
        self.assertEqual(record2['light']['possible_lamps'], ['A', 'B'])

        # 向前一轮提交后一轮的实装请求号，不取得测量资格。
        cross = self.check(rid1, 'E2-L1', 'E2-R1', expect=409)
        self.assertIn('不属本轮', cross['error'])
        self.assertEqual(self.result(
            self.lab.call('teaching', f"/records/{record1['record_id']}"), 200,
        )['light']['possible_lamps'], ['A', 'C'])
        self.assertEqual(self.result(
            self.lab.call('teaching', f"/records/{record2['record_id']}"), 200,
        )['light']['possible_lamps'], ['A', 'B'])

    def test_restart_reopens_round_and_record(self):
        _p, reply = self.open_case('A')
        rid = self.result(reply, 201)['round_id']
        self.lab.restart()
        view = self.result(self.lab.call('teaching', f'/rounds/{rid}'), 200)
        self.assertEqual(view['light']['phase'], 'awaiting_reading')
        # 重开后启动补送不得越过参照读数闸门。
        self.assertEqual(self.lab.call('left', f'/bench/left/rounds/{rid}').status, 404)
        payload = {'round_id': rid, 'object': 'reference', 'channel': 2,
                   'request_id': 'RST-READ', 'value': 96}
        got = self.reading(rid, payload)
        self.assertEqual(got['reading']['possible_lamps'], ['A'])
        replay = self.reading(rid, dict(payload))
        self.assertEqual(replay['reading']['value'], 96)
        self.deliver(rid)
        self.assertEqual(self.lab.form('left', rid).choices, ('L1',))
        self.mount('left', rid, 'L1', 'RST-L')
        self.mount('right', rid, 'R1', 'RST-R')
        record = self.finish(rid, 'RST-L', 'RST-R')
        self.lab.restart()
        back = self.result(
            self.lab.call('teaching', f"/records/{record['record_id']}"), 200)
        self.assertEqual(back['round_id'], rid)
        self.assertEqual(back['proof_id'], record['proof_id'])
        self.assertEqual(back['left_receipt']['request_id'], 'RST-L')
        self.assertEqual(back['right_receipt']['request_id'], 'RST-R')
        self.assertEqual(back['light']['object'], 'reference')
        self.assertEqual(back['light']['channel'], 2)
        self.assertEqual(back['light']['reading']['value'], 96)
        self.assertEqual(back['light']['possible_lamps'], ['A'])
        self.assertTrue(back['light']['meets_target'])
        reopened = self.result(self.lab.call('teaching', f'/rounds/{rid}'), 200)
        self.assertEqual(reopened['light']['phase'], 'finished')
        self.assertEqual(reopened['light']['record_id'], record['record_id'])

    def test_change_forbidden_on_light_round(self):
        _p, reply = self.open_case('A')
        rid = self.result(reply, 201)['round_id']
        error = self.result(
            self.lab.call('teaching', f'/rounds/{rid}/change', {'candidate': 'R2'}), 409)
        self.assertIn('禁止普通右侧增选', error['error'])

    def test_format_and_unknown_ids(self):
        proof = self.result(self.lab.proof(), 201)
        base = {
            'proof_id': proof['proof_id'], 'left': ['L0', 'L1'], 'right': ['R0', 'R1'],
            'reference': [1, 1, 100],
            'lamps': [{'name': 'A', 'gain': [100, 100, 96]},
                      {'name': 'B', 'gain': [60, 100, 97]}],
        }
        invalid_payloads = [
            {**base, 'lamps': base['lamps'][:1]},
            {**base, 'lamps': base['lamps'] + [
                {'name': 'C', 'gain': [1, 1, 1]}, {'name': 'D', 'gain': [2, 2, 2]},
                {'name': 'E', 'gain': [3, 3, 3]}]},
            {**base, 'lamps': [{'name': 'A', 'gain': [1, 1, 1]},
                               {'name': 'A', 'gain': [2, 2, 2]}]},
            {**base, 'lamps': [{'name': 'A', 'gain': [101, 1, 1]},
                               {'name': 'B', 'gain': [1, 1, 1]}]},
            {**base, 'lamps': [{'name': 'A', 'gain': [1.0, 1, 1]},
                               {'name': 'B', 'gain': [1, 1, 1]}]},
            {**base, 'reference': [1, 1, 101]},
            {key: value for key, value in base.items() if key != 'proof_id'},
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                self.result(self.lab.call('teaching', '/light-rounds', payload), 400)
        unknown_proof = {**base, 'proof_id': 9999}
        self.result(self.lab.call('teaching', '/light-rounds', unknown_proof), 404)
        self.result(self.lab.call('teaching', '/rounds/9999'), 404)
        self.result(self.lab.call('teaching', '/records/9999'), 404)

        # 读数格式错 → 400，且不落任何读数。
        _p, reply = self.open_case('C')
        rid = self.result(reply, 201)['round_id']
        for bad in (
            {'round_id': rid, 'object': 'reference', 'channel': 2,
             'request_id': 'FMT-1', 'value': 101},
            {'round_id': rid, 'object': 'reference', 'channel': 3,
             'request_id': 'FMT-2', 'value': 1},
            {'round_id': rid, 'object': 'reference', 'channel': 0, 'value': 1},
        ):
            with self.subTest(bad=bad):
                self.result(self.lab.call(
                    'teaching', f'/rounds/{rid}/light-reading', bad), 400)
        self.assertEqual(self.lab.count('teaching', 'light_readings'), 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
