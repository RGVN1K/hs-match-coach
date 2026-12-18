"""What can this card get out of my deck? "Draw a Beast" -> the Beasts that are left, with chances.

The rule is read from the card's text. A text that is not fully understood gives no answer:
a wrong list is worse than none.
"""
import re
from functools import lru_cache
from math import comb
from typing import NamedTuple

from . import cards

_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}
_TRIBES = "Beast|Demon|Dragon|Elemental|Mech|Murloc|Naga|Pirate|Quilboar|Totem|Undead|Draenei"
_SCHOOLS = "Arcane|Fel|Fire|Frost|Holy|Nature|Shadow"
_WHAT = (rf"(?:(?P<tribe>{_TRIBES})(?: minion)?s?|(?P<school>{_SCHOOLS}) spells?|(?P<word>Deathrattle|Battlecry|Taunt|Rush) minions?"
         r"|(?P<attack>\d+)-Attack minions?|(?P<old>Old Gods?)|(?P<kind>minion|spell|weapon|location|card)s?)")
_COST = r"(?: that costs? \((?P<cost>\d+)\) or (?P<side>less|more))?"
_DECK = r"(?P<deck> (?:from|in) your deck)?"
_RULE = re.compile(rf"\b(?P<verb>draw|summon|discover|cast|reveal) (?P<n>an?|one|two|three|\d+)(?: random)? {_WHAT}{_DECK}{_COST}"
                   r"(?= \((?:targets)|[.,;:]| and | to |$)", re.I)
_BY_ATTACK = re.compile(r"\bdraw cards equal to this minion's Attack", re.I)
_LIST = re.compile(rf"\bdraw an? ((?:{_TRIBES})(?:, (?:and )?(?:{_TRIBES}))+)", re.I)


_LABELS = {"old god": "Old God", "kindred": "Kindred card", "types": "typed minion", "added": "added card"}
# Texts that name a rule of their own. Explained by someone who plays the cards.
_SPECIAL = (
    (r"\bdraw your (?:(\d+) )?highest Cost (minion|card)", "highest"),
    (r"\bdraw an Old God", "old god"),
    (r"\bdraw two minions of different minion types", "types"),
    (r"\bdraw a Kindred card and another card that activates it", "kindred"),
    (r"\bdraw a spell that didn't start in your deck", "added"),
    (r"\bif there is a card in your deck that didn't start there, draw it", "added"),
    (r"\bdraw a spell that started in your deck and one that didn't", "started"),
)


class Rule(NamedTuple):
    count: int                  # 0 = as many as the minion's Attack
    tribe: str = ""
    school: str = ""
    word: str = ""
    kind: str = ""
    attack: int = -1
    low: int = 0                # cost limits
    high: int = 99
    discover: bool = False
    special: str = ""           # rules that need more than one card to decide, see `options`

    def fits(self, card):
        return ((not self.tribe or self.tribe in card.group or card.group == "All")
                and (not self.school or card.kind == "Spell" and card.group == self.school)
                and (not self.word or card.kind == "Minion" and self.word in card.description)
                and (not self.kind or card.kind == self.kind)
                and (self.attack < 0 or card.kind == "Minion" and card.attack == self.attack)
                and self.low <= card.cost <= self.high
                and (self.special != "old god" or cards.readable(card.description).startswith("Old God"))
                and (self.special != "kindred" or "Kindred:" in card.description)
                and (self.special != "types" or card.kind == "Minion" and bool(card.group)))

    def label(self):
        if self.special in _LABELS:
            return _LABELS[self.special]
        what = self.tribe or (f"{self.school} spell" if self.school else "") or (f"{self.word} minion" if self.word else "") \
            or (f"{self.attack}-Attack minion" if self.attack >= 0 else "") or self.kind.lower() or "card"
        limit = f" of {self.low}+ mana" if self.low else f" up to {self.high} mana" if self.high < 99 else ""
        return what + limit


@lru_cache(maxsize=None)
def rules(name):
    """The rules in the text of a card, in order; () when it takes nothing from my deck."""
    card = cards._by_name().get(name)
    text = cards.readable(card.description) if card else ""
    # Not mine to draw, or only later and under a condition on somebody else.
    text = re.sub(r"[^.]*\b(?:opponent|enemy|both players)\b[^.]*\.?", " ", text, flags=re.I)
    if _BY_ATTACK.search(text):
        return (Rule(0),)
    for pattern, special in _SPECIAL:
        m = re.search(pattern, text, re.I)
        if m:
            if special == "highest":
                kind = "Minion" if m[2].lower() == "minion" else ""
                return (Rule(int(m[1] or 1), kind=kind, special=special),)
            if special == "started":
                return Rule(1, kind="Spell"), Rule(1, special="added")
            return (Rule(2 if special == "types" else 1, special=special),)
    found = _LIST.search(text)
    if found:
        return tuple(Rule(1, tribe=t.title()) for t in re.findall(_TRIBES, found.group(1), re.I))
    if re.search(r"Combo: And\b", text):
        return ()                           # half of the rule depends on what was played before
    out = []
    for m in _RULE.finditer(text):
        if m["verb"].lower() != "draw" and not m["deck"] or m["old"]:
            continue                        # "Summon a Beast" does not take it from the deck
        rest = text[m.end():m.end() + 45]
        if re.match(r"[^.;]*(?:didn't start|started in|different|highest|lowest)", rest):
            continue
        n = m["n"].lower()
        kind = (m["kind"] or "").capitalize()
        limit = dict(low=int(m["cost"])) if m["side"] == "more" else dict(high=int(m["cost"])) if m["cost"] else {}
        out.append(Rule(int(_NUMBERS.get(n) or n), (m["tribe"] or "").title(), (m["school"] or "").title(),
                        (m["word"] or "").title(), "" if kind == "Card" else kind, int(m["attack"] or -1),
                        discover=m["verb"].lower() == "discover", **limit))
    return tuple(dict.fromkeys(out))


def options(rule, deck, attack=0):
    """[(card name, copies, chance to get at least one)] from `deck` = {name: copies}, likely ones first.

    None instead of a chance: a Discover, where I choose, or a rule where it can't be worked out.
    Cards that were shuffled in later are not in `deck`, so "added" finds nothing here."""
    if rule.special == "added":
        return []
    fitting = {n: k for n, k in deck.items() if n in cards._by_name() and rule.fits(cards._by_name()[n])}
    pool, count = sum(fitting.values()), rule.count or attack
    if rule.special == "highest":
        return _highest(fitting, count)
    out = []
    for name, copies in fitting.items():
        hit = None if rule.discover or rule.special == "types" else 1 - comb(pool - copies, min(count, pool)) / comb(pool, min(count, pool))
        out.append((name, copies, hit))
    return sorted(out, key=lambda x: (-(x[2] or 0), cards.cost_of(x[0]), x[0]))


def _highest(fitting, count):
    """The most expensive ones are certain; only a tie for the last place is left to chance."""
    out = []
    for cost in sorted({cards.cost_of(n) for n in fitting}, reverse=True):
        tied = {n: k for n, k in fitting.items() if cards.cost_of(n) == cost}
        pool = sum(tied.values())
        take = min(count, pool)
        out += [(n, k, 1 - comb(pool - k, take) / comb(pool, take)) for n, k in sorted(tied.items())]
        count -= take
        if not count:
            break
    return out


def describe(name, deck, attack=None, added=0):
    """(short text, {card: chance or None for a Discover}), or None when it takes nothing from my deck."""
    found = rules(name)
    if not found or not deck:
        return None
    if attack is None:
        attack = cards._by_name()[name].attack
    short, chances = [], {}
    for rule in found:
        got = options(rule, deck, attack)
        left, label = added if rule.special == "added" else sum(k for _, k, _ in got), rule.label().split(" of ")[0].split(" up to ")[0]
        short.append(f"{left} {label}{'' if left == 1 or label == 'Undead' else 's'}")
        for card, _, hit in got:
            before = chances.get(card)
            chances[card] = hit if before is None or hit is None else 1 - (1 - before) * (1 - hit)
    if found[0].special == "highest":
        short = ["highest Cost"]
    return ", ".join(short), chances
