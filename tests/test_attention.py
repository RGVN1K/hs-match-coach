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
