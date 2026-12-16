"""Look for missed lethals in every saved match."""
import csv
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import sources
from .dataset import match_id
from .lethal import missed
from .match import parse


def _one(path):
    try:
        m = parse(sources.read_replay(path))
    except Exception as e:       # one damaged file must not stop the scan
        return None, f"{type(e).__name__}: {e}"
    rows = [dict(match_id=match_id(m.source), date=m.date, format=m.format, my_class=m.my_class,
                 opp_class=m.opp_class, result=m.result, turn=d.turn, last_turn=m.turns,
                 damage=d.damage, enemy_health=d.enemy_health, enemy_secrets=d.enemy_secrets,
                 plan=" | ".join(d.plan)) for d in missed(m)]
    last = [d for d in m.decisions if d.turn == m.turns]
    won = m.won_on_my_turn and bool(last)
    return dict(rows=rows, checks=m.damage_checks, won=won, my_class=m.my_class,
                seen=won and any(d.lethal for d in last), turns=len({d.turn for d in m.decisions})), None


def run(replay_dir, out_dir, workers=None, progress=print):
    files = sorted(Path(replay_dir).glob("*.hdtreplay"))
    rows, checks, stats, skipped = [], [], Counter(), 0
    with ProcessPoolExecutor(workers) as pool:
        for i, (r, error) in enumerate(pool.map(_one, files, chunksize=4), 1):
            if error:
                skipped += 1
            else:
                rows += r["rows"]
                checks += r["checks"]
                stats.update(matches=1, turns=r["turns"], won=r["won"], seen=r["seen"])
            if i % 100 == 0:
                progress(f"{i}/{len(files)} replays read")
    rows.sort(key=lambda r: r["date"])
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fields = ["match_id", "date", "format", "my_class", "opp_class", "result", "turn", "last_turn",
              "damage", "enemy_health", "enemy_secrets", "plan"]
    with open(out_dir / "missed_lethals.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fields)
        w.writeheader()
        w.writerows(rows)
    with open(out_dir / "damage_checks.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["action", "predicted", "real", "times"])
        w.writerows([*k, n] for k, n in Counter(checks).most_common() if k[1] != k[2])
    exact = sum(p == real for _, p, real in checks)
    over = sum(p > real for _, p, real in checks)
    games = len({r["match_id"] for r in rows})
    lost = [r for r in rows if r["result"] == "LOST"]
    sure = [r for r in rows if not r["enemy_secrets"]]
    out = [f"{stats['matches']} matches, {stats['turns']} of my turns ({skipped} files skipped)", "",
           f"Missed lethals: {len(rows)} turns in {games} matches",
           f"  certain (no enemy secret in play): {len(sure)}",
           f"  in matches I went on to LOSE: {len(lost)}", "",
           "Can we trust this?",
           f"  damage predicted exactly: {exact} of {len(checks)} hits"
           + (f" ({exact / len(checks):.1%})" if checks else ""),
           f"  predicted TOO MUCH (could cause a false alarm): {over}",
           f"  wins on my turn where we also saw the lethal: {stats['seen']} of {stats['won']}"
           " (the rest: opponent conceded early, or luck and card draw did it)", ""]
    if rows:
        out.append("Most recent:")
        for r in rows[-10:]:
            out.append(f"  {r['date']} {r['my_class']} vs {r['opp_class']} {r['result']:<4} "
                       f"turn {r['turn']}: {r['damage']} damage vs {r['enemy_health']} health"
                       + (" [secret]" if r["enemy_secrets"] else ""))
            out.append(f"      {r['plan']}")
    out += ["", f"Full list: {out_dir / 'missed_lethals.csv'}"]
    return "\n".join(out)
