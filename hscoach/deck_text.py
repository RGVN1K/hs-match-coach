"""What a whole deck can do, read from the texts of its cards.

Counted per deck list: cards that clear, remove, freeze, have Taunt or heal (see answers.py), damage that can go from the
hand to the hero, cards that silence, transform or take a minion, and the starting health. The numbers are what the cards
say: "up to 6 damage" may need a condition, and what a created card can do is not in there.

This describes, it does not predict. See `matchup.py` for what was tried.
"""
import re
from collections import Counter
from functools import lru_cache
from statistics import median

from . import answers, attention, cards

SIZE = {"Azalina Soulsever": 40}                                 # 20 cards of mine and 20 copied from the other deck
HEALTH = {"Azalina Soulsever": 40, "Prince Renathal": 40}       # "Your starting Health is 40."
_HIT = re.compile(r"\bdeal \$?(\d+) damage([^.]*)", re.I)
_LIFE = re.compile(r"(?:restore|gain) #?(\d+) (?:health|armor)", re.I)
_TAKE = re.compile(r"\bsilence\b|transform (?:a|an|the|all)\b|return (?:a|an) (?:enemy )?minion|take control of|\bsteal (?:a|an)\b", re.I)


def _now(name):
    """The part of the text that happens when the card is played."""
    return answers._LATER.sub("", attention._text(name))


@lru_cache(maxsize=None)
def burn(name):
    """Damage this card can do to a hero in the turn it is played, at most, without a minion that has to wait a turn."""
    card = cards._by_name().get(name)
    if not card:
        return 0
    if card.kind == "Weapon":
        return card.attack
    text, damage = _now(name), 0
    if card.kind == "Minion" and re.search(r"(?:^|[.,] ?)Charge\b", attention._text(name)):
        damage += card.attack
    for amount, rest in _HIT.findall(text):
        if not re.search(r"\bminions?\b|your hero|yourself", rest, re.I):
            damage += int(amount)
    return damage


@lru_cache(maxsize=None)
def life(name):
    """Health and Armor this card gives its owner when played, as far as the text has a number."""
    text = _now(name)
    out = sum(int(x) for x in _LIFE.findall(text))
    if re.search(r"\bLifesteal\b", text):
        out += sum(int(amount) for amount, _ in _HIT.findall(text))
    return out


@lru_cache(maxsize=None)
def takes(name):
    """Does it silence, transform, return or take a minion? Then a Deathrattle or a big minion does not save me."""
    return bool(_TAKE.search(_now(name)))


ROLES = {
    "clear": ("Clears", lambda n: answers.kind(n) == "clear"),
    "removal": ("Removes one minion", lambda n: answers.kind(n) in ("removal", "freeze")),
    "takes": ("Silences, transforms or takes one", takes),
    "taunt": ("Taunt", lambda n: answers.kind(n) == "Taunt"),
    "life": ("Heals or gives Armor", lambda n: life(n) > 0),
    "burn": ("Can hit the hero from hand", lambda n: burn(n) > 0),
    "early": ("Minions for 2 or less", lambda n: _is_early(n)),
}


def _is_early(name):
    card = cards._by_name().get(name)
    return bool(card) and card.kind == "Minion" and card.cost <= 2


def profile(lists):
    """The middle of several lists of one kind: {role: copies per deck}, plus health, size, cost, burn and life in points,
    and which cards do it: {role: [(name, share of the lists, copies)]}."""
    lists = [getattr(d, "cards", d) for d in lists]
    out, who = Counter(), {r: Counter() for r in ROLES}
    copies = {r: Counter() for r in ROLES}
    for deck in lists:
        for name, n in deck.items():
            for role, (_, has) in ROLES.items():
                if has(name):
                    out[role] += n / len(lists)
                    who[role][name] += 1 / len(lists)
                    copies[role][name] += n / len(lists)
            out["burn points"] += burn(name) * n / len(lists)
            out["life points"] += life(name) * n / len(lists)
            out["cost"] += (cards.cost_of(name) or 0) * n / sum(deck.values()) / len(lists)
        out["size"] += max(sum(deck.values()), *(SIZE.get(c, 0) for c in deck)) / len(lists)
    out["health"] = median(max([HEALTH.get(c, 30) for c in deck], default=30) for deck in lists)
    names = {r: [(c, s, copies[r][c] / s) for c, s in sorted(who[r].items(), key=lambda x: (-x[1], x[0]))] for r in ROLES}
    return dict(out), names


def in_hand_by(copies, size, turn, first=True):
    """Chance that at least one of `copies` cards was drawn by that turn: 3 or 4 cards at the start and one per turn.

    Replacing cards in the mulligan and extra draws make it higher, so this is the least it can be."""
    miss, size = 1.0, max(round(size), 1)
    whole, part = int(copies), copies - int(copies)
    draws = min((3 if first else 4) + turn, size)

    def none(k):
        out = 1.0
        for i in range(draws):
            out *= max(size - k - i, 0) / max(size - i, 1)
        return out
    miss = (1 - part) * none(whole) + part * none(whole + 1)
    return 1 - miss
