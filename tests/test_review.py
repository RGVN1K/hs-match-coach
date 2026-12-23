from hscoach.match import EnemyTurn, Event, Match, Snapshot
from hscoach.review import clear_risk, good_order, held_for_a_reason, half_turns, moments, review, unused_mana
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


def half(**change):
    base = dict(turn=3, mine=True, at=0, cards=[], hit=0, by={}, hitAt=1, removed=0, clears=[], gained=0, new=[], boardAt=2, gainAt=3,
                own=[30, 30], other=[30, 30], board=[0, 0], critical=False, lead=0, attacks=[0, 0], answers=[], before=None,
                race=[(9, 9), (9, 9)], hands=[3, 3], boards=[0, 0])
    return dict(base, **change)


class Result:
    def __init__(self, result):
        self.result = result


def test_a_big_play_only_counts_when_it_changes_the_race():
    play = dict(hit=9, by={"Megafin": 6, "my hero": 3}, removed=5, clears=[(4, 5, "Decimation", "play"), (1, 6, "Megafin", "attack")], other=[30, 21])
    nothing = half(**play, race=[(5, 6), (5, 6)])
    assert moments(None, [nothing]) == [] and not nothing["critical"]
    answered = half(**play, race=[(5, 2), (5, 6)])
    note, = moments(None, [nothing, answered])
    assert note.title == "I removed 5 minions of theirs and hit their hero for 9"
    assert note.text.startswith("They could kill me in 2 turns, now in 6 turns.") and "Decimation took 4 of them at once." in note.text
    assert note.at == 5 and answered["critical"]


def test_a_threat_left_standing_decides_too():
    big = half(hit=12, by={"Watfin": 12}, other=[30, 18], attacks=[1, 2], race=[(6, 2), (4, 2)])
    note, = moments(Result("LOST"), [big])
    assert note.title == "Their threat stood, although I hit their hero for 12"
    assert "My attacks: 2 to the hero, 1 into minions." in note.text and "All 12 came from Watfin." in note.text
    assert moments(Result("WON"), [big]) == []                        # it went the loser's way
    # The faster one doesn't have to answer, and a threat that stands for several turns is told once.
    assert moments(None, [half(race=[(1, 2), (1, 2)])]) == []
    assert len(moments(None, [half(turn=t, race=[(5, 2), (5, 2)]) for t in (3, 4, 5)])) == 1


def test_the_turning_point_and_nothing_after_it():
    halves = [half(turn=1, race=[(9, 9), (9, 9)]), half(turn=2, race=[(9, 3), (2, 5)]),
              half(turn=3, hit=9, by={"Watfin": 9}, race=[(4, 5), (1, 5)])]
    note, = moments(Result("WON"), halves)
    assert note.turn == 2 and note.title == "I went ahead for good" and "I stayed ahead" in note.text


def test_a_card_that_would_have_bought_time():
    from hscoach.review import kept_answers
    unit = lambda i, a, h: dict(i=i, id="", n="Chillwind Yeti", a=a, h=h, loc=False, f=[], k=[])
    side = lambda hp, *board: dict(hero=dict(hp=hp, armor=0), board=list(board))
    table = dict(me=side(20), opp=side(30, unit(1, 6, 3), unit(2, 5, 2)))
    kept = half(race=[(9, 2), (9, 2)], before=table, answers=[("Consecration", 3, "clear"), ("Frost Nova", 3, "freeze")])
    note, = kept_answers(None, [kept])
    assert note.title == "Consecration stayed in my hand" and note.ask          # 2 damage leaves a 6/1: 4 turns
    assert "in 2 turns, and in 2 turns after my turn" in note.text and "they would have needed 4 turns. Frost Nova (freeze): 3 turns." in note.text
    assert kept_answers(None, [dict(kept, cards=["Consecration", "Frost Nova"])]) == []
    assert kept_answers(None, [dict(kept, race=[(1, 2), (1, 2)])]) == []        # I win first


def test_the_page_defines_what_it_calls():
    import re
    from hscoach.visual import ASSETS
    page = (ASSETS / "report.html").read_text(encoding="utf-8")
    start = next(l for l in page.splitlines() if l.startswith("head(); "))
    assert set(re.findall(r"\b([a-z]+)\(", start)) - {"if", "go"} <= set(re.findall(r"function ([a-z]+)\(", page)) | {"scrollIntoView", "getElementById", "then"}


def test_only_the_biggest_moments_in_match_order():
    many = [half(turn=t, hit=8 + t, by={"Watfin": 8 + t}, race=[(9, 9), (3 if t > 9 else 6, 9)]) for t in range(1, 13)]
    assert [n.turn for n in moments(None, many)] == [10, 11, 12]


def test_the_page_shows_every_turn():
    from hscoach.visual import film
    m = real_match()
    halves = half_turns(m)
    assert {h["turn"] for h in halves} == {t for t in range(1, m.turns + 1) if film(m, t)}
    undone = {id(a) for a, b in zip(m.steps, m.steps[1:]) if b.kind == "rewind"}
    played = [s.name for s in m.steps if s.kind in ("play", "power", "use") and id(s) not in undone]
    assert sorted(c for h in halves for c in h["cards"]) == sorted(played)
    page = render_html(m, notes=review(m))
    assert "Every turn" in page and "What decided it" in page
    assert len(to_data(m)["halves"]) == len(halves)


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


def test_rating_page_mixes_kinds_and_matches(tmp_path):
    import json
    import re
    from hscoach.visual import save_rating_page
    matches = []
    for day in range(1, 9):
        m = match(playable={1: (0, [("Megafin", 5)])}, unspent=9)
        m.date = f"2026-01-{day:02} 10:00"
        matches.append(m)
    path, n, _ = save_rating_page(iter(matches), tmp_path)
    html = path.read_text(encoding="utf-8")
    items = json.loads(re.search(r'application/json">(.*?)</script>', html, re.S).group(1))["notes"]
    assert n == len(items) == 5 and "{{" not in html                     # five of a kind, from different matches
    assert [i["kind"] for i in items].count("mana") == 5
    assert all((path.parent / i["page"]).exists() for i in items)


def test_the_film_shows_the_table_after_every_step():
    import gzip
    from hscoach.match import parse
    from hscoach.sources import RawMatch
    from hscoach.visual import card_ids, film
    from test_match import FIXTURE
    m = parse(RawMatch("x", "2026-11-04 18:43", gzip.open(FIXTURE, "rt", encoding="utf-8").read().splitlines()))
    for snap in {s.turn: s for s in m.snapshots}.values():
        start = [s for s in film(m, snap.turn) if s["mine"] and s["kind"] == "start"][-1]["state"]
        assert [(c["n"], c["a"], c["h"]) for c in start["me"]["board"]] == snap.my_board
        assert [(c["n"], c["a"], c["h"]) for c in start["opp"]["board"]] == snap.opp_board
        assert [(c["n"], c["c"]) for c in start["me"]["hand"]] == snap.hand
        assert start["me"]["hero"]["hp"] + start["me"]["hero"]["armor"] == snap.my_health
        assert len(start["opp"]["hand"]) == len(snap.opp_hand)
    acts = [s for t in range(1, m.turns + 1) for s in film(m, t) if s["kind"] in ("play", "use", "power", "attack")]
    assert len(acts) == sum(e.kind in ("play", "use", "power", "attack") for e in m.events)
    assert card_ids(m) and "" not in card_ids(m)


def test_pictures_are_fetched_once_and_gaps_are_named(tmp_path):
    from hscoach.art import Art
    asked = []

    def fetch(url):
        asked.append(url.rsplit("/", 1)[1])
        if "CORE_CS2_029" in url or "NOPE" in url:
            raise OSError("404")
        return b"picture"
    art = Art(tmp_path, fetch=fetch, background=False)
    # Fireball's Core version has no picture here, so the older version of the same card is used.
    assert art.fetch_all("card", {"EX1_277", "CORE_CS2_029", "NOPE"}) == ["NOPE"]
    assert art.file("card", "CORE_CS2_029").exists()
    before = len(asked)
    assert art.fetch_all("card", {"EX1_277", "NOPE"}) == ["NOPE"] and len(asked) == before     # not asked twice
    art.fetch_all("card", {"NOPE"}, again=True)
    assert len(asked) == before + 1


def test_every_card_name_on_the_page_has_an_id():
    import gzip
    from hscoach.match import parse
    from hscoach.sources import RawMatch
    from hscoach.visual import card_ids, card_map
    from test_match import FIXTURE
    m = parse(RawMatch("x", "2026-11-04 18:43", gzip.open(FIXTURE, "rt", encoding="utf-8").read().splitlines()))
    names = card_map(m)
    shown = {e.card for e in m.events if e.kind in ("play", "power", "use", "draw")}
    shown |= {n for s in m.snapshots for n in s.deck_left} | {h["srcName"] for s in m.steps for h in s.hits}
    assert not {n for n in shown - {"my hero", "enemy hero"} if n not in names}
    assert set(names.values()) <= card_ids(m)


def test_hits_explain_every_lost_point_of_health():
    import gzip
    from hscoach.match import parse
    from hscoach.sources import RawMatch
    from test_match import FIXTURE
    m = parse(RawMatch("x", "2026-11-04 18:43", gzip.open(FIXTURE, "rt", encoding="utf-8").read().splitlines()))
    total = 0
    for a, b in zip(m.steps, m.steps[1:]):
        if b.kind == "rewind":
            continue
        for side in ("me", "opp"):
            before, after = a.state[side]["hero"], b.state[side]["hero"]
            lost = before["hp"] + before["armor"] - after["hp"] - after["armor"]
            logged = sum(h["n"] * (1 if h["kind"] == "damage" else -1) for h in b.hits if h["dst"] == before["i"])
            assert lost <= logged                    # never more than the hits say; less means Armor was gained
            total += max(logged, 0)
    assert total > 0
    attack = next(s for s in m.steps if s.kind == "attack" and s.hits)
    assert (attack.hits[0]["src"], attack.hits[0]["dst"]) in {(attack.source, attack.target), (attack.target, attack.source)}


def real_match():
    import gzip
    from hscoach.match import parse
    from hscoach.sources import RawMatch
    from test_match import FIXTURE
    return parse(RawMatch("x", "2026-11-04 18:43", gzip.open(FIXTURE, "rt", encoding="utf-8").read().splitlines()))


def test_damage_summary_leaves_out_what_was_rewound():
    from hscoach.review import damage
    m = real_match()
    found = damage(m)
    undone = {id(a) for a, b in zip(m.steps, m.steps[1:]) if b.kind == "rewind"}
    assert undone and found["me"] == sorted(found["me"], key=lambda e: -e["n"])
    for side in ("me", "opp"):
        expected = sum(h["n"] for s in m.steps if id(s) not in undone for h in s.hits
                       if h["kind"] == "damage" and h["dst"] == s.state[side]["hero"]["i"])
        assert sum(e["n"] for e in found[side]) == expected


def test_a_note_opens_the_film_at_its_moment():
    from hscoach.review import Note, moment
    from hscoach.visual import film
    m = real_match()
    turn = next(t for t in range(1, m.turns + 1) if any(s["kind"] == "play" and s["mine"] for s in film(m, t)))
    steps = film(m, turn)
    i = next(i for i, s in enumerate(steps) if s["kind"] == "play")
    assert moment(Note(turn, "order", "", "", card=steps[i]["name"]), steps) == i
    assert steps[moment(Note(turn, "mana", "", ""), steps)]["mine"]
    for n in moments(m):
        assert 0 <= moment(n, film(m, n.turn)) < len(film(m, n.turn))
    assert moment(Note(1, "mana", "", ""), []) == 0


def test_a_hero_skin_can_use_the_plain_hero():
    from hscoach.cards import versions
    assert versions("HERO_06bc")[0] == "HERO_06"


def test_every_page_can_lead_to_the_other_matches(tmp_path):
    from hscoach.visual import have_review, review_list, save_review
    a, b = match(), match()
    b.date, b.opp_class = "2026-01-02 10:00", "MAGE"
    first = save_review(b, tmp_path, "b.zip")
    save_review(a, tmp_path, "a.zip")
    save_review(a, tmp_path, "a.zip")                       # made again: still one entry
    assert [m["opp"] for m in review_list(tmp_path)] == ["Mage", "Priest"]
    assert 'src="matches.js"' in first.read_text(encoding="utf-8")
    assert have_review(tmp_path, "b.zip") == first and have_review(tmp_path, "c.zip") is None
    first.unlink()
    assert len(review_list(tmp_path)) == 1 and have_review(tmp_path, "b.zip") is None


def test_attacks_and_effects_are_told_apart():
    m = real_match()
    for s in m.steps:
        for h in s.hits:
            assert h["attack"] or not h["back"]
            if h["attack"]:
                assert s.kind == "attack" or h["src"] != s.source       # playing a card is never an attack
        if s.kind == "attack" and any(h["src"] == s.source and h["dst"] == s.target for h in s.hits):
            assert any(h["attack"] for h in s.hits)
