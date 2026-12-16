"""How good are the guesses? Replays history in order, like it really happened.

For every match we hide the future, predict after each turn, then check. Only EARLIER
matches are used as knowledge, so the model can never peek at decks that came later.

Main question: of the new cards the opponent reveals NEXT turn, how many were in our
top 10 list? (Cards that stay hidden all game can't be checked, so we don't score them.)

Settings were chosen on June-July 2026. The test period starts on 1 August 2026.
"""
import csv
import random
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .predict import Predictor, history, load_decks

TEST_START = datetime(2026, 8, 1)
SEASON_START = datetime(2026, 1, 1)     # older matches are from a different card pool
MIN_HISTORY = 5
METHODS = ("class average", "nearest deck", "bayes")


def collectible_names():
    """Score only real deck choices. Seeing one piece of a multi-card package makes its
    other pieces certain; counting those free points would flatter the model."""
    from hearthstone import cardxml
    db, _ = cardxml.load()
    return {c.name for c in db.values() if c.collectible}


def rank(method, model, past, seen, now):
    if method == "bayes":
        scores = model.predict(past, seen, now)
    else:
        scores = {c: p for c, p in model.popularity(past, now).items() if c not in seen}
        if method == "nearest deck":
            closest = max(past, key=lambda d: (len(seen & d.first_seen.keys()), d.date))
            scores = {c: p + (c in closest.first_seen) for c, p in scores.items()}
    return sorted(scores, key=lambda c: (-scores[c], c))


def collect(decks, start, end, real_cards, model=None, top=10, last_turn=8):
    """One row per (match, turn, method): how many new cards came, how many we had listed."""
    model = model or Predictor()
    rows = []
    for d in decks:
        if not start <= d.date < end:
            continue
        past = history(decks, d.opp_class, d.date)
        if len(past) < MIN_HISTORY:
            continue
        for turn in range(1, last_turn + 1):
            new = {c for c, t in d.first_seen.items() if t == turn + 1 and c in real_cards}
            if not new:
                continue
            known = {c for p in past for c in p.first_seen}
            for method in METHODS:
                order = rank(method, model, past, d.seen_by(turn), d.date)
                guess = set([c for c in order if c in real_cards][:top])
                rows.append(dict(match=d.match_id, opp_class=d.opp_class, turn=turn,
                                 method=method, new=len(new), hits=len(new & guess),
                                 known=len(new & known)))
    return rows


def rate(rows, key="hits"):
    total = sum(r["new"] for r in rows)
    return sum(r[key] for r in rows) / total if total else float("nan")


def interval(rows, n=2000, seed=0):
    """95% bootstrap interval. Whole matches are resampled: turns of one match are not
    independent, and treating them as such would make us look more certain than we are."""
    by_match = defaultdict(lambda: [0, 0])
    for r in rows:
        by_match[r["match"]][0] += r["hits"]
        by_match[r["match"]][1] += r["new"]
    pairs, rng = list(by_match.values()), random.Random(seed)
    out = []
    for _ in range(n):
        s = rng.choices(pairs, k=len(pairs))
        out.append(sum(h for h, _ in s) / sum(t for _, t in s))
    out.sort()
    return out[int(.025 * n)], out[int(.975 * n)]


def run(data_dir):
    decks = [d for d in load_decks(data_dir) if d.date >= SEASON_START]
    rows = collect(decks, TEST_START, datetime(2100, 1, 1), collectible_names())
    if not rows:
        return "Not enough matches after the test date."
    out = [f"Test period: from {TEST_START:%Y-%m-%d}, {len({r['match'] for r in rows})} matches",
           "", "New cards next turn that were in our top 10:"]
    for m in METHODS:
        sub = [r for r in rows if r["method"] == m]
        lo, hi = interval(sub)
        out.append(f"  {m:<14} {rate(sub):6.1%}   (95% interval {lo:.0%} - {hi:.0%})")
    bayes = [r for r in rows if r["method"] == "bayes"]
    out += ["", f"Best possible with this history: {rate(bayes, 'known'):.1%} "
                "(the rest were never seen from that class before)", "",
            "After turn   class average   bayes   new cards"]
    for t in sorted({r["turn"] for r in rows}):
        a = [r for r in rows if r["turn"] == t and r["method"] == "class average"]
        b = [r for r in bayes if r["turn"] == t]
        out.append(f"{t:>10} {rate(a):>15.0%} {rate(b):>7.0%} {sum(r['new'] for r in b):>11}")
    out += ["", "Opponent      class average   bayes   new cards   past decks at the end"]
    for c in sorted({r["opp_class"] for r in rows}):
        a = [r for r in rows if r["opp_class"] == c and r["method"] == "class average"]
        b = [r for r in bayes if r["opp_class"] == c]
        n = sum(d.opp_class == c for d in decks)
        out.append(f"{c:<12} {rate(a):>14.0%} {rate(b):>7.0%} {sum(r['new'] for r in b):>11} {n:>12}")
    with open(Path(data_dir) / "evaluation.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    return "\n".join(out)
