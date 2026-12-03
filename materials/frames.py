LEFT = 'left'
RIGHT = 'right'


def parse_side(value):
    if value not in (LEFT, RIGHT):
        raise ValueError('未知半框侧别')
    return value


def require_frame_side(card, expected):
    if card.side != parse_side(expected):
        raise ValueError(f'色片 {card.card_id} 不适用 {expected} 半框')
    return card
