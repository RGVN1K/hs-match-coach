import csv
from datetime import datetime, time

import pytest

from hscoach import dataset, sources
from hscoach.archive import Archive, started, without_names
from hscoach.match import parse

from test_live import CARDS, LINES

START = datetime(2026, 12, 16, 17, 4, 29)


def rows(folder, name="matches.csv"):
    return list(csv.reader(open(folder / name, encoding="utf-8")))[1:]


def test_a_saved_match_reads_back_the_same(tmp_path):
    archive = Archive(tmp_path)
    saved = archive.save(START, LINES, CARDS, "OTK")
    raw, = sources.load(archive.file(START))
    again = parse(raw)
    assert raw.deck == CARDS and raw.deck_name == "OTK" and again.date == "2026-12-16 17:04"
    assert [vars(e) for e in again.events] == [vars(e) for e in saved.events]
    assert len(rows(tmp_path)) == 1 and rows(tmp_path, "opponent_cards.csv")


def test_a_match_is_learned_only_once(tmp_path):
    archive = Archive(tmp_path)
    assert archive.save(START, LINES, CARDS, "")
    assert archive.save(START, LINES, CARDS, "") is None
    # The same match, saved by HDT when it ended.
    other = parse(sources.RawMatch("x.hdtreplay", "2026-12-16 17:21", LINES))
    assert not dataset.add(other, tmp_path)
    later = parse(sources.RawMatch("y.hdtreplay", "2026-12-16 21:00", LINES))
    assert dataset.add(later, tmp_path)
    assert len(rows(tmp_path)) == 2


def test_a_locked_table_means_nothing_is_half_saved(tmp_path, monkeypatch):
    archive = Archive(tmp_path)
    archive.save(START, LINES, CARDS, "")
    monkeypatch.setattr(dataset, "same_match", lambda a, b: False)
    normal = open

    def locked(path, mode="r", **more):
        if mode == "a" and str(path).endswith("mulligans.csv"):
            raise PermissionError("open in Excel")
        return normal(path, mode, **more)

    monkeypatch.setattr("builtins.open", locked)
    second = START.replace(hour=20)
    with pytest.raises(PermissionError):
        archive.save(second, LINES, CARDS, "")
    monkeypatch.undo()
    assert not archive.file(second).exists() and len(rows(tmp_path)) == 1


def test_battletags_never_reach_the_disk():
    lines = ["PlayerID=1, PlayerName=Some One#1234", "TAG_CHANGE Entity=Some One#1234 tag=A value=1",
             "Player=Öther#21999 TaskList=3",
             "    FULL_ENTITY - Updating Öther CardID=", "PlayerID=2, PlayerName=UNKNOWN HUMAN PLAYER"]
    text = "\n".join(without_names(lines))
    assert "Some One" not in text and "Öther" not in text
    assert text.count("Player1#1") + text.count("Player2#1") == 3


def test_a_match_after_midnight_belongs_to_the_next_day():
    folder = "Hearthstone_2026_12_16_22_30_00"
    assert started(folder, time(23, 50)) == datetime(2026, 12, 16, 23, 50)
    assert started(folder, time(0, 10)) == datetime(2026, 12, 17, 0, 10)
    assert started("Logs", time(0, 10)) is None


def test_catch_up_saves_finished_matches_and_leaves_the_running_one(tmp_path):
    session = tmp_path / "logs" / "Hearthstone_2026_12_16_10_00_00"
    session.mkdir(parents=True)
    running = LINES[:4000]
    (session / "Power.log").write_text("\n".join(LINES + running), encoding="utf-8")
    archive = Archive(tmp_path / "data")
    assert len(archive.catch_up(tmp_path / "logs")) == 1
    assert archive.catch_up(tmp_path / "logs") == []


def test_arena_and_brawl_are_not_saved(tmp_path):
    archive = Archive(tmp_path)
    for mode in ("GT_ARENA", "GT_TAVERNBRAWL", "GT_VS_AI"):
        lines = [x.replace("GameType=GT_RANKED", f"GameType={mode}") for x in LINES]
        assert archive.save(START, lines, CARDS, "") is None
    assert not (tmp_path / "matches.csv").exists() and not archive.file(START).exists()
    casual = [x.replace("GameType=GT_RANKED", "GameType=GT_CASUAL") for x in LINES]
    assert archive.save(START, casual, CARDS, "")


def test_mode_names():
    from hscoach import modes
    assert modes.normal("GT_RANKED") and modes.normal("CASUAL") and modes.normal("")
    assert not modes.normal("GT_ARENA") and not modes.normal("UNDERGROUND_ARENA")
    assert modes.name("GT_FSG_BRAWL") == "Tavern Brawl" and modes.name("GT_ARENA") == "Arena"
