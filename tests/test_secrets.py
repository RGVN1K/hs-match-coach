"""A small made-up table is enough here; `coach.py secrets` checks the rules on real matches."""
from datetime import datetime
from types import SimpleNamespace

import pytest
from hearthstone.enums import BlockType, CardClass, CardType, GameTag, Step, Zone

from hscoach import secrets
from hscoach.overlay_text import secret_detail

MAGE, DAY = int(CardClass.MAGE), datetime(2026, 12, 22)


class Player:
    def __init__(self, table, side):
        self.table, self.side, self.tags = table, side, {}

    def in_zone(self, zone):
        return [e for e in self.table.cards if e.side == self.side and e.zone == zone]


class Table:
    """Stands in for the match recorder: it is my turn and they have one face-down Mage secret."""

    def __init__(self):
        self.cards, self._depth, self.turn, self.arrived = [], 0, 5, {}
        self.me, self.opp = Player(self, "me"), Player(self, "opp")
        self.me.tags = {GameTag.CURRENT_PLAYER: 1, GameTag.RESOURCES: 5}
        self.game = SimpleNamespace(tags={GameTag.TURN: 9})
        self.my_hero = self.add("me", CardType.HERO)
        self.hero = self.add("opp", CardType.HERO)
        self.secret = self.add("opp", CardType.SPELL, Zone.SECRET, {GameTag.SECRET: 1, GameTag.CLASS: MAGE})
        self.watch = secrets.Watch(self)

    def add(self, side, kind, zone=Zone.PLAY, tags=(), card_id=None):
        e = SimpleNamespace(id=len(self.cards) + 10, side=side, type=kind, zone=zone, card_id=card_id,
                            tags={GameTag.HEALTH: 3, **dict(tags)})
        self.cards.append(e)
        return e

    def _entity(self, ref):
        return next((e for e in self.cards if e.id == ref), None)

    def _is_mine(self, e):
        return e.side == "me"

    def _health(self, e):
        return e.tags.get(GameTag.HEALTH, 0) - e.tags.get(GameTag.DAMAGE, 0)

    def _mana_left(self, player):
        return player.tags.get(GameTag.RESOURCES, 0) - player.tags.get(GameTag.RESOURCES_USED, 0)

    def do(self, kind, entity, target=None, during=lambda: None):
        packet = SimpleNamespace(type=kind, entity=entity.id, target=target and target.id)
        was = self.watch.before(packet)
        self._depth += 1
        during()
        self._depth -= 1
        self.watch.after(packet, was)

    def fire(self):
        self.watch.before(SimpleNamespace(type=BlockType.TRIGGER, entity=self.secret.id, target=None))

    def left(self):
        self.watch.settle()
        found = self.watch.report("STANDARD", day=DAY)
        return found[0]["possible"] if found else None


def test_attacking_the_hero_without_armor_rules_out_ice_barrier():
    t = Table()
    assert "Ice Barrier" in t.left() and len(t.left()) == 6
    t.do(BlockType.ATTACK, t.my_hero, t.hero)
    assert "Ice Barrier" not in t.left()
    assert "Mystic Misdirection" in t.left()          # that one waits for a MINION to attack
    t.do(BlockType.ATTACK, t.add("me", CardType.MINION), t.hero)
    assert "Mystic Misdirection" not in t.left()
    assert "Ruled out: Ice Barrier, Mystic Misdirection (I attacked)" in secret_detail(t.watch.report("STANDARD", day=DAY)[0])


def test_nothing_is_learned_when_a_secret_goes_off():
    t = Table()
    t.do(BlockType.ATTACK, t.my_hero, t.hero, during=t.fire)
    assert len(t.left()) == 6


def test_a_full_board_leaves_no_room_for_a_summon():
    t = Table()
    theirs = [t.add("opp", CardType.MINION) for _ in range(7)]
    t.do(BlockType.ATTACK, t.my_hero, theirs[0])
    assert "Oasis Ally" in t.left()
    theirs.pop().zone = Zone.GRAVEYARD
    t.do(BlockType.ATTACK, t.my_hero, theirs[0])
    assert "Oasis Ally" not in t.left()


def test_a_minion_that_died_on_arrival_says_nothing_about_explosive_runes():
    t = Table()
    minion = t.add("me", CardType.MINION, Zone.HAND)
    t.do(BlockType.PLAY, minion, during=lambda: setattr(minion, "zone", Zone.GRAVEYARD))
    assert "Explosive Runes" in t.left()
    minion = t.add("me", CardType.MINION, Zone.HAND)
    t.do(BlockType.PLAY, minion, during=lambda: setattr(minion, "zone", Zone.PLAY))
    assert "Explosive Runes" not in t.left()


def test_end_of_turn_and_a_new_secret():
    t = Table()
    t.watch.step(Step.MAIN_END)                       # no minion of mine: nothing to hit
    assert "Flames of Infinity" in t.left()
    t.add("me", CardType.MINION)
    t.watch.step(Step.MAIN_END)
    assert "Flames of Infinity" not in t.left()
    t.secret.zone = Zone.GRAVEYARD
    assert t.left() is None
    t.secret = t.add("opp", CardType.SPELL, Zone.SECRET, {GameTag.SECRET: 1, GameTag.CLASS: MAGE})
    assert len(t.left()) == 6                         # what the old one was not says nothing here


@pytest.mark.parametrize("cls", [CardClass.MAGE, CardClass.HUNTER, CardClass.PALADIN, CardClass.ROGUE])
def test_every_secret_has_a_rule_or_is_kept_on_purpose(cls):
    names = secrets.pool(int(cls), "WILD")
    assert names and not [n for n in names if n not in secrets.RULES and n not in secrets.CANT_TELL]


def test_standard_only_has_secrets_that_can_be_met():
    assert "Ice Barrier" in secrets.pool(MAGE, "STANDARD", DAY)
    assert "Ice Block" not in secrets.pool(MAGE, "STANDARD", DAY)
    assert "Ice Block" in secrets.pool(MAGE, "STANDARD", DAY, True)     # made by a card "from the past"


def test_a_killing_blow_says_nothing_about_evasion():
    t = Table()
    t.secret.tags[GameTag.CLASS] = int(CardClass.ROGUE)
    left = lambda: (t.watch.settle(), t.watch.report("WILD")[0]["possible"])[1]
    t.watch.hero_hurt(0)
    assert "Evasion" in left()
    t.watch.hero_hurt(12)
    assert "Evasion" not in left()


def test_upgraded_versions_follow_the_normal_card():
    assert secrets.plain("Improved Ice Trap") == "Ice Trap" and secrets.plain("Ice Trap") == "Ice Trap"
    assert secrets.plain("[CORE 2024] Cheat Death") == "Cheat Death"
    assert {"Mirror Entity", "Freezing Trap"} & set(secrets.pool(MAGE, "STANDARD", datetime(2023, 2, 19)))
