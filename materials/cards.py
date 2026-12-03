from dataclasses import dataclass

from materials.frames import parse_side
from materials.reference_samples import ReferenceSample


@dataclass(frozen=True)
class CardRevision:
    card_id: str
    side: str
    revision: int
    channels: tuple[int, int, int]
    reference: ReferenceSample

    @classmethod
    def from_frozen(cls, data):
        return cls(data['card_id'], data['side'], data['revision'],
                   parse_channels(data['channels']), ReferenceSample(**data['reference']))


def required_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'缺少{label}')
    return value.strip()


def parse_channels(values):
    if not isinstance(values, (list, tuple)) or len(values) != 3:
        raise ValueError('须填写三个通道值')
    if any(type(value) is not int or not 0 <= value <= 100 for value in values):
        raise ValueError('通道值须为 0–100 的整数')
    return tuple(values)


def make_card_revision(card_id, side, revision, channels, reference):
    return CardRevision(required_text(card_id, '片号'), parse_side(side), revision,
                        parse_channels(channels), reference)
