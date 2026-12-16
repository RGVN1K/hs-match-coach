from datetime import datetime, timedelta

from hscoach.evaluate import collect
from hscoach.predict import UNFAMILIAR, PastDeck, Predictor, Timing, chance_to_appear, history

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
    costs = {c: 3 for c in real}
    a = collect(decks, start, end, real, costs=costs)
    assert a == collect(both, start, end, real, costs=costs) != []


def test_calibration_keeps_the_order_and_never_promises_too_much():
    values = [chance_to_appear(x / 100) for x in range(101)]
    assert values == sorted(values)
    assert values[0] == 0 and values[-1] == 0.44


def test_timing_learns_that_cheap_cards_come_early():
    costs = {"Cheap": 1, "Big": 8}
    older = [PastDeck(str(i), NOW, "MAGE", 10, {"Cheap": 2, "Big": 9}) for i in range(60)]
    timing = Timing(older, costs)
    assert timing.next_turn("Cheap", 1) > 3 * timing.next_turn("Big", 1)
    assert timing.next_turn("Big", 8) > 3 * timing.next_turn("Big", 2)


def test_timing_is_a_probability_even_without_data():
    timing = Timing([], {})
    assert all(0 < timing.next_turn("Anything", t) < 1 for t in range(0, 30))


def test_a_known_deck_is_recognised_and_a_strange_one_is_not():
    past = [deck(str(i), ["Fire", "Flame", "Burn", "Ash"]) for i in range(8)]
    model = Predictor()
    assert model.unfamiliar(past, {"Fire", "Flame"}, NOW) < UNFAMILIAR
    assert model.unfamiliar(past, {"Odd", "Weird", "New"}, NOW) > UNFAMILIAR
    assert model.unfamiliar([], {"Fire"}, NOW) == 1.0
