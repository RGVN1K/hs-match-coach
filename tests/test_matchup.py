"""What two decks can do to each other, read from their cards."""
from collections import Counter
from datetime import date
from types import SimpleNamespace

from hscoach import deck_text, kinds, matchup
from hscoach.decklists import DeckList


def deck(name, hero, **cards):
    return DeckList(name, "", date(2026, 12, 1), hero, "STANDARD", Counter({k.replace("_", " "): n for k, n in cards.items()}))


def side(name, want, *names):
    return matchup.Side(name, [DeckList(name, "", date(2026, 12, 1), "MAGE", "STANDARD", Counter(names))], want)


def test_numbers_come_from_the_text():
    assert deck_text.burn("Frostbolt") == 3 and deck_text.burn("Holy Smite") == 0           # only minions
    assert deck_text.burn("Kayn Sunfury") > 0 and deck_text.burn("Bloodfiend") == 0         # Charge; damage to minions
    assert deck_text.life("Shield Block") == 5 and deck_text.life("Frostbolt") == 0
    assert deck_text.takes("Hex") and not deck_text.takes("Drain Soul")                     # Lifesteal is no steal


def test_chance_to_have_drawn_one():
    assert deck_text.in_hand_by(0, 30, 5) == 0 and deck_text.in_hand_by(30, 30, 1) == 1
    assert abs(deck_text.in_hand_by(1, 30, 5) - 8 / 30) < 1e-9
    assert deck_text.in_hand_by(2, 30, 5) < deck_text.in_hand_by(2.5, 30, 5) < deck_text.in_hand_by(3, 30, 5)


def test_forty_health_is_told_in_turns_of_my_own_matches():
    me, them = side("my deck", "board", "Azalina Soulsever"), side("Burn Mage", "hit", *["Frostbolt"] * 4)
    assert me["health"] == 40 and me["size"] == 40
    title, text = matchup.points(me, them)[0]
    assert title == "10 more Health" and "turns" not in text                                # nothing known yet
    past = [dict(last=2, plan=["Hits my hero"])] * 5 + [dict(last=9, plan=["Outlasts me"])]
    assert "the last 10 damage took them 2 turns" in matchup.points(me, them, past)[0][1]
    assert "They have 10 more Health" in [t for t, _ in matchup.points(them, me)]


def test_the_last_ten_damage():
    half = lambda turn, hit, mine=False: dict(turn=turn, hit=hit, mine=mine)
    halves = [half(1, 0), half(2, 12), half(3, 4), half(3, 30, True), half(4, 7)]
    assert matchup.last_ten(SimpleNamespace(result="LOST", turns=4), halves) == 2
    assert matchup.last_ten(SimpleNamespace(result="WON", turns=4), halves) is None
    assert matchup.last_ten(SimpleNamespace(result="LOST", turns=1), halves[:1]) is None


def test_old_matches_get_their_kind_from_the_lists_of_today(tmp_path):
    lists = [deck("Burn Mage", "MAGE", Frostbolt=2, Fireball=2, Runed_Orb=2), deck("Ice Mage", "MAGE", Blizzard=2, Runed_Orb=2)]
    game = lambda day, won: dict(date=f"2026-{day} 10:00", me="PRIEST", mine="azalina", opp="MAGE", cards=["Fireball", "Frostbolt"],
                                 won=won, turns=8, last=None)
    matchup.remember(tmp_path, [("a", game("12-20", True)), ("b", game("12-21", False)), ("c", game("01-02", True)), None])
    past = matchup.history(matchup.load(tmp_path), lists, {"Burn Mage": "hit", "Ice Mage": "board"})
    assert [e["kind"] for e in past] == ["Burn Mage"] * 2                                   # January had other sets
    rows = matchup.record(past, "azalina", side("Burn Mage", "hit", "Frostbolt"))
    assert [(w, n) for _, w, n, _ in rows] == [(1, 2)] * 3
    path, n, _ = matchup.save_page(tmp_path, lists)
    assert n == 2 and "{{" not in path.read_text(encoding="utf-8")


def test_twins_and_the_card_that_tells_them_apart():
    same = {f"C{i}": 2 for i in range(14)}
    a, b = deck("Burn Mage", "MAGE", Frostbolt=2, **same), deck("Other Mage", "MAGE", Fireball=2, **same)
    (share, *_), = kinds.twins(kinds.by_kind([a, b]))
    assert share > .9 and kinds.tells([a.cards] * 3, [b.cards] * 3, [a.cards, b.cards]) == (["Frostbolt"], ["Fireball"])


def test_a_card_with_a_rule_for_the_deck_names_it():
    zee = deck("Herald Shaman", "SHAMAN", **{"Mug'Zee": 1, "Kayn_Sunfury": 2})
    mug = deck("Herald Shaman", "SHAMAN", **{"Mug'Zee": 1, "Frostbolt": 2})
    both = deck("Herald Shaman", "SHAMAN", Frostbolt=2, Kayn_Sunfury=2)
    assert (zee.kind, mug.kind, both.kind) == ("Zee Shaman", "Mug Shaman", "Herald Shaman")


def test_some_decks_are_named_by_two_cards_together():
    void = {"Irida_Sinseeker": 1, "C'Thun, Eye of the Empire": 1}
    assert deck("C'Thun Demon Hunter", "DEMONHUNTER", **void).kind == "Void C'Thun Demon Hunter"
    assert deck("Quest Demon Hunter", "DEMONHUNTER", Irida_Sinseeker=1).kind == "Quest Demon Hunter"
    assert deck("Pure Paladin", "PALADIN", **{"Gnomish Aura": 2, "Mekkatorque's Aura": 1}).kind == "Aura Paladin"
    assert deck("Pure Paladin", "PALADIN", Consecration=2).kind == "Holy Paladin"


def test_the_time_i_had_against_a_deck_with_a_finisher():
    half = lambda turn, mine, hit=0, *names: dict(turn=turn, mine=mine, hit=hit, cards=list(names))
    halves = [half(1, True, 5), half(1, False), half(2, True, 7), half(2, False, 0, "Timethief Rafaam")]
    assert matchup.finish(SimpleNamespace(steps=[]), halves) == ("Timethief Rafaam", 2)
    past = [dict(kind="Rafaam Warlock", end=["Timethief Rafaam", t]) for t in (13, 12)] + [dict(kind="Zoo Warlock", end=None)]
    title, text = matchup._clock(dict(end=("Timethief Rafaam", 2), turns=2), past, "Rafaam Warlock", halves)
    assert "on turn 2" in text and "12 damage, 6.0 a turn" in text and "turns 12, 13" in text
    assert "before they got there" in matchup._clock(dict(end=None, turns=2), past, "Rafaam Warlock", halves)[1]
    assert matchup._clock(dict(end=None, turns=2), past, "Zoo Warlock", halves) is None


def test_a_quest_is_done_when_none_is_left():
    step = lambda turn, *q: SimpleNamespace(kind="end", turn=turn, state={"me": {}, "opp": {"hero": {}, "quests": list(q)}})
    steps = [step(1), step(1, "a", "b"), step(4, "a"), step(7), step(8)]
    assert matchup.finish(SimpleNamespace(steps=steps), []) == ("their quest", 7)
    assert matchup.finish(SimpleNamespace(steps=steps[:3]), []) is None


def test_both_plans_of_a_deck_count():
    them = side("Two ways", "outlast+hit", *["Frostbolt"] * 4)
    past = [dict(last=2, plan=["Outlasts me", "Hits my hero"])] * 5
    assert "decks that hit my hero" in matchup.points(side("my deck", "board", "Azalina Soulsever"), them, past)[0][1]
