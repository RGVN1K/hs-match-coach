"""Kinds of deck: what sets them apart, how well they are recognised, what they want."""
from collections import Counter
from datetime import date

from hscoach import kinds
from hscoach.decklists import DeckList


def deck(name, *own, shared=("Fireball", "Frostbolt"), hero="MAGE"):
    return DeckList(name, "", date(2026, 12, 1), hero, "STANDARD", Counter(own + tuple(shared)))


LISTS = [deck("Egg Mage", "The Egg of Khelos", f"A{i}") for i in range(3)] + [deck("Ice Mage", "Blizzard", f"B{i}") for i in range(3)]


def test_the_card_that_names_the_deck_is_found_and_common_ones_are_not():
    groups = kinds.by_kind(LISTS)
    names = [c for c, *_ in kinds.signature(("MAGE", "Egg Mage"), groups)]
    assert names[0] == "The Egg of Khelos" and "Fireball" not in names
    # A legendary that all decks of the class run says nothing.
    everywhere = [deck(d.name, *d.cards, "Commander Beatrix", shared=()) for d in LISTS]
    assert "Commander Beatrix" not in [c for c, *_ in kinds.signature(("MAGE", "Egg Mage"), kinds.by_kind(everywhere))]


def test_two_names_for_one_kind_count_together():
    a, b = deck("Thief Priest", "Azalina Soulsever", hero="PRIEST"), deck("Azalina Priest", "Azalina Soulsever", hero="PRIEST")
    assert list(kinds.by_kind([a, b])) == [("PRIEST", "Azalina Priest")]
    assert kinds.by_kind([deck("Mage with Fireball", "X")]) == {}                # no real name


def test_the_defining_card_beats_the_name_of_the_page():
    d = deck("Hand Warlock", "Timethief Rafaam", hero="WARLOCK")
    assert d.kind == "Rafaam Warlock" and deck("Hand Warlock", "Drain Soul", hero="WARLOCK").kind == "Hand Warlock"


def test_a_list_with_the_wrong_name_is_reported():
    more = [deck("Egg Mage", "The Egg of Khelos", "Egg Two", f"C{i}") for i in range(4)] + [deck("Ice Mage", "Blizzard", "Ice Two", f"D{i}") for i in range(4)]
    wrong = deck("Ice Mage", "The Egg of Khelos", "Egg Two", "C9")
    assert "Ice Mage looks like Egg Mage" in kinds.report(more + [wrong])


def test_near_copies_never_help_each_other_in_the_test():
    copies = [deck("Egg Mage", "The Egg of Khelos", *"ABCDEFGHIJKLMNOPQR") for _ in range(3)]
    other = [deck("Ice Mage", "Blizzard", *"abcdefghijklmnopqr", shared=())]
    out, *_ = kinds.test(copies + other, cards_seen=(4,), repeats=2)
    assert set(out[4]) == {0}                                                  # hidden together, so never known
    out, *_ = kinds.test(LISTS, cards_seen=(4,), repeats=3)
    assert max(out[4]) >= 1 and "lists" in kinds.report(LISTS)


def test_plans_go_from_the_page_to_the_file(tmp_path):
    text = "Plans of decks\nChef Druid = hit\nQuest Priest = condition\nZoo Warlock = nonsense"
    assert kinds.read_plans(text) == {"Chef Druid": "hit", "Quest Priest": "condition"} and kinds.read_plans("Chef Druid = hit") == {}
    kinds.save_plans(tmp_path, kinds.read_plans(text))
    assert kinds.save_plans(tmp_path, {"Chef Druid": "board"}) == {"Chef Druid": "board", "Quest Priest": "condition"}
    path, n, ids = kinds.save_plan_page(tmp_path, LISTS)
    page = path.read_text(encoding="utf-8")
    assert n == 2 and "{{" not in page and "The Egg of Khelos" in page


def test_kinds_with_the_same_plan_add_up():
    plans = {"A": "hit", "B": "hit", "C": "board"}
    assert kinds.plan_chances([("C", .4), ("A", .35), ("B", .2), ("D", .05)], plans)[0] == ("Hits my hero", .55)
    assert kinds.plan_chances([("D", 1.0)], plans) == [] == kinds.plan_chances([], plans)
    text = kinds.report(LISTS * 2, {"Egg Mage": "condition", "Ice Mage": "outlast"})
    assert "What it wants" in text and "Always saying" in text


def test_a_deck_can_win_in_two_ways(tmp_path):
    text = "Plans of decks\nAzalina Priest = board+outlast\nChef Druid = hit\nOdd Deck = hit+fly\nThree = hit+board+outlast\nWrong = fly"
    plans = kinds.read_plans(text)
    assert plans == {"Azalina Priest": "board+outlast", "Chef Druid": "hit", "Odd Deck": "hit", "Three": "hit+board"}
    kinds.save_plans(tmp_path, plans)
    assert kinds.load_plans(tmp_path) == plans
    assert kinds.say("board+outlast") == "Wins with the board or outlasts me" and kinds.say("") == ""
    assert kinds.plan_chances([("Azalina Priest", .7), ("Chef Druid", .3)], plans) == [
        ("Wins with the board", .7), ("Outlasts me", .7), ("Hits my hero", .3)]
