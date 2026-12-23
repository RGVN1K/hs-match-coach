"""Which of my cards answer a board that is about to kill me?

First the kind of card, read from its text. Then `buys` plays it on the table as it was and counts the race again. That is
what "it depends" means for these cards: a 1/3 Taunt wins a turn against two small minions and nothing against big ones.

  clear    hits all enemy minions
  removal  destroys, silences to nothing or damages one minion
  Taunt    a minion that has to be fought through first
  freeze   a frozen minion misses its next attack
  healing  gives health or Armor
"""
import copy
import re
from functools import lru_cache

from . import attention, cards
from .race import race

_REMOVAL = re.compile(r"destroy (?:a|an enemy|a random enemy|the) minion|destroy an? (?:damaged|undamaged|enemy) minion|"
                      r"deal \$?(?:\d+|\?) damage to (?:a|an enemy|a random enemy) minion|return an? (?:enemy )?minion to|"
                      r"transform an? (?:enemy )?minion|take control of an? (?:enemy )?minion", re.I)
_HEAL = re.compile(r"(?:restore|heal) #?\d+ (?:health )?to (?:your hero|all friendly|a character|a friendly)|gain #?(\d+) armor|"
                   r"restore your hero to full", re.I)
_FREEZE = re.compile(r"\bfreeze (all enem|an? |another |the |it|two |three )", re.I)
# Not at once: a Deathrattle, a turn's end or a condition that waits.
_LATER = re.compile(r"(?:Deathrattle|At the (?:end|start) of|After |Whenever |Inspire|Overheal|Secret|Start of Game)[^.]*\.?", re.I)


@lru_cache(maxsize=None)
def kind(name):
    """'clear', 'removal', 'freeze', 'Taunt', 'healing' or ''."""
    card = cards._by_name().get(name)
    if not card or name == "The Coin" or attention.is_secret(name):
        return ""
    if attention.is_clear(name):
        return "clear"
    full = attention._text(name)
    now = _LATER.sub("", full)
    if _REMOVAL.search(now):
        return "removal"
    if _FREEZE.search(now):
        return "freeze"
    if card.kind == "Minion" and re.search(r"(?:^|[.,] ?)Taunt\b", full):
        return "Taunt"
    return "healing" if _HEAL.search(now) else ""


def affordable(hand, mana):
    """[(name, cost, kind)] of the answers in a hand (as in the film's states) that this mana pays for."""
    found = {}
    for c in hand:
        if kind(c["n"]) and c["c"] <= mana:
            found[c["n"]] = c["n"], c["c"], kind(c["n"])
    order = ("clear", "removal", "freeze", "Taunt", "healing")
    return sorted(found.values(), key=lambda x: (order.index(x[2]), x[1], x[0]))


def _hurt(u, damage):
    """The minion after that much damage from a card, or None."""
    if "shield" in u["f"]:
        return dict(u, f=[x for x in u["f"] if x != "shield"])
    return dict(u, h=u["h"] - damage) if u["h"] > damage else None


def buys(name, state):
    """Turns they would need to kill me after this one card, played on `state` and aimed as well as possible.

    None when the text gives no plain number or the target has conditions that are not read here."""
    what, text = kind(name), _LATER.sub("", attention._text(name))
    after = copy.deepcopy(state)
    me, foes = after["me"], [u for u in after["opp"]["board"] if not u["loc"]]
    rest = [u for u in after["opp"]["board"] if u["loc"]]
    turns = lambda board: race(dict(after, opp=dict(after["opp"], board=rest + board)))[1]
    if what == "clear":
        damage = re.search(r"deal \$?(\d+) damage to all", text, re.I)
        if damage:
            left = [x for x in (_hurt(u, int(damage.group(1))) for u in foes) if x]
            cold = re.search(r"\bfreeze (?:them|all)", text, re.I)
            return turns([dict(u, f=u["f"] + ["frozen"]) for u in left] if cold else left)
        plain = re.search(r"destroy all (?:other |enemy )?minions(?:\.|$)", text, re.I)
        return turns([]) if plain else None
    if what in ("removal", "freeze"):
        can = [u for u in foes if not {"stealth", "dormant"} & set(u["f"]) and "immune" not in u["k"]
               and ("silenced" in u["k"] or not re.search(r"\bElusive\b", attention._text(u["n"])))]
        if what == "freeze":
            cold = lambda u: dict(u, f=u["f"] + ["frozen"])
            if re.search(r"freeze all enem", text, re.I):
                return turns([cold(u) for u in foes])
            return max((turns([cold(x) if x is u else x for x in foes]) for u in can), default=turns(foes))
        if re.search(r"(?:damaged|undamaged|random) (?:enemy )?minion|with \d+|if |unless", text, re.I):
            return None
        damage = re.search(r"deal \$?(\d+) damage to", text, re.I)
        if not damage and re.search(r"deal \?", text, re.I):
            return None
        hit = (lambda u: _hurt(u, int(damage.group(1)))) if damage else lambda u: None
        return max((turns([y for y in (hit(x) if x is u else x for x in foes) if y]) for u in can), default=turns(foes))
    if what == "Taunt":
        card = cards._by_name()[name]
        if len(me["board"]) >= 7 or not card.health:
            return None
        me["board"].append(dict(i=-1, id=card.card_id, n=name, a=card.attack, h=card.health, loc=False, f=["taunt"], k=[]))
        return turns(foes)
    amount = re.search(r"(?:restore|heal|gain) #?(\d+)", text, re.I)
    if what == "healing" and amount:
        if re.search(r"armor", amount.string[amount.end():amount.end() + 8], re.I):
            me["hero"]["armor"] += int(amount.group(1))
        else:
            me["hero"]["hp"] = max(me["hero"]["hp"], min(me["hero"]["hp"] + int(amount.group(1)), me["hero"].get("full", 30)))
        return turns(foes)
    return None


def chance_to_draw(deck):
    """(answers left, cards left, chance that the next card is one). `deck`: [dict(name, count, draw)] of the live view."""
    mine = [c for c in deck if kind(c["name"])]
    return sum(c["count"] for c in mine), sum(c["count"] for c in deck), min(sum(c["draw"] for c in mine), 1)
