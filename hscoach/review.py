"""Moments of a finished match that are worth a second look.

The program can't know the best move: a win chance model on 970 matches was right only 56% of the
time, too weak to judge a play. So it does what can be checked. It points at facts, and where only
the player knows the reason, it ASKS instead of calling it a mistake.

  * a trade that was better in every way, with the board it would have left
  * a card kept in hand that would have slowed down a threat
  * mana left over while a card could be played. Not when holding it makes sense: a Rush minion with
    nothing to attack, or a board clear kept for later
  * more minions put on a big board although a clear was likely, whether or not it came
  * good order: enemy minions removed before an effect that hits a random enemy
  * critical moments: turns that changed who kills whom first (race.py), or left a threat standing.
    A big hit or clear alone is not one. Measured on 147 matches, see `moments`
"""
import re
from collections import Counter
from dataclasses import dataclass, field

from . import answers, attention, cards
from .race import EASED, NEVER, THREAT, race, turns, verdict

MANA, FULL, ADDED, RISK, MOMENTS = 3, 3, 2, .25, 3
HIT, CLEAR, CLEAR_AT_ONCE, SAVE, BOARD = 8, 4, 3, 10, 30
INSTANT = 1000      # some cards end the match with a number like 2147483647


@dataclass
class Note:
    turn: int
    kind: str           # trade | answer | mana | risk | order | key
    title: str
    text: str
    ask: str = ""
    card: str = ""      # the play it is about, so that the film can open there
    at: int = -1        # or the step of the film itself
    mine: bool = True   # who did it
    line: list = field(default_factory=list)      # a better way to play it, as a film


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
                        "Did I need them all this turn, or could one have waited?", came or ""))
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
                                f"chance to hit their hero went from {1 / (before + 1):.0%} to {1 / (e.foes + 1):.0%}.", card=e.card))
    return out


def _stats(board):
    return sum(min(a, 99) + min(h, 99) for _, a, h in board)


def trades(m):
    """Attacks of mine that could have gone better in every way. See trades.py."""
    from .trades import better_trades
    out = []
    for turn, saved, killed, _, line, film in better_trades(m):
        what = [f"kept {_plural(saved, 'more minion')}"] * (saved > 0) + [f"killed {_plural(killed, 'more minion')}"] * (killed > 0)
        out.append(Note(turn, "trade", f"A trade that {' and '.join(what)}",
                        "; then ".join(f"{a} into {t}" for a, t in line) + ". Everything that died still dies and their hero "
                        "takes no less damage.", "Did I want it the way I did it?", at=0, line=film))
    return out


def _names(items, most=5):
    """['Jade Coin', 'Aya', 'Jade Coin'] -> "Jade Coin x2; Aya". Card names have commas themselves."""
    count = Counter(items)
    names = [n + (f" x{k}" if k > 1 else "") for n, k in count.items()]
    return "; ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _minions(side):
    return {u["i"]: u for u in side["board"] if not u["loc"]}


def half_turns(m):
    """Every turn of both players in order: what was played and what it did.

    `turn` is the page of the review it is on, `at` the step of that page's film where it starts."""
    from .visual import film
    life = lambda side: side["hero"]["hp"] + side["hero"]["armor"]
    size = lambda side: _stats([(u["n"], u["a"], u["h"]) for u in _minions(side).values()])
    out, before = [], None
    for turn in range(1, m.turns + 1):
        steps, half = film(m, turn), None
        for i, s in enumerate(steps):
            own, other = ("me", "opp") if s["mine"] else ("opp", "me")
            if half is None or half["mine"] != s["mine"]:
                start = before or s["state"]
                half = dict(turn=turn, mine=s["mine"], at=i, cards=[], hit=0, by={}, hitAt=i, removed=0, clears=[], gained=0,
                            new=[], boardAt=i, gainAt=i, own=[life(start[own])] * 2, other=[life(start[other])] * 2,
                            board=[size(start[own])] * 2, critical=False,
                            attacks=[0, 0], before=s["state"],
                            answers=answers.affordable(s["state"]["me"]["hand"], s["state"]["me"]["max"]) if s["mine"] else [],
                            race=[race(start, s["mine"])] * 2, hands=[0, 0], boards=[0, 0],
                            lead=life(start[own]) + size(start[own]) - life(start[other]) - size(start[other]))
                best = dict(hit=0, gain=0, board=0)
                out.append(half)
            a, b = before or s["state"], s["state"]
            before = b
            half["own"], half["other"] = [half["own"][0], life(b[own])], [half["other"][0], life(b[other])]
            half["board"] = [half["board"][0], size(b[own])]
            half["race"] = [half["race"][0], race(b, s["mine"], done=True)]
            half["hands"], half["boards"] = [len(b[own]["hand"]), len(b[other]["hand"])], [size(b[own]), size(b[other])]
            # What a rewind takes back never happened: that is the one step right before it.
            if s["kind"] == "rewind" or i + 1 < len(steps) and steps[i + 1]["kind"] == "rewind":
                continue
            if s["kind"] in ("play", "power", "use"):
                half["cards"].append(s["name"])
            if s["kind"] == "attack":                   # into minions, to the hero
                half["attacks"][s["target"] == b[other]["hero"]["i"]] += 1
            hit = 0
            for h in s["hits"]:
                if h["kind"] == "damage" and h["dst"] == b[other]["hero"]["i"] and h["srcMine"] == s["mine"]:
                    hit += h["n"]
                    half["by"][h["srcName"]] = half["by"].get(h["srcName"], 0) + h["n"]
            gone = len(_minions(a[other]).keys() - _minions(b[other]).keys())
            fresh = [u["n"] for k, u in _minions(b[own]).items() if k not in _minions(a[own])]
            gain, grown = max(life(b[own]) - life(a[own]), 0), size(b[own]) - size(a[own])
            half["hit"] += hit
            half["removed"] += gone
            half["gained"] += gain
            half["new"] += fresh
            if gone:
                half["clears"].append((gone, i, s["name"], s["kind"]))
            for key, value, name in (("hit", hit, "hitAt"), ("gain", gain, "gainAt"), ("board", grown, "boardAt")):
                if value > best[key]:
                    best[key], half[name] = value, i
    return out


def _race_text(h):
    """The race before and after a turn, in the words of the player whose report it is."""
    (kill0, die0), (kill1, die1) = h["race"]
    if kill1 == 0:
        return "That was the match."
    def change(they, before, now):
        who, whom = ("They", "me") if they else ("I", "them")
        can = lambda n: f"could kill {whom} in {turns(n)}"
        if before == now:
            return f"{who} still {can(now)}." if now <= THREAT else ""
        if now >= NEVER:
            return f"{who} {can(before)}, now nothing of {'theirs' if they else 'mine'} threatens that."
        return f"{who} had nothing on board for that, now {who.replace('They', 'they')} {can(now)}." if before >= NEVER else f"{who} {can(before)}, now in {turns(now)}."
    return " ".join(x for x in (change(h["mine"], die0, die1), change(not h["mine"], kill0, kill1)) if x)


def _pressure(n):
    """What a clock of n turns is worth: death next turn counts most, eight turns hardly at all."""
    return 1.5 if n == 0 else 0 if n >= NEVER else 1 / n


def _lead(pair):
    kill, die = pair
    return _pressure(kill) - _pressure(die)


def _turning_point(halves, winner):
    """The turn after which the winner was ahead in the race until the end, with a kill within 3 turns, or None."""
    last = None
    for h in halves:
        kill, die = h["race"][1] if h["mine"] == winner else h["race"][1][::-1]
        if kill < die and kill <= THREAT:
            last = last or h
        else:
            last = None
    if last is None or last is halves[0] or (last["race"][1][0] == 0 and last["race"][0][0] <= 1):
        return None                                 # the last blow of someone who was about to win anyway decided nothing
    return last


def _answers(h):
    """[(card, cost, kind, turns they would have needed)] for the cards of my hand that beat what I did."""
    out = []
    for name, cost, what in h["answers"]:
        if name not in h["cards"]:
            turns_then = answers.buys(name, h["before"])
            if turns_then is not None and turns_then > h["race"][1][1]:
                out.append((name, cost, what, turns_then))
    return sorted(out, key=lambda a: -a[3])


def kept_answers(m, halves=None):
    """A threat to be killed within 3 turns stood, and one card in my hand would have bought more time than I did.

    Every such card is played on the table as it was at the start of the turn, alone and aimed as well as possible, and
    the race is counted again. What else I could have done with the rest of the mana is not in it."""
    out = []
    for h in half_turns(m) if halves is None else halves:
        (_, die0), (kill1, die1) = h["race"]
        if not h["mine"] or die0 > THREAT or die1 > THREAT or kill1 <= 1:
            continue                                # no threat, or I was about to win first
        cards_kept = _answers(h)
        if cards_kept:
            name, cost, what, then = cards_kept[0]
            say = lambda n: turns(n) if n < NEVER else "more than 8 turns"
            more = "".join(f" {n} ({k}): {say(t)}." for n, _, k, t in cards_kept[1:3])
            out.append(Note(h["turn"], "answer", f"{name} stayed in my hand",
                            f"They could kill me in {turns(die0)}, and in {turns(die1)} after my turn. With {name} "
                            f"({what}, {cost} mana) alone they would have needed {say(then)}.{more}", "What was I saving it for?",
                            at=h["at"]))
    return out


def moments(m, halves=None):
    """The turns that decided the match, at most three. Told with the end in mind: only turns that went the winner's way.

    A big play alone is not one. In 147 matches I looked at every turn with 8+ damage, 4+ minions removed (or 3 at
    once), 10+ health gained or 30+ attack and health added. What happened to the race decided what it was worth:

      it answered a threat to be killed within 3 turns    that side won 59%
      it moved the race by 2 turns without such a threat  65%
      it left the threat standing                         19%

    So a candidate is a big play that moved the race, a threat left standing, or the turn after which the winner stayed
    ahead for good. The ones that moved the race the most are kept."""
    halves = half_turns(m) if halves is None else halves
    winner = {"WON": True, "LOST": False}.get(getattr(m, "result", None))
    point = _turning_point(halves, winner) if halves and winner is not None else None
    found, stood, over = [], {}, False
    for h in halves:
        if over:
            break                                   # what follows the turning point is only its result
        over = h is point
        mine, parts = h["mine"], []
        their, my, me = ("their", "my", "I") if mine else ("my", "their", "They")
        top = max(h["clears"], default=(0, 0, "", ""))
        grown = h["board"][1] - h["board"][0]
        if h["hit"] >= HIT:
            name, n = max(h["by"].items(), key=lambda x: x[1])
            source = f"{'my' if mine else 'their'} hero's attack" if name in ("my hero", "enemy hero") else "a card never shown" if name == "?" else name
            if n >= INSTANT:
                parts.append((9, h["hitAt"], f"destroyed {their} hero", f"It was {source}."))
            else:
                parts.append((h["hit"] / HIT, h["hitAt"], f"hit {their} hero for {h['hit']}",
                              (f"{source[0].upper()}{source[1:]} dealt {n} of the {h['hit']}. " if n < h["hit"] else f"All {n} came from {source}. ")
                              + f"{their.capitalize()} health went from {h['other'][0]} to {max(h['other'][1], 0)}."))
        if h["removed"] >= CLEAR or top[0] >= CLEAR_AT_ONCE:
            how = "The turn's end" if top[3] in ("start", "end") else {"my hero": "My hero", "enemy hero": "Their hero"}.get(top[2], top[2])
            parts.append((max(h["removed"] / CLEAR, top[0] / CLEAR_AT_ONCE), top[1], f"removed {_plural(h['removed'], 'minion')} of {'theirs' if mine else 'mine'}",
                          f"{how} took {top[0]} of them at once." if 1 < top[0] < h["removed"] else f"{how} did it at once." if top[0] > 1 else "One by one."))
        if h["gained"] >= SAVE:
            parts.append((h["gained"] / SAVE, h["gainAt"], f"gained {h['gained']} health",
                          f"{my.capitalize()} health went from {h['own'][0]} to {h['own'][1]}."))
        if grown >= BOARD:
            parts.append((grown / BOARD, h["boardAt"], f"made {my} board {grown} bigger",
                          f"Attack plus health went from {h['board'][0]} to {h['board'][1]}." + (f" New: {_names(h['new'])}." if h["new"] else "")))
        did = verdict(*h["race"])
        (kill0, die0), (kill1, die1) = h["race"]
        before, stood[mine] = stood.get(mine), did == "stood"
        parts.sort(key=lambda p: -p[0])
        what = [p[2] for p in parts]
        big = ", ".join(what[:-1]) + " and " + what[-1] if len(what) > 1 else "".join(what)
        shift = _lead(h["race"][1]) - _lead(h["race"][0])
        if did == "stood":
            if before and h is not point:           # only the first of several turns in a row
                continue
            left = "Their threat stood" if mine else "My threat stood"
            title = f"{left}, although {me} {big}".replace("although They", "although they") if big else left
            shift = -_pressure(die1)                # it helped the other side by as much as the threat is worth
        elif parts and shift > 0 and (did in ("answered", "turned", "won") or die1 - die0 >= EASED or kill0 - kill1 >= EASED):
            title = f"{me} {big}"
        elif h is point:
            title = "The last blow" if kill1 == 0 else f"{'I' if winner else 'They'} went ahead for good"
        else:
            continue
        if winner is not None and h is not point and (shift > 0) != (mine == winner):
            continue                                # it went the loser's way, so it did not decide the match
        if h is point and "for good" not in title:
            title = f"Turning point: {title[0].lower() + title[1:] if title.startswith('The') else title}"
        text = [_race_text(h)] + [p[3] for p in parts]
        if h is point:
            text.insert(0, f"From here on {'I' if winner else 'they'} stayed ahead in the race.")
        if did == "stood" and sum(h["attacks"]):
            into, face = h["attacks"]
            text.append(f"{'My' if mine else 'Their'} attacks: {face} to the hero, {into} into minions.")
        note = Note(h["turn"], "key", title, " ".join(text), at=parts[0][1] if parts else h["at"], mine=mine)
        found.append((abs(shift) + (h is point) * 2, h, note))
    found = sorted(sorted(found, key=lambda x: -x[0])[:MOMENTS], key=lambda x: (x[1]["turn"], x[1]["at"]))
    for _, h, _ in found:
        h["critical"] = True
    return [n for _, _, n in found]


def moment(note, film):
    """Which step of the turn's film shows what the note is about?"""
    if note.at >= 0:
        return note.at
    if note.card:
        return next((i for i, s in enumerate(film) if s["name"] == note.card and s["kind"] != "attack"), 0)
    mine = [i for i, s in enumerate(film) if s["mine"]]
    return mine[-1] if mine else 0


def damage(m):
    """{"me": [...], "opp": [...]}: what hit each hero during the match, the most first.

    What a rewind undid does not count: that is the one step right before it."""
    undone = {id(a) for a, b in zip(m.steps, m.steps[1:]) if b.kind == "rewind"}
    out = {}
    for side, mine in (("me", True), ("opp", False)):
        by = {}
        for s in m.steps:
            if id(s) in undone:
                continue
            hero = s.state["me" if mine else "opp"]["hero"]["i"]
            for h in s.hits:
                if h["kind"] == "damage" and h["dst"] == hero:
                    e = by.setdefault((h["srcName"], h["srcMine"]), dict(name=h["srcName"], mine=h["srcMine"], n=0, times=0, turns=[]))
                    e["n"] += h["n"]
                    e["times"] += 1
                    if s.turn not in e["turns"]:
                        e["turns"].append(s.turn)
        out[side] = sorted(by.values(), key=lambda e: -e["n"])
    return out


def review(m, chances=None):
    """All notes, in order of the turns."""
    order = {"trade": 0, "answer": 1, "mana": 2, "risk": 3, "order": 4, "key": 5}
    halves = half_turns(m)
    notes = trades(m) + kept_answers(m, halves) + unused_mana(m) + clear_risk(m, chances or {}) + good_order(m) + moments(m, halves)
    return sorted(notes, key=lambda n: (n.turn, order[n.kind], n.at))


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
