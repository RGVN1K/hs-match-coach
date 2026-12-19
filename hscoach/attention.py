"""Things worth keeping in mind about the opponent: facts, never a move to make.

* Board clear: the chance that they play one next turn. Built from the same next-turn chances as
  the guesses, so it can be checked the same way (see `check` below).
* Damage: what their board can hit me for next turn, which is public, plus the burn cards they may
  play with their mana. "Could be lethal" only names a possibility.
* Secrets: the secrets of their class that decks like theirs have played.

Which card belongs to which group comes from its text; the patterns were chosen by reading the
matching cards, and someone who plays the game checks them.
"""
import re
from functools import lru_cache

from . import cards

_CLEAR = re.compile(
    r"deal \d+(?:-\d+)? damage to all (?:other |enemy |)(?:minions|enemies|characters)"
    r"|damage (?:randomly )?split among all enemy minions"
    r"|destroy all (?:other |enemy |)minions(?! except)"
    r"|deal \d+ damage to all enemy minions", re.I)
# Repeated small effects and ones that wait for something are not a sudden clear.
_NOT_NOW = re.compile(r"^(?:At the (?:end|start) of|After you|Whenever|Frenzy|Honorable Kill)", re.I)
_BURN = re.compile(r"\bdeal (\d+) damage(?:\.| to (?:a character|an enemy(?! minion)|the enemy hero|all enemies|all characters|enemies)\b)",
                   re.I)


@lru_cache(maxsize=None)
def is_clear(name):
    text = _text(name)
    return bool(_CLEAR.search(text)) and not _NOT_NOW.match(text)


@lru_cache(maxsize=None)
def burn(name):
    """Damage this card can do to my face from hand in one turn, or 0.

    Only plain cases: a spell whose text starts with "Deal N damage" to any target or to all, and a
    minion whose own keywords include Charge. Conditional Charge ("if you have...") is left out."""
    card = cards._by_name().get(name)
    if not card:
        return 0
    text = _text(name)
    if card.kind == "Minion":
        plain = re.match(r"^(?:[A-Z][\w'-]*(?: [A-Z][\w'-]*)?, )*Charge(?:[.,]|$)", text)
        odd = re.search(r"Instead of damaging heroes|Disappear", text)
        return card.attack if plain and not odd else 0
    if card.kind != "Spell" or is_secret(name):
        return 0
    m = re.match(r"^(?:\w+\. )*" + _BURN.pattern, text, re.I)
    return int(m.group(1)) if m else 0


@lru_cache(maxsize=None)
def is_secret(name):
    return _text(name).startswith("Secret:")


def _text(name):
    found = cards.describe(name)
    return found[1] if found else ""


def any_of(chances, names):
    """Chance that at least one of `names` comes, from each one's chance."""
    miss = 1.0
    for n in names:
        miss *= 1 - chances.get(n, 0)
    return 1 - miss


SHOW_CLEAR = 0.10      # below this it would be on screen half of the time and mean little
STRONG_CLEAR = 0.20


def board_clear(chances, top=4):
    """(chance next turn, [(card, chance)]) or None when no card of theirs can be one."""
    found = {c: p for c, p in chances.items() if p > 0 and is_clear(c)}
    if not found:
        return None
    return any_of(found, found), sorted(found.items(), key=lambda x: -x[1])[:top]


def damage(board, health, chances, mana, shown=0.01):
    """What they can hit me for. `board` = attack of their board next turn (public).

    Burn cards they may play are added, one at a time, if their mana allows it."""
    options = sorted(((c, burn(c), p) for c, p in chances.items()
                      if p >= shown and burn(c) and (cards.cost_of(c) or 0) <= mana),
                     key=lambda x: (-x[1], -x[2]))
    lethal = [] if board >= health else [(c, d, p) for c, d, p in options if board + d >= health]
    return dict(board=board, health=health, burn=options[:4], lethal=lethal[:3])
