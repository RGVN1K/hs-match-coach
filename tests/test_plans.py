"""What my decks try to do."""
from hscoach import plans
from test_review import real_match

from hscoach.review import half_turns


class Deck:
    """Just enough of a match to recognise a deck."""

    def __init__(self, my_class, *hand):
        self.my_class, self.snapshots, self.mulligan, self.events = my_class, [], [], []
        step = type("Step", (), dict(state=dict(me=dict(hand=[dict(n=n) for n in hand]))))
        self.steps = [step]


def test_a_deck_is_known_by_its_card_not_its_name():
    assert plans.plan_of(Deck("DRUID", "Chef Neth'rek")).key == "chef"
    assert plans.plan_of(Deck("PRIEST", "Azalina Soulsever")).key == "azalina"
    # Copied from the enemy it says nothing about my deck.
    assert plans.plan_of(Deck("PRIEST", "Jailhouse Manastorm")) is None
    assert plans.plan_of(Deck("WARLOCK", "Tiny Rafaam", "Giant Rafaam", "Mindflayer R'faam")).key == "rafaam"
    assert plans.plan_of(Deck("WARLOCK", "Tiny Rafaam")) is None


def test_every_plan_has_its_facts_and_its_card():
    from hscoach.cards import _by_name
    for p in plans.PLANS:
        assert p.card in _by_name() and all(f in plans.FACTS for f in p.facts)
        assert not p.row or p.row in plans.ROWS or p.row == "ahead"


def test_numbers_of_a_real_match_and_what_is_usual(tmp_path):
    from hscoach.visual import render_html, to_data
    m = real_match()
    halves, plan = half_turns(m), plans.plan_of(m)
    assert plan and plan.key == "manastorm"
    facts = plans.numbers(m, halves)
    assert facts["manastorm"] and 0 <= facts["ahead"] <= 100
    plans.remember(tmp_path, [plans.entry(m, halves)])
    plans.remember(tmp_path, [plans.entry(m, halves), None])
    known = plans.load(tmp_path)
    assert len(known) == 1
    assert plans.summary(m, halves, known)["facts"][0]["usual"] == []          # never compared with itself
    for i in range(6):
        known[f"other {i}"] = dict(plan=plan.key, won=i < 3, facts=dict(facts, manastorm=5 if i < 3 else None))
    first = plans.summary(m, halves, known)["facts"][0]
    assert first["usual"] == ["5", "never"]
    assert to_data(m, known=known)["plan"]["wins"] == 3 and "My plan" in render_html(m, known=known)
    assert "Early Manastorm" in plans.table(known.values())
