from tests.lab import LabCase


class ChangeTests(LabCase):
    def _pending(self, rid, old_right):
        page = self.lab.change(rid, html=True)
        self.assertEqual(page.status, 202, page.text())
        self.assertIn('待查', page.text())
        self.assertIn('data-status="pending"', page.text())
        current = self.result(self.lab.call('teaching', f'/rounds/{rid}'), 200)
        self.assertEqual(current['right']['choices'], ['R0', 'R1'])
        self.assertEqual(self.lab.form('right', rid).fields, old_right.fields)
        self.result(self.lab.submit(old_right, 'R2', 'unconfirmed-right'), 409)
        self.result(self.lab.call('right', '/bench/right/receipts/unconfirmed-right'), 404)

    def _check_finish(self, rid, left, right, color):
        result = self.result(self.lab.finish(rid, left['request_id'], right['request_id']), 200)['assembly']
        self.assertEqual(result['left_receipt'], left)
        self.assertEqual(result['right_receipt'], right)
        self.assertEqual(result['color'], color)

    def test_mount_wins(self):
        rid = self.sample_round()['round_id']
        left = self.lab.form('left', rid)
        right = self.lab.form('right', rid)
        self.lab.submit_without_reply(left, 'L1', 'M1')
        self.lab.wires['left'].drop('/internal/change', 'before')
        self._pending(rid, right)
        self.lab.restart()
        actual = self.result(self.lab.call('left', '/bench/left/receipts/M1'), 200)
        self.assertEqual(actual['card_id'], 'L1')
        self.assertEqual(self.result(self.lab.submit(left, 'L1', 'M1'), 200), actual)
        rejected = self.result(self.lab.change(rid), 409)
        self.assertEqual(rejected['change']['status'], 'rejected')
        self.assertIn('已装 L1', rejected['change']['reason'])
        self.assertEqual(rejected['right']['choices'], ['R0', 'R1'])
        self.assertEqual(self.result(self.lab.change(rid), 409), rejected)
        right_receipt = self.result(self.lab.submit(right, 'R1', 'MR1'), 200)
        self._check_finish(rid, actual, right_receipt, [59, 52, 67])

    def test_original_page_after_change(self):
        rid = self.sample_round()['round_id']
        old_a, old_b = self.lab.form('left', rid), self.lab.form('left', rid)
        self.assertEqual(old_a.fields['page_id'], old_b.fields['page_id'])
        self.assertIn('L1', old_a.choices)
        changed = self.result(self.lab.change(rid), 200)
        self.assertEqual(changed['change']['status'], 'opened')
        self.result(self.lab.submit(old_a, 'L1', 'late-L1'), 409)
        self.result(self.lab.call('left', '/bench/left/receipts/late-L1'), 404)
        self.assertEqual(self.lab.count('left', 'mounts'), 0)
        actual = self.result(self.lab.submit(old_b, 'L0', 'original-L0'), 200)
        self.assertEqual(actual['page_id'], old_a.fields['page_id'])
        right = self.mount('right', rid, 'R2', 'new-R2')
        self._check_finish(rid, actual, right, [55, 56, 86])
        self.assertEqual(self.lab.count('left', 'mounts'), 1)
        self.assertEqual(self.lab.count('right', 'mounts'), 1)

    def test_offline(self):
        rid = self.sample_round()['round_id']
        left, right = self.lab.form('left', rid), self.lab.form('right', rid)
        self.lab.wires['left'].set_offline(True)
        self._pending(rid, right)
        self.assertEqual(self.lab.count('left', 'station_settlements'), 0)
        actual = self.result(self.lab.submit(left, 'L0', 'offline-L0'), 200)
        self._pending(rid, right)
        self.lab.wires['left'].set_offline(False)
        opened = self.result(self.lab.change(rid), 200)
        self.assertIn('已装 L0', opened['change']['reason'])
        self._check_finish(rid, actual, self.mount('right', rid, 'R2', 'online-R2'), [55, 56, 86])

    def test_commit_without_reply(self):
        self.lab.wires['left'].drop('/internal/pages', 'after')
        offer = self.sample_round()
        self.assertEqual(offer['undelivered'], [offer['left']['page_id']])
        rid = offer['round_id']
        left, right = self.lab.form('left', rid), self.lab.form('right', rid)
        self.lab.wires['left'].drop('/internal/change', 'after')
        self._pending(rid, right)
        self.assertEqual(self.lab.count('left', 'station_settlements'), 1)
        self.result(self.lab.submit(left, 'L1', 'withdrawn-before-confirm'), 409)
        self.lab.restart()
        self.assertEqual(self.lab.form('left', rid).choices, ('L0',))
        self.result(self.lab.submit(left, 'L1', 'withdrawn-after-replay'), 409)
        self.assertEqual(self.lab.count('left', 'mounts'), 0)
        actual = self.result(self.lab.submit(left, 'L0', 'kept-L0'), 200)
        self.result(self.lab.change(rid), 200)
        self.assertEqual(self.lab.count('left', 'station_settlements'), 1)
        self._check_finish(rid, actual, self.mount('right', rid, 'R2', 'resent-R2'), [55, 56, 86])

    def test_right_page_confirmed(self):
        rid = self.sample_round()['round_id']
        old = self.lab.form('right', rid)
        self.lab.wires['right'].drop('/internal/pages', 'before')
        opened = self.result(self.lab.change(rid), 200)
        self.assertEqual(opened['right']['choices'], ['R0', 'R1', 'R2'])
        self.assertEqual(opened['undelivered'], [opened['right']['page_id']])
        self.assertEqual(self.lab.form('right', rid).choices, ('R0', 'R1'))
        self.result(self.lab.submit(old, 'R2', 'not-yet-at-station'), 409)
        sent = self.result(self.lab.call('teaching', f'/rounds/{rid}/deliver', {}), 200)
        self.assertEqual(sent['undelivered'], [])
        self.assertEqual(self.lab.form('right', rid).choices, ('R0', 'R1', 'R2'))
        self.result(self.lab.submit(old, 'R2', 'new-option-on-old-page'), 409)
        actual = self.result(self.lab.submit(old, 'R1', 'old-right-still-live'), 200)
        left = self.mount('left', rid, 'L0', 'left-for-old-right')
        self._check_finish(rid, left, actual, [45, 60, 81])
