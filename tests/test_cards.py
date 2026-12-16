from hscoach import cards


def test_cache_gives_the_same_cards_and_survives_damage(tmp_path, monkeypatch):
    cache = tmp_path / "cards.json"
    calls = []
    few = [cards.Card("A", "Café", 3, 4, True, "Deal $2 damage.", 7)]
    monkeypatch.setattr(cards, "_read_package", lambda: calls.append(1) or few)
    assert cards.load_cards(cache) == few           # reads the package and writes the cache
    assert cards.load_cards(cache) == few           # now from the cache
    assert len(calls) == 1
    cache.write_text("[[broken", encoding="utf-8")
    assert cards.load_cards(cache) == few
    assert len(calls) == 2


def test_lookups():
    assert cards.card_name("CS2_029") == "Fireball"
    assert cards.card_name(None) == "?" and cards.card_name("NEW_999") == "NEW_999"
    assert cards.collectible_costs()["Fireball"] == 4
    assert cards.collectible_costs()["Deathwing"] == 10                # a hero portrait of that name costs 0
    assert cards.hero_class("HERO_08") == "MAGE"
    assert cards.name_from_dbf(cards._by_id()["CS2_029"].dbf_id) == "Fireball"


def test_card_text_is_shown_the_way_players_see_it():
    assert cards.readable("[x]<b>Taunt</b>\n<b>Deathrattle:</b>& Summon two\n2/4 Cubs.") == \
        "Taunt. Deathrattle: Summon two 2/4 Cubs."
    assert cards.readable("Deal $6 damage. Restore #3 Health.") == "Deal 6 damage. Restore 3 Health."
    assert cards.readable("Gain <b>Charge</b>.@ <i>({0} left!)</i>@ <i>(Ready!)</i>") == "Gain Charge."
    assert cards.readable("Summon two\n@/4 Demons.") == "Summon two ?/4 Demons."
    assert cards.readable("<b>Shatter</b>\nDraw 3.@Draw 3 minions.") == "Shatter. Draw 3."
    assert cards.readable("<b>Herald</b> {0}.\nDraw a card.") == "Herald. Draw a card."
    assert cards.readable("Gain @ |4(<b>Corpse</b>, <b>Corpses</b>).") == "Gain ? Corpses."
    assert cards.readable("Draw a card.~GAMEPLAY_ASPROXY_BE_997") == "Draw a card."


def test_no_markup_is_left_in_any_collectible_card():
    import re
    for card in cards._by_id().values():
        if card.collectible:
            left = re.findall(r"[<>@~{}|_$#]|\[x\]", cards.readable(card.description))
            assert not left, (card.name, cards.readable(card.description))


def test_describe():
    assert cards.describe("Fireball") == ("4 mana, Fire spell", "Deal 6 damage.")
    facts, text = cards.describe("Skywall Sentinel")
    assert facts == "2 mana, 0/2, Elemental minion" and text.startswith("Taunt")
    assert cards.describe("Hogger")[0].startswith("6 mana, 4/4")      # the minion, not the hero portrait
    assert cards.describe("Jim Raynor")[0].startswith("7 mana")
    assert cards.describe("Not a card") is None
