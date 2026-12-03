from tests.lab import LabCase


class FinishTests(LabCase):
    def test_missing_half(self):
        rid = self.sample_round()['round_id']
        left = self.mount('left', rid, 'L0', 'left')
        missing = self.result(self.lab.finish(rid, 'left', 'right'), 409)
        self.assertIn('尚无该号实装原执', missing['error'])
        self.assertNotIn('record_id', missing)
        self.assertEqual(self.lab.count('teaching', 'finished_samples'), 0)
        self.result(self.lab.call('teaching', '/records/1'), 404)
        right = self.mount('right', rid, 'R0', 'right')
        record = self.result(self.lab.finish(rid, 'left', 'right'), 200)
        result = record['assembly']
        self.assertEqual((result['left_receipt'], result['right_receipt']), (left, right))
        self.assertEqual(result['color'], [42, 64, 77])
        self.assertTrue(result['meets_target'])
        self.assertEqual(self.result(self.lab.finish(rid, 'left', 'right'), 200), record)
        self.assertEqual(self.lab.count('teaching', 'finished_samples'), 1)

    def test_foreign_receipt(self):
        offer = self.sample_round()
        other = self.result(self.lab.open_round(offer['proof_id']), 201)
        rid = offer['round_id']
        self.mount('right', other['round_id'], 'R1', 'other-right')
        left = self.mount('left', rid, 'L1', 'real-left')
        error = self.result(self.lab.finish(rid, 'real-left', 'other-right'), 409)
        self.assertIn('出处不属本轮', error['error'])
        self.assertEqual(self.lab.count('teaching', 'finished_samples'), 0)
        right = self.mount('right', rid, 'R1', 'real-right')
        result = self.result(self.lab.finish(rid, 'real-left', 'real-right'), 200)['assembly']
        self.assertEqual((result['left_receipt'], result['right_receipt']), (left, right))
        self.assertEqual(result['color'], [59, 52, 67])

    def test_archived_color(self):
        offer = self.sample_round()
        rid = offer['round_id']
        left = self.mount('left', rid, 'L1', 'archived-left')
        right = self.mount('right', rid, 'R1', 'archived-right')
        original = self.result(self.lab.finish(rid, 'archived-left', 'archived-right'), 200)
        self.assertEqual(original['assembly'], {'round_id': rid, 'proof_id': offer['proof_id'],
                                                'color': [59, 52, 67], 'meets_target': True,
                                                'left_receipt': left, 'right_receipt': right})
        revision = self.result(self.lab.call('teaching', '/cards', {
            'card_id': 'L1', 'side': 'left', 'channels': [86, 70, 75],
            'reference': 'BZ-L1', 'reference_label': '次日复核',
        }), 201)
        self.assertEqual(revision['revision'], 2)
        self.assertEqual(revision['reference']['revision'], 2)
        self.lab.restart()
        self.assertEqual(self.result(self.lab.call('teaching', '/cards/L1'), 200), revision)
        old = self.result(self.lab.call('teaching', '/cards/L1/revisions/1'), 200)
        self.assertEqual(old['channels'], [85, 70, 75])
        self.assertEqual(old['reference']['revision'], 1)
        self.assertEqual(self.lab.count('teaching', 'card_revisions'), 6)
        self.assertEqual(self.lab.count('teaching', 'reference_samples'), 6)
        proof = self.result(self.lab.call('teaching', f"/proofs/{offer['proof_id']}"), 200)
        self.assertEqual(next(card for card in proof['left_cards'] if card['card_id'] == 'L1'), old)
        self.assertEqual(self.result(self.lab.call('left', '/bench/left/receipts/archived-left'), 200), left)
        record_path = f"/records/{original['record_id']}"
        self.assertEqual(self.result(self.lab.call('teaching', record_path), 200), original)
        html = self.lab.call('teaching', record_path, html=True)
        self.assertEqual(html.status, 200)
        for value in ('59、52、67', left['receipt_id'], right['receipt_id']):
            self.assertIn(value, html.text())

    def test_unknown_id(self):
        self.assertEqual(self.result(self.lab.call('teaching', '/records/99'), 404), {'error': '无此结课单'})
