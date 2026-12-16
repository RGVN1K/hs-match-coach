import json
import re

from hscoach.lethal import Decision
from hscoach.match import Event, Match, Snapshot
from hscoach.visual import render_html, split_plan, to_data


def fake_match(card="Fireball"):
    snap = Snapshot(1, 5, 20, 10, [(card, 4)], [], [], [], 10, 10, {}, 0)
    return Match("secret-name.hdtreplay", "2026-01-01 10:00", "STANDARD", "RANKED", "MAGE",
                 "DEATHKNIGHT", True, "LOST", 1, "", events=[Event(1, True, "play", card, "enemy hero")],
                 snapshots=[snap], final_health=(0, 4),
                 decisions=[Decision(1, 10, 5, (), (), (), damage=12,
                                     plan=["The Coin", "Imp -> Wall", "Imp -> face (3 x2)", f"{card} -> face (6)"])])


def page_data(html):
    return json.loads(re.search(r'application/json">(.*?)</script>', html, re.S).group(1))


def test_plan_is_split_into_hits_and_preparation():
    hits, before = split_plan(["The Coin", "Imp -> Wall", "Imp -> face (3 x2)"])
    assert hits == [{"name": "Imp", "damage": 6}]
    assert before == ["The Coin", "Imp -> Wall"]


def test_missed_lethal_bar_adds_up_to_the_claimed_damage():
    lethal = to_data(fake_match())["rounds"][0]["missed"]
    assert sum(h["damage"] for h in lethal["hits"]) == lethal["damage"] == 12


def test_page_is_complete_and_does_not_leak_the_source_name():
    html = render_html(fake_match())
    assert "{{" not in html and "secret-name" not in html
    assert page_data(html)["opp"] == "Death Knight"


def test_odd_card_names_cannot_break_the_page():
    name = "</script><b>x"
    assert page_data(render_html(fake_match(name)))["rounds"][0]["hand"][0]["name"] == name
