"""Which cards answer a board, read from their text."""
from hscoach.answers import affordable, chance_to_draw, kind


def test_kinds_of_answers():
    assert kind("Decimation") == kind("Consecration") == "clear"
    assert kind("Show of Force") == "removal" and kind("Hex") == "removal"
    assert kind("Tirion Fordring") == "Taunt" and kind("Shield Block") == "healing"
    assert kind("The Coin") == kind("Explosive Trap") == kind("Chillwind Yeti") == kind("no such card") == ""


def test_only_what_my_mana_pays_for():
    hand = [dict(n="Decimation", c=5), dict(n="Shield Block", c=3), dict(n="Tirion Fordring", c=8), dict(n="Chillwind Yeti", c=4)]
    assert affordable(hand, 5) == [("Decimation", 5, "clear"), ("Shield Block", 3, "healing")]


def test_the_chance_to_draw_one():
    deck = [dict(name="Decimation", count=2, draw=.2), dict(name="Chillwind Yeti", count=8, draw=.8)]
    assert chance_to_draw(deck) == (2, 10, .2)


def table(*foes, health=20):
    foes = [dict(i=i, id="", n="Chillwind Yeti", a=a, h=h, loc=False, f=[], k=[]) for i, (a, h) in enumerate(foes)]
    return dict(me=dict(hero=dict(hp=health, armor=0, full=30), board=[]), opp=dict(hero=dict(hp=30, armor=0), board=foes))


def test_what_a_card_buys_depends_on_the_table():
    from hscoach.answers import buys
    from hscoach.race import NEVER
    small, big = table((2, 1), (1, 2), health=6), table((8, 8), (7, 7), (6, 6))
    assert buys("Consecration", small) == NEVER and buys("Consecration", big) == 1
    # A 5/6 Taunt holds small minions up for a turn. Bigger ones go through it and still need two turns.
    assert buys("Fen Creeper", table((3, 2), (3, 2), health=9)) == 3
    assert buys("Fen Creeper", big) == 2 == buys("Hex", big)
    assert buys("Frost Nova", big) == 2                              # 21 attack kills in 1, a turn later in 2
    assert buys("Shield Block", table((5, 5), health=20)) == 5
    assert buys("Chillwind Yeti", big) is None


def test_healing_stops_at_full_health():
    from hscoach.answers import buys
    full = table((5, 5), health=30)
    assert buys("Holy Light", full) == buys("Shield Block", table((5, 5), health=25)) == 6
