import json
import unittest

from tests.lab import LabCase


class DayScenarioTests(LabCase):
    def test_school_visit(self):
        card = self.result(self.lab.call('teaching', '/cards', {
            'card_id': 'L1', 'side': 'left', 'c0': '85', 'c1': '70', 'c2': '75',
            'reference': 'BZ-L1', 'reference_label': '当天导教校对',
        }, form=True), 201)
        proof = self.result(self.lab.call('teaching', '/proofs', {
            'left': 'L0,L1', 'right': 'R0,R1,R2', 'left_baseline': 'L0', 'right_baseline': 'R0',
            'lo0': '42', 'hi0': '65', 'lo1': '49', 'hi1': '64', 'lo2': '63', 'hi2': '86',
        }, form=True), 201)
        offer = self.result(self.lab.call('teaching', '/rounds', {
            'proof_id': str(proof['proof_id']), 'left': 'L0,L1', 'right': 'R0,R1',
        }, form=True), 201)
        rid = offer['round_id']
        old = self.lab.form('left', rid)
        self.assertEqual(old.choices, ('L0', 'L1'))
        changed = self.result(self.lab.change(rid), 200)
        stale = self.lab.submit(old, 'L1', 'VISIT-STALE')
        self.result(self.lab.call('left', '/bench/left/receipts/VISIT-STALE'), 404)
        left = self.result(self.lab.submit(old, 'L0', 'VISIT-L'), 200)
        right = self.mount('right', rid, 'R2', 'VISIT-R')
        sealed = self.result(self.lab.finish(rid, 'VISIT-L', 'VISIT-R'), 200)
        readback = self.result(self.lab.call('teaching', f"/records/{sealed['record_id']}"), 200)
        self.assertEqual(readback, sealed)
        self.assertEqual((readback['assembly']['left_receipt'], readback['assembly']['right_receipt']), (left, right))
        self.assertEqual(readback['assembly']['proof_id'], proof['proof_id'])
        actual = {'left_revision': card['revision'], 'compatible_pairs': len(proof['pairs']),
                  'change': changed['change']['status'], 'stale_status': stale.status}
        expected = {'left_revision': 2, 'compatible_pairs': 5, 'change': 'opened', 'stale_status': 409}
        assembly = readback['assembly']
        downstream_actual = {'cards': [assembly[side + '_receipt']['card_id'] for side in ('left', 'right')],
                             'color': assembly['color'], 'meets_target': assembly['meets_target']}
        downstream_expected = {'cards': ['L0', 'R2'], 'color': [55, 56, 86], 'meets_target': True}
        self.assertEqual(actual, expected)
        self.assertEqual(downstream_actual, downstream_expected)
        event = {
            'case_id': 'v6',
            'input': {'left_initial': ['L0', 'L1'], 'right_initial': ['R0', 'R1'], 'addition': 'R2',
                      'target': proof['target'], 'old_page_choices': list(old.choices),
                      'L0': [65, 80, 91], 'R2': [85, 70, 95]},
            'expected': expected, 'actual': actual,
            'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
            'code_paths': ['materials/catalog.py', 'proof/pairing.py', 'teaching/changes.py',
                           'bench/changeover.py', 'bench/mounts.py', 'finish/assembly.py', 'finish/records.py'],
            'oracle': '固定样例逐项手算，六对中仅 L1/R2 的第一通道 72 超上界 65。L0/R2 三项整数商为 55、56、86。',
        }
        print('POINTWISE_SCENARIO ' + json.dumps(event, ensure_ascii=False, sort_keys=True), flush=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
