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
from datetime import datetime
from pathlib import Path

from . import cards, sources
from .match import parse


TABLES = (
    ("matches.csv", ["match_id", "date", "format", "game_type", "my_class", "opp_class",
                     "going_first", "result", "turns"]),
    ("opponent_cards.csv", ["match_id", "turn_seen", "turn_drawn", "origin", "card_id", "card"]),
    ("mulligans.csv", ["match_id", "side", "card_id", "card", "kept"]),
)


def match_id(source):
    return hashlib.sha1(source.encode("utf-8")).hexdigest()[:12]


def _rows(m):
    mid = match_id(m.source)
    row = [mid, m.date, m.format, m.game_type, m.my_class, m.opp_class,
           int(m.going_first), m.result, m.turns]
    seen = [[mid, c.turn_seen, c.turn_drawn, c.origin, c.card_id, cards.card_name(c.card_id)]
            for c in m.opp_deck_seen]
    mull = [[mid, "me" if c.mine else "opponent", c.card_id,
             cards.card_name(c.card_id) if c.card_id else "", int(c.kept)] for c in m.mulligan]
    return row, seen, mull


def _one(path):
    try:
        return _rows(parse(sources.read_replay(path))), None
    except Exception as e:          # e.g. a damaged zip; count it, don't stop the run
        return None, f"{type(e).__name__}: {e}"


def same_match(a, b):
    """Is this one match that two programs saved? `a`, `b` = what _rows returns.

    Their clocks differ by the length of the match, so compare what happened: the result, and
    every card the opponent showed with its turn."""
    (x, cards_x, _), (y, cards_y, _) = a, b
    if [str(v) for v in x[2:]] != [str(v) for v in y[2:]]:
        return False
    apart = datetime.strptime(x[1], "%Y-%m-%d %H:%M") - datetime.strptime(y[1], "%Y-%m-%d %H:%M")
    shown = lambda rows: sorted((str(r[1]), r[4]) for r in rows)
    return abs(apart.total_seconds()) < 2 * 3600 and shown(cards_x) == shown(cards_y)


def build(replay_dir, out_dir, workers=None, progress=print):
    out_dir = Path(out_dir)
    files = sources.replay_files(replay_dir, out_dir)       # before anything is written: a wrong folder must not empty the tables
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, seen, mull, errors, replays = [], [], [], {}, []
    with ProcessPoolExecutor(workers) as pool:
        for i, (ok, error) in enumerate(pool.map(_one, files, chunksize=4), 1):
            if ok and files[i - 1].suffix == ".zip" and any(same_match(ok, r) for r in replays):
                ok, error = None, "saved twice, by HDT and by the live panels"
            if ok:
                replays.append(ok)
                rows.append(ok[0])
                seen += ok[1]
                mull += ok[2]
            else:
                errors[error] = errors.get(error, 0) + 1
            if i % 100 == 0:
                progress(f"{i}/{len(files)} matches read")
    rows.sort(key=lambda r: r[1])
    for (name, header), content in zip(TABLES, (rows, seen, mull)):
        _write(out_dir / name, header, content)
    return len(files), len(rows), errors


def add(match, out_dir):
    """Append one match to the CSV files. False if it is in there already."""
    out_dir, new = Path(out_dir), _rows(match)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / name for name, _ in TABLES]
    if paths[0].exists():
        old, shown = _read(paths[0]), None
        for row in old:
            if row[0] == new[0][0]:
                return False
            if [str(v) for v in new[0][2:]] == row[2:]:         # might be the same match
                shown = shown or _read(paths[1])
                if same_match(new, (row, [r for r in shown if r[0] == row[0]], None)):
                    return False
    for path, (_, header) in zip(paths, TABLES):
        if not path.exists():
            _write(path, header, [])
    # Open all three before writing any: if one is locked by Excel, nothing is half added.
    files = []
    try:
        for path in paths:
            files.append(open(path, "a", newline="", encoding="utf-8"))
        for f, lines in zip(files, ([new[0]], *new[1:])):
            csv.writer(f).writerows(lines)
    finally:
        for f in files:
            f.close()
    return True


def _read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.reader(f))[1:]


def _write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
