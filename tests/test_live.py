"""The live view must agree with reading the whole match afterwards, however the log is cut up."""
import gzip
import random
from pathlib import Path

import pytest
from hearthstone.deckstrings import Deck
from hearthstone.enums import GameTag, Zone

from hscoach import cards, effects
from hscoach.live import Guesser, LiveMatch, LogTail
from hscoach.match import parse
from hscoach.sources import RawMatch

from test_match import DECK, FIXTURE

LINES = gzip.open(FIXTURE, "rt", encoding="utf-8").read().splitlines()
CARDS = dict(Deck.from_deckstring(DECK).cards)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_live_equals_afterwards(seed):
    rng, live, i = random.Random(seed), LiveMatch(lambda start: ("OTK", CARDS)), 0
    pictures = 0
    while i < len(LINES):
        step = rng.randint(1, 300)
        live.feed(LINES[i:i + step])
        i += step
        if rng.random() < .5:
            live.feed([])                       # the log is quiet for a moment
        pictures += live.picture() is not None
    live.feed([])
    full = parse(RawMatch("x", "2026-11-04 18:43", LINES, CARDS))
    assert pictures > 10
    assert [vars(e) for e in live.recorder.events] == [vars(e) for e in full.events]
    assert [vars(s) for s in live.recorder.snapshots] == [vars(s) for s in full.snapshots]
    assert live.picture() is None               # the match is over


def test_played_cards_of_both_sides():
    live = LiveMatch(lambda start: ("OTK", CARDS))
    live.feed(LINES)
    mine = {(c["name"], c["own"]): c["count"] for c in live.recorder.played(True)}
    theirs = {(c["name"], c["own"]): c["count"] for c in live.recorder.played(False)}
    assert mine["Sands of Time", True] == 1             # it was rewound and played again: one card
    assert mine["The Coin", False] == 1
    assert theirs["Nightmare Lord Xavius", True] == 2 and theirs["Innervate", False] == 1


def test_a_face_down_secret_is_not_named():
    live = LiveMatch(lambda start: ("OTK", CARDS))
    live.feed(LINES)
    r = live.recorder
    entity, *_ = next(p for p in r.plays if not p[1])
    entity.tags[GameTag.SECRET], entity.tags[GameTag.ZONE] = 1, Zone.SECRET
    assert "Unknown secret" in [c["name"] for c in r.played(False)]


def test_a_finished_match_is_handed_over_once():
    live = LiveMatch(lambda start: ("OTK", CARDS))
    live.feed(LINES)
    assert live.take_finished() is None         # the log may still be growing
    live.feed([])
    start, lines, deck, name = live.take_finished()
    assert len(lines) == sum(" GameState." in x for x in LINES) and (deck, name) == (CARDS, "OTK")
    assert live.take_finished() is None


def test_no_play_advice_is_computed_live():
    live = LiveMatch()
    live.feed(LINES)
    assert live.recorder.decisions == []


def test_only_the_last_match_in_a_file_is_followed():
    both, alone = LiveMatch(), LiveMatch()
    both.feed(LINES + LINES[:4000])
    alone.feed(LINES[:4000])
    for live in (both, alone):
        live.feed([])
    assert both.picture() == alone.picture() is not None


def test_tail_waits_for_whole_lines_and_moves_to_new_sessions(tmp_path):
    first = tmp_path / "Hearthstone_2026_01_01_10_00_00"
    first.mkdir()
    (first / "Power.log").write_bytes("one\r\ntwo é".encode("utf-8")[:-1])     # cut inside a letter
    tail = LogTail(tmp_path)
    assert tail.poll() == ["one"]
    with open(first / "Power.log", "ab") as f:
        f.write("é".encode("utf-8")[-1:] + b"\r\n")
    assert tail.poll() == ["two é"]
    second = tmp_path / "Hearthstone_2026_01_02_10_00_00"
    second.mkdir()
    assert tail.poll() == []
    (second / "Power.log").write_text("new\n", encoding="utf-8")
    assert tail.poll() == ["new"]


def kind(name):
    card = next(c for c in cards._by_id().values() if c.name == name and c.collectible)
    return effects.kind_of(card.card_id)


@pytest.mark.parametrize("name, expected", [
    ("Psychic Conjurer", effects.MY_DECK), ("Ashamane", effects.MY_DECK),
    ("Mimicry", effects.MY_HAND), ("Deja Vu", effects.MY_HAND), ("Rat Burglar", effects.MY_HAND),
    ("Intertwined Fate", effects.EITHER_DECK),
    ("Q'onzu", effects.DISCOVER),               # mentions my deck, but only to put a card there
    ("Runed Orb", effects.DISCOVER), ("Witch's Apprentice", effects.RANDOM),
    ("Contraband Wands", effects.MADE),
])
def test_card_text_tells_where_a_hidden_card_comes_from(name, expected):
    assert kind(name) == expected


def test_a_stolen_card_is_never_named_even_if_the_log_knows_it():
    """The log keeps the id of a card I once revealed. Which of my stolen cards it is, is
    something no player could see, so the overlay must not tell."""
    live = LiveMatch()
    live.feed(LINES[:6000])
    r = live.recorder
    mine = next(e for e in r.me.initial_deck if e.zone == Zone.DECK)
    mine.card_id = "CS2_029"
    mine.tag_change(GameTag.CONTROLLER, r.opp.player_id)
    mine.tag_change(GameTag.ZONE, Zone.HAND)
    slot = next(s for s in r.enemy_hand() if s.kind == effects.TAKEN)
    assert slot.card == "" and "Fireball" not in slot.note


def test_cards_i_give_away_are_labelled_as_mine():
    assert effects.kind_of("EX1_295", owner_is_enemy=False) == effects.GIVEN


def test_plain_cards_need_no_note():
    assert effects.HandSlot(3, "drawn").note == ""
    slot = effects.HandSlot(3, "created", source="Deja Vu", kind=effects.MY_HAND, candidates=("A", "B"))
    assert slot.note == "copy from my hand (Deja Vu), one of: A, B"


def azalina_match():
    live = LiveMatch(lambda start: ("OTK", CARDS))
    live.feed(LINES[:len(LINES) // 2])
    r = live.recorder
    key = next(iter(r.opp_seen))
    r.opp_seen[key].card_id = "JAIL_430"
    return live, r


def test_azalina_copies_from_my_deck_without_naming_which():
    live, r = azalina_match()
    copied = r.copied_from_me()
    assert len(copied) == len(CARDS) and all(.6 < p <= 1 for p in copied.values())
    assert live.picture()["copied"] == copied
    r.opp_seen.clear()
    assert r.copied_from_me() == {}


def test_a_drawn_card_is_not_called_created_when_only_the_log_knows():
    live, r = azalina_match()
    card = next(e for e in r.opp.in_zone(Zone.HAND) if e.id not in r.public)
    card.initial_creator, card.initial_zone = 99, Zone.DECK
    slot = r.enemy_hand()[card.tags.get(GameTag.ZONE_POSITION, 1) - 1]
    assert slot.note == ""


ARENA = [x.replace("GameType=GT_RANKED", "GameType=GT_ARENA") for x in LINES]


def test_arena_is_followed_without_guesses_or_an_old_deck():
    live = LiveMatch(lambda start: ("My ranked deck", CARDS))
    live.feed(ARENA[:len(ARENA) // 2])
    live.feed([])
    pic = live.picture(Guesser("no such folder"))
    assert pic["mode"] == "Arena" and pic["guesses"] == [] and pic["closest"] is None
    assert pic["deck"] == [] and live.recorder.deck == {}
    assert pic["enemy_played"]                      # the match itself is still followed
    ranked = LiveMatch(lambda start: ("My ranked deck", CARDS))
    ranked.feed(LINES[:len(LINES) // 2])
    ranked.feed([])
    assert ranked.picture()["mode"] == "" and ranked.picture()["deck"]


def test_next_mana_uses_the_games_cap():
    from types import SimpleNamespace
    from hearthstone.enums import GameTag
    from hscoach.live import next_mana
    p = lambda **t: SimpleNamespace(tags={getattr(GameTag, k): v for k, v in t.items()})
    assert next_mana(p(RESOURCES=4)) == 5
    assert next_mana(p(RESOURCES=10)) == 10                    # normal cap
    assert next_mana(p(RESOURCES=10, MAXRESOURCES=10)) == 10
    assert next_mana(p(RESOURCES=17, MAXRESOURCES=20)) == 18   # Ysera, Emerald Aspect: cap 20
    assert next_mana(p(RESOURCES=20, MAXRESOURCES=20)) == 20


def test_the_live_race_is_the_one_of_the_report():
    from types import SimpleNamespace
    from hscoach.race import race
    live, found = LiveMatch(lambda start: ("OTK", CARDS)), set()
    for i in range(0, len(LINES), 400):
        live.feed(LINES[i:i + 400])
        if live.picture():
            found.add(live.attention(SimpleNamespace(chances={}))["race"])
    full = parse(RawMatch("x", "2026-11-04 18:43", LINES, CARDS))
    seen = {race(s.state) for s in full.steps}
    assert len(found) > 3 and len(found & seen) >= len(found) - 2       # a cut in the middle of a step may differ
