"""Who kills whom first?"""
from hscoach.overlay_text import race_row
from hscoach.race import NEVER, clock, race, verdict


def unit(a, h, *flags, k=(), loc=False):
    return dict(i=id(object()), a=a, h=h, f=list(flags), k=list(k), loc=loc)


def side(hp, *board, armor=0, weapon=None):
    out = dict(hero=dict(hp=hp, armor=armor), board=list(board))
    return dict(out, weapon=weapon) if weapon else out


def test_the_example_this_came_from():
    """Turn 5, 20 health each, 11 attack on my board and 4 on theirs."""
    state = dict(me=side(20, unit(6, 5), unit(5, 4)), opp=side(20, unit(4, 4)))
    assert race(state) == (2, 5) and race(state, mine=False) == (5, 2)


def test_what_counts():
    foe = side(20)
    assert clock(side(30), foe) == NEVER
    assert clock(side(30, unit(5, 5)), side(0)) == 0
    assert clock(side(30, unit(10, 5)), side(15, armor=6)) == 3
    assert clock(side(30, unit(5, 5, k=["windfury"])), foe) == 2
    assert clock(side(30, unit(20, 5, "dormant")), foe) == NEVER
    assert clock(side(30, unit(0, 5, loc=True)), foe) == NEVER
    assert clock(side(30, weapon=dict(a=5, h=2)), foe) == 4


def test_taunts_cost_the_first_turn_only():
    mine = side(30, unit(6, 5), unit(5, 4), unit(1, 1))
    assert clock(mine, side(12)) == 1
    assert clock(mine, side(12, unit(1, 1, "taunt"))) == 2           # the 1/1 is enough for it, 11 go to the face
    assert clock(mine, side(11, unit(1, 1, "taunt"))) == 1
    assert clock(mine, side(12, unit(1, 40, "taunt"))) == 2          # nothing gets through this turn
    assert clock(mine, side(11, unit(1, 1, "taunt", "stealth"))) == 1


def test_verdicts():
    assert verdict((5, 2), (5, 4)) == "answered"
    assert verdict((5, 2), (5, 3)) == "stood"
    assert verdict((2, 2), (2, 2)) == ""                              # I am not the slower one
    assert verdict((8, 4), (3, 4)) == "turned"
    assert verdict((3, 2), (0, 2)) == "won"


def test_the_panel_says_facts_only():
    assert race_row((5, 6)) is None and race_row((0, 2)) is None
    right, detail, warn = race_row((5, 2))
    assert right == "me 5, they 2" and warn and "they need 2 turns to kill me" in detail
    assert race_row((NEVER, 1))[0] == "me -, they 1" and "they need 1 turn to" in race_row((NEVER, 1))[1]
    assert "3 of 12 cards" in race_row((5, 2), (3, 12, .25))[1] and "25% of the time" in race_row((5, 2), (3, 12, .25))[1]
    assert "of 12" not in race_row((2, 5), (3, 12, .25))[1]
    assert not race_row((2, 5))[2] and not race_row((2, 2))[2]
    assert not any(word in detail.lower() for word in ("should", "play ", "attack with", "trade"))


def test_the_study_counts_matches_not_turns():
    from hscoach.race_study import rate, report, rows_of
    from test_review import real_match
    rows = rows_of(real_match())
    assert rows and all(r["won"] in (True, False) for r in rows)
    many = [dict(rows[0], match=m, date=f"2026-01-{m + 1:02} 10:00", won=m % 2 == 0, threat=True, big=True, did="stood")
            for m in range(20) for _ in range(5)]
    share, low, high, matches = rate(many)
    assert share == .5 and matches == 20 and high - low > .3            # 100 turns, but only 20 matches
    text = report(many, [("2026-01-01 10:00", "LOST", 5, 1, 0, [("Watfin", "Megafin")])], 20)
    assert "big play, left it" in text and "too few matches" in text and "1 more kept with Watfin into Megafin" in text


def test_a_frozen_minion_misses_one_attack():
    cold = side(30, unit(10, 5, "frozen"))
    assert clock(cold, side(20)) == 3 and clock(cold, side(20), thawed=True) == 2


def test_damage_that_needs_no_attack():
    from hscoach.race import every_turn
    dreadscale = dict(unit(4, 2), n="Dar'Khan Drathir")
    assert every_turn(side(30, dreadscale)) > 0 and every_turn(side(30, dict(dreadscale, k=["silenced"]))) == 0
