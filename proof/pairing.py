from dataclasses import dataclass

from proof.targets import matches_target
from proof.transmission import transmit_color


@dataclass(frozen=True)
class CompatiblePair:
    left_id: str
    right_id: str
    color: tuple[int, int, int]


def build_pairs(left_cards, right_cards, target):
    pairs = []
    for left in sorted(left_cards, key=lambda card: card.card_id):
        for right in sorted(right_cards, key=lambda card: card.card_id):
            color = transmit_color(left.channels, right.channels)
            if matches_target(color, target):
                pairs.append(CompatiblePair(left.card_id, right.card_id, color))
    return tuple(pairs)


def all_pairs_compatible(pairs, left_ids, right_ids):
    keys = {(pair.left_id, pair.right_id) for pair in pairs}
    return all((left, right) in keys for left in left_ids for right in right_ids)


def require_baseline_coverage(pairs, left_ids, right_ids, left_baseline, right_baseline):
    if left_baseline not in left_ids or right_baseline not in right_ids:
        raise ValueError('基准片须在对应侧的校样候选中')
    if not all_pairs_compatible(pairs, (left_baseline,), right_ids):
        raise ValueError('左基准片不能覆盖右侧全部候选')
    if not all_pairs_compatible(pairs, left_ids, (right_baseline,)):
        raise ValueError('右基准片不能覆盖左侧全部候选')


def conflicting_left_ids(pairs, left_ids, right_id):
    compatible = {pair.left_id for pair in pairs if pair.right_id == right_id}
    return tuple(sorted(set(left_ids) - compatible))
