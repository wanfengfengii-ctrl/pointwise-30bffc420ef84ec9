from dataclasses import dataclass


@dataclass(frozen=True)
class TargetBand:
    lower: int
    upper: int


@dataclass(frozen=True)
class ColorTarget:
    bands: tuple[TargetBand, TargetBand, TargetBand]


def parse_target(values):
    if not isinstance(values, (list, tuple)) or len(values) != 3:
        raise ValueError('目标须有三个区间')
    bands = []
    for value in values:
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            raise ValueError('每个目标区间须有上下界')
        lower, upper = value
        if type(lower) is not int or type(upper) is not int or not 0 <= lower <= upper <= 100:
            raise ValueError('目标须为 0–100 内顺序有效的整数闭区间')
        bands.append(TargetBand(lower, upper))
    return ColorTarget(tuple(bands))


def matches_target(color, target):
    return len(color) == len(target.bands) and all(
        band.lower <= value <= band.upper for value, band in zip(color, target.bands, strict=True)
    )
