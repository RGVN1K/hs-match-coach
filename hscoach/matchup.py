"""My deck against theirs: what in the cards matters, and how it went so far.

Two sources. The texts of all cards (deck_text.py) say what each deck can do. My own matches say how it went, and turn
a number on a card into something useful: 10 more Health are worth as many turns as the last 10 damage took them.

No "you are the favourite" on purpose. A score from the texts was checked against 38 published statements like "Quest
Priest beats Zee Shaman" (Vicious Syndicate reports of November and December 2026, HS Pulse). Leaving out one statement
at a time it was right 34% to 61% of the time, while simply naming the deck that wins more in general was right 68%.
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median

from . import attention, deck_text, kinds
from .cards import card_name
from .decklists import archetypes, as_past_decks
from .plans import PLANS as MINE
from .plans import _key, plan_of

# What my own decks want, in the words used for theirs (kinds.PLANS).
WANTS = {"lost-city": "outlast", "rafaam": "condition", "chef": "hit", "azalina": "board+outlast", "manastorm": "board", "moragg": "board"}
DAYS = 100          # older matches were played with other sets
ENOUGH = 5          # matches before a middle value means anything
SURE = 0.6


def last_ten(match, halves):
    """In a match I lost on health: how many of their turns did the last 10 damage take? None when it says nothing."""
    hits = {}
    for h in halves:
        if not h["mine"] and h["hit"] < 100:            # more is a card that destroys the hero
            hits[h["turn"]] = hits.get(h["turn"], 0) + h["hit"]
    if match.result != "LOST" or sum(hits.values()) < 20:
        return None
    total = 0
    for n, turn in enumerate(range(match.turns, 0, -1), 1):
        total += hits.get(turn, 0)
        if total >= 10:
            return n
    return None


_DESTROYS = re.compile(r"destroy the enemy hero", re.I)


def finish(match, halves):
    """(what, turn) when the opponent got what their deck works for: a card that destroys my hero, or their whole quest.

    Some quests are two at once (Reach Equilibrium). The turn counts on which none is left."""
    for h in halves:
        if not h["mine"]:
            for card in h["cards"]:
                if _DESTROYS.search(attention._text(card)):
                    return card, h["turn"]
    had = False
    for s in match.steps:
        if s.kind == "end":
            quests = next((v.get("quests") for k, v in s.state.items() if k != "me" and isinstance(v, dict) and "hero" in v), None)
            if had and quests == []:
                return "their quest", s.turn
            had = had or bool(quests)
    return None


def _clock(now, past, kind, halves):
    """(title, text) about the time I had, or None. Only for decks that ended a match of mine this way, or did it now."""
    turns = sorted(e["end"][1] for e in past if e.get("end") and e["kind"] == kind)
    done = lambda until: sum(h["hit"] for h in halves if h["mine"] and h["turn"] <= until and h["hit"] < 100)
    others = ""
    if turns:
        others = (f" In {len(turns)} other match{'es' if len(turns) > 1 else ''} of mine it came on turn{'s' if len(turns) > 1 else ''} "
                  + ", ".join(map(str, turns)) + ".")
    if now.get("end"):
        what, turn = now["end"]
        came = (f"{what} destroys my hero, however much Health I have. They played it on turn {turn}." if what != "their quest"
                else f"They finished their quest on turn {turn}.")
        return "The time I had", f"{came} Up to then I did {done(turn)} damage, {done(turn) / turn:.1f} a turn.{others}"
    if len(turns) >= 2:
        return "The time I had", (f"This match ended on turn {now['turns']}, before they got there. I did {done(now['turns'])} damage, "
                                  f"{done(now['turns']) / now['turns']:.1f} a turn.{others}")
    return None


def entry(match, halves):
    """What is kept of a match. The cards, not the kind of deck: its name gets better with every list I add."""
    if match.format != "STANDARD" or match.result not in ("WON", "LOST") or not match.steps:
        return None
    plan = plan_of(match)
    return _key(match), dict(date=match.date, me=match.my_class, mine=plan.key if plan else "", opp=match.opp_class,
                             cards=sorted({card_name(c.card_id) for c in match.opp_deck_seen}), won=match.result == "WON",
                             turns=match.turns, last=last_ten(match, halves), end=finish(match, halves))


def _file(data_dir):
    return Path(data_dir) / "matchups.json"


def load(data_dir):
    try:
        return json.loads(_file(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remember(data_dir, entries):
    known, new = load(data_dir), dict(e for e in entries if e)
    if new and Path(data_dir).exists():
        known.update(new)
        _file(data_dir).write_text(json.dumps(known, ensure_ascii=False, indent=0), encoding="utf-8")


def history(entries, lists, wants):
    """The matches with what their deck was: [entry + kind, plan]. "" where it isn't clear enough."""
    entries = list(dict(entries).values())
    if not entries:
        return []
    day = lambda e: datetime.strptime(e["date"][:10], "%Y-%m-%d")
    newest, past, out = max(map(day, entries)), as_past_decks(lists, "STANDARD"), []
    for e in entries:
        if day(e) < newest - timedelta(days=DAYS):
            continue
        found = archetypes(past, e["opp"], set(e["cards"]))
        plan = kinds.plan_chances(found, wants)
        out.append(dict(e, kind=found[0][0] if found and found[0][1] >= SURE else "",
                        plan=[name for name, chance in plan[:2] if chance >= SURE]))
    return out


class Side:
    """One of the two decks: lists of its kind, what it can do and what it wants."""

    def __init__(self, name, lists, want=""):
        self.name, self.want, self.size = name, want, len(lists)
        self.wants = kinds.both(want)              # one plan or two, the main one first
        self.can, self.names = deck_text.profile(lists)

    def __getitem__(self, what):
        return self.can.get(what, 0)

    def best(self, role, value=None, most=3):
        """The cards that do it, the strongest or the most common first."""
        value = value or (lambda n: 0)
        some = [(n, s) for n, s, _ in self.names[role] if s >= .5] or [(n, s) for n, s, _ in self.names[role]]
        return "; ".join(n for n, _ in sorted(some, key=lambda x: (-value(x[0]), -x[1], x[0]))[:most])


def _count(n, thing="card"):
    n = round(n)
    return f"{n or 'no'} {thing}{'' if n == 1 else 's'}"


def _that(n, does):
    return f"{_count(n)} that {does + 's' if round(n) == 1 else does}"


def _drawn(side, role):
    chance = lambda turn: deck_text.in_hand_by(side[role], side["size"], turn)
    return f"At least one is drawn by turn 5 in {chance(5):.0%} of matches, by turn 7 in {chance(7):.0%}."


def points(mine, theirs, past=()):
    """[(title, text)] of what the texts of both decks say, the most important for these two plans first.

    `mine` may be None when my deck is in no list. Then only their side is told."""
    out = []
    add = lambda weight, title, text: out.append((weight, title, text))
    they_hit, they_board = "hit" in theirs.wants, "board" in theirs.wants
    mine_is = lambda *plans: mine is not None and any(p in mine.wants for p in plans)
    i_attack = mine is None or mine_is("board", "hit")
    more = round(mine["health"] - theirs["health"]) if mine else round(30 - theirs["health"])
    if more > 0:
        plan = kinds.PLANS["hit" if they_hit else "board"][0]
        took = [e["last"] for e in past if e["last"] and plan in e["plan"]]
        text = f"I start with {round(mine['health'])} Health, {more} more than they do."
        if len(took) >= ENOUGH and (they_hit or they_board):
            decks = "decks that hit my hero" if they_hit else "decks that win with the board"
            text += (f" In the {len(took)} matches I lost to {decks}, the last 10 damage took them {median(took):g} turns"
                     f" (middle value). So that is about how much longer I have to find an answer.")
        add(9 if they_hit else 7 if they_board else 3, f"{more} more Health", text)
    elif more < 0:
        add(8 if mine_is("hit") else 5, f"They have {-more} more Health",
            f"They start with {round(theirs['health'])} Health, so killing them takes {-more} more damage.")
    if theirs["burn"] >= 3:
        add(8 if they_hit else 4 if theirs["burn points"] >= 15 else 1, "Damage from their hand",
            f"{_count(theirs['burn']).capitalize()} can hit my hero in the turn they are played, up to {round(theirs['burn points'])} damage "
            f"together. A clear board does not stop those. Most: {theirs.best('burn', deck_text.burn)}.")
    if i_attack and theirs["clear"] >= 1:
        add(8 if mine is None or mine_is("board") else 6, "Their board clears",
            f"They run {_that(theirs['clear'], 'hit')} all my minions: {theirs.best('clear')}. {_drawn(theirs, 'clear')} "
            "Minions that are still in my hand survive it.")
    elif i_attack:
        add(5, "No board clear", "No list of this deck runs a card that hits all my minions.")
    if theirs["takes"] >= 1.5 and (mine is None or mine_is("board", "condition")):
        add(6, "They take a minion out for good", f"{_count(theirs['takes']).capitalize()} silence, transform or take a minion, "
            f"so a Deathrattle or a big minion can be lost without its effect: {theirs.best('takes')}.")
    if theirs["life points"] >= 10 and i_attack:
        add(7 if mine_is("hit") else 3, "They get health back",
            f"{_count(theirs['life']).capitalize()} give up to {round(theirs['life points'])} Health or Armor together. "
            f"Most: {theirs.best('life', deck_text.life)}.")
    if mine and (they_hit or they_board):
        if mine["clear"] >= 1:
            add(7, "My board clears", f"I run {_that(mine['clear'], 'hit')} all their minions: {mine.best('clear')}. {_drawn(mine, 'clear')}")
        if mine["life points"] >= 8:
            add(6 if they_hit else 3, "My healing", f"{_count(mine['life']).capitalize()} of mine give up to {round(mine['life points'])} "
                f"Health or Armor together. Most: {mine.best('life', deck_text.life)}.")
        if not mine["clear"] and not mine["removal"] and not mine["taunt"]:
            add(6, "I have few answers", "My deck has no clear, no removal and no Taunt. What they put on the board stays there unless my minions attack it.")
    if mine and abs(theirs["early"] - mine["early"]) >= 4:
        first = "They" if theirs["early"] > mine["early"] else "I"
        add(5 if first == "They" else 4, f"{first} have more early minions",
            f"Minions that cost 2 or less: they run {round(theirs['early'])}, I run {round(mine['early'])}.")
    return [(title, text) for _, title, text in sorted(out, key=lambda x: -x[0])]


def record(past, mine, theirs):
    """[(what, won, played, middle length)] from narrow to wide, only rows that have matches."""
    of = [e for e in past if e["mine"] == mine] if mine else []
    plan = kinds.PLANS[theirs.wants[0]][0] if theirs and theirs.wants else None        # its main way to win
    rows = [("this deck of mine against this kind of deck", [e for e in of if theirs and e["kind"] == theirs.name]),
            (f"this deck of mine against all that want the same (\"{plan}\")", [e for e in of if plan and plan in e["plan"]]),
            ("all my decks against this kind of deck", [e for e in past if theirs and e["kind"] == theirs.name])]
    return [(what, sum(e["won"] for e in some), len(some), median(e["turns"] for e in some)) for what, some in rows if some]


def _mine(match_plan, lists):
    """Lists of my deck: those with the card it is built around."""
    plan = next((p for p in MINE if p.key == match_plan), None)
    return plan and [d for d in lists if d.format == "STANDARD" and d.hero_class == plan.my_class and plan.card in d.cards]


def about(match, halves, lists, wants, entries):
    """The part of the match page about the two decks, or None when theirs isn't known well enough."""
    now = entry(match, halves)
    if not now or not lists:
        return None
    this = history(dict([now]), lists, wants)[0]
    if not this["kind"]:
        return None
    groups = kinds.by_kind(lists)
    theirs = Side(this["kind"], groups[match.opp_class, this["kind"]], wants.get(this["kind"], ""))
    own = _mine(this["mine"], lists)
    mine = Side("my deck", own, WANTS[this["mine"]]) if own else None
    past = [e for e in history({k: e for k, e in dict(entries).items() if k != now[0]}, lists, wants)]
    clock = _clock(now[1], past, theirs.name, halves)
    facts = ([clock] if clock else []) + points(mine, theirs, past)
    return dict(kind=theirs.name, lists=theirs.size, want=kinds.say(theirs.want),
                points=[dict(title=t, text=x) for t, x in facts[:4]],
                record=[dict(what=w, won=a, of=n, turns=t) for w, a, n, t in record(past, this["mine"], theirs)])


# ---- all decks against all, as a page ------------------------------------------

def save_page(data_dir, lists):
    """A page to put any two kinds of deck next to each other. Returns (path, number of kinds, ids of its pictures)."""
    from .cards import _by_name
    from .visual import ASSETS, PICTURES, _json, _style
    groups, wants = kinds.common(kinds.by_kind(lists)), kinds.load_plans(data_dir)
    past = history(load(data_dir), lists, wants)
    nice = {"DEATHKNIGHT": "Death Knight", "DEMONHUNTER": "Demon Hunter"}
    order = sorted(groups)
    sides = [Side(k[1], groups[k], wants.get(k[1], "")) for k in order]
    keys = [next((p.key for p in MINE if p.my_class == k[0] and sum(p.card in d.cards for d in groups[k]) > len(groups[k]) / 2), "") for k in order]
    near = {}
    for share, a, b in kinds.twins(groups):
        near.setdefault(order.index(a), []).append((order.index(b), round(share, 2)))
        near.setdefault(order.index(b), []).append((order.index(a), round(share, 2)))
    decks = []
    for i, (k, s) in enumerate(zip(order, sides)):
        rows = {r: dict(n=round(s[r], 1), cards=[n for n, x, _ in s.names[r] if x >= .5][:8]) for r in deck_text.ROLES}
        decks.append(dict(name=s.name, cls=nice.get(k[0], k[0].title()), lists=s.size, want=kinds.say(s.want), mine=bool(keys[i]),
                          health=round(s["health"]), cost=round(s["cost"], 1), burn=round(s["burn points"]), life=round(s["life points"]),
                          rows=rows, near=near.get(i, []), marks=[c for c, *_ in kinds.signature(k, groups, 4)]))
    pairs = [[[list(p) for p in points(a, b, past)] for b in sides] for a in sides]
    records = [[record(past, keys[i], b) for b in sides] for i in range(len(sides))]
    ids = {n: _by_name()[n].card_id for d in decks for n in d["marks"] + [c for r in d["rows"].values() for c in r["cards"]] if n in _by_name()}
    page = (ASSETS / "matchups.html").read_text(encoding="utf-8").replace("{{style}}", _style())
    page = page.replace("{{board}}", (ASSETS / "board.html").read_text(encoding="utf-8")).replace("{{art}}", PICTURES)
    path = Path(data_dir) / "reviews" / "matchups.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dict(decks=decks, points=pairs, records=records, wants=kinds.PLANS, roles={r: t for r, (t, _) in deck_text.ROLES.items()}, cards=ids)
    path.write_text(page.replace("{{data}}", _json(data)), encoding="utf-8")
    return path, len(decks), set(ids.values())
