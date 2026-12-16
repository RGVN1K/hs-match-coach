"""The fixture is a real ranked match with player names and account ids replaced."""
import gzip
from collections import Counter
from pathlib import Path

import pytest
from hearthstone.deckstrings import Deck

from hscoach.lethal import missed
from hscoach.match import MatchError, parse
from hscoach.report import render
from hscoach.sources import RawMatch, read_decks_log, split_games

DECK = "AAECAf0EBJuWB6TZB5HbB9jwBw3x0wTxkQf6mwfYngfRpgfYsgfksgfLtgeT2geU2weG4AeAgQi/jAgAAA=="
FIXTURE = Path(__file__).parent / "fixtures" / "rewind_match.txt.gz"


@pytest.fixture(scope="module")
def match():
    lines = gzip.open(FIXTURE, "rt", encoding="utf-8").read().splitlines()
    deck = dict(Deck.from_deckstring(DECK).cards)
    return parse(RawMatch("fixture", "2026-11-04 18:43", lines, deck, "OTK"))


def test_headline_facts(match):
    assert (match.my_class, match.opp_class) == ("MAGE", "DRUID")
    assert (match.result, match.turns, match.format) == ("WON", 8, "STANDARD")


def test_remaining_deck_agrees_with_the_game(match):
    """Two independent counts: our decklist subtraction vs. cards the game says are left."""
    assert match.snapshots
    for s in match.snapshots:
        assert sum(s.deck_left.values()) == s.unseen_in_deck


def test_rewind_is_survived_and_recorded(match):
    assert sum(e.kind == "rewind" for e in match.events) == 1


def test_mulligan_is_not_counted_as_draws(match):
    first_turn_draws = [e for e in match.events if e.turn == 1 and e.kind == "draw"]
    assert len(first_turn_draws) == 1


def test_opponent_deck_respects_deck_rules(match):
    """More than 2 copies would mean generated cards leaked into the training data."""
    assert max(Counter(c.card_id for c in match.opp_deck_seen).values()) <= 2


def test_report_renders(match):
    assert "===== TURN 8 =====" in render(match)


def test_truncated_log_is_refused():
    lines = gzip.open(FIXTURE, "rt", encoding="utf-8").read().splitlines()[:3000]
    with pytest.raises(MatchError):
        parse(RawMatch("cut", "", lines))


def test_split_games_drops_the_duplicate_stream():
    log = ["D 10:00:00.0 GameState.DebugPrintPower() - CREATE_GAME",
           "D 10:00:01.0 PowerTaskList.DebugPrintPower() - CREATE_GAME",
           "D 10:30:00.0 GameState.DebugPrintPower() - CREATE_GAME"]
    assert [len(g) for g in split_games(log)] == [1, 1]


def test_decks_log_only_counts_queued_decks(tmp_path):
    path = tmp_path / "Decks.log"
    path.write_text(
        "I 18:00:00.0 Deck Contents Received:\n"
        f"I 18:00:00.0 ### Other\nI 18:00:00.0 {DECK}\n"
        "I 18:10:00.0 Finding Game With Deck:\n"
        f"I 18:10:00.0 ### OTK\nI 18:10:00.0 # Deck ID: 1\nI 18:10:00.0 {DECK}\n",
        encoding="utf-8")
    decks = read_decks_log(path)
    assert [d[1] for d in decks] == ["OTK"]
    assert sum(decks[0][2].values()) == 30


def test_mulligan_of_both_players(match):
    mine = [c for c in match.mulligan if c.mine]
    theirs = [c for c in match.mulligan if not c.mine]
    assert sorted([len(mine), len(theirs)]) == [3, 4]      # going first sees 3, second sees 4
    assert all(c.card_id for c in mine)


def test_opponent_cards_are_never_seen_before_they_arrive(match):
    for c in match.opp_deck_seen:
        assert c.turn_drawn is None or c.turn_drawn <= c.turn_seen
    for s in match.snapshots:
        assert all(h.turn <= s.turn for h in s.opp_hand)


def test_lethal_finder_on_a_real_match(match):
    """End to end: on the turn I won, the lethal must be seen, and no earlier one invented."""
    last = [d for d in match.decisions if d.turn == match.turns]
    assert match.won_on_my_turn and last[0].lethal
    assert missed(match) == []
    assert match.damage_checks
    assert all(predicted == real for _, predicted, real in match.damage_checks)
