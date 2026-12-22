from hscoach.attention import board_clear, burn, damage, is_clear, is_secret


def test_board_clears_are_told_apart_from_slow_effects():
    for name in ("Flamestrike", "Hellfire", "Twisting Nether", "Blizzard", "Holy Nova", "Fan of Knives"):
        assert is_clear(name), name
    for name in ("Fireball", "Dreadscale", "Iceblood Garrison", "Titanic Thrasher", "Enter the Coliseum"):
        assert not is_clear(name), name


def test_burn_counts_only_what_can_hit_my_face():
    assert burn("Fireball") == 6 and burn("Leeroy Jenkins") == 6 and burn("Hellfire") == 3
    assert burn("Backstab") == 0 and burn("River Crocolisk") == 0 and burn("Flamestrike") == 0


def test_secrets_are_recognised():
    assert is_secret("Counterspell") and not is_secret("Fireball")


def test_chances_add_up_without_passing_certainty():
    chance, which = board_clear({"Flamestrike": .3, "Blizzard": .2, "Fireball": .5})
    assert abs(chance - (1 - .7 * .8)) < 1e-9 and [c for c, _ in which] == ["Flamestrike", "Blizzard"]
    assert board_clear({"Fireball": .5}) is None


def test_lethal_needs_the_mana_and_the_damage():
    d = damage(board=5, health=10, chances={"Fireball": .1, "Pyroblast": .1, "Frostbolt": .1}, mana=5)
    assert [c for c, _, _ in d["lethal"]] == ["Fireball"]            # Pyroblast costs 10
    assert damage(board=10, health=10, chances={}, mana=5)["board"] == 10


def test_no_board_clear_when_my_board_is_empty_or_out_of_reach():
    chances = {"Flamestrike": .3, "Shadow Word: Ruin": .3}
    assert board_clear(chances, attacks=[]) is None
    chance, which = board_clear(chances, attacks=[2, 3])                # Ruin needs 5+ Attack
    assert [c for c, _ in which] == ["Flamestrike"] and abs(chance - .3) < 1e-9
    assert len(board_clear(chances, attacks=[6])[1]) == 2


def test_their_hero_power_counts_as_damage():
    from hscoach.attention import hero_power
    assert hero_power("DIE, INSECT!") == 8 and hero_power("Fireblast") == 1
    assert hero_power("Lesser Heal") == 0 and hero_power("Blessing of the Moon") == 0
    d = damage(board=3, health=10, chances={}, mana=5, power=8)
    assert d["board"] == 11 and d["power"] == 8


def test_deck_counts_only_when_they_matter():
    from hscoach.attention import decks
    assert decks(22, 25) is None                       # close and both have plenty
    assert decks(22, 49) == dict(mine=22, theirs=49, low=False)   # Azalina: 40 cards against 30
    assert decks(8, 9) == dict(mine=8, theirs=9, low=False)       # both running out
    assert decks(4, 30)["low"]                          # I am nearly out


def test_clear_chance_follows_who_is_ahead():
    from hscoach.attention import clear_chance
    behind, even, ahead = (clear_chance(.15, 7, 3, 3 - d) for d in (-3, 0, 3))
    assert behind < even < ahead
    assert clear_chance(.3, 7, 3, 3) > clear_chance(.05, 7, 3, 3)       # their cards still count
    assert 0 < clear_chance(0, 1, 0, 7) < clear_chance(1, 30, 7, 0) < 1
