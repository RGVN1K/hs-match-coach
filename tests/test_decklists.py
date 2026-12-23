from datetime import date, datetime, timedelta

from hscoach import cards
from hscoach.decklists import DeckFile, as_past_decks, closest, decode, read
from hscoach.predict import PastDeck, Predictor

from hearthstone.deckstrings import Deck
from hearthstone.enums import FormatType
from test_match import DECK


def code(names, hero="HERO_08", fmt=FormatType.FT_STANDARD):
    deck = Deck()
    deck.heroes, deck.format = [cards._by_id()[hero].dbf_id], fmt
    deck.cards = [(cards._by_name()[n].dbf_id, c) for n, c in names.items()]
    return deck.as_deckstring


MAGE = code({"Fireball": 2, "Flamestrike": 2, "Arcane Missiles": 1})


def test_the_text_the_game_copies_is_read():
    text = f"### Burn\n# Class: Mage\n# Format: Standard\n#\n# 2x (4) Fireball\n#\n{MAGE}\n# \n# To use this deck, copy it"
    deck, = read(text)
    assert (deck.name, deck.hero_class, deck.format) == ("Burn", "MAGE", "STANDARD")
    assert deck.cards["Fireball"] == 2
    real, = read(DECK)
    assert sum(real.cards.values()) == 30


def test_bare_codes_get_a_name_and_rubbish_is_ignored():
    deck, = read(f"some text {MAGE} more text\nAAEnonsense\nhello")
    assert deck.name == "Mage with Flamestrike"
    assert decode(MAGE[:14]) is None


def test_the_same_deck_is_kept_once_and_becomes_current_again(tmp_path):
    file = DeckFile(tmp_path)
    file.path.write_text(f"### Burn\n# Added: 2026-01-05\n{MAGE}\n", encoding="utf-8")
    assert file.load()[0].added == date(2026, 1, 5)
    new, again = file.add(MAGE)
    assert (len(new), len(again)) == (0, 1)
    deck, = file.load()
    assert deck.name == "Burn" and deck.added == date.today()
    assert len(file.add(code({"Fireball": 1}))[0]) == 1 and len(file.load()) == 2


def test_a_list_lets_the_model_guess_a_card_it_never_met():
    now = datetime.now()
    past = [PastDeck(str(i), now - timedelta(days=3), "MAGE", 9, {"Frostbolt": 1, "Blizzard": 5}) for i in range(6)]
    lists = as_past_decks(read(MAGE, date.today() - timedelta(days=1)), "STANDARD")
    seen = {"Fireball", "Arcane Missiles"}
    assert "Flamestrike" not in Predictor().predict(past, seen, now)
    with_list = Predictor().predict(past + lists, seen, now)
    assert max(with_list, key=with_list.get) == "Flamestrike"
    assert as_past_decks(read(MAGE), "WILD") == []


def test_a_package_is_added_only_with_pieces_really_seen():
    text = code({"Timethief Rafaam": 1}, "HERO_07")
    seen = [PastDeck("x", datetime.now(), "WARLOCK", 9, {"Tiny Rafaam": 1, "Giant Rafaam": 8})]
    deck, = as_past_decks(read(text), "STANDARD", seen)
    assert set(deck.first_seen) == {"Timethief Rafaam", "Tiny Rafaam", "Giant Rafaam"}


def test_closest_list_stays_silent_when_nothing_fits():
    lists = read(MAGE)
    assert closest(lists, "STANDARD", "MAGE", {"Fireball", "Flamestrike"}) is None          # too early
    assert closest(lists, "STANDARD", "MAGE", {"Fireball", "Flamestrike", "Arcane Missiles", "Blizzard"})[1] == 3
    assert closest(lists, "STANDARD", "MAGE", {"Fireball", "Blizzard", "Frostbolt"}) is None
    assert closest(lists, "STANDARD", "PRIEST", {"Fireball", "Flamestrike", "Arcane Missiles"}) is None


def test_a_list_is_used_only_from_the_moment_it_was_saved(tmp_path):
    import os
    file = DeckFile(tmp_path)
    file.path.write_text(f"### Burn\n# Added: 2026-12-17\n{MAGE}\n", encoding="utf-8")
    saved = datetime(2026, 12, 17, 13, 50).timestamp()
    os.utime(file.path, (saved, saved))
    deck, = file.load()
    assert deck.known_from == datetime(2026, 12, 17, 13, 50)           # the file's own time
    os.utime(file.path, (saved + 86400, saved + 86400))
    assert file.load()[0].known_from == datetime(2026, 12, 18)         # else the end of that day
    file.add(code({"Fireball": 1}))
    assert "# Added: " + str(date.today()) + " " in file.path.read_text(encoding="utf-8")


def test_missing_decks_are_named_with_the_cards_to_look_for():
    from collections import Counter
    from datetime import date, datetime, timedelta
    from hscoach.decklists import DeckList, coverage, what_to_copy
    from hscoach.predict import PastDeck
    now = datetime(2026, 12, 22)
    known = ["Fireball", "Frostbolt", "Flamestrike", "Blizzard"]
    other = ["Fireball", "Pyroblast", "Counterspell", "Ice Barrier"]
    deck = DeckList("Spell Mage", "", date(2026, 12, 17), "MAGE", "STANDARD", Counter(known))
    met = lambda names, days=1, cls="MAGE": PastDeck("m", now - timedelta(days=days), cls, 8, dict.fromkeys(names, 1))
    found = coverage([met(known), met(other), met(other[:2]), met(other, days=40), met(known, 0, "HUNTER")], [deck])
    assert found["MAGE"] == (2, [(now - timedelta(days=1), other[1:])])     # two cards seen: too few to say
    assert found["HUNTER"][0] == 1 and len(found["HUNTER"][1]) == 1         # no list of that class at all
    text = what_to_copy([met(known), met(other)], [deck])
    assert "1 of 2" in text and "Pyroblast" in text
    assert "Worth copying" not in what_to_copy([met(known)], [deck]) and what_to_copy([], [deck]) == ""
