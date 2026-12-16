"""Running totals. On real matches they are also compared with the number the game prints on a card."""
from types import SimpleNamespace

from hearthstone.enums import CardType, GameTag

from hscoach.counters import Play, Side, totals

MINION, SPELL = (SimpleNamespace(type=t) for t in (CardType.MINION, CardType.SPELL))


def side(plays=(), tags=None, died=(), known=(), hand=()):
    plays = [Play(MINION if kind == "m" else SPELL, True, True, name, paid) for kind, name, paid in plays]
    return Side(tags or {}, plays, list(died), frozenset(known) | {p.name for p in plays}, 0, frozenset(hand))


def test_nothing_is_shown_when_no_card_cares():
    assert totals(side([("s", "Fireball", 4)], known=["Fireball"])) == []


def test_rafaams_count_once_and_say_where_the_rest_is():
    t, = totals(side([("m", "Tiny Rafaam", 1), ("m", "Tiny Rafaam", 1), ("m", "Mindflayer R'faam", 7)],
                     known=["Timethief Rafaam"], hand=["Archmage Rafaam"]))
    assert (t.value, t.goal) == (2, 9)
    assert t.detail.startswith("In hand: Archmage. Not in hand: Green")


def test_two_mana_means_what_was_really_paid():
    t, = totals(side([("s", "Fireball", 2), ("m", "River Crocolisk", 1), ("m", "River Crocolisk", 2)],
                     known=["Jade Guardians"]))
    assert t.value == 2


def test_totals_the_game_keeps_itself_are_read_not_counted():
    herald = {GameTag.HERALD_COLOSSAL_AMOUNT: 3}
    t, = totals(side(tags=herald))
    assert (t.title, t.value, t.goal) == ("Herald", 3, 4)


def test_only_dead_minions_with_a_deathrattle_count_for_umbra():
    t, = totals(side(died=["Loot Hoarder", "Loot Hoarder", "River Crocolisk"], known=["Endbringer Umbra"]))
    assert t.value == 2 and t.detail == "Loot Hoarder ×2"


def test_every_rafaam_of_the_deck_is_on_the_list():
    from hscoach import cards
    from hscoach.counters import RAFAAMS, _rafaam
    real = {c.name for i, c in cards._by_id().items() if i.startswith("TIME_005t") and "faam" in c.name and c.cost
            and c.name != "Baaaafam"}
    assert {_rafaam(r) for r in RAFAAMS} == real and len(real) == 9


def test_void_souls_grow_up_to_ten():
    for played, cost in ((0, 1), (3, 4), (14, 10)):
        t, = totals(side([("s", "Void Soul", 1)] * played, known=["Void Soul"]))
        assert t.value == cost


def test_facts_show_only_for_the_cards_that_use_them():
    facts = {"rituals": 2, "discards": 5}
    t, = totals(side(known=["Kith'ix"])._replace(facts=facts))
    assert (t.title, t.value) == ("Rituals completed", 2)
    t, = totals(side(known=["Duke of Below"])._replace(facts=facts))
    assert (t.title, t.value) == ("Cards discarded", 5)


def test_cards_from_outside_the_deck():
    plays = [Play(SPELL, True, own, "Fireball", 4) for own in (True, False, False)]
    t, = totals(side(known=["Techysaurus"])._replace(plays=plays))
    assert t.value == 2
