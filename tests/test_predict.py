from datetime import datetime, timedelta

from hscoach.evaluate import collect
from hscoach.predict import PastDeck, Predictor, chance_to_appear, history

NOW = datetime(2026, 10, 1)


def deck(name, cards, days_ago=1, cls="MAGE"):
    return PastDeck(name, NOW - timedelta(days=days_ago), cls, 10, {c: i + 1 for i, c in enumerate(cards)})


PAST = [deck("a", ["Frost", "Ice", "Snow"]), deck("b", ["Fire", "Flame", "Burn"]),
        deck("c", ["Fire", "Flame", "Burn"])]


def test_evidence_changes_the_guess():
    model = Predictor()
    before = model.predict(PAST, set(), NOW)
    after = model.predict(PAST, {"Frost"}, NOW)
    assert before["Flame"] > before["Ice"]      # fire decks are more common...
    assert after["Ice"] > after["Flame"]        # ...until we see a frost card


def test_belief_sums_to_one_and_seen_cards_are_not_repeated():
    belief, _ = Predictor().posterior(PAST, {"Frost"}, NOW)
    assert abs(sum(belief) - 1) < 1e-9
    assert "Frost" not in Predictor().predict(PAST, {"Frost"}, NOW)


def test_unknown_card_does_not_break_anything():
    guess = Predictor().predict(PAST, {"Card From Next Expansion"}, NOW)
    assert all(0 <= p <= 1 for p in guess.values())


def test_recent_decks_count_more():
    past = [deck("old", ["Old"], days_ago=120), deck("new", ["New"], days_ago=1)]
    guess = Predictor().predict(past, set(), NOW)
    assert guess["New"] > guess["Old"]


def test_history_never_contains_the_future_or_the_match_itself():
    past = history(PAST + [deck("later", ["X"], days_ago=-1), deck("same", ["X"], days_ago=0)],
                   "MAGE", NOW)
    assert {d.match_id for d in past} == {"a", "b", "c"}


def test_future_matches_cannot_change_a_past_score():
    """The leak test: adding later matches must leave earlier results untouched."""
    real = {"Fire", "Flame", "Burn", "Frost", "Ice", "Snow", "Leak"}
    old = [deck(str(i), ["Fire", "Flame", "Burn"], days_ago=20 + i) for i in range(6)]
    target = deck("t", ["Fire", "Flame", "Leak"], days_ago=5)
    later = [deck(f"l{i}", ["Fire", "Leak"], days_ago=i) for i in range(4)]
    start, end = NOW - timedelta(days=6), NOW - timedelta(days=4)
    decks = sorted(old + [target], key=lambda d: d.date)
    both = sorted(old + [target] + later, key=lambda d: d.date)
    assert collect(decks, start, end, real) == collect(both, start, end, real) != []


def test_calibration_keeps_the_order_and_never_promises_too_much():
    values = [chance_to_appear(x / 100) for x in range(101)]
    assert values == sorted(values)
    assert values[0] == 0 and values[-1] == 0.44
