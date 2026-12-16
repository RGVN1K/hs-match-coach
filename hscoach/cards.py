"""Card id -> human readable facts. Data ships with the `hearthstone_data` package."""
from functools import lru_cache

from hearthstone import cardxml
from hearthstone.enums import CardClass


@lru_cache(maxsize=1)
def _by_id():
    db, _ = cardxml.load()
    return db


@lru_cache(maxsize=1)
def _by_dbf():
    db, _ = cardxml.load_dbf()
    return db


def card_name(card_id):
    """Name of a card, or '?' when the log never revealed it (e.g. a hidden secret)."""
    if not card_id:
        return "?"
    card = _by_id().get(card_id)
    # A brand new card may be missing until hearthstone_data is upgraded.
    return card.name if card else card_id


@lru_cache(maxsize=1)
def collectible_costs():
    """{name: mana cost} of every card a player can put in a deck."""
    out = {}
    for card in _by_id().values():
        if card.collectible:
            out.setdefault(card.name, card.cost or 0)
    return out


def card_text(card_id):
    card = _by_id().get(card_id)
    return card.description if card else ""


def name_from_dbf(dbf_id):
    card = _by_dbf().get(dbf_id)
    return card.name if card else f"dbf:{dbf_id}"


def hero_class(card_id):
    """Class of a hero card. Looked up by id because older logs don't print the class."""
    card = _by_id().get(card_id)
    return CardClass(card.card_class).name if card and card.card_class else "UNKNOWN"
