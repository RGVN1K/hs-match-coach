"""How good are the guesses? Replays history in order, like it really happened.

For every match we hide the future, predict after each turn, then check. Only EARLIER
matches are used as knowledge, so the model can never peek at decks that came later.

Main question: of the new cards the opponent reveals NEXT turn, how many were in our
top 10 list? (Cards that stay hidden all game can't be checked, so we don't score them.)

A test set only stays honest while it is not used to make choices:
  June-July 2026 Standard   used for every choice, so its score proves nothing
  August-15 Dec 2026        scored the first version once, then this one. Nothing was tuned on it
  Sep 2024-Apr 2025 Wild    another format, first touched after this version was final
  from 16 Dec 2026          matches that did not exist yet when the model was written
"""
import csv
import random
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .cards import collectible_costs
from .decklists import DeckFile, as_past_decks
from .predict import UNFAMILIAR, Predictor, Timing, history, load_decks

SEASON_START = datetime(2026, 1, 1)     # older matches are from a different card pool
TEST_START = datetime(2026, 8, 1)
FRESH_START = datetime(2026, 12, 16)
PERIODS = [
    # title, format, history starts, test starts, test ends
    ("Standard, Aug-Dec 2026", "STANDARD", SEASON_START, TEST_START, FRESH_START),
    ("Wild, Sep 2024-Apr 2025", "WILD", datetime(2024, 9, 1), datetime(2024, 9, 1), datetime(2025, 6, 1)),
    ("Standard, fresh matches", "STANDARD", SEASON_START, FRESH_START, datetime(2100, 1, 1)),
]
MIN_HISTORY = 5
MIN_MATCHES = 50
METHODS = ("class average", "nearest deck", "bayes", "bayes + timing")
BEST = METHODS[-1]


def collectible_names():
    """Score only real deck choices. Seeing one piece of a multi-card package makes its
    other pieces certain; counting those free points would flatter the model."""
    return set(collectible_costs())


def rank(method, model, past, seen, now, timing=None, turn=0):
    if method.startswith("bayes"):
        scores = model.predict(past, seen, now)
        if method == BEST:
            scores = {c: p * timing.next_turn(c, turn) for c, p in scores.items()}
    else:
        scores = {c: p for c, p in model.popularity(past, now).items() if c not in seen}
        if method == "nearest deck":
            closest = max(past, key=lambda d: (len(seen & d.first_seen.keys()), d.date))
            scores = {c: p + (c in closest.first_seen) for c, p in scores.items()}
    return sorted(scores, key=lambda c: (-scores[c], c))


def collect(decks, start, end, real_cards, model=None, top=10, last_turn=8, costs=None, lists=()):
    """One row per (match, turn, method): how many new cards came, how many we had listed."""
    model = model or Predictor()
    costs = collectible_costs() if costs is None else costs
    rows = []
    for d in decks:
        if not start <= d.date < end:
            continue
        past = history(decks, d.opp_class, d.date) + history(lists, d.opp_class, d.date)
        if len(past) < MIN_HISTORY:
            continue
        timing = Timing([x for x in decks if x.date < d.date], costs)
        known = {c for p in past for c in p.first_seen}
        for turn in range(1, last_turn + 1):
            new = {c for c, t in d.first_seen.items() if t == turn + 1 and c in real_cards}
            if not new:
                continue
            seen = d.seen_by(turn)
            unfamiliar = model.unfamiliar(past, seen, d.date) > UNFAMILIAR
            for method in METHODS:
                order = rank(method, model, past, seen, d.date, timing, turn)
                guess = set([c for c in order if c in real_cards][:top])
                rows.append(dict(match=d.match_id, opp_class=d.opp_class, turn=turn,
                                 method=method, new=len(new), hits=len(new & guess),
                                 known=len(new & known), unfamiliar=int(unfamiliar)))
    return rows


def rate(rows, key="hits"):
    total = sum(r["new"] for r in rows)
    return sum(r[key] for r in rows) / total if total else float("nan")


def interval(rows, baseline=None, n=2000, seed=0):
    """95% bootstrap interval of the hit rate, or of its lead over `baseline`.

    Whole matches are resampled: turns of one match are not independent, and treating them
    as such would make us look more certain than we are.
    """
    by_match = defaultdict(lambda: [0, 0])
    for r in rows:
        by_match[r["match"]][0] += r["hits"]
        by_match[r["match"]][1] += r["new"]
    for r in baseline or []:
        by_match[r["match"]][0] -= r["hits"]
    pairs, rng = list(by_match.values()), random.Random(seed)
    out = []
    for _ in range(n):
        s = rng.choices(pairs, k=len(pairs))
        out.append(sum(h for h, _ in s) / sum(t for _, t in s))
    out.sort()
    return out[int(.025 * n)], out[int(.975 * n)]


def _section(title, rows):
    by = {m: [r for r in rows if r["method"] == m] for m in METHODS}
    best = by[BEST]
    out = [f"== {title}: {len({r['match'] for r in rows})} matches, "
           f"{sum(r['new'] for r in best)} new cards",
           "   in our top 10 the turn before they came:"]
    for m in METHODS:
        lo, hi = interval(by[m])
        out.append(f"     {m:<15} {rate(by[m]):6.1%}   (95% interval {lo:.0%} - {hi:.0%})")
    for m in METHODS[:-1]:
        lo, hi = interval(best, by[m])
        out.append(f"   lead over {m:<14} {100 * (rate(best) - rate(by[m])):+5.1f} points"
                   f"   ({100 * lo:+.1f} to {100 * hi:+.1f})")
    yes = [r for r in best if r["unfamiliar"]]
    no = [r for r in best if not r["unfamiliar"]]
    if yes:
        out.append(f"   deck recognised: {rate(no):.0%} of {sum(r['new'] for r in no)} cards"
                   f"   |   not recognised: {rate(yes):.0%} of {sum(r['new'] for r in yes)} cards")
    out.append(f"   best possible with this history: {rate(best, 'known'):.0%}")
    return out + [""]


def run(data_dir):
    out, saved = [], []
    cache = {}
    for title, fmt, history_start, start, end in PERIODS:
        if fmt not in cache:
            cache[fmt] = load_decks(data_dir, fmt)
        decks = [d for d in cache[fmt] if d.date >= history_start]
        rows = collect(decks, start, end, collectible_names())
        lists = as_past_decks(DeckFile(data_dir).load(), fmt, decks)
        played = len({r["match"] for r in rows})
        if played < MIN_MATCHES:
            out += [f"== {title}: {played} so far. Shown from {MIN_MATCHES} on; a result from "
                    "a handful of matches would be noise.", ""]
            continue
        out += _section(title, rows)
        if start == FRESH_START and lists:      # older matches can't use lists from today
            best = [r for r in rows if r["method"] == BEST]
            more = [r for r in collect(decks, start, end, collectible_names(), lists=lists) if r["method"] == BEST]
            same = {r["match"] for r in best}
            more = [r for r in more if r["match"] in same]
            lo, hi = interval(more, best)
            out[-1:] = [f"   with deck lists: {rate(more):.1%}, {100 * (rate(more) - rate(best)):+.1f} points"
                        f"   ({100 * lo:+.1f} to {100 * hi:+.1f})", ""]
        saved += [dict(period=title, **r) for r in rows]
    if saved:
        with open(Path(data_dir) / "evaluation.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, saved[0].keys())
            w.writeheader()
            w.writerows(saved)
    return "\n".join(out)
