"""Card id -> human readable facts. Data ships with the `hearthstone_data` package.

Reading that package takes seconds (it describes every card in every detail), so the few
facts we use are kept in a small cache file. A new package version makes a new cache.
"""
import json
import os
import re
import tempfile
from datetime import datetime
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import NamedTuple

from hearthstone.enums import CardClass

CACHE_VERSION = 4        # raise when the fields of Card change


class Card(NamedTuple):
    card_id: str
    name: str
    cost: int
    card_class: int
    collectible: bool
    description: str
    dbf_id: int
    kind: str = ""          # Minion, Spell, Weapon, ...
    group: str = ""         # Dragon, Mech / Fire, Frost
    attack: int = 0
    health: int = 0         # durability for a weapon
    card_set: str = ""      # CORE, TIME_TRAVEL, ...
    legendary: bool = False


_GROUPS = {"PET": "Beast", "MECHANICAL": "Mech", "BLANK": "", "INVALID": "", "NONE": ""}


def _facts(c):
    names = [r.name for r in c.races] if c.type.name == "MINION" else \
        [c.spell_school.name] if c.type.name == "SPELL" and c.spell_school else []
    group = ", ".join(filter(None, (_GROUPS.get(n, n.replace("_", " ").title()) for n in names)))
    return Card(c.card_id, c.name, c.cost or 0, int(c.card_class or 0), bool(c.collectible),
                c.description or "", c.dbf_id, c.type.name.replace("_", " ").capitalize(), group,
                c.atk or 0, c.health or c.durability or 0, c.card_set.name if c.card_set else "",
                getattr(c.rarity, "name", "") == "LEGENDARY")


def _read_package():
    from hearthstone import cardxml
    db, _ = cardxml.load()
    return [_facts(c) for c in db.values()]


def _cache_file():
    try:
        return Path(tempfile.gettempdir()) / \
            f"hs-match-coach-cards-{CACHE_VERSION}-{version('hearthstone_data')}.json"
    except PackageNotFoundError:
        return None


def load_cards(cache):
    if cache:
        try:
            return [Card(*row) for row in json.loads(cache.read_text(encoding="utf-8"))]
        except (OSError, ValueError, TypeError):
            pass                              # no cache yet, or a damaged one
    found = _read_package()
    if cache:
        try:
            # Write aside and swap in, so another process never sees half a file.
            part = cache.with_suffix(f".{os.getpid()}")
            part.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
            part.replace(cache)
        except OSError:
            pass                              # works without a cache, just slower
    return found


@lru_cache(maxsize=1)
def _by_id():
    return {c.card_id: c for c in load_cards(_cache_file())}


@lru_cache(maxsize=1)
def _by_dbf():
    return {c.dbf_id: c for c in _by_id().values()}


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
    return {name: card.cost for name, card in _by_name().items() if card.collectible}


@lru_cache(maxsize=1)
def _by_name():
    """Several cards can share a name; the one players can put in a deck wins, not a hero portrait."""
    out = {}
    for card in sorted(_by_id().values(), key=lambda c: (not c.collectible, c.kind == "Enchantment",
                                                        c.kind == "Hero" and not c.cost)):
        out.setdefault(card.name, card)
    return out


def standard_sets(day=None):
    """Names of the sets that are allowed in Standard on that day (default: today)."""
    from hearthstone.utils import STANDARD_SETS, ZODIAC_ROTATION_DATES
    day = day or datetime.now()
    year = max(y for y, start in ZODIAC_ROTATION_DATES.items() if start <= day)
    return {s.name for s in STANDARD_SETS[year]}


def versions(card_id):
    """Other ids of the same card (reprints, copies made by other cards), most original first."""
    card = _by_id().get(card_id)
    if card is None:
        return []
    same = [c for c in _by_id().values() if c.name == card.name and c.kind == card.kind and c.card_id != card_id]
    found = [c.card_id for c in sorted(same, key=lambda c: (not c.collectible, c.card_id.startswith("CORE_"), len(c.card_id), c.card_id))]
    hero = re.match(r"HERO_\d\d", card_id)          # a hero skin falls back on the plain hero of its class
    return ([hero.group()] if hero and hero.group() != card_id else []) + found


def id_from_dbf(dbf_id):
    card = _by_dbf().get(dbf_id)
    return card.card_id if card else None


def package_of(name):
    """Names of the cards a Fabled legendary may bring along, by their card id."""
    card = _by_name().get(name)
    if not card or "Fabled" not in (card.description or ""):
        return []
    piece = re.compile(re.escape(card.card_id) + r"t\d*$")
    return [c.name for i, c in _by_id().items() if piece.match(i)]


def text_of(card_id):
    """Raw text of a card, still with the game's markup."""
    card = _by_id().get(card_id)
    return card.description or "" if card else ""


def cost_of(name):
    """Mana cost of any card, also one that only other cards or effects can give you."""
    card = _by_name().get(name)
    return card.cost if card else None


def type_of(name):
    """Minion, Spell, Weapon, ... or "" for a card we don't know."""
    card = _by_name().get(name)
    return card.kind if card else ""


def readable(text):
    """Card text as a player sees it, without the game's markup."""
    text = text.split("~")[0]
    # "@" starts an alternative wording, or stands for a number that grows during the match.
    text = re.split(r"@\s*(?=<|\[x\]|$)|@(?=[A-Z])", text)[0].replace("@", "?")
    # Gaps the game fills with a name or a size we can leave out, then the ones it fills with a number.
    text = re.sub(r"(Herald</b>) \{0\}", r"\1", text.replace("a{1} {0}", "a").replace("a{1}\n{0}", "a"))
    text = re.sub(r"\{0\}\s(?=Silver Hand)|\s*<i>\(\{0\} left!\)</i>", "", text)
    text = re.sub(r"\{\d\}", "?", text)
    # A keyword on a line of its own ("Taunt") needs a full stop once the lines are joined.
    text = re.sub(r"(?<![:.,!?])</b>\s*\n\s*(?=(?:<b>)?[A-Z])", ". ", text)
    text = re.sub(r"<[^>]+>|\[x\]", "", text).replace("&", " ").replace("_", " ")
    text = re.sub(r"\|4\([^,()]+, ?([^()]+)\)", r"\1", text)
    text = re.sub(r"\s+", " ", re.sub(r"[$#](?=[\d?])", "", text))
    return re.sub(r"\.? \.(?!\.)", ".", text).strip()


def describe(name):
    """(one line of facts, text) of a card, or None for a name we don't know."""
    card = _by_name().get(name)
    if not card:
        return None
    facts = f"{card.cost} mana"
    if card.kind in ("Minion", "Weapon"):
        facts += f", {card.attack}/{card.health}"
    elif card.kind == "Location":
        facts += f", {card.health} uses"
    group = card.group + " " if card.group else ""
    facts += f", {group}{card.kind.lower()}"
    return facts, readable(card.description) or "No text."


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
