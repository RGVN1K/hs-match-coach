"""Who kills whom first?

Players call it the clock: in how many turns does a board kill the enemy hero, if nobody answers and every attack goes
to the face. What a play is worth depends on it. 11 attack against 20 health is a threat that must be answered now, the
same 11 attack against 60 health is not.

Counted from what lies on the table, so both players can see it: attack of the minions, a weapon, and Taunt minions
that have to be fought through on the first turn, frozen minions that miss one, and damage a minion deals every turn. Cards in hand, charge and burn are not in it. The clock says what is
threatened, not what will happen.
"""
import math
import re
from functools import lru_cache

from . import cards

NEVER = 9           # nine turns or more: no pressure worth a number
THREAT = 3          # up to three turns an answer mattered in my matches, at four it no longer did
EASED = 2           # an answer has to buy at least this many turns


def health(side):
    return max(side["hero"]["hp"], 0) + side["hero"]["armor"]


def _strikes(u):
    return min(u["a"], 99) * (2 if "windfury" in u.get("k", ()) else 1)


def attackers(side, frozen=True):
    """What each of them can hit for in one of its turns. frozen=False leaves out who misses the next attack."""
    out = [_strikes(u) for u in side["board"] if not u["loc"] and u["a"] > 0 and "dormant" not in u["f"]
           and "no attack" not in u.get("k", ()) and (frozen or "frozen" not in u["f"])]
    return out + ([side["weapon"]["a"]] if side.get("weapon") and side["weapon"]["a"] > 0 else [])


_EVERY_TURN = re.compile(r"At the (?:start|end) of your turn,? deal (\d+) damage to (?:the enemy hero|your opponent|all enemies)", re.I)


@lru_cache(maxsize=None)
def _by_text(name):
    found = _EVERY_TURN.search((cards.describe(name) or ("", ""))[1].replace("\n", " ")) if name else None
    return int(found.group(1)) if found else 0


def every_turn(side):
    """Damage to the enemy hero that comes from a minion's text each turn. No Taunt stops it."""
    return sum(_by_text(u.get("n", "")) for u in side["board"] if "silenced" not in u.get("k", ()) and "dormant" not in u["f"])


def _through(hits, taunts):
    """Damage left for the hero after the Taunt minions are fought down with as little attack as possible."""
    for life in sorted(taunts):
        best = {0: 0}                       # attack used -> set of attackers as bits
        for i, a in enumerate(hits):
            for used, bits in list(best.items()):
                best.setdefault(used + a, bits | 1 << i)
        enough = [u for u in best if u >= life]
        if not enough:
            return 0
        used = best[min(enough)]
        hits = [a for i, a in enumerate(hits) if not used >> i & 1]
    return sum(hits)


def clock(side, enemy, thawed=False):
    """Turns `side` needs to kill the enemy hero with what is on the table now, at most NEVER.

    `thawed`: side has just finished its turn, so its frozen minions are free again before their next attack."""
    hits, extra, life = attackers(side), every_turn(side), health(enemy)
    if life <= 0:
        return 0
    if not sum(hits) + extra:
        return NEVER
    now = hits if thawed else attackers(side, frozen=False)
    taunts = [u["h"] for u in enemy["board"] if "taunt" in u["f"] and not {"stealth", "dormant"} & set(u["f"])]
    first = extra + (_through(now, taunts) if taunts else sum(now))
    return min(1 + math.ceil(max(life - first, 0) / (sum(hits) + extra)), NEVER)


def race(state, mine=True, done=False):
    """(turns I need, turns they need) from my side, or from theirs with mine=False.

    `done`: the player it is told for has just finished a turn."""
    own, other = (state["me"], state["opp"]) if mine else (state["opp"], state["me"])
    return clock(own, other, done), clock(other, own)


def verdict(before, after):
    """What a turn did to the race, for the player who took it. `before` and `after`: (turns I need, turns they need).

    answered  they threatened to kill in 3 turns or less, and now need at least 2 more
    stood     that threat is still there and I am the slower one
    turned    I was the slower one, now I kill first and soon"""
    (kill0, die0), (kill1, die1) = before, after
    if kill1 == 0:
        return "won"
    if die0 <= THREAT and die1 >= die0 + EASED:
        return "answered"
    if die0 <= THREAT and die1 <= THREAT and kill1 > die1:
        return "stood"
    if kill0 > die0 and kill1 < die1 and kill1 <= THREAT:
        return "turned"
    return ""


def turns(n):
    return f"{n} turn{'' if n == 1 else 's'}"
