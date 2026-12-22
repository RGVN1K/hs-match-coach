from hscoach.match import EnemyTurn, Event, Match, Snapshot
from hscoach.review import clear_risk, good_order, held_for_a_reason, key_turns, review, unused_mana
from hscoach.visual import render_html, to_data

IMP = ("Nether Imp", 3, 2)


def match(events=(), playable=None, unspent=0, mine=(), theirs=(), before=(), first=True):
    snap = lambda t, hp: Snapshot(t, 10, hp, 30, [], list(before), [], [], 10, 10, {}, 0)
    after = EnemyTurn(1 if first else 2, list(mine), list(theirs), 30, 30, 1, [], 10, 10, 10, unspent, 0)
    return Match("x", "2026-01-01 10:00", "STANDARD", "RANKED", "WARRIOR", "PRIEST", first, "LOST", 2, "",
                 events=list(events), snapshots=[snap(1, 60), snap(2, 25)], final_health=(0, 5),
                 playable=playable or {}, enemy_turns=[after])


def test_cards_kept_on_purpose_are_not_questioned():
    """Turn 13 of a real match: 9 mana left, holding a Rush minion and a clear against an empty board."""
    hand = [("The Great Dracorex", 8), ("Decimation", 5)]
    assert unused_mana(match(playable={1: (0, hand)}, unspent=9)) == []
    note, = unused_mana(match(playable={1: (2, hand)}, unspent=9))        # now Rush had targets
    assert "The Great Dracorex (8)" in note.text and "Decimation" not in note.text and note.ask
    assert held_for_a_reason("The Coin", 3)


def test_little_mana_or_nothing_to_play_is_fine():
    assert unused_mana(match(playable={1: (0, [("Megafin", 5)])}, unspent=2)) == []
    assert unused_mana(match(playable={1: (0, [])}, unspent=9)) == []


def test_the_enemys_turn_is_matched_when_i_go_second():
    assert len(unused_mana(match(playable={1: (0, [("Megafin", 5)])}, unspent=9, first=False))) == 1


def test_adding_to_a_big_board_is_asked_about_even_when_no_clear_came():
    plays = [Event(1, True, "play", "Megafin"), Event(1, True, "play", "Rockskipper")]
    risky = dict(before=[IMP] * 3, mine=[IMP] * 5)
    note, = clear_risk(match(plays, **risky), {1: (.4, ["Flamestrike"])})
    assert "40%" in note.text and "didn't come" in note.text
    came = plays + [Event(1, False, "play", "Flamestrike")]
    assert "Flamestrike came." in clear_risk(match(came, **risky), {1: (.4, ["Flamestrike"])})[0].text
    assert clear_risk(match(plays, **risky), {1: (.1, ["Flamestrike"])}) == []
    assert clear_risk(match(plays[:1], **risky), {1: (.4, ["Flamestrike"])}) == []


def test_clearing_before_a_random_hit_is_good_order():
    acts = [Event(1, True, "play", "Decimation", foes=4), Event(1, True, "power", "DIE, INSECT!", foes=1)]
    note, = good_order(match(acts))
    assert "20% to 50%" in note.text and not note.ask
    assert good_order(match(acts[::-1])) == []
    late = [acts[0], Event(1, True, "play", "Tank Regiment", foes=1)]      # that one hits when it dies
    assert good_order(match(late)) == []


def test_big_swings_and_the_page():
    m = match()
    note, = key_turns(m)
    assert note.title == "My health fell: 60 to 25"
    notes = review(m)
    assert to_data(m, notes=notes)["notes"][0]["turn"] == 1
    assert "Worth a second look" in render_html(m, notes=notes)


def test_a_real_match_knows_what_was_playable():
    import gzip
    from hscoach.match import parse
    from hscoach.sources import RawMatch
    from test_match import FIXTURE
    m = parse(RawMatch("x", "2026-11-04 18:43", gzip.open(FIXTURE, "rt", encoding="utf-8").read().splitlines()))
    assert m.playable and all(cost >= 0 for _, cards in m.playable.values() for _, cost in cards)
    assert isinstance(review(m), list)


def test_clears_with_a_growing_number_count():
    from hscoach.attention import is_clear
    assert is_clear("Decimation") and is_clear("Flamestrike") and not is_clear("Fireball")


def test_a_swing_says_what_caused_it():
    m = match([Event(1, True, "play", "Watfin")] + [Event(1, False, "play", c) for c in ("Aya, Lotus Kingpin", "Jade Coin", "Jade Coin")])
    m.snapshots[1].my_health, m.snapshots[1].opp_board = 60, [("Aya, Lotus Kingpin", 6, 3), ("Jade Golem", 3, 3), ("Jade Golem", 4, 4)]
    note, = key_turns(m)
    assert note.title == "Their board grew: 0 to 23"
    assert note.text == "They played Aya, Lotus Kingpin; Jade Coin x2. New on their board: Aya, Lotus Kingpin; Jade Golem x2."
