from tests.lab import LabCase


class BenchTests(LabCase):
    def test_mount_and_readback(self):
        round_id = self.sample_round()['round_id']
        form = self.lab.form('left', round_id)
        first = self.result(self.lab.submit(form, 'L0', 'M0'), 200)
        self.assertEqual(first['card_id'], 'L0')
        self.assertEqual(first['page_id'], form.fields['page_id'])
        self.assertEqual(self.result(self.lab.submit(form, 'L0', 'M0'), 200), first)
        self.assertIn('不可办', self.result(self.lab.submit(form, 'L1', 'M0'), 409)['error'])
        self.result(self.lab.submit(form, 'L1', 'M1'), 409)
        self.assertEqual(self.result(self.lab.call('left', '/bench/left/receipts/M0'), 200), first)
        self.result(self.lab.call('left', '/bench/left/receipts/M1'), 404)
        self.assertEqual(self.lab.count('left', 'mounts'), 1)
        self.assertEqual(self.lab.count('left', 'mount_receipts'), 1)
        another = self.lab.form('left', self.sample_round()['round_id'])
        self.result(self.lab.submit(another, 'L0', 'M0'), 409)
        self.assertEqual(self.lab.count('left', 'mounts'), 1)

    def test_reopen(self):
        round_id = self.sample_round()['round_id']
        form = self.lab.form('left', round_id)
        self.lab.submit_without_reply(form, 'L0', 'LOST')
        self.lab.restart()
        actual = self.result(self.lab.call('left', '/bench/left/receipts/LOST'), 200)
        self.assertEqual((actual['card_id'], actual['round_id'], actual['request_id']), ('L0', round_id, 'LOST'))
        self.assertEqual(self.result(self.lab.submit(form, 'L0', 'LOST'), 200), actual)
        self.assertEqual(self.lab.count('left', 'mounts'), 1)
        self.assertEqual(self.lab.count('left', 'mount_receipts'), 1)
