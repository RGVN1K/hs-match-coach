"""Questions about enemy turns, answered from turns.csv.

The ideas come from someone who plays the game; here each one gets the same test:

  1. Matches are put in order of time and cut into five blocks. A block is always predicted
     from the blocks BEFORE it, never from itself or the future.
  2. Two models see the same turns: one without the idea, one with it. Both are fitted the same
     way, so the idea can't get credit for the fitting itself.
  3. Whole matches are resampled for the interval, because turns of one match are not independent.

The rule was fixed before the results were seen: an idea is added only when the whole 95%
interval is on the better side. Otherwise it is closed. Score = Brier: the squared distance
between the chance we said and what happened (0 or 1), so LOWER is better.
"""
import math
import random
from collections import defaultdict
from datetime import datetime

from . import attention, turns
from .cards import collectible_costs
from .evaluate import MIN_HISTORY, SEASON_START
from .predict import Predictor, Timing, chance_to_appear, history, load_decks

BLOCKS = 5
MIN_MATCHES = 50


def clip(x, lo, hi):
    return max(lo, min(hi, x))


def logit(p):
    return math.log(p / (1 - p))


# Every idea = the extra numbers the second model may use. The first round is in the README.
IDEAS = {
    "how many minions I have": lambda r: [min(r["my_minions"], 7) / 2],
    "who is ahead in attack + health": lambda r: [clip(r["my_stats"] - r["opp_stats"], -30, 30) / 10],
    "cards they held 3+ turns": lambda r: [min(r["opp_held3"], 5) / 2],
    "mana they left unused": lambda r: [min(r["opp_unspent"] or 0, 5) / 2],
    "unused mana, apart for 4+ minions": lambda r: [
        min(r["opp_unspent"] or 0, 5) / 2 * (r["opp_minions"] < 4),
        min(r["opp_unspent"] or 0, 5) / 2 * (r["opp_minions"] >= 4)],
}


def base(r):
    """What the warning on screen uses."""
    return attention.clear_features(r["said"], r["turn"], r["my_minions"], r["opp_minions"])


def without_lead(r):
    return base(r)[:3]


def solve(a, b):
    """Solve a small set of linear equations (Gaussian elimination)."""
    n, m = len(b), [row[:] + [y] for row, y in zip(a, b)]
    for i in range(n):
        p = max(range(i, n), key=lambda k: abs(m[k][i]))
        m[i], m[p] = m[p], m[i]
        for k in range(i + 1, n):
            f = m[k][i] / m[i][i]
            m[k] = [x - f * y for x, y in zip(m[k], m[i])]
    out = [0.0] * n
    for i in reversed(range(n)):
        out[i] = (m[i][n] - sum(m[i][j] * out[j] for j in range(i + 1, n))) / m[i][i]
    return out


def chance(w, x):
    return 1 / (1 + math.exp(-clip(sum(a * b for a, b in zip(w, x)), -30, 30)))


def fit(xs, ys, ridge=1.0, steps=12):
    """Logistic regression by Newton's method. `ridge` keeps the weights small; not the first."""
    n = len(xs[0])
    w = [logit(clip(sum(ys) / len(ys), .01, .99))] + [0.0] * (n - 1)
    for _ in range(steps):
        grad = [0.0] + [ridge * v for v in w[1:]]
        curve = [[ridge * (i == j and i > 0) + 1e-9 * (i == j) for j in range(n)] for i in range(n)]
        for x, y in zip(xs, ys):
            p = chance(w, x)
            for i in range(n):
                grad[i] += (p - y) * x[i]
                for j in range(n):
                    curve[i][j] += p * (1 - p) * x[i] * x[j]
        step = solve(curve, grad)
        w = [a - b for a, b in zip(w, step)]
        if max(map(abs, step)) < 1e-6:
            break
    return w


def blocks(rows, n=BLOCKS):
    """Whole matches, oldest first, in n parts."""
    order = sorted({(r["date"], r["match_id"]) for r in rows})
    part = {m: i * n // len(order) for i, (_, m) in enumerate(order)}
    out = [[] for _ in range(n)]
    for r in rows:
        out[part[r["match_id"]]].append(r)
    return out


def walk_forward(rows, features):
    """{id(row): chance} for every row after the first block."""
    parts, out = blocks(rows), {}
    for k in range(1, len(parts)):
        past = [r for part in parts[:k] for r in part]
        w = fit([features(r) for r in past], [r["came"] for r in past])
        out.update((id(r), chance(w, features(r))) for r in parts[k])
    return out


def difference(rows, new, old, n=2000, seed=0):
    """(Brier of new - Brier of old, low, high). Below zero = new is better."""
    by_match = defaultdict(lambda: [0.0, 0])
    for r in rows:
        m = by_match[r["match_id"]]
        m[0] += (new(r) - r["came"]) ** 2 - (old(r) - r["came"]) ** 2
        m[1] += 1
    pairs, rng, out = list(by_match.values()), random.Random(seed), []
    for _ in range(n):
        s = rng.choices(pairs, k=len(pairs))
        out.append(sum(d for d, _ in s) / sum(c for _, c in s))
    out.sort()
    return sum(d for d, _ in pairs) / sum(c for _, c in pairs), out[int(.025 * n)], out[int(.975 * n)]


def verdict(high):
    return "ADD" if high < 0 else "CLOSED"


def add_chances(rows, data_dir):
    """What the live panel would have said about a clear, using only matches from before."""
    costs, model, by_match = collectible_costs(), Predictor(), defaultdict(list)
    for r in rows:
        by_match[r["match_id"]].append(r)
    done, extra = [], []
    for fmt in ("STANDARD", "WILD"):
        decks = load_decks(data_dir, fmt)
        for d in decks:
            past = history(decks, d.opp_class, d.date)
            if d.match_id not in by_match or len(past) < MIN_HISTORY:
                continue
            timing = Timing([x for x in decks if x.date < d.date], costs)
            for r in by_match[d.match_id]:
                before = r["turn"] - 1
                seen = d.seen_by(before)
                belief = {c: p for c, p in model.predict(past, seen, d.date).items() if c in costs}
                chances = {c: chance_to_appear(p) * timing.next_turn(c, before) for c, p in belief.items()}
                attacks = [int(a) for a in r["my_attacks"].split()]
                found = attention.board_clear(chances, attacks) if attacks else None
                done.append(dict(r, said=found[0] if found else 0.0, came=int(bool(r["clear"]))))
                # More mana than the turn number gives: does timing by mana find more cards?
                new = {c for c, t in d.first_seen.items() if t == r["turn"] and c in costs}
                if new and r["opp_mana"] > min(r["turn"], 10):
                    at = min(r["opp_mana"], Timing.LAST_TURN) - 1
                    top = lambda turn: set(sorted(belief, key=lambda c: (-belief[c] * timing.next_turn(c, turn), c))[:10])
                    extra.append((d.match_id, len(new), len(new & top(before)), len(new & top(at))))
    return done, extra


def table(title, rows, key):
    n = defaultdict(lambda: [0, 0])
    for r in rows:
        n[key(r)][0] += 1
        n[key(r)][1] += r["came"]
    cells = "   ".join(f"{k}: {c / t:.0%} of {t}" for k, (t, c) in sorted(n.items()))
    return f"     {title:<34} {cells}"


def run(data_dir):
    rows, extra = add_chances(turns.load(data_dir), data_dir)
    rows = [r for r in rows if r["my_minions"]]           # with an empty board there is nothing to clear
    matches = len({r["match_id"] for r in rows})
    if matches < MIN_MATCHES:
        return f"{matches} matches so far. Shown from {MIN_MATCHES} on."
    parts = blocks(rows)
    later = [r for part in parts[1:] for r in part]
    average = {}
    for k in range(1, len(parts)):
        past = [r for part in parts[:k] for r in part]
        average.update((id(r), sum(x["came"] for x in past) / len(past)) for r in parts[k])
    plain, no_lead = walk_forward(rows, base), walk_forward(rows, without_lead)
    show = lambda name, d, word: f"     {name:<36} {d[0]:+.4f}   ({d[1]:+.4f} to {d[2]:+.4f})   {word}"
    out = [f"== Will they clear my board this turn? {matches} matches, {len(rows)} enemy turns, "
           f"{sum(r['came'] for r in rows)} clears", f"   checked on the {len(later)} turns after the first block",
           "", "   what happened:",
           table("my minions - theirs", rows, lambda r: clip(r["my_minions"] - r["opp_minions"], -3, 3)),
           table("cards held 3+ turns", rows, lambda r: min(r["opp_held3"], 4)),
           table("unused mana, their board < 4", [r for r in rows if r["opp_minions"] < 4],
                 lambda r: min(r["opp_unspent"] or 0, 5)),
           table("unused mana, their board 4+", [r for r in rows if r["opp_minions"] >= 4],
                 lambda r: min(r["opp_unspent"] or 0, 5)),
           "", "   the warning against always saying the average (below 0 = better):"]
    for name, part in (("all matches", later),
                       ("Standard 2026", [r for r in later if r["format"] == "STANDARD"
                                          and datetime.strptime(r["date"], "%Y-%m-%d %H:%M") >= SEASON_START])):
        if len({r["match_id"] for r in part}) < 2:
            continue
        d = difference(part, lambda r: r["said"], lambda r: average[id(r)])
        out.append(show(f"their cards only, {name}", d, "PROVEN" if d[2] < 0 else "NOT PROVEN"))
        d = difference(part, lambda r: plain[id(r)], lambda r: average[id(r)])
        out.append(show(f"the warning, {name}", d, "PROVEN" if d[2] < 0 else "NOT PROVEN"))
    d = difference(later, lambda r: plain[id(r)], lambda r: no_lead[id(r)])
    out += ["", "   does \"who has more minions\" still earn its place in the warning?",
            show("with it, against without it", d, "KEEP" if d[2] < 0 else "NOT PROVEN"),
            "", "   each new idea, added to the warning (below 0 = better):"]
    for name, more in IDEAS.items():
        new = walk_forward(rows, lambda r: base(r) + more(r))
        d = difference(later, lambda r: new[id(r)], lambda r: plain[id(r)])
        out.append(show(name, d, verdict(d[2])))
    if extra:
        cards = sum(n for _, n, _, _ in extra)
        by, rng, sums = defaultdict(lambda: [0, 0]), random.Random(0), []
        for m, n, old, new in extra:
            by[m][0] += new - old
            by[m][1] += n
        for _ in range(2000):
            s = rng.choices(list(by.values()), k=len(by))
            sums.append(sum(d for d, _ in s) / sum(n for _, n in s))
        sums.sort()
        old, new = (sum(x[i] for x in extra) / cards for i in (2, 3))
        out += ["", f"== Turns with extra mana (Ysera and others): {len(by)} matches, {cards} new cards",
                f"     in our top 10, timing by turn {old:.1%}, by mana {new:.1%}: {100 * (new - old):+.1f} points"
                f"   ({100 * sums[50]:+.1f} to {100 * sums[1949]:+.1f})   {'ADD' if sums[50] > 0 else 'CLOSED'}"]
    return "\n".join(out)
