"""Many matches -> turns.csv, one row per ENEMY turn: what the table looked like when it began and
whether a board clear came. A match gives one result but about nine turns, so questions about
turns can be answered from far fewer matches.

Only facts go in the file; the questions are asked in study.py. No player names are written.
"""
import csv
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import attention, modes, sources
from .dataset import _read, _rows, match_id, same_match
from .match import parse

FIELDS = ["match_id", "date", "format", "game_type", "my_class", "opp_class", "result", "turn",
          "my_minions", "my_attacks", "my_stats", "opp_minions", "opp_stats", "my_health", "opp_health",
          "my_hand", "opp_hand", "opp_held3", "my_deck", "opp_deck", "opp_mana", "my_unspent",
          "opp_unspent", "opp_minions_played", "clear"]


def rows(m):
    """One dict per enemy turn. `clear` = the board clear they played that could hit my board."""
    out = []
    for t in m.enemy_turns:
        attacks = [a for _, a, _ in t.my_board]
        played = [e.card for e in m.events if e.turn == t.turn and not e.mine and e.kind == "play"]
        clear = next((c for c in played if attention.is_clear(c) and attention.hits(c, attacks)), "")
        out.append(dict(
            match_id=match_id(m.source), date=m.date, format=m.format, game_type=m.game_type,
            my_class=m.my_class, opp_class=m.opp_class, result=m.result, turn=t.turn,
            my_minions=len(t.my_board), my_attacks=" ".join(map(str, attacks)),
            my_stats=sum(a + h for _, a, h in t.my_board),
            opp_minions=len(t.opp_board), opp_stats=sum(a + h for _, a, h in t.opp_board),
            my_health=t.my_health, opp_health=t.opp_health, my_hand=t.my_hand, opp_hand=len(t.opp_hand),
            # Waiting for three of their turns or more; the opening hand arrived on "turn 0".
            opp_held3=sum(t.turn - c.turn >= 3 and c.origin != "coin" for c in t.opp_hand),
            my_deck=t.my_deck, opp_deck=t.opp_deck, opp_mana=t.opp_mana,
            my_unspent="" if t.my_unspent is None else t.my_unspent,
            opp_unspent="" if t.opp_unspent is None else t.opp_unspent,
            opp_minions_played=sum(attention.is_minion(c) for c in played), clear=clear))
    return out


def _one(path):
    try:
        m = parse(sources.read_replay(path))
        return (_rows(m), rows(m) if modes.normal(m.game_type) else []), None
    except Exception as e:          # one damaged file must not stop the run
        return None, f"{type(e).__name__}: {e}"


def build(replay_dir, out_dir, workers=None, progress=print):
    out_dir = Path(out_dir)
    files = sorted(Path(replay_dir).glob("*.hdtreplay")) + sorted((out_dir / "saved").glob("*.zip"))
    if not files:
        raise FileNotFoundError(f"no replays in {replay_dir}")
    # A match saved by both programs has two ids. Use the one that is in matches.csv, or the
    # predictor would not find its cards.
    known = {r[0] for r in _read(out_dir / "matches.csv")} if (out_dir / "matches.csv").exists() else set()
    out, errors, replays, rename, used = [], {}, [], {}, 0
    with ProcessPoolExecutor(workers) as pool:
        for i, (ok, error) in enumerate(pool.map(_one, files, chunksize=4), 1):
            if ok and files[i - 1].suffix == ".zip":
                twin = next((r for r in replays if same_match(ok[0], r)), None)
                if twin:
                    if ok[0][0][0] in known and twin[0][0] not in known:
                        rename[twin[0][0]] = ok[0][0][0]
                    ok, error = None, "saved twice, by HDT and by the live panels"
            if ok:
                replays.append(ok[0])
                out += ok[1]
                used += bool(ok[1])
            else:
                errors[error] = errors.get(error, 0) + 1
            if i % 100 == 0:
                progress(f"{i}/{len(files)} matches read")
    for r in out:
        r["match_id"] = rename.get(r["match_id"], r["match_id"])
    out.sort(key=lambda r: (r["date"], r["match_id"], r["turn"]))
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "turns.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(out)
    return len(files), used, len(out), errors


def load(data_dir):
    text = {"match_id", "date", "format", "game_type", "my_class", "opp_class", "result", "my_attacks", "clear"}
    with open(Path(data_dir) / "turns.csv", encoding="utf-8", newline="") as f:
        return [{k: v if k in text else None if v == "" else int(v) for k, v in r.items()}
                for r in csv.DictReader(f)]
