from tests.lab import LabCase


class RoundTests(LabCase):
    def _assert_no_round(self):
        self.assertEqual(self.lab.count('teaching', 'rounds'), 0)
        self.assertEqual(self.lab.count('teaching', 'page_offers'), 0)
        for side in ('left', 'right'):
            reply = self.lab.call(side, f'/bench/{side}/rounds/1', html=True)
            self.assertEqual(reply.status, 404)
            self.assertIn('未开放', reply.text())
            self.assertNotIn('<form', reply.text())

    def test_incompatible_open(self):
        proof_id = self.result(self.lab.proof(), 201)['proof_id']
        error = self.result(self.lab.open_round(proof_id, right=['R0', 'R2']), 409)
        self.assertIn('不能合框', error['error'])
        self._assert_no_round()

    def test_full_cartesian(self):
        proof_id = self.result(self.lab.proof(), 201)['proof_id']
        self.result(self.lab.open_round(proof_id, left=['L0', 'L1'], right=['R2', 'R0']), 409)
        self._assert_no_round()
        result = self.result(self.lab.open_round(proof_id, right=['R1', 'R0']), 201)
        self.assertEqual(self.lab.form('right', result['round_id']).choices, ('R0', 'R1'))

    def test_valid_control(self):
        self.lab.wires['right'].drop('/internal/pages', 'before')
        offer = self.sample_round()
        rid = offer['round_id']
        self.assertEqual(offer['undelivered'], [offer['right']['page_id']])
        self.assertEqual(self.lab.form('left', rid).choices, ('L0', 'L1'))
        self.result(self.lab.call('right', f'/bench/right/rounds/{rid}'), 404)
        self.lab.restart()
        current = self.result(self.lab.call('teaching', f'/rounds/{rid}'), 200)
        self.assertEqual(current['undelivered'], [])
        self.assertEqual(current['right'], offer['right'])
        self.assertEqual(self.lab.form('right', rid).choices, ('R0', 'R1'))
        for side in ('left', 'right'):
            page = self.result(self.lab.call(side, f'/bench/{side}/rounds/{rid}'), 200)['page']
            self.assertEqual((page['round_id'], page['proof_id']), (rid, offer['proof_id']))
