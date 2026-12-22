"""Moments of a finished match that are worth a second look.

The program can't know the best move: a win chance model on 970 matches was right only 56% of the
time, too weak to judge a play. So it does what can be checked. It points at facts, and where only
the player knows the reason, it ASKS instead of calling it a mistake.

  * mana left over while a card could be played. Not when holding it makes sense: a Rush minion with
    nothing to attack, or a board clear kept for later
  * more minions put on a big board although a clear was likely, whether or not it came
  * good order: enemy minions removed before an effect that hits a random enemy
  * the turns where health and board changed the most
"""
import re
from collections import Counter
from dataclasses import dataclass

from . import attention, cards

MANA, FULL, ADDED, RISK, SWING, KEY_TURNS = 3, 3, 2, .25, 15, 2


@dataclass
class Note:
    turn: int
    kind: str           # mana | risk | order | key
    title: str
    text: str
    ask: str = ""


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _text(name):
    found = cards.describe(name)
    return found[1] if found else ""


def held_for_a_reason(name, foes):
    """The player's own rule: these are often kept on purpose."""
    return name == "The Coin" or attention.is_clear(name) or (
        not foes and bool(re.search(r"(?:^|[.,:] )Rush\b", _text(name))))


def _after_my_turn(m):
    """My turn number -> the table when the enemy's next turn began."""
    shift = 0 if m.going_first else 1
    return {t.turn - shift: t for t in m.enemy_turns}


def unused_mana(m):
    tables, out = _after_my_turn(m), []
    for turn, (foes, options) in sorted(m.playable.items()):
        table = tables.get(turn)
        if not table or not table.my_unspent or table.my_unspent < MANA:
            continue
        cards_left = [(n, c) for n, c in options if MANA <= c <= table.my_unspent and not held_for_a_reason(n, foes)]
        if cards_left:
            names = list(dict.fromkeys(f"{n} ({c})" for n, c in sorted(cards_left, key=lambda x: -x[1])))
            out.append(Note(turn, "mana", f"{table.my_unspent} mana left over",
                            f"I could still have played {', '.join(names)}.",
                            "Was I saving it for something?"))
    return out


def clear_risk(m, chances):
    """`chances`: my turn -> chance of a board clear in the enemy's next turn, as the panel shows it."""
    out, tables = [], _after_my_turn(m)
    for turn, (chance, names) in sorted(chances.items()):
        start = next((s for s in m.snapshots if s.turn == turn), None)
        table = tables.get(turn)
        if not start or not table or chance < RISK:
            continue
        before = sum(cards_kind(n) == "Minion" for n, _, _ in start.my_board)
        added = sum(e.turn == turn and e.mine and e.kind == "play" and attention.is_minion(e.card) for e in m.events)
        if before < FULL or added < ADDED or len(table.my_board) <= before:
            continue
        attacks = [a for _, a, _ in table.my_board]
        came = next((e.card for e in m.events if e.turn == table.turn and not e.mine and e.kind == "play"
                     and attention.is_clear(e.card) and attention.hits(e.card, attacks)), None)
        out.append(Note(turn, "risk", f"{_plural(added, 'more minion')} on a board of {before}",
                        f"The chance of a board clear was {chance:.0%}, most likely {names[0]}. "
                        + (f"{came} came." if came else "It didn't come."),
                        "Did I need them all this turn, or could one have waited?"))
    return out


def cards_kind(name):
    card = cards._by_name().get(name)
    return card.kind if card else ""


def hits_at_random(name):
    """Does playing it hit a random enemy right away? Not at the end of the turn or on death."""
    m = re.search(r"([^.]*) to a random enemy(?! minion)", _text(name))
    if not m:
        return False
    start = m.group(1).strip()
    return start.startswith("Battlecry:") or cards_kind(name) != "Minion" and start.startswith("Deal")


def good_order(m):
    out = []
    for turn in sorted({e.turn for e in m.events if e.mine}):
        acts = [e for e in m.events if e.turn == turn and e.mine and e.kind in ("play", "power", "use", "attack")]
        for i, e in enumerate(acts):
            if e.kind == "attack" or not hits_at_random(e.card):
                continue
            before = max((a.foes for a in acts[:i + 1]), default=0)
            if before - e.foes >= 2:
                out.append(Note(turn, "order", f"Good order: {e.card} after clearing",
                                f"It hits a random enemy. {_plural(before, 'enemy minion')} became {e.foes}, so the "
                                f"chance to hit their hero went from {1 / (before + 1):.0%} to {1 / (e.foes + 1):.0%}."))
    return out


def _stats(board):
    return sum(min(a, 99) + min(h, 99) for _, a, h in board)


def _names(items, most=5):
    """['Jade Coin', 'Aya', 'Jade Coin'] -> "Jade Coin x2; Aya". Card names have commas themselves."""
    count = Counter(items)
    names = [n + (f" x{k}" if k > 1 else "") for n, k in count.items()]
    return "; ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _why(m, turn, good):
    """What the side that gained did: the cards it played between the two moments."""
    enemy_turn = turn if m.going_first else turn + 1
    played = [e.card for e in m.events if e.mine == good and e.turn == (turn if good else enemy_turn)
              and e.kind in ("play", "power", "use") and e.card not in ("The Coin", "?")]
    return f"{'I' if good else 'They'} played {_names(played)}." if played else ""


def key_turns(m):
    """The biggest changes from one of my turns to the next: health plus board, mine minus theirs."""
    snaps = list({s.turn: s for s in m.snapshots}.values())
    found = []
    for a, b in zip(snaps, snaps[1:]):
        parts = [("My health", a.my_health, b.my_health, 1), ("Their health", a.opp_health, b.opp_health, -1),
                 ("My board", _stats(a.my_board), _stats(b.my_board), 1),
                 ("Their board", _stats(a.opp_board), _stats(b.opp_board), -1)]
        change = sum(sign * (y - x) for _, x, y, sign in parts)
        if abs(change) >= SWING:
            found.append((abs(change), change > 0, a, b, parts))
    out = []
    for _, good, a, b, parts in sorted(found, key=lambda x: -x[0])[:KEY_TURNS]:
        # The parts that pulled in the same direction, biggest first; the first one is the headline.
        parts = sorted((p for p in parts if (p[3] * (p[2] - p[1]) > 0) == good and p[1] != p[2]),
                       key=lambda p: -abs(p[2] - p[1]))
        who, x, y, _ = parts[0]
        text = _why(m, a.turn, good)
        for name, before, now in (("my", a.my_board, b.my_board), ("their", a.opp_board, b.opp_board)):
            new = list((Counter(n for n, _, _ in now) - Counter(n for n, _, _ in before)).elements())
            if new and who == name.title() + " board" and y > x:
                text += f" New on {name} board: {_names(new)}."
        rest = ", ".join(f"{n.lower()} {p} to {q}" for n, p, q, _ in parts[1:])
        out.append(Note(a.turn, "key", f"{who} {'grew' if y > x else 'fell'}: {x} to {y}",
                        (text + (f" Also {rest}." if rest else "")).strip()))
    return out


def review(m, chances=None):
    """All notes, in order of the turns."""
    order = {"mana": 0, "risk": 1, "order": 2, "key": 3}
    notes = unused_mana(m) + clear_risk(m, chances or {}) + good_order(m) + key_turns(m)
    return sorted(notes, key=lambda n: (n.turn, order[n.kind]))


def clear_chances(m, decks, lists=()):
    """What the panel said about a board clear at the end of each of my turns, from older matches only."""
    from datetime import datetime
    from .evaluate import MIN_HISTORY
    from .predict import Predictor, Timing, chance_to_appear, history
    now = datetime.strptime(m.date, "%Y-%m-%d %H:%M")
    past = history(decks, m.opp_class, now) + history(lists, m.opp_class, now)
    if len(past) < MIN_HISTORY:
        return {}
    costs = cards.collectible_costs()
    timing, model, out = Timing([d for d in decks if d.date < now], costs), Predictor(), {}
    for turn, table in _after_my_turn(m).items():
        done = table.turn - 1
        seen = {cards.card_name(c.card_id) for c in m.opp_deck_seen if c.turn_seen <= done}
        chance = {c: chance_to_appear(p) * timing.next_turn(c, done)
                  for c, p in model.predict(past, seen, now).items() if c in costs}
        found = attention.board_clear(chance, [a for _, a, _ in table.my_board])
        if found:
            out[turn] = (attention.clear_chance(found[0], table.turn, len(table.my_board), len(table.opp_board)),
                         [c for c, _ in found[1]])
    return out
