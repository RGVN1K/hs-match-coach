"""Many matches -> three CSV files. This is the training data for deck prediction.

matches.csv         one row per match
opponent_cards.csv  one row per card that was in the opponent's STARTING deck,
                    with the turn we saw it and the turn they drew it
mulligans.csv       every opening-hand card and whether it was kept, for both players
                    (an opponent card has no name unless it was revealed later)
Player names are never written: a match is identified by a hash of its file name.
"""
import csv
import hashlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import cards, sources
from .match import MatchError, parse


def match_id(source):
    return hashlib.sha1(source.encode("utf-8")).hexdigest()[:12]


def _one(path):
    try:
        m = parse(sources.read_replay(path))
    except (MatchError, OSError, KeyError, ValueError) as e:
        return None, f"{type(e).__name__}: {e}"
    except Exception as e:          # e.g. a damaged zip; count it, don't stop the run
        return None, f"{type(e).__name__}: {e}"
    mid = match_id(m.source)
    row = [mid, m.date, m.format, m.game_type, m.my_class, m.opp_class,
           int(m.going_first), m.result, m.turns]
    seen = [[mid, c.turn_seen, c.turn_drawn, c.origin, c.card_id, cards.card_name(c.card_id)]
            for c in m.opp_deck_seen]
    mull = [[mid, "me" if c.mine else "opponent", c.card_id,
             cards.card_name(c.card_id) if c.card_id else "", int(c.kept)] for c in m.mulligan]
    return (row, seen, mull), None


def build(replay_dir, out_dir, workers=None, progress=print):
    files = sorted(Path(replay_dir).glob("*.hdtreplay"))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, seen, mull, errors = [], [], [], {}
    with ProcessPoolExecutor(workers) as pool:
        for i, (ok, error) in enumerate(pool.map(_one, files, chunksize=4), 1):
            if ok:
                rows.append(ok[0])
                seen += ok[1]
                mull += ok[2]
            else:
                errors[error] = errors.get(error, 0) + 1
            if i % 100 == 0:
                progress(f"{i}/{len(files)} replays read")
    rows.sort(key=lambda r: r[1])
    _write(out_dir / "matches.csv",
           ["match_id", "date", "format", "game_type", "my_class", "opp_class",
            "going_first", "result", "turns"], rows)
    _write(out_dir / "opponent_cards.csv",
           ["match_id", "turn_seen", "turn_drawn", "origin", "card_id", "card"], seen)
    _write(out_dir / "mulligans.csv", ["match_id", "side", "card_id", "card", "kept"], mull)
    return len(files), len(rows), errors


def _write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
