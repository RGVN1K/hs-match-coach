"""One match as a single HTML file: no internet, no server, just open it.

Python prepares plain data, assets/report.html draws it. The opponent's name is never
written, so a report can be shared.
"""
import base64
import json
import re
from pathlib import Path

from .cards import card_name
from .lethal import missed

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


def _turn(match, turn, snapshot, lethal, guess):
    s = snapshot
    data = {
        "turn": turn,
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
    if lethal:
        hits, before = split_plan(lethal.plan)
        last = [d for d in match.decisions if d.turn == turn][-1]
        data["missed"] = {"damage": lethal.damage, "health": lethal.enemy_health, "hits": hits,
                          "before": before, "secrets": lethal.enemy_secrets,
                          "left": max(last.enemy_health, 0)}
    return data


def to_data(match, guesses=None, notes=()):
    m, guesses = match, guesses or {}
    snapshots = {s.turn: s for s in m.snapshots}     # after a rewind the later one is real
    lethals = {d.turn: d for d in missed(m)}
    return {
        "me": _class(m.my_class), "opp": _class(m.opp_class), "result": m.result,
        "turns": m.turns, "first": m.going_first, "date": m.date, "deck": m.deck_name,
        "mode": f"{m.format} {m.game_type}".title(), "final": list(m.final_health),
        "mulligan": [{"mine": c.mine, "kept": c.kept,
                      "name": card_name(c.card_id) if c.card_id else None} for c in m.mulligan],
        "seen": [{"turn": c.turn_seen, "name": card_name(c.card_id), "drawn": c.turn_drawn,
                  "origin": c.origin} for c in m.opp_deck_seen],
        "notes": [vars(n) for n in notes],
        "rounds": [_turn(m, t, snapshots.get(t), lethals.get(t), guesses.get(t))
                   for t in range(1, m.turns + 1)],
    }


def render_html(match, guesses=None, notes=()):
    page = (ASSETS / "report.html").read_text(encoding="utf-8")
    for weight in ("400", "600"):
        font = base64.b64encode((ASSETS / f"barlow-{weight}.woff2").read_bytes()).decode()
        page = page.replace(f"{{{{font{weight}}}}}", font)
    # "</" inside a card name must not be able to close the script tag.
    data = json.dumps(to_data(match, guesses, notes), ensure_ascii=False).replace("</", "<\\/")
    return page.replace("{{data}}", data)


def knowledge(match, data_dir):
    """(guesses per turn, chance of a clear per turn) from older matches and saved deck lists."""
    from . import decklists, predict
    from .report import guess_by_turn
    from .review import clear_chances
    if not (Path(data_dir) / "matches.csv").exists() or match.format not in ("STANDARD", "WILD"):
        return None, {}
    past = predict.load_decks(data_dir, match.format)
    lists = decklists.as_past_decks(decklists.DeckFile(data_dir).load(), match.format, past)
    # The guesses are measured on Standard only, so only those are shown.
    guesses = guess_by_turn(match, past, lists=lists) if match.format == "STANDARD" else None
    return guesses, clear_chances(match, past, lists)


def save_review(match, data_dir):
    """Write the review of a finished match to <data>/reviews and return its path."""
    from .review import review
    guesses, chances = knowledge(match, data_dir)
    path = Path(data_dir) / "reviews" / f"{re.sub('[^0-9]+', '-', match.date)}_{match.my_class}_vs_{match.opp_class}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(match, guesses, review(match, chances)), encoding="utf-8")
    return path
