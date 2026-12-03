from dataclasses import dataclass

from bench.receipts import MountReceipt
from materials.cards import CardRevision, required_text
from materials.frames import LEFT, RIGHT


class FinishConflict(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedHalves:
    left_receipt: MountReceipt
    right_receipt: MountReceipt
    left_card: CardRevision
    right_card: CardRevision


def _verified_half(offer, proof, publication, stations, side, request_id):
    receipt = stations.read_receipt(side, request_id)
    if receipt is None:
        raise FinishConflict(f'{side} 工位尚无该号实装原执')
    if (receipt.request_id, receipt.round_id, receipt.side, receipt.proof_id) != (
        request_id, offer.round_id, side, proof.proof_id
    ):
        raise FinishConflict(f'{side} 工位原执出处不属本轮')
    page = publication.get_page(receipt.page_id)
    if (page is None or (page.round_id, page.proof_id, page.side) != (offer.round_id, proof.proof_id, side)
            or receipt.card_id not in page.choices):
        raise FinishConflict(f'{side} 工位原执与正式页不符')
    try:
        card = proof.card_for(side, receipt.card_id)
    except LookupError as error:
        raise FinishConflict(f'{side} 工位原片不属于冻结校样') from error
    return receipt, card


def verify_halves(offer, proof, publication, stations, left_request, right_request):
    try:
        left_request = required_text(left_request, '左台原请求号')
        right_request = required_text(right_request, '右台原请求号')
    except ValueError as error:
        raise FinishConflict(str(error)) from error
    left_receipt, left_card = _verified_half(offer, proof, publication, stations, LEFT, left_request)
    right_receipt, right_card = _verified_half(offer, proof, publication, stations, RIGHT, right_request)
    return VerifiedHalves(left_receipt, right_receipt, left_card, right_card)
