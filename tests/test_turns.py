import csv
import gzip
import random
from pathlib import Path

import pytest

from hscoach import study, turns
from hscoach.match import parse
from hscoach.sources import RawMatch

FIXTURE = Path(__file__).parent / "fixtures" / "rewind_match.txt.gz"


@pytest.fixture(scope="module")
def match():
    return parse(RawMatch("fixture", "2026-11-04 18:43", gzip.open(FIXTURE, "rt", encoding="utf-8").read().splitlines()))


def test_one_row_per_enemy_turn(match):
    rows = turns.rows(match)
    numbers = [r["turn"] for r in rows]
    assert numbers == sorted(set(numbers)) and numbers[0] == 1      # a rewind must not repeat a turn
    assert set(rows[0]) == set(turns.FIELDS)
    assert rows[0]["opp_unspent"] == ""                             # nothing came before their first turn
    assert all(r["opp_unspent"] == "" or 0 <= r["opp_unspent"] <= 20 for r in rows)
    assert all(len(r["my_attacks"].split()) == r["my_minions"] for r in rows)
    assert not any("#" in str(v) for r in rows for v in r.values())  # no player names


def test_table_survives_the_file(match, tmp_path):
    rows = turns.rows(match)
    with open(tmp_path / "turns.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, turns.FIELDS)
        w.writeheader()
        w.writerows(rows)
    back = turns.load(tmp_path)
    assert [r["my_minions"] for r in back] == [r["my_minions"] for r in rows]
    assert back[0]["opp_unspent"] is None


def fake(matches, effect, seed=1):
    """Turns where a clear really does (or doesn't) depend on the mana they left unused."""
    rng, out = random.Random(seed), []
    for m in range(matches):
        for t in range(1, 10):
            unused = rng.choice([0, 0, 0, 2, 5])
            out.append(dict(match_id=f"m{m}", date=f"2026-01-01 {m:05}", turn=t, said=.15, opp_unspent=unused,
                            opp_minions=2, my_minions=3, came=int(rng.random() < .1 + effect * (unused == 5))))
    return out


@pytest.mark.parametrize("effect, answer", [(.4, "ADD"), (0, "CLOSED")])
def test_a_real_effect_is_found_and_a_missing_one_is_not(effect, answer):
    rows, idea = fake(300, effect), study.IDEAS["mana they left unused"]
    old = study.walk_forward(rows, study.base)
    new = study.walk_forward(rows, lambda r: study.base(r) + idea(r))
    later = [r for r in rows if id(r) in new]
    assert study.verdict(study.difference(later, lambda r: new[id(r)], lambda r: old[id(r)])[2]) == answer


def test_blocks_keep_matches_whole_and_in_order():
    parts = study.blocks(fake(23, 0))
    ids = [{r["match_id"] for r in p} for p in parts]
    assert sum(map(len, ids)) == 23 == len(set.union(*ids))
    assert all(max(r["date"] for r in a) < min(r["date"] for r in b) for a, b in zip(parts, parts[1:]))


def test_the_future_does_not_change_a_prediction():
    rows = fake(50, .3)
    before = study.walk_forward(rows, study.base)
    second = study.blocks(rows)[1]
    kept = [before[id(r)] for r in second]
    for r in study.blocks(rows)[4]:
        r["came"] = 1 - r["came"]
    after = study.walk_forward(rows, study.base)
    assert [after[id(r)] for r in second] == kept


def test_a_match_saved_twice_keeps_the_id_the_predictor_knows(tmp_path):
    from hscoach import dataset
    from hscoach.archive import Archive
    from test_archive import START
    from test_live import CARDS, LINES
    import zipfile
    data, replays = tmp_path / "data", tmp_path / "replays"
    saved = Archive(data).save(START, LINES, CARDS, "")             # the live panels saved it first
    replays.mkdir()
    with zipfile.ZipFile(replays / "a vs b 1721-161226.hdtreplay", "w") as z:
        z.writestr("output_log.txt", "\n".join(LINES))
    turns.build(replays, data, workers=1)
    assert {r["match_id"] for r in turns.load(data)} == {dataset.match_id(saved.source)}
