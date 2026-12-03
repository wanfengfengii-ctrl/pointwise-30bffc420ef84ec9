from bench.changeover import ChangeInquiry
from materials.cards import required_text
from materials.frames import LEFT, RIGHT
from proof.pairing import all_pairs_compatible, conflicting_left_ids
from teaching.delivery import StationUnavailable, deliver_confirmed_pages
from teaching.publication import PageOffer
from teaching.rounds import ChangeDecision as ChangeDecision
from teaching.rounds import RoundConflict


def request_right_change(rounds, client, round_id, candidate):
    candidate = required_text(candidate, '右侧增选片号')
    offer = rounds.get_round(round_id)
    current = rounds.get_change(round_id)
    if current is None:
        proof = rounds.proofs.read_proof(offer.proof_id)
        if candidate not in {card.card_id for card in proof.right_cards} or candidate in offer.right.choices:
            raise RoundConflict('不可开放：增选须为本站尚未开放的校样候选')
        current = rounds.save_change_state(round_id, candidate, 'pending', '待查左台实际装片及选项资格')
    if current.candidate != candidate:
        raise RoundConflict('本轮已登记另一右侧增选')
    return resume_right_change(rounds, client, round_id)


def _confirmed_status(offer, proof, inquiry, settlement):
    if settlement.inquiry != inquiry:
        return None
    receipt = settlement.mounted
    if receipt is not None:
        if ((receipt.round_id, receipt.proof_id, receipt.side, receipt.page_id)
                != (offer.round_id, offer.proof_id, LEFT, offer.left.page_id)
                or receipt.card_id not in offer.left.choices):
            return None
        compatible = all_pairs_compatible(proof.pairs, (receipt.card_id,), (inquiry.candidate,))
        if compatible:
            return 'opened', f'查实左台已装 {receipt.card_id}，可合框'
        return 'rejected', f'不可开放：左台已装 {receipt.card_id}，不能与 {inquiry.candidate} 合框'
    live = set(settlement.live_choices)
    if (set(settlement.withdrawn) != set(inquiry.conflicts)
            or live != set(offer.left.choices) - set(inquiry.conflicts)
            or offer.left.baseline not in live
            or not all_pairs_compatible(proof.pairs, live, (inquiry.candidate,))):
        return None
    return 'opened', '已查实本站保留的左片均可与右侧新片合框'


def resume_right_change(rounds, client, round_id):
    current = rounds.get_change(round_id)
    if current is None:
        raise LookupError('本轮尚无换样办理')
    if current.status == 'opened':
        deliver_confirmed_pages(rounds.publication, client, round_id)
        return current
    if current.status == 'rejected':
        return current
    # The view and pending decision must describe the same formal edition.
    offer, current, _ = rounds.read_view(round_id)
    if current.status != 'pending':
        if current.status == 'opened':
            deliver_confirmed_pages(rounds.publication, client, round_id)
        return current
    proof = rounds.proofs.read_proof(offer.proof_id)
    conflicts = conflicting_left_ids(proof.pairs, offer.left.choices, current.candidate)
    inquiry = ChangeInquiry(round_id, proof.proof_id, offer.left.page_id,
                            current.change_id, current.candidate, conflicts)
    try:
        settlement = client.resolve_change(inquiry)
    except StationUnavailable:
        return rounds.get_change(round_id)
    confirmed = _confirmed_status(offer, proof, inquiry, settlement)
    if confirmed is None:
        return rounds.get_change(round_id)
    status, reason = confirmed
    page = None
    if status == 'opened':
        choices = tuple(sorted((*offer.right.choices, current.candidate)))
        page = PageOffer.issued(round_id, proof.proof_id, RIGHT, offer.right.edition + 1,
                                offer.right.baseline, choices)
    decision = rounds.save_change_state(round_id, current.candidate, status, reason, page)
    if decision.status == 'opened':
        deliver_confirmed_pages(rounds.publication, client, round_id)
    return decision
