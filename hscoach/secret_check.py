"""Can the crossing out in secrets.py be trusted? Two checks on real matches, where the secret
was shown in the end:

  * was the true secret ever crossed out while it was still face down? It must never be;
  * when a secret went off, did our rule say that this was the moment? If not, the rule is
    misunderstood, even when no harm was done this time.

Each match is read from both sides, so my own secrets are tests too.
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from hslog import LogParser
from hslog.export import FriendlyPlayerExporter

from hearthstone.enums import GameTag

from . import cards, secrets, sources
from .live import LiveRecorder


class _Checked(secrets.Watch):
    def __init__(self, recorder):
        super().__init__(recorder)
        self.should, self.first, self.gone = set(), {}, []
        self.last_out = {}

    def _saw(self, event, ids, **moment):
        # Judged as it was before the secret acted: it may have filled the board or killed the minion.
        m = SimpleNamespace(**{**moment, "room": True, "hand_room": True, "alive": True})
        self.should |= {n for n, (what, enough) in secrets.RULES.items() if what == event and enough(m)}
        super()._saw(event, ids, **moment)

    def settle(self):
        fired = self.fired
        super().settle()
        there = {e.id for e in self.face_down()}
        for i in list(self.first):
            if i not in there:
                self.gone.append((i, self.first.pop(i), self.last_out.pop(i, {}), fired, set(self.should)))
        for i in there:
            self.first.setdefault(i, self.r.turn)
            self.last_out[i] = dict(self.out.get(i, {}))
        self.should = set()


def _one(path):
    try:
        raw, parser = sources.read_replay(path), LogParser()
        for line in raw.lines:
            parser.read_line(line)
        parser.flush()
        tree = parser.games[0]
        me = FriendlyPlayerExporter(tree).export()
        day = datetime.strptime(raw.date[:10], "%Y-%m-%d")
        fmt = parser.game_meta["FormatType"].name.replace("FT_", "")
        out = []
        for side in (me, 3 - me):
            r = LiveRecorder(tree, side, {})
            r.secrets = _Checked(r)
            r.export()
            r.secrets.settle()
            left = [(i, t, r.secrets.last_out.get(i, {}), False, set()) for i, t in r.secrets.first.items()]
            for i, _, ruled_out, fired, should in r.secrets.gone + left:
                e = r.game.find_entity_by_id(i)
                if not e.card_id:
                    continue
                name = secrets.plain(cards.card_name(e.card_id))
                names = secrets.pool(int(e.tags.get(GameTag.CLASS, 0)), fmt, day, r.secrets.from_the_past(e))
                out.append((raw.date, fmt, name, ruled_out.get(name), name in names, len(names),
                            sum(n not in ruled_out for n in names), fired, name in should))
        return out
    except Exception:           # a damaged or unfinished log
        return []


def run(replay_dir, data_dir=None, workers=None, progress=print):
    files = sorted(Path(replay_dir).glob("*.hdtreplay"))
    if data_dir:
        files += sorted((Path(data_dir) / "saved").glob("*.zip"))
    if not files:
        raise FileNotFoundError(f"no replays in {replay_dir}")
    rows = []
    with ProcessPoolExecutor(workers) as pool:
        for i, found in enumerate(pool.map(_one, files, chunksize=4), 1):
            rows += found
            if i % 100 == 0:
                progress(f"{i}/{len(files)} matches read")
    wrong = [r for r in rows if r[3]]
    known = [r for r in rows if r[7] and r[2] in secrets.RULES]
    missed = Counter(r[2] for r in known if not r[8])
    out = [f"{len(rows)} secrets that were shown in the end, in {len(files)} matches (both sides)",
           f"  true secret wrongly ruled out: {len(wrong)}"]
    out += [f"    {date} {fmt} {name}: {why}" for date, fmt, name, why, *_ in wrong[:20]]
    out.append(f"  true secret not in our list for its class: {sum(not r[4] for r in rows)}")
    out += [f"    {r[0]} {r[1]} {r[2]}" for r in rows if not r[4]][:20]
    for fmt in ("STANDARD", "WILD"):
        part = [r for r in rows if r[1] == fmt and r[4]]
        if part:
            out.append(f"  {fmt.title()}: {len(part)} secrets, from {sum(r[5] for r in part) / len(part):.1f} "
                       f"possible to {sum(r[6] for r in part) / len(part):.1f} before they were shown")
    out.append(f"  went off when our rule said so: {len(known) - sum(missed.values())} of {len(known)}")
    out += [f"    not explained: {n} x{k}" for n, k in missed.most_common()]
    return "\n".join(out)
