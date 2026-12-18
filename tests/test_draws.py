from math import isclose

from hscoach.draws import describe, options, rules

DECK = {"River Crocolisk": 2, "Bloodfen Raptor": 1, "Fireball": 2, "Arcane Missiles": 1, "Murloc Raider": 2}


def chances(name, attack=0):
    return {n: hit for r in rules(name) for n, _, hit in options(r, DECK, attack)}


def test_only_fitting_cards_with_their_chance():
    got = chances("Exotic Houndmaster")                 # draw a Beast
    assert set(got) == {"River Crocolisk", "Bloodfen Raptor"}
    assert isclose(got["River Crocolisk"], 2 / 3) and isclose(got["Bloodfen Raptor"], 1 / 3)


def test_drawing_as_many_cards_as_its_attack():
    got = chances("Foraging Slyvern", attack=2)
    assert len(got) == 5 and isclose(got["Fireball"], 1 - (6 * 5) / (8 * 7))
    assert chances("Foraging Slyvern", attack=8)["Fireball"] == 1
    assert chances("Foraging Slyvern", attack=20)["Fireball"] == 1


def test_cost_limits_lists_and_discover():
    rule, = rules("Oaken Summons")
    assert (rule.kind, rule.high, rule.count) == ("Minion", 4, 1)
    assert [r.tribe for r in rules("The Curator")] == ["Beast", "Dragon", "Murloc"]
    rule, = rules("Tracking")
    assert rule.discover and options(rule, DECK)[0][2] is None


def test_silent_when_the_text_is_not_fully_understood():
    for name in ("Fireball", "Prize Vendor", "Swindle", "Intertwined Fate"):
        assert rules(name) == (), name
    assert describe("Fireball", DECK) is None
    assert describe("Exotic Houndmaster", {"Fireball": 1}) == ("0 Beasts", {})
    assert describe("Exotic Houndmaster", DECK)[0] == "3 Beasts"


def test_highest_cost_is_certain_and_only_ties_are_chance():
    deck = {"Fireball": 1, "River Crocolisk": 1, "Boulderfist Ogre": 1, "Lord of the Arena": 1}
    assert describe("Taelan Fordring", deck) == ("highest Cost", {"Boulderfist Ogre": .5, "Lord of the Arena": .5})
    assert describe("Taelan Fordring", {"River Crocolisk": 2, "Pyroblast": 1})[1] == {"River Crocolisk": 1}
    assert describe("Chronogor", {"Pyroblast": 1, "Boulderfist Ogre": 1, "Fireball": 2})[1] == \
        {"Pyroblast": 1, "Boulderfist Ogre": 1}


def test_rules_with_a_meaning_of_their_own():
    deck = {"Mastermind Yogg-Saron": 1, "N'Zoth, Dream's End": 1, "Fireball": 2, "River Crocolisk": 1,
            "Boulderfist Ogre": 1, "Dread Raptor": 1}
    assert describe("Drest'agath", deck) == ("2 Old Gods", {"Mastermind Yogg-Saron": .5, "N'Zoth, Dream's End": .5})
    assert describe("Flight of the Firehawk", deck)[1] == {"River Crocolisk": None, "Dread Raptor": None}
    assert describe("Torga", deck)[1] == {"Dread Raptor": 1}
    assert describe("Smuggled Shovel", deck, added=3) == ("3 added cards", {})
    short, chances = describe("Dragonscale Armaments", deck, added=1)
    assert short == "2 spells, 1 added card" and chances == {"Fireball": 1}
