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
from .decklists import COVERED, DeckFile, archetype_check, as_past_decks, fit, what_to_copy
from .predict import UNFAMILIAR, Predictor, Timing, chance_to_appear, history, load_decks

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
MIN_FRESH = 10         # the newest matches are shown earlier, with their wide intervals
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


def clear_check(decks, start, end):
    """Does "board clear next turn: X%" come true X% of the time? See attention.py."""
    from .attention import board_clear, is_clear
    from .cards import collectible_costs
    model, costs, bins = Predictor(), collectible_costs(), {}
    for d in (d for d in decks if start <= d.date < end):
        past = history(decks, d.opp_class, d.date)
        if len(past) < MIN_HISTORY:
            continue
        timing = Timing([x for x in decks if x.date < d.date], costs)
        for t in range(1, min(d.turns, 10)):
            seen = {c for c, x in d.first_seen.items() if x <= t}
            chances = {c: chance_to_appear(p) * timing.next_turn(c, t)
                       for c, p in model.predict(past, seen, d.date).items() if c in costs}
            found = board_clear(chances)
            if found:
                b = bins.setdefault(min(int(found[0] * 10), 3), [0, 0, 0.0])
                b[0] += 1
                b[1] += any(is_clear(c) and x == t + 1 for c, x in d.first_seen.items())
                b[2] += found[0]
    lines = ["   board clear next turn, from their cards alone, said vs came:"]
    for k, (n, came, said) in sorted(bins.items()):
        if n >= 10:
            lines.append(f"     said {said / n:4.0%} on average ({n:>4} times)   came {came / n:4.0%}")
    return lines


def by_fit(decks, lists, fmt, without, with_lists):
    """Do the lists help more when one of them looks like the opponent's deck?

    The fit is measured on every card seen in the match, so this explains the result afterwards. It is
    not known in advance."""
    real, share = collectible_names(), {}
    for d in decks:
        same = [x for x in lists if x.format == fmt and x.hero_class == d.opp_class]
        share[d.match_id] = fit([c for c in d.first_seen if c in real], same)[0]
    out = []
    for title, low, high in ((f"a list fits {0.9:.0%} or more", .9, 2), (f"{COVERED:.0%} to 90%", COVERED, .9),
                             (f"less than {COVERED:.0%}", -1, COVERED)):
        a, b = ([r for r in rows if low <= share[r["match"]] < high] for rows in (without, with_lists))
        if a and b:
            out.append(f"     {title:<26} {len({r['match'] for r in a}):>3} matches   "
                       f"{rate(a):4.0%} without, {rate(b):4.0%} with")
    return out


def run(data_dir):
    out, saved = [], []
    cache = {}
    for title, fmt, history_start, start, end in PERIODS:
        if fmt not in cache:
            cache[fmt] = load_decks(data_dir, fmt)
        decks = [d for d in cache[fmt] if d.date >= history_start]
        rows = collect(decks, start, end, collectible_names())
        lists = as_past_decks(DeckFile(data_dir).load(days=None), fmt, decks)
        played = len({r["match"] for r in rows})
        small = start == FRESH_START and MIN_FRESH <= played < MIN_MATCHES
        if played < MIN_MATCHES and not small:
            out += [f"== {title}: {played} so far. Shown from {MIN_MATCHES} on; a result from "
                    "a handful of matches would be noise.", ""]
            continue
        out += _section(title + (" (few matches: read the intervals)" if small else ""), rows)
        out[-1:] = clear_check(decks, start, end) + [""]
        if lists:                       # every list only for matches after the day it was published or copied
            first = min(d.date for d in lists)
            when = {d.match_id: d.date for d in decks}
            best = [r for r in rows if r["method"] == BEST and when.get(r["match"], first) >= first]
            more = [r for r in collect(decks, max(start, first), end, collectible_names(), lists=lists)
                    if r["method"] == BEST]
            same = {r["match"] for r in best} & {r["match"] for r in more}
            best, more = [r for r in best if r["match"] in same], [r for r in more if r["match"] in same]
            if same:
                lo, hi = interval(more, best)
                out[-1:] = [f"   {len(same)} matches with the deck lists of that day: {rate(best):.1%} without them,"
                            f" {rate(more):.1%} with them, {100 * (rate(more) - rate(best)):+.1f} points"
                            f"   ({100 * lo:+.1f} to {100 * hi:+.1f})", ""]
            if same and start == FRESH_START:
                now = DeckFile(data_dir).load()
                out[-1:] = [*by_fit(decks, now, fmt, best, more),
                            *archetype_check([d for d in decks if d.date >= start], as_past_decks(now, fmt, decks)), ""]
        saved += [dict(period=title, **r) for r in rows]
    lists = DeckFile(data_dir).load()
    if lists and "STANDARD" in cache:
        out.append(what_to_copy(cache["STANDARD"], lists))
    if saved:
        with open(Path(data_dir) / "evaluation.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, saved[0].keys())
            w.writeheader()
            w.writerows(saved)
    return "\n".join(out)
