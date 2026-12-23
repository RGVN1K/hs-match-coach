"""Turn a Match into something a human can read after the game."""
from dataclasses import dataclass

from .lethal import missed
from .match import HandCard

_VERB = {"draw": "draws", "play": "plays", "use": "uses", "power": "hero power:", "attack": "attacks with",
         "rewind": "REWIND -"}


def _cards(items):
    return ", ".join(items) or "-"


def _minion(m):
    return f"{m[0]} {m[1]}/{m[2]}"


def _event(e):
    arrow = f" -> {e.target}" if e.target else ""
    return f"{_VERB[e.kind]} {e.card}{arrow}"


def _hand_card(h):
    """T3 = arrived on turn 3. The longer a card is held, the more situational it is."""
    if h.turn == 0:
        return {"coin": "Coin", "kept": "start (kept)"}.get(h.origin, "start")
    return f"T{h.turn}" + (" created" if h.origin == "created" else "")


@dataclass
class Guess:
    cards: list            # [(card, chance it is shown next turn, turn it really came or None)]
    unfamiliar: bool       # True: no past deck fits, so don't trust the list
    kinds: tuple = ()      # [(kind of deck, chance)] from the copied lists


def guess_by_turn(match, decks, top=6, lists=()):
    """What the predictor would have said at the start of each of my turns.

    Uses only cards the opponent had already shown, and only matches older than this one.
    """
    from datetime import datetime
    from .cards import card_name, collectible_costs
    from .decklists import archetypes
    from .evaluate import MIN_HISTORY, SEASON_START
    from .predict import UNFAMILIAR, Predictor, Timing, chance_to_appear, history
    now = datetime.strptime(match.date, "%Y-%m-%d %H:%M")
    decks = [d for d in decks if SEASON_START <= d.date < now]
    past = history(decks, match.opp_class, now) + history(lists, match.opp_class, now)
    if len(past) < MIN_HISTORY:
        return {}
    costs, model, out = collectible_costs(), Predictor(), {}
    timing = Timing(decks, costs)
    first = {}
    for c in match.opp_deck_seen:
        first.setdefault(card_name(c.card_id), c.turn_seen)
    for s in match.snapshots:
        # Going first, I act before the opponent's card of the same turn is played.
        until = s.turn - 1 if match.going_first else s.turn
        seen = {n for n, t in first.items() if t <= until}
        chance = {c: chance_to_appear(p) * timing.next_turn(c, until)
                  for c, p in model.predict(past, seen, now).items() if c in costs}
        best = sorted(chance, key=lambda c: (-chance[c], c))[:top]
        out[s.turn] = Guess([(c, chance[c], first.get(c)) for c in best],
                            model.unfamiliar(past, seen, now) > UNFAMILIAR, archetypes(lists, match.opp_class, seen))
    return out


def c_hand(seen):
    return HandCard(seen.turn_drawn, seen.origin)


def _mulligan(match):
    from .cards import card_name
    mine = [c for c in match.mulligan if c.mine]
    theirs = [c for c in match.mulligan if not c.mine]
    if not match.mulligan:
        return []
    out = ["", "===== MULLIGAN ====="]
    out.append("  I kept     : " + _cards([card_name(c.card_id) for c in mine if c.kept]))
    out.append("  I replaced : " + _cards([card_name(c.card_id) for c in mine if not c.kept]))
    known = [card_name(c.card_id) for c in theirs if c.kept and c.card_id]
    out.append(f"  Enemy kept {sum(c.kept for c in theirs)} of {len(theirs)}"
               + (f", later revealed: {_cards(known)}" if known else ""))
    return out


def render(match, guesses=None):
    """guesses: {turn: Guess}, see `guess_by_turn`."""
    m = match
    out = [
        f"{m.my_class} vs {m.opp_class}  |  {m.result} in {m.turns} turns  |  "
        f"{'going first' if m.going_first else 'on the coin'}  |  {m.format} {m.game_type}  |  {m.date}",
    ]
    if m.deck_name:
        out.append(f"Deck: {m.deck_name}")
    out += _mulligan(m)
    lethals = {d.turn: d for d in missed(m)}
    snapshots = {}
    for s in m.snapshots:
        snapshots[s.turn] = s      # after a rewind the later snapshot is the real one
    for turn in range(1, m.turns + 1):
        out += ["", f"===== TURN {turn} ====="]
        s = snapshots.get(turn)
        mine = [_event(e) for e in m.events if e.turn == turn and e.mine]
        theirs = [_event(e) for e in m.events if e.turn == turn and not e.mine]
        me = []
        if s:
            me += [
                f"  Mana {s.mana} | me {s.my_health} HP, enemy {s.opp_health} HP | "
                f"deck {s.my_deck_count}, enemy hand {len(s.opp_hand)}, enemy deck {s.opp_deck_count}",
                "  Hand : " + _cards([f"{n} ({c})" for n, c in s.hand]),
                "  Board: " + _cards([_minion(x) for x in s.my_board]),
                "  Enemy: " + _cards([_minion(x) for x in s.opp_board]),
                "  Enemy hand: " + _cards([_hand_card(h) for h in s.opp_hand]),
            ]
            if s.deck_left and s.unseen_in_deck:
                left = [f"{n} x{c}" if c > 1 else n for n, c in sorted(s.deck_left.items())]
                out_of = s.my_deck_count
                me.append(f"  Deck : {_cards(left)}   (a single copy = {100 / out_of:.0f}% next draw)")
        if guesses and guesses.get(turn):
            g = guesses[turn]
            me.append("  Next turn? " + _cards(
                [f"{n} {p:.0%}{f' [came T{t}]' if t else ''}" for n, p, t in g.cards])
                + ("   (deck not recognised, don't trust this)" if g.unfamiliar else ""))
        if turn in lethals:
            d = lethals[turn]
            me.append(f"  !! MISSED LETHAL: {d.damage} damage vs {d.enemy_health} health"
                      + (f" (but {d.enemy_secrets} enemy secret)" if d.enemy_secrets else ""))
            me.append("     " + " | ".join(d.plan))
        me += ["  ME    " + x for x in mine]
        enemy = ["  ENEMY " + x for x in theirs]
        out += me + enemy if m.going_first else enemy + me
    if m.opp_deck_seen:
        from .cards import card_name
        out += ["", "===== ENEMY DECK, CARDS SEEN (generated cards excluded) ====="]
        for c in m.opp_deck_seen:
            held = "" if c.turn_drawn is None else f"  (held since {_hand_card(c_hand(c))})"
            out.append(f"  turn {c.turn_seen:>2}: {card_name(c.card_id)}{held}")
    return "\n".join(out)
