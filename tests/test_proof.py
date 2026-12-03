from proof.targets import matches_target, parse_target
from proof.transmission import transmit_channel, transmit_color
from tests.lab import LabCase


class ProofTests(LabCase):
    def test_integer_transmission(self):
        self.assertEqual(transmit_channel(51, 51), 26)
        color = transmit_color((51, 80, 75), (51, 80, 85))
        self.assertEqual(color, (26, 64, 63))
        self.assertTrue(matches_target(color, parse_target([[26, 27], [63, 64], [63, 63]])))

    def test_floor_fraction(self):
        for card_id, side, channels in (('A0', 'left', [51, 80, 75]), ('B0', 'right', [51, 80, 85]),
                                        ('B1', 'right', [52, 80, 85])):
            self.result(self.lab.call('teaching', '/cards', {
                'card_id': card_id, 'side': side, 'channels': channels, 'reference': card_id + '-ref',
            }), 201)
        proof = self.result(self.lab.proof(left=['A0'], right=['B0', 'B1'], left_baseline='A0',
                                          right_baseline='B0', target=[[26, 26], [64, 64], [63, 63]]), 201)
        self.assertEqual(proof['pairs'], [{'left_id': 'A0', 'right_id': 'B0', 'color': [26, 64, 63]},
                                          {'left_id': 'A0', 'right_id': 'B1', 'color': [26, 64, 63]}])
        reopened = self.result(self.lab.call('teaching', '/proofs/1'), 200)
        self.assertEqual(reopened, proof)

    def test_upper_and_order(self):
        target = parse_target([[26, 26], [49, 64], [63, 86]])
        self.assertTrue(matches_target((26, 64, 86), target))
        self.assertFalse(matches_target((26, 65, 86), target))
        self.assertFalse(matches_target((64, 26, 86), target))
        for invalid in ([[42, 65], [49, 64]], [[65, 42], [49, 64], [63, 86]],
                        [[42], [49, 64], [63, 86]], [[False, 65], [49, 64], [63, 86]],
                        [[42, 101], [49, 64], [63, 86]]):
            with self.subTest(invalid=invalid):
                self.result(self.lab.proof(target=invalid), 400)
        self.assertEqual(self.lab.count('teaching', 'proofs'), 0)

    def test_unknown_card(self):
        error = self.result(self.lab.proof(left=['L0', 'MISSING']), 400)
        self.assertIn('未知色片 MISSING', error['error'])
        self.assertNotIn('proof_id', error)
        self.assertEqual(self.lab.count('teaching', 'proofs'), 0)
        self.result(self.lab.proof(), 201)

    def test_same_color_distinct(self):
        self.result(self.lab.call('teaching', '/cards', {
            'card_id': 'Lcopy', 'side': 'left', 'channels': [65, 80, 91], 'reference': 'other-piece',
        }), 201)
        proof = self.result(self.lab.proof(left=['Lcopy', 'L1', 'L0']), 201)
        self.assertEqual([card['card_id'] for card in proof['left_cards']], ['L0', 'L1', 'Lcopy'])
        pairs = {(pair['left_id'], pair['right_id']): pair['color'] for pair in proof['pairs']}
        self.assertEqual(len(pairs), 8)
        self.assertEqual(pairs['L0', 'R2'], [55, 56, 86])
        self.assertEqual(pairs['Lcopy', 'R2'], [55, 56, 86])
        self.assertNotIn(('L1', 'R2'), pairs)

    def test_invalid_card_preserved(self):
        before = self.result(self.lab.call('teaching', '/cards/L0'), 200)
        for fields in ({'side': 'center'}, {'channels': [101, 80, 91]}, {'channels': [65, 80]},
                       {'channels': [65, 80, 91.0]}, {'reference': ''}):
            with self.subTest(fields=fields):
                data = {'card_id': 'L0', 'side': 'left', 'channels': [65, 80, 91], 'reference': 'new-ref', **fields}
                self.result(self.lab.call('teaching', '/cards', data), 400)
        self.assertEqual(self.result(self.lab.call('teaching', '/cards/L0'), 200), before)
        self.assertEqual(self.result(self.lab.call('teaching', '/cards/L0/revisions/1'), 200), before)
        self.assertEqual(self.lab.count('teaching', 'reference_samples'), 5)
        self.assertEqual(self.lab.count('teaching', 'card_revisions'), 5)

    def test_wrong_side_and_baseline(self):
        for fields, reason in (({'left': ['L0', 'R0']}, '半框'), ({'left_baseline': 'L1'}, '不能覆盖'),
                               ({'left': ['L0'], 'left_baseline': 'L1'}, '须在')):
            with self.subTest(fields=fields):
                self.assertIn(reason, self.result(self.lab.proof(**fields), 400)['error'])
        self.assertEqual(self.lab.count('teaching', 'proofs'), 0)

    def test_seed_lookup(self):
        for card_id, side, channels in (('L0', 'left', [65, 80, 91]), ('L1', 'left', [85, 70, 75]),
                                        ('R0', 'right', [65, 80, 85]), ('R1', 'right', [70, 75, 90]),
                                        ('R2', 'right', [85, 70, 95])):
            with self.subTest(card=card_id):
                card = self.result(self.lab.call('teaching', '/cards/' + card_id), 200)
                self.assertEqual((card['side'], card['channels'], card['revision']), (side, channels, 1))
                self.assertEqual(card['reference']['sample_id'], 'BZ-' + card_id)
