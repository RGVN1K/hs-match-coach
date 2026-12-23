"""What is my deck trying to do?

The same turn means different things to different decks. One that only wants to hit the hero is late on turn 10, one with a
quest to survive ten turns is just getting there. The plans below are in the words of the player who plays these decks;
each deck is recognised by the card it is built around, so it doesn't matter how it is called.

For every plan a few numbers say whether it worked, next to what is usual in my own wins and losses with it. They compare,
they don't explain: a won match lasts long enough to finish a quest because it is going well.
"""
import json
from pathlib import Path
from statistics import median
from typing import NamedTuple

from .race import health

LATE = 99           # stands for "never" in the middle value
ENOUGH = 3          # wins and losses needed before "usual" means anything


class Plan(NamedTuple):
    key: str
    card: str               # the card the deck is built around
    my_class: str
    title: str
    aim: str
    facts: tuple            # names of the functions below
    row: str = ""           # what the "Plan" row counts


PLANS = (
    Plan("lost-city", "Enter the Lost City", "WARRIOR", "Survive the quest, then win late",
         "Stay healthy and keep the board small or clear until the quest is done. Its reward wins the long game.",
         ("reward", "lowest", "removed"), "quest"),
    Plan("rafaam", "Timethief Rafaam", "WARLOCK", "Survive until all Rafaams are played",
         "Control and clear the board to stay alive. With nine other Rafaams played, Timethief Rafaam wins the match.",
         ("rafaams", "lowest", "removed"), "rafaams"),
    Plan("chef", "Chef Neth'rek", "DRUID", "Hit the hero",
         "Everything goes to the hero, early. The later it gets, the better for them.", ("by5", "by7", "length"), "damage"),
    Plan("azalina", "Azalina Soulsever", "PRIEST", "Take the board and wear them down",
         "Win the board and outlast them. Many cards take something away from them.", ("left", "ahead", "removed"), "left"),
    Plan("manastorm", "Jailhouse Manastorm", "MAGE", "Early Manastorm, then the board",
         "Draw and play Jailhouse Manastorm early, take the board with the minions it brings and win slowly with them. "
         "A kill from the hand is a bonus, not the plan.", ("manastorm", "ahead", "removed"), "ahead"),
    Plan("moragg", "Moragg", "WARLOCK", "Take the board",
         "Win the board and kill them with minions.", ("ahead", "removed", "lowest"), "ahead"),
)


def _rafaam(name):
    return name.endswith(" Rafaam") or name == "Mindflayer R'faam"


def plan_of(match):
    """The plan of my deck, or None for a deck I have not described."""
    mine = {n for s in match.snapshots for n in s.deck_left} | {c.card_id and _name(c.card_id) for c in match.mulligan if c.mine}
    mine |= {e.card for e in match.events if e.mine and e.kind == "play"}
    mine |= {c["n"] for s in match.steps for c in s.state["me"].get("hand", ())}
    for p in PLANS:
        if p.my_class == match.my_class and p.card in mine:
            return p
    # The big one is often never drawn, but no other deck plays three of the small ones.
    if match.my_class == "WARLOCK" and sum(_rafaam(n) for n in mine if n) >= 3:
        return next(p for p in PLANS if p.key == "rafaam")
    return None


def _name(card_id):
    from .cards import card_name
    return card_name(card_id)


def _rounds(halves):
    """(my board, their board) after both turns of every round."""
    last = {h["turn"]: h for h in halves}
    return {t: h["boards"] if h["mine"] else h["boards"][::-1] for t, h in last.items()}


def _hit(halves, turn):
    return sum(h["hit"] for h in halves if h["mine"] and h["turn"] <= turn and h["hit"] < 1000)


def _first_turn(match, name, zone="hand"):
    return min((s.turn for s in match.steps if s.mine for c in s.state["me"].get(zone, ()) if c["n"].startswith(name)), default=None)


def _played(match):
    return {e.card for e in match.events if e.mine and e.kind == "play"}


def _ahead(m, halves):
    rounds = [b for t, b in _rounds(halves).items() if 3 <= t <= 8]
    return round(100 * sum(a > b for a, b in rounds) / len(rounds)) if rounds else None


# name -> (label, value(match, halves), unit). None means it never happened.
FACTS = {
    "reward": ("Turn I had the quest reward", lambda m, h: _first_turn(m, "Latorvius"), ""),
    "lowest": ("My lowest health", lambda m, h: max(min(health(s.state["me"]) for s in m.steps), 0), ""),
    "removed": ("Their minions removed per turn", lambda m, h: round(sum(x["removed"] for x in h if x["mine"]) / max(m.turns, 1), 1), ""),
    "rafaams": ("Different Rafaams played, of 10", lambda m, h: sum(map(_rafaam, _played(m))), ""),
    "by5": ("Damage to their hero by turn 5", lambda m, h: _hit(h, 5), ""),
    "by7": ("Damage to their hero by turn 7", lambda m, h: _hit(h, 7), ""),
    "length": ("Turns the match took", lambda m, h: m.turns, ""),
    "left": ("Cards they had left, hand and deck", lambda m, h: len(m.steps[-1].state["opp"]["hand"]) + m.steps[-1].state["opp"]["deck"], ""),
    "ahead": ("Rounds 3 to 8 with the bigger board", _ahead, "%"),
    "manastorm": ("Turn I played Jailhouse Manastorm", lambda m, h: min((e.turn for e in m.events if e.mine and e.kind == "play"
                                                                           and e.card == "Jailhouse Manastorm"), default=None), ""),
}


def _row(plan, match, halves):
    """How far the plan was after every round, for the table "Who was ahead": {turn: text}."""
    out, rounds = {}, _rounds(halves)
    for t, (mine, theirs) in rounds.items():
        steps = [s for s in match.steps if s.mine and s.turn <= t]
        if not steps:
            continue
        state = steps[-1].state
        if plan.row == "quest":
            quest = next((q for q in state["me"].get("quests", ()) if q["n"] == plan.card), None)
            reward = _first_turn(match, "Latorvius")            # after it the quest can be played once more
            out[t] = "done" if reward and t >= reward else f"{quest['done']}/{quest['of']}" if quest else ""
        elif plan.row == "rafaams":
            out[t] = f"{sum(_rafaam(c) for c in {e.card for e in match.events if e.mine and e.kind == 'play' and e.turn <= t})}/10"
        elif plan.row == "damage":
            out[t] = str(_hit(halves, t))
        elif plan.row == "left":
            out[t] = str(len(state["opp"]["hand"]) + state["opp"]["deck"])
    return out


ROWS = {"quest": "quest progress", "rafaams": "Rafaams played", "damage": "damage to their hero", "left": "cards they have left"}


def numbers(match, halves):
    """{fact: value} for the plan of this match."""
    plan = plan_of(match)
    return plan and match.steps and {f: FACTS[f][1](match, halves) for f in plan.facts}


def _file(data_dir):
    return Path(data_dir) / "plans.json"


def _key(match):
    return f"{match.date[:13]} {match.opp_class} {match.turns} {match.result}"


def load(data_dir):
    try:
        return json.loads(_file(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def entry(match, halves):
    plan = plan_of(match)
    if plan and match.result in ("WON", "LOST") and match.steps:
        return _key(match), dict(plan=plan.key, won=match.result == "WON", facts=numbers(match, halves))
    return None


def remember(data_dir, entries):
    """Add matches to data/plans.json, where "usual" comes from."""
    known, new = load(data_dir), dict(e for e in entries if e)
    if new and Path(data_dir).exists():
        known.update(new)
        _file(data_dir).write_text(json.dumps(known, ensure_ascii=False, indent=0), encoding="utf-8")


def _middle(values):
    return median(LATE if v is None else v for v in values)


def summary(match, halves, known=()):
    """What the report shows about the plan, or None. `known`: the content of data/plans.json."""
    plan = plan_of(match)
    if not plan or not match.steps:
        return None
    others = [e for k, e in dict(known).items() if e["plan"] == plan.key and k != _key(match)]
    wins, losses = ([e["facts"] for e in others if e["won"] == won] for won in (True, False))
    show = lambda v, unit: "never" if v is None or v >= LATE else f"{v:g}{unit}"
    enough = len(wins) >= ENOUGH and len(losses) >= ENOUGH
    rows = []
    for f, value in numbers(match, halves).items():
        label, _, unit = FACTS[f]
        usual = [show(_middle([x.get(f) for x in part]), unit) for part in (wins, losses)] if enough else []
        rows.append(dict(label=label, now=show(value, unit), usual=usual))
    return dict(title=plan.title, aim=plan.aim, facts=rows, wins=len(wins), losses=len(losses),
                row=ROWS.get(plan.row, ""), rounds=_row(plan, match, halves) if plan.row in ROWS else {})


def table(entries):
    """The same numbers over all matches, as text for `coach.py race`."""
    out = ["", "My decks and their plans (middle value in wins / losses)"]
    for p in PLANS:
        mine = [e for e in entries if e["plan"] == p.key]
        if not mine:
            continue
        wins, losses = ([e["facts"] for e in mine if e["won"] == won] for won in (True, False))
        out.append(f"  {p.title} ({p.card}): {len(wins)} won, {len(losses)} lost")
        for f in p.facts:
            label, _, unit = FACTS[f]
            show = lambda part: "-" if not part else "never" if _middle([x.get(f) for x in part]) >= LATE else f"{_middle([x.get(f) for x in part]):g}{unit}"
            out.append(f"    {label:<40}{show(wins):>7} / {show(losses)}")
    return "\n".join(out)
