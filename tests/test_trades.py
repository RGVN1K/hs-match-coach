"""Trades that were better in every way."""
from collections import Counter

from hscoach.match import Step
from hscoach.review import trades
from hscoach.trades import better, better_trades, fight


def unit(i, a, h, *flags, name="Chillwind Yeti", id="CORE_CS2_182", k=()):
    return dict(i=i, id=id, n=name, a=a, h=h, hurt=False, loc=False, f=list(flags), k=list(k))


def state(mine, foes, secrets=0, face=30):
    side = lambda i, board, hp: dict(hero=dict(i=i, id="", hp=hp, armor=0, atk=0), board=board, hand=[], deck=9, mana=0, max=9, secrets=0)
    out = dict(me=side(100, mine, 30), opp=side(200, foes, face))
    out["opp"]["secrets"] = secrets
    return out


class Played:
    def __init__(self, *steps):
        self.steps = list(steps)


def attack(source, target, after, *hits):
    return Step(3, True, "attack", "", "Chillwind Yeti", source, target, "", list(hits), after)


def wasteful(**change):
    """My 5/5 kills a 2/2 and my 2/2 bounces off a 5/4. The other way round both die."""
    start = state([unit(1, 5, 5), unit(2, 2, 2)], [unit(3, 2, 2), unit(4, 5, 4)], **change)
    middle = state([unit(1, 5, 3), unit(2, 2, 2)], [unit(4, 5, 4)], **change)
    end = state([unit(1, 5, 3)], [unit(4, 5, 2)], **change)
    return Played(Step(3, True, "start", state=start), attack(1, 3, middle), attack(2, 4, end))


def test_a_fight():
    pos = (30, 0, 0, ((1, 5, 5, False, False),), ((3, 2, 2, True, False),))
    after = fight(pos, 1, 3)
    assert after[3] == ((1, 5, 3, False, False),) and after[4] == ((3, 2, 2, False, False),)      # the shield went
    poison = (30, 0, 0, ((1, 1, 1, False, True),), ((3, 0, 9, False, False),))
    assert fight(poison, 1, 3)[4] == ()


def test_weakening_a_big_minion_is_not_a_mistake():
    pos = (30, 0, 0, ((1, 2, 2, False, False),), ((3, 5, 9, False, False),))
    assert better(fight(pos, 1, 0), fight(pos, 1, 3)) is None


def test_it_finds_the_trade_that_kills_one_more():
    m = wasteful()
    # Here the 5/5 dies to the 5/4, so it is no trade that is better in every way ...
    assert better_trades(m) == []
    # ... but with 6 health it lives.
    for s in m.steps:
        s.state["me"]["board"][0]["h"] += 1
    (turn, saved, killed, real, line, film), = better_trades(m)
    assert (turn, saved, killed) == (3, 0, 1) and len(line) == 2
    assert [u["i"] for u in film[-1]["state"]["opp"]["board"]] == []
    assert [(u["i"], u["h"]) for u in film[-1]["state"]["me"]["board"]] == [(1, 1)]
    assert m.steps[0].state["opp"]["board"][1]["h"] == 4           # the real match stays as it was
    note, = trades(m)
    assert note.kind == "trade" and note.line and note.ask


def test_it_claims_nothing_when_something_else_may_be_going_on():
    def good(**change):
        m = wasteful(**change)
        for s in m.steps:
            s.state["me"]["board"][0]["h"] += 1
        return m
    seen = Counter()
    assert better_trades(good(secrets=1), seen) == [] and seen["special text or a secret"]
    m, seen = good(), Counter()
    m.steps[-1].state["me"]["board"][0]["h"] -= 1                   # the game logged something else
    assert better_trades(m, seen) == [] and seen["not as logged"]
    m, seen = good(), Counter()
    m.steps[0].state["opp"]["board"][1]["f"].append("taunt")        # the 2/2 could not have been attacked first
    assert all(line[0][1] for *_, line, _ in better_trades(m))
