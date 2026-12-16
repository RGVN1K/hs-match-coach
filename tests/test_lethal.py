import random

from hearthstone.enums import CardType, GameTag

from hscoach.lethal import (AFTER_TAUNTS, HERO, NEVER, NOW, Attacker, Burn, Decision, Setup, Taunt,
                            best_damage, best_line, hero_protection, missed, stops_fatal_damage)


def minion(attack, face=NOW, swings=1, health=5, name="Minion"):
    return Attacker(name, attack, health, swings, face)


def damage(attackers=(), burns=(), taunts=(), mana=10, **kw):
    return best_damage(attackers, burns, taunts, mana, **kw)[0]


def test_attacks_and_burn_add_up_within_mana():
    assert damage([minion(3), minion(2)], [Burn("Fireball", 4, 6)], mana=4) == 11
    assert damage([minion(3), minion(2)], [Burn("Fireball", 4, 6)], mana=3) == 5


def test_best_mix_of_cards_is_chosen():
    burns = [Burn("Big", 5, 6), Burn("Small", 3, 4), Burn("Small", 3, 4)]
    assert damage(burns=burns, mana=6) == 8


def test_coin_unlocks_a_card():
    coin = Burn("The Coin", 0, 0, face=False, aimed=False, mana=1)
    assert damage(burns=[coin, Burn("Fireball", 4, 6)], mana=3) == 6


def test_taunt_blocks_then_the_cheapest_attacker_clears_it():
    team = [minion(6, AFTER_TAUNTS), minion(2, AFTER_TAUNTS)]
    assert damage(team, taunts=[Taunt("Wall", 1, 2)]) == 6
    assert damage(team, taunts=[Taunt("Wall", 1, 9)]) == 0


def test_rush_minion_can_clear_but_not_go_face():
    team = [minion(5, AFTER_TAUNTS), minion(4, NEVER)]
    assert damage(team, taunts=[Taunt("Wall", 1, 4)]) == 5
    assert damage([minion(4, NEVER)]) == 0


def test_divine_shield_needs_an_extra_hit():
    team = [minion(5, AFTER_TAUNTS), minion(1, AFTER_TAUNTS)]
    assert damage(team, taunts=[Taunt("Wall", 1, 1, shield=True)]) == 0
    assert damage(team + [minion(2, AFTER_TAUNTS)], taunts=[Taunt("Wall", 1, 1, shield=True)]) == 5


def test_windfury_second_swing_needs_to_survive():
    wall = [Taunt("Wall", 4, 3)]
    assert damage([minion(3, AFTER_TAUNTS, swings=2, health=5)], taunts=wall) == 3
    assert damage([minion(3, AFTER_TAUNTS, swings=2, health=4)], taunts=wall) == 0


def test_deathrattle_taunt_is_never_assumed_gone():
    assert damage([minion(9, AFTER_TAUNTS)] * 2, taunts=[Taunt("Egg", 0, 1, tricky=True)]) == 0


def test_weapon_replaces_hero_attack_and_costs_mana():
    sword = Setup("Sword", 3, Attacker(HERO, 4, 20, 1, NOW), hero=True)
    assert best_line([minion(2)], [], [], 3, setups=[sword])[0] == 6
    assert best_line([minion(2)], [], [], 2, setups=[sword])[0] == 2
    assert best_line([minion(1, name=HERO)], [], [], 3, setups=[sword])[0] == 4


def simulate(attackers, burns, taunts, mana):
    """An independent, deliberately dumb player that tries every order of every action."""
    best = 0

    def play(team, hand, walls, mana, dealt):
        nonlocal best
        best = max(best, dealt)
        for i, (a, swings, hp) in enumerate(team):
            if not swings:
                continue
            others = team[:i] + team[i + 1:]
            if not walls and a.face != NEVER:
                play(others + [(a, swings - 1, hp)], hand, walls, mana, dealt + a.attack)
            for j, (t, life, shield) in enumerate(walls):
                rest = walls[:j] + walls[j + 1:]
                life2, shield2 = (life, False) if shield else (life - a.attack, False)
                hp2 = hp - t.attack
                play(others + ([(a, swings - 1, hp2)] if hp2 > 0 else []), hand,
                     rest + ([(t, life2, shield2)] if life2 > 0 else []), mana, dealt)
        for i, b in enumerate(hand):
            if b.cost > mana:
                continue
            rest_hand = hand[:i] + hand[i + 1:]
            play(team, rest_hand, walls, mana - b.cost + b.mana, dealt + b.damage)
            if b.aimed:
                for j, (t, life, shield) in enumerate(walls):
                    life2 = life if shield else life - b.damage
                    play(team, rest_hand, walls[:j] + walls[j + 1:]
                         + ([(t, life2, False)] if life2 > 0 else []), mana - b.cost, dealt)

    play([(a, a.swings, a.health) for a in attackers], list(burns),
         [(t, t.health, t.shield) for t in taunts], mana, 0)
    return best


def test_search_against_brute_force():
    """The clever search may never promise more than the dumb simulator can really do."""
    rng, equal = random.Random(1), 0
    for _ in range(400):
        walls = [Taunt(f"T{i}", rng.randint(0, 4), rng.randint(1, 5), rng.random() < .3)
                 for i in range(rng.randint(0, 2))]
        team = [Attacker(f"A{i}", rng.randint(1, 5), rng.randint(1, 5), rng.choice([1, 1, 2]),
                         rng.choice([AFTER_TAUNTS if walls else NOW] * 3 + [NEVER]))
                for i in range(rng.randint(0, 3))]
        burns = [Burn(f"B{i}", rng.randint(0, 4), rng.randint(1, 5)) for i in range(rng.randint(0, 2))]
        if rng.random() < .3:
            burns.append(Burn("The Coin", 0, 0, face=False, aimed=False, mana=1))
        mana = rng.randint(0, 6)
        ours, truth = damage(team, burns, walls, mana), simulate(team, burns, walls, mana)
        assert ours <= truth
        equal += ours == truth
    assert equal >= 395


# ---- effects that save the enemy hero ---------------------------------------
class FakeEntity:
    def __init__(self, id, kind, card_id="", controller=None, **tags):
        self.id, self.type, self.card_id = id, kind, card_id
        self.tags, self.controller = tags.get("tags", {}), controller


def protection(card_id, kind, attached=True):
    opp = FakeEntity(2, CardType.PLAYER)
    opp.hero = FakeEntity(60, CardType.HERO)
    effect = FakeEntity(99, kind, card_id, opp, tags={GameTag.ATTACHED: 60 if attached else 5})

    class Game:
        def in_zone(self, zone):
            return [effect]
    return hero_protection(Game(), opp)


def test_resurrection_and_damage_caps_cancel_a_lethal():
    assert protection("TIME_618e", CardType.ENCHANTMENT)                  # Eternal Life
    assert protection("REV_504e", CardType.ENCHANTMENT)                   # Solid Alibi
    assert not protection("TIME_618e", CardType.ENCHANTMENT, attached=False)
    assert not protection("CATA_155", CardType.MINION)    # Arisen Onyxia: only on its owner's turn
    assert Decision(1, 5, 0, (), (), (), damage=9).lethal
    assert not Decision(1, 5, 0, (), (), (), damage=9, saved_by="Eternal Life").lethal


def test_ice_block_is_recognised():
    assert stops_fatal_damage("EX1_295") and not stops_fatal_damage("CS2_029")


def test_a_lethal_stopped_by_ice_block_is_not_called_missed():
    class M:
        decisions = [Decision(4, 5, 0, (), (), (), damage=9), Decision(6, 5, 0, (), (), (), damage=9)]
        won_on_my_turn, turns, saved_turns = False, 9, {4}
    assert [d.turn for d in missed(M)] == [6]
