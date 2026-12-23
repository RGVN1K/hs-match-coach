"""One match as a single HTML file: no internet, no server, just open it.

Python prepares plain data, assets/report.html draws it. The opponent's name is never
written, so a report can be shared.
"""
import base64
import hashlib
import json
import re
from pathlib import Path

from . import decklists, matchup, plans
from .cards import _by_name, card_name
from .kinds import SURE_PLAN, load_plans, plan_chances
from .lethal import missed
from .race import race
from .review import damage, half_turns, moment, moments

ASSETS = Path(__file__).parent / "assets"
_FACE_STEP = re.compile(r"^(.*) -> face \((\d+)(?: x(\d+))?\)$")


def _class(name):
    return {"DEATHKNIGHT": "Death Knight", "DEMONHUNTER": "Demon Hunter"}.get(name, name.title())


def split_plan(plan):
    """['Hellfire -> face (3)', 'The Coin'] -> (hits on the hero, steps before them)."""
    hits, before = [], []
    for step in plan:
        m = _FACE_STEP.match(step)
        if m:
            hits.append({"name": m.group(1), "damage": int(m.group(2)) * int(m.group(3) or 1)})
        else:
            before.append(step)
    return hits, before


def _turn(match, turn, snapshot, lethal, guess, wanted=None):
    s = snapshot
    data = {
        "turn": turn,
        "film": film(match, turn),
        "mine": [vars(e) for e in match.events if e.turn == turn and e.mine],
        "theirs": [vars(e) for e in match.events if e.turn == turn and not e.mine],
    }
    if s:
        data.update(
            mana=s.mana, myHealth=s.my_health, oppHealth=s.opp_health,
            hand=[{"name": n, "cost": c} for n, c in s.hand],
            myBoard=[{"name": n, "atk": a, "hp": h} for n, a, h in s.my_board],
            oppBoard=[{"name": n, "atk": a, "hp": h} for n, a, h in s.opp_board],
            oppHand=[{"turn": h.turn, "origin": h.origin} for h in s.opp_hand],
            myDeck=s.my_deck_count, oppDeck=s.opp_deck_count,
            deckLeft=[{"name": n, "count": c} for n, c in sorted(s.deck_left.items())],
        )
    if guess:
        data["guesses"] = [{"name": n, "chance": p, "came": t} for n, p, t in guess.cards]
        data["unfamiliar"] = guess.unfamiliar
        plan = plan_chances(guess.kinds, wanted or {})
        data["plan"] = dict(name=plan[0][0], chance=plan[0][1]) if plan and plan[0][1] >= SURE_PLAN else None
        data["kinds"] = [{"name": n, "chance": p} for n, p in guess.kinds if p >= .1]
    if lethal:
        hits, before = split_plan(lethal.plan)
        last = [d for d in match.decisions if d.turn == turn][-1]
        data["missed"] = {"damage": lethal.damage, "health": lethal.enemy_health, "hits": hits,
                          "before": before, "secrets": lethal.enemy_secrets,
                          "left": max(last.enemy_health, 0)}
    return data


def film(match, turn):
    """The steps of my turn and of the enemy's answer. Their very first turn goes with my first."""
    theirs = turn if match.going_first else turn + 1
    out = [s for s in match.steps if (s.turn == turn if s.mine else s.turn == theirs or (turn == 1 and s.turn < theirs))]
    # The end of a turn is only worth a step when it changed something on the table.
    keep, last = [], None
    for s in out:
        table = [[(m["i"], m["a"], m["h"]) for m in s.state[k]["board"]] + [s.state[k]["hero"]["hp"] + s.state[k]["hero"]["armor"]]
                 for k in ("me", "opp")]
        if s.kind != "end" or table != last or s.hits:
            keep.append(dict(mine=s.mine, kind=s.kind, card=s.card_id if s.name not in ("my hero", "enemy hero") else "",
                             name=s.name, source=s.source, target=s.target, targetName=s.target_name, hits=s.hits, state=s.state, race=race(s.state)))
        last = table
    return keep


def card_map(match, guesses=None):
    """{name: card id} of every card the page can mention, so that each name can show its picture.

    Ids from the match come first: they are the version that was really played."""
    out = {}
    def add(name, card_id):
        if name and card_id and name != "?" and not name.startswith("dbf:"):
            out.setdefault(name, card_id)
    for t in range(1, match.turns + 1):
        for s in film(match, t):
            add(s["name"], s["card"])
            for side in ("me", "opp"):
                for m in s["state"][side]["board"]:
                    add(m["n"], m["id"])
                w = s["state"][side].get("weapon")
                add(w and w["n"], w and w["id"])
            for c in s["state"]["me"]["hand"]:
                add(c["n"], c["id"])
    for c in match.opp_deck_seen:
        add(card_name(c.card_id), c.card_id)
    for c in match.mulligan:
        add(c.card_id and card_name(c.card_id), c.card_id)
    names = {n for s in match.snapshots for n in s.deck_left}
    names |= {n for s in match.snapshots for n, _ in s.hand}
    names |= {e.card for e in match.events} | {h[k] for s in match.steps for h in s.hits for k in ("srcName", "dstName")}
    for g in (guesses or {}).values():
        names |= {n for n, _, _ in g.cards}
    known = _by_name()
    for n in names - set(out):
        if n in known:
            add(n, known[n].card_id)
    return out


def card_ids(match, guesses=None):
    """Every card picture the page needs."""
    out = set(card_map(match, guesses).values())
    for t in range(1, match.turns + 1):
        for s in film(match, t):
            out.add(s["card"])
            for side in ("me", "opp"):
                out.add(s["state"][side]["hero"]["id"])
                out |= {m["id"] for m in s["state"][side]["board"]}
            out |= {c["id"] for c in s["state"]["me"]["hand"]}
    return out - {""}


def to_data(match, guesses=None, notes=(), art="", known=None, wanted=None, facing=None):
    m, guesses = match, guesses or {}
    snapshots = {s.turn: s for s in m.snapshots}     # after a rewind the later one is real
    lethals = {d.turn: d for d in missed(m)}
    halves = half_turns(m)
    moments(m, halves)                               # marks the critical ones
    return {
        "me": _class(m.my_class), "opp": _class(m.opp_class), "result": m.result,
        "turns": m.turns, "first": m.going_first, "date": m.date, "deck": m.deck_name,
        "mode": f"{m.format} {m.game_type}".title(), "final": list(m.final_health),
        "mulligan": [{"mine": c.mine, "kept": c.kept,
                      "name": card_name(c.card_id) if c.card_id else None} for c in m.mulligan],
        "seen": [{"turn": c.turn_seen, "name": card_name(c.card_id), "drawn": c.turn_drawn,
                  "origin": c.origin} for c in m.opp_deck_seen],
        "notes": [dict(vars(n), at=moment(n, film(m, n.turn))) for n in notes],
        "damage": damage(m),
        "plan": plans.summary(m, halves, known or {}), "facing": facing,
        "halves": [{k: h[k] for k in ("turn", "mine", "at", "cards", "hit", "removed", "gained", "own", "other", "board", "critical", "race", "hands", "boards")} for h in halves],
        "art": art, "cards": card_map(m, guesses),
        "rounds": [_turn(m, t, snapshots.get(t), lethals.get(t), guesses.get(t), wanted)
                   for t in range(1, m.turns + 1)],
    }


def _with_fonts(page):
    for weight in ("400", "600"):
        font = base64.b64encode((ASSETS / f"barlow-{weight}.woff2").read_bytes()).decode()
        page = page.replace(f"{{{{font{weight}}}}}", font)
    return page


def _style():
    """The look of the match page, for the other pages."""
    return _with_fonts(re.search(r"<style>.*?</style>", (ASSETS / "report.html").read_text(encoding="utf-8"), re.S).group())


def _json(data):
    # "</" inside a card name must not be able to close the script tag.
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def render_html(match, guesses=None, notes=(), art="", known=None, wanted=None, facing=None):
    """`art`: where the page finds the card pictures; without it the cards are shown by name."""
    page = _with_fonts((ASSETS / "report.html").read_text(encoding="utf-8"))
    page = page.replace("{{board}}", (ASSETS / "board.html").read_text(encoding="utf-8"))
    return page.replace("{{data}}", _json(to_data(match, guesses, notes, art, known, wanted, facing)))


def knowledge(match, data_dir, guess=True):
    """(guesses per turn, chance of a clear per turn) from older matches and saved deck lists."""
    from . import predict
    from .report import guess_by_turn
    from .review import clear_chances
    if not (Path(data_dir) / "matches.csv").exists() or match.format not in ("STANDARD", "WILD"):
        return None, {}
    past = predict.load_decks(data_dir, match.format)
    lists = decklists.as_past_decks(decklists.DeckFile(data_dir).load(), match.format, past)
    # The guesses are measured on Standard only, so only those are shown.
    guesses = guess_by_turn(match, past, lists=lists) if guess and match.format == "STANDARD" else None
    return guesses, clear_chances(match, past, lists)


PICTURES = "../art/card/"        # as seen from data/reviews; never inside the page, they are not ours to share


def _made_by():
    """Changes with the code that makes the pages, so that old pages are made again after an update."""
    files = [ASSETS / "report.html", ASSETS / "board.html"] + [Path(__file__).with_name(f"{n}.py") for n in ("answers", "deck_text", "kinds", "match", "matchup", "plans", "race", "review", "trades", "visual")]
    return hashlib.sha1(b"".join(f.read_bytes() for f in files)).hexdigest()[:12]


def _list_file(data_dir):
    return Path(data_dir) / "reviews" / "matches.js"


def review_list(data_dir):
    """The matches that have a page, newest first. Every page loads this file, so old pages see new matches."""
    path = _list_file(data_dir)
    try:
        found = json.loads(path.read_text(encoding="utf-8").split("=", 1)[1].rstrip(";\n"))
    except (OSError, IndexError, ValueError):
        return []
    return [m for m in found if (path.parent / m["file"]).exists()]


def save_review(match, data_dir, source=""):
    """Write the review of a finished match to <data>/reviews and return its path."""
    from .review import review
    guesses, chances = knowledge(match, data_dir)
    path = Path(data_dir) / "reviews" / f"{re.sub('[^0-9]+', '-', match.date)}_{match.my_class}_vs_{match.opp_class}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    halves, wanted = half_turns(match), load_plans(data_dir)
    if match.game_type in ("RANKED", "CASUAL"):
        plans.remember(data_dir, [plans.entry(match, halves)])
        matchup.remember(data_dir, [matchup.entry(match, halves)])
    facing = matchup.about(match, halves, decklists.DeckFile(data_dir).load(), wanted, matchup.load(data_dir))
    path.write_text(render_html(match, guesses, review(match, chances), PICTURES, plans.load(data_dir), wanted, facing), encoding="utf-8")
    entry = dict(file=path.name, date=match.date, me=_class(match.my_class), opp=_class(match.opp_class),
                 result=match.result, turns=match.turns, made=_made_by(), source=source or Path(match.source).name)
    entries = [m for m in review_list(data_dir) if m["file"] != path.name] + [entry]
    entries.sort(key=lambda m: m["date"], reverse=True)
    _list_file(data_dir).write_text("window.MATCHES = " + _json(entries) + ";\n", encoding="utf-8")
    return path


def have_review(data_dir, source):
    """The page made from this saved file by this version of the program, if there is one."""
    return next((Path(data_dir) / "reviews" / m["file"] for m in review_list(data_dir)
                 if m.get("source") == source and m.get("made") == _made_by()), None)


def save_rating_page(matches, data_dir, per_kind=5):
    """One page with notes of every kind from many matches (newest first), to be rated in one go.

    Taking whole matches would show the most common kind again and again and the rare ones never."""
    from .review import review
    count, items, pictures, names = {}, [], set(), {}
    for m in matches:
        if all(count.get(k, 0) >= per_kind for k in ("trade", "answer", "mana", "risk", "order", "key")):
            break
        chosen = []
        for n in review(m, knowledge(m, data_dir, guess=False)[1]):
            # At most one note of a kind per match, so that they come from different matches.
            if count.get(n.kind, 0) < per_kind and n.kind not in {c.kind for c in chosen}:
                count[n.kind] = count.get(n.kind, 0) + 1
                chosen.append(n)
        if chosen:
            page = save_review(m, data_dir).name
            nice = lambda c: {"DEATHKNIGHT": "Death Knight", "DEMONHUNTER": "Demon Hunter"}.get(c, str(c).title())
            title = f"{nice(m.my_class)} against {nice(m.opp_class)}, {m.result.lower()}, {m.date}"
            items += [dict(vars(n), date=m.date, match=title, page=page, film=film(m, n.turn), at=moment(n, film(m, n.turn)))
                      for n in chosen]
            pictures |= card_ids(m)
            names = {**card_map(m), **names}
    style = re.search(r"<style>.*?</style>", (ASSETS / "report.html").read_text(encoding="utf-8"), re.S).group()
    page = (ASSETS / "rate.html").read_text(encoding="utf-8").replace("{{style}}", _with_fonts(style))
    page = page.replace("{{board}}", (ASSETS / "board.html").read_text(encoding="utf-8")).replace("{{art}}", PICTURES)
    path = Path(data_dir) / "reviews" / "rate.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page.replace("{{data}}", _json({"notes": items, "cards": names})), encoding="utf-8")
    return path, len(items), pictures
