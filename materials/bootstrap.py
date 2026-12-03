import json
from pathlib import Path

from materials.catalog import Catalog


SEED_PATH = Path(__file__).resolve().parents[1] / 'samples' / 'cards.json'


def read_catalog_seed(path=SEED_PATH):
    with Path(path).open(encoding='utf-8') as source:
        cards = json.load(source)
    if not isinstance(cards, list) or not all(isinstance(card, dict) for card in cards):
        raise ValueError('馆方样例须为色卡列表')
    return cards


def initialize_catalog(db, path=SEED_PATH):
    catalog = Catalog(db)
    catalog.create_schema()
    inserted = []
    for fields in read_catalog_seed(path):
        card = catalog.save_card(**fields, only_missing=True)
        if card is not None:
            inserted.append(card.card_id)
    return tuple(inserted)
