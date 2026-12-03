from dataclasses import dataclass

from bench.receipts import MountReceipt
from proof.targets import matches_target
from proof.transmission import transmit_color


@dataclass(frozen=True)
class AssemblyResult:
    round_id: int
    proof_id: int
    left_receipt: MountReceipt
    right_receipt: MountReceipt
    color: tuple[int, int, int]
    meets_target: bool

    @classmethod
    def from_wire(cls, data):
        return cls(data['round_id'], data['proof_id'], MountReceipt(**data['left_receipt']),
                   MountReceipt(**data['right_receipt']), tuple(data['color']), data['meets_target'])


def assemble_halves(halves, proof):
    color = transmit_color(halves.left_card.channels, halves.right_card.channels)
    return AssemblyResult(halves.left_receipt.round_id, proof.proof_id, halves.left_receipt,
                          halves.right_receipt, color, matches_target(color, proof.target))
