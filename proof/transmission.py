def transmit_channel(left, right):
    if any(type(value) is not int or not 0 <= value <= 100 for value in (left, right)):
        raise ValueError('透色通道须为 0–100 的整数')
    return left * right // 100


def transmit_color(left, right):
    if len(left) != 3 or len(right) != 3:
        raise ValueError('合框须有三个对应通道')
    return tuple(transmit_channel(a, b) for a, b in zip(left, right, strict=True))
