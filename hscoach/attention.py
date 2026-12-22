"""Things worth keeping in mind about the opponent: facts, never a move to make.

* Board clear: the chance that they play one next turn. Built from the same next-turn chances as
  the guesses, so it can be checked the same way (see `check` below).
* Damage: what their board can hit me for next turn, which is public, plus the burn cards they may
  play with their mana. "Could be lethal" only names a possibility.
* Secrets: what a face-down secret can still be, see secrets.py.

Which card belongs to which group comes from its text; the patterns were chosen by reading the
matching cards, and someone who plays the game checks them.
"""
import math
import re
from functools import lru_cache

from . import cards

# "?" is a number the game fills in, as in Decimation.
_CLEAR = re.compile(
    r"deal (?:\d+(?:-\d+)?|\?) damage to all (?:other |enemy |)(?:minions|enemies|characters)"
    r"|damage (?:randomly )?split among all enemy minions"
    r"|destroy all (?:other |enemy |)minions(?! except)"
    r"|deal (?:\d+|\?) damage to all enemy minions", re.I)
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


def is_minion(name):
    card = cards._by_name().get(name)
    return bool(card and card.kind == "Minion")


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


def hits(name, attacks):
    """Does this clear touch my board at all? "Destroy all minions with 5 or more Attack" doesn't
    when all of mine have less."""
    text = _text(name)
    m = re.search(r"minions? with (\d+) or (more|less) Attack", text)
    if not m:
        return True
    limit = int(m.group(1))
    return any(a >= limit if m.group(2) == "more" else a <= limit for a in attacks)


# Fitted on 4,875 enemy turns (799 matches) by study.py, which also shows that it works on matches
# it was not fitted on. "Who is ahead" is an idea from play: the side with more minions doesn't clear.
CLEAR_WEIGHTS = (-2.765, .285, .808, .518)


def clear_features(said, turn, mine, theirs):
    """What the clear warning looks at: the chance from their cards alone, how late it is, and by how
    many minions I am ahead. study.py uses the same function, so the test is about the real thing."""
    said = min(max(said, 1e-3), 1 - 1e-3)
    lead = min(max(mine - theirs, -4), 4)
    return [1.0, math.log(said / (1 - said)), min(turn, 12) / 5, lead / 2]


def clear_chance(said, turn, mine, theirs):
    return 1 / (1 + math.exp(-sum(w * x for w, x in zip(CLEAR_WEIGHTS, clear_features(said, turn, mine, theirs)))))


def board_clear(chances, attacks=None, top=4):
    """(chance from their cards alone, [(card, chance)]) or None when no card of theirs can be one.

    `attacks`: the Attack of each of my minions. With none on my board there is nothing to clear:
    in 1,192 opponent turns of my matches, they played one 3% of the time then. `clear_chance` turns this into the number on screen."""
    if attacks is not None and not attacks:
        return None
    found = {c: p for c, p in chances.items() if p > 0 and is_clear(c) and (attacks is None or hits(c, attacks))}
    if not found:
        return None
    return any_of(found, found), sorted(found.items(), key=lambda x: -x[1])[:top]


def hero_power(name):
    """Damage their Hero Power can do to my face, or 0 ("DIE, INSECT!": 8 to a random enemy)."""
    m = re.match(r"^(?:\w+\. )*Deal (\d+) damage(?:\.| to (?:a random enemy|an enemy(?! minion)|the enemy hero|"
                 r"a character|all enemies|enemies)\b)", _text(name), re.I)
    return int(m.group(1)) if m else 0


def damage(board, health, chances, mana, shown=0.01, power=0):
    """What they can hit me for. `board` = attack of their board next turn (public), plus their Hero
    Power when it can hit me (`power`, its damage; it is public too).

    Burn cards they may play are added, one at a time, if their mana allows it."""
    board += power
    options = sorted(((c, burn(c), p) for c, p in chances.items()
                      if p >= shown and burn(c) and (cards.cost_of(c) or 0) <= mana),
                     key=lambda x: (-x[1], -x[2]))
    lethal = [] if board >= health else [(c, d, p) for c, d, p in options if board + d >= health]
    return dict(board=board, health=health, burn=options[:4], lethal=lethal[:3], power=power)


# Copy decks (Azalina) start with 40 cards against my 30 and try to outlast me. The deck counts
# are public on the game screen, so we only show them when they start to matter.
DECK_GAP = 10       # one side has this many more cards
DECK_LOW = 10       # or one side is running out


def decks(mine, theirs):
    """Cards left in both decks, or None while it doesn't matter.

    With one draw a turn, a player with N cards takes the first fatigue damage on draw N+1.
    """
    if abs(mine - theirs) < DECK_GAP and min(mine, theirs) > DECK_LOW:
        return None
    return dict(mine=mine, theirs=theirs, low=mine <= 5)
