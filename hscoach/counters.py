"""Running totals that cards care about: Heralds, Rafaams played, 2-Mana cards, dead minions...

Where the game keeps the number itself, we read it from the log instead of counting. It then
also includes what effects added. The rest is counted from the cards that were played. All of it
is public: both players could keep these totals on paper.

A counter appears only when it matters: one of your cards (or a card they showed) mentions it.
"""
import re
from collections import Counter
from functools import lru_cache
from typing import NamedTuple

from hearthstone.enums import CardType, GameTag

from . import cards

IMBUED = 3527                   # the game's own number for this; it has no public name yet
RAFAAMS = ("Tiny", "Green", "Murloc", "Explorer", "Warchief", "Calamitous", "Mindflayer", "Giant", "Archmage")
SISTERS = ("Ranger Captain Alleria", "Ranger General Sylvanas", "Ranger Initiate Vereesa")


class Play(NamedTuple):
    entity: object
    mine: bool
    own: bool                   # started in that player's deck
    name: str
    paid: int                   # mana really spent on it


class Side(NamedTuple):
    """What we know about one player."""
    tags: dict
    plays: list
    died: list                  # names of their minions that died, in order
    known: frozenset            # names of their cards we know about
    attacks: int
    hand: frozenset = frozenset()
    facts: dict = {}            # things that are not plays: discards, rituals completed...
    quests: list = ()           # [dict(n, done, of)] on the table now


class Total(NamedTuple):
    title: str
    value: int
    goal: int = 0               # 0 = there is nothing to reach
    detail: str = ""


@lru_cache(maxsize=None)
def _text(name):
    return cards.describe(name)[1] if cards.describe(name) else ""


def _mentions(side, pattern):
    return any(re.search(pattern, _text(name)) for name in side.known)


def _listed(names):
    return ", ".join(f"{n} ×{c}" if c > 1 else n for n, c in Counter(names).items())


def _next(value, *steps):
    """The next threshold, or the last one when all are reached."""
    return next((s for s in steps if value < s), steps[-1] if steps else 0)


def _tag(title, tag, pattern, *steps):
    """A total the game keeps itself."""
    def count(side):
        value = side.tags.get(tag, 0)
        if _mentions(side, pattern):
            return Total(title, value, _next(value, *steps))
    return count


def herald(side):
    value = side.tags.get(GameTag.HERALD_COLOSSAL_AMOUNT, 0)
    if value or _mentions(side, r"\bHerald\b"):
        return Total("Herald", value, _next(value, 2, 4), "Cards that say “Herald twice to upgrade” improve at 2 and 4.")


def imbue(side):
    value = side.tags.get(IMBUED, 0)
    if value or _mentions(side, r"\bImbued?\b"):
        steps = [n for n, word in ((2, "twice"), (4, "4 times")) if _mentions(side, rf"Imbued your Hero Power {word}")]
        return Total("Imbue", value, _next(value, *steps))


def rafaams(side):
    played = {p.name for p in side.plays}
    done = [r for r in RAFAAMS if _rafaam(r) in played]
    if not done and "Timethief Rafaam" not in side.known:
        return None
    rest = [r for r in RAFAAMS if r not in done]
    here = [r for r in rest if _rafaam(r) in side.hand]
    away = [r for r in rest if r not in here]
    detail = [f"In hand: {', '.join(here)}." if here else "",
              f"{'Not in hand' if side.hand else 'Not played'}: {', '.join(away)}." if away else ""]
    return Total("Rafaams played", len(done), len(RAFAAMS), " ".join(filter(None, detail)) or "All played.")


def _rafaam(first):
    return "Mindflayer R'faam" if first == "Mindflayer" else f"{first} Rafaam"


def sisters(side):
    done = [s for s in SISTERS if any(p.name == s for p in side.plays)]
    if done or side.known & set(SISTERS):
        return Total("Windrunner sisters played", len(done), 3,
                     "Played: " + ", ".join(s.split()[-1] for s in done) + "." if done else "None played yet.")


def for_two(side):
    if _mentions(side, r"for 2 Mana"):
        return Total("Cards played for 2 Mana", sum(p.paid == 2 for p in side.plays))


def cheap_minions(side):
    if _mentions(side, r"1-Cost minion you've played"):
        names = [p.name for p in side.plays if p.entity.type == CardType.MINION and cards.cost_of(p.name) == 1]
        return Total("1-Cost minions played", len(names), detail=_listed(names))


def minion_mana(side):
    if _mentions(side, r"spent 30 [Mm]ana on minions"):
        return Total("Mana spent on minions", sum(p.paid for p in side.plays if p.entity.type == CardType.MINION), 30)


def deathrattles(side):
    if _mentions(side, r"Deathrattles? of .*died this game"):
        names = [n for n in side.died if "Deathrattle:" in _text(n)]
        return Total("Deathrattle minions dead", len(names), detail=_listed(names))


def dead_minions(side):
    # Cards that only use the Deathrattles have their own total above.
    if _mentions(side, r"^(?!.*Deathrattles? of).*died this game"):
        value = side.tags.get(GameTag.NUM_FRIENDLY_MINIONS_THAT_DIED_THIS_GAME, 0)
        return Total("Minions dead", value, detail=_listed(side.died))


def cthun(side):
    used = sum(bool(side.tags.get(getattr(GameTag, f"CTHUN_ABILITY{i}_USED"), 0)) for i in range(1, 5))
    if used or _mentions(side, r"C'Thun abilit"):
        return Total("C'Thun abilities used", used, 4)


def _fact(title, key, pattern):
    """A total the live recorder keeps in `facts`."""
    def count(side):
        if _mentions(side, pattern):
            return Total(title, side.facts.get(key, 0))
    return count


def _played(title, pattern, which, goal=0):
    """How many cards were played for which `which(play)` is true, and which ones."""
    def count(side):
        if _mentions(side, pattern):
            names = [p.name for p in side.plays if which(p)]
            return Total(title, len(names), goal, _listed(names))
    return count


def eggs(side):
    cracks = sum(n == "The Egg of Khelos" for n in side.died)
    if cracks or "The Egg of Khelos" in side.known:
        return Total("Egg of Khelos broken", cracks, 5)


def archmages(side):
    dead = side.died.count("Captured Archmage")
    if dead or "Captured Archmage" in side.known:
        return Total("Captured Archmages dead", dead, 4)


def void_souls(side):
    played = sum(p.name == "Void Soul" for p in side.plays)
    if played or "Void Soul" in side.known:
        return Total("Next Void Soul: Demon cost", min(played + 1, 10))


def attacks(side):
    if _mentions(side, r"time a friendly character attacked this game"):
        return Total("Attacks this game", side.attacks)


ALL = (
    herald, imbue, rafaams, sisters, for_two, cheap_minions, minion_mana, deathrattles, dead_minions, cthun, attacks,
    void_souls, eggs, archmages,
    _fact("Rituals completed", "rituals", r"completed a Ritual this game"),
    _fact("Deathrattle minions summoned", "deathrattles", r"Deathrattle minion you've summoned this game"),
    _fact("Cards discarded", "discards", r"you've discarded this game"),
    _fact("Cards shuffled into deck", "shuffles", r"you've shuffled cards into your deck"),
    _fact("Hero attacks", "hero attacks", r"your hero attacks this game"),
    _played("Cards played from outside the deck", r"this game that didn't start in your deck", lambda p: not p.own),
    _played("Old Gods played", r"played an Old God this game", lambda p: _text(p.name).startswith("Old God."), 1),
    _played("Quests played", r"played a Quest this game", lambda p: _text(p.name).startswith("Quest:"), 1),
    _played("Sylvanas's Triumph played", r"^Deal 3 damage\. If you've played another copy",
            lambda p: p.name == "Sylvanas's Triumph", 1),
    _played("Renferal played", r"Improved for each time you've played this", lambda p: p.name.startswith("Renferal")),
    _played("Leyline upgrades played", r"Leylines", lambda p: "Leylines" in _text(p.name)),
    _tag("Mana Crystals Overloaded", GameTag.OVERLOAD_THIS_GAME, r"Overloaded this game"),
    _tag("Spells cast", GameTag.NUM_SPELLS_PLAYED_THIS_GAME, r"spells? you've cast this game|you've cast \d+ spells"),
    _tag("Health restored", GameTag.AMOUNT_HEALED_THIS_GAME, r"restored \d+ Health this game"),
    _tag("Armor gained", GameTag.ARMOR_GAINED_THIS_GAME, r"gained \d+ or more Armor this game"),
    _tag("Hero Power used", GameTag.NUM_TIMES_HERO_POWER_USED_THIS_GAME, r"used your Hero Power .*this game"),
    _tag("Hero Power damage", GameTag.NUM_HERO_POWER_DAMAGE_THIS_GAME, r"damage with your Hero Power this game"),
)


def totals(side):
    # How many turns a quest still needs is not guessed: from its pace so far, only 24% of 143 guesses were right within a turn.
    quests = [Total(q["n"], q["done"], q["of"], _text(q["n"])) for q in side.quests]
    return quests + [t for t in (count(side) for count in ALL) if t]
