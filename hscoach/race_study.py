"""Is "who kills whom first" really what decides a turn? Asked to every saved match.

The rule in race.py was found on 147 matches, so those can't prove it. This runs the same question over the whole
archive, once for the older and once for the newer half of the matches. Whole matches are resampled for the interval,
because the turns of one match are not independent.
"""
import random
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import matchup, plans, sources
from .match import parse
from .race import THREAT, verdict
from .review import BOARD, CLEAR, CLEAR_AT_ONCE, HIT, SAVE, half_turns
from .trades import better_trades

REACH = {"ROGUE", "MAGE", "HUNTER", "DEMONHUNTER"}         # known for damage from the hand

GROUPS = [
    # title, which turns
    ("Threat of 3 turns or less, big play, answered it", lambda r: r["threat"] and r["big"] and r["did"] == "answered"),
    ("Threat of 3 turns or less, big play, left it", lambda r: r["threat"] and r["big"] and r["did"] == "stood"),
    ("Threat of 3 turns or less, small play, answered it", lambda r: r["threat"] and not r["big"] and r["did"] == "answered"),
    ("Threat of 3 turns or less, small play, left it", lambda r: r["threat"] and not r["big"] and r["did"] == "stood"),
    ("No threat, big play that moved the race", lambda r: not r["threat"] and r["big"] and r["moved"]),
    ("No threat, big play that did not", lambda r: not r["threat"] and r["big"] and not r["moved"]),
    ("I kill next turn, they do not", lambda r: r["race"][0] == 1 and r["race"][1] > 1),
    ("My health 15 to 21 against Rogue, Mage, Hunter, DH", lambda r: r["reach"] and 15 <= r["health"] <= 21),
    ("My health 1 to 14 against Rogue, Mage, Hunter, DH", lambda r: r["reach"] and r["health"] < 15),
    ("My health 15 to 21 against other classes", lambda r: r["reach"] is False and 15 <= r["health"] <= 21),
    ("My health 1 to 14 against other classes", lambda r: r["reach"] is False and r["health"] < 15),
    ("Turn 6 to 9, 1 or more cards ahead in hand", lambda r: 6 <= r["turn"] <= 9 and r["cards"] >= 1),
    ("Turn 6 to 9, 1 or more cards behind", lambda r: 6 <= r["turn"] <= 9 and r["cards"] <= -1),
    ("Turn 3 to 5, board 8 or more behind", lambda r: 3 <= r["turn"] <= 5 and r["board"] <= -8),
    ("Turn 3 to 5, board 8 or more ahead", lambda r: 3 <= r["turn"] <= 5 and r["board"] >= 8),
]


def rows_of(match):
    """One row per turn of either player, told from the side of the one who took it. The winning blow itself is left
    out: it always belongs to the winner and would only flatter the big plays."""
    out = []
    for h in half_turns(match):
        (kill0, die0), (kill1, die1) = h["race"]
        if not kill1 or not die1:
            continue
        big = (h["hit"] >= HIT or h["removed"] >= CLEAR or max((c[0] for c in h["clears"]), default=0) >= CLEAR_AT_ONCE
               or h["gained"] >= SAVE or h["board"][1] - h["board"][0] >= BOARD)
        out.append(dict(match=match.source, date=match.date, turn=h["turn"], won=(match.result == "WON") == h["mine"], big=big,
                        race=h["race"][1], health=h["own"][1],
                        reach=match.opp_class in REACH if h["mine"] else None, threat=die0 <= THREAT, did=verdict(*h["race"]), moved=die1 - die0 >= 2 or kill0 - kill1 >= 2,
                        cards=h["hands"][0] - h["hands"][1], board=h["boards"][0] - h["boards"][1]))
    return out


def _both(m):
    halves = half_turns(m)
    return plans.entry(m, halves), matchup.entry(m, halves)


def _one(path):
    try:
        m = parse(sources.read_replay(path))
        if m.game_type not in ("RANKED", "CASUAL") or m.result not in ("WON", "LOST"):
            return None
        return (m.date, m.opp_class, m.turns, m.result), rows_of(m), [(m.date, m.result, *t[:3], t[4]) for t in better_trades(m)], _both(m)
    except Exception:           # a damaged or unfinished log
        return None


def rate(rows, n=1000):
    """(share won, low, high, matches)"""
    by = {}
    for r in rows:
        w = by.setdefault(r["match"], [0, 0])
        w[0] += r["won"]
        w[1] += 1
    pairs, rng, tries = list(by.values()), random.Random(0), []
    for _ in range(n):
        some = rng.choices(pairs, k=len(pairs))
        tries.append(sum(w for w, _ in some) / sum(k for _, k in some))
    tries.sort()
    return sum(r["won"] for r in rows) / len(rows), tries[int(.025 * n)], tries[int(.975 * n)], len(pairs)


def report(rows, trades, matches):
    out = [f"{matches} matches, {len(rows)} turns of both players", "",
           f"{'After a turn like this, that player won':<54}{'share':>6}  {'95% interval':>13}  {'turns':>6}  older / newer half"]
    dates = sorted({(r["date"], r["match"]) for r in rows})
    middle = dates[len(dates) // 2][0] if dates else ""
    for title, belongs in GROUPS:
        found = [r for r in rows if belongs(r)]
        if len({r["match"] for r in found}) < 10:
            out.append(f"{title:<54}  too few matches")
            continue
        share, low, high, _ = rate(found)
        halves = [[r["won"] for r in found if (r["date"] < middle) == old] for old in (True, False)]
        both = " / ".join(f"{sum(h) / len(h):.0%}" if h else "-" for h in halves)
        out.append(f"{title:<54}{share:>6.0%}  {f'{low:.0%} to {high:.0%}':>13}  {len(found):>6}  {both}")
    out += ["", f"Trades of mine that could have been better in every way: {len(trades)}"]
    out += [f"  {date} {result.lower()}, turn {turn}: " + (f"{saved} more kept " if saved else "") + (f"{killed} more killed " if killed else "")
            + "with " + "; ".join(f"{a} into {t}" for a, t in line) for date, result, turn, saved, killed, line in trades[:25]]
    return "\n".join(out)


def run(replay_dir, data_dir=None, workers=None, progress=print):
    files = sources.replay_files(replay_dir, data_dir)
    seen, rows, trades, played = set(), [], [], []
    with ProcessPoolExecutor(workers) as pool:
        for i, found in enumerate(pool.map(_one, files, chunksize=4), 1):
            if found and (found[0][0][:13], *found[0][1:]) not in seen:       # the same match can be in both folders
                seen.add((found[0][0][:13], *found[0][1:]))
                rows += found[1]
                trades += found[2]
                played.append(found[3])
            if i % 100 == 0:
                progress(f"{i}/{len(files)} matches read")
    faced, played = [b for _, b in played if b], [a for a, _ in played if a]
    if data_dir:
        matchup.remember(data_dir, faced)
        plans.remember(data_dir, played)
    return report(rows, trades, len(seen)) + "\n" + plans.table([e for _, e in played])
