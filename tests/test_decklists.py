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
