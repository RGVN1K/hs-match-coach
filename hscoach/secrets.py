"""Which secret can it be? Cross out every one that should have gone off but didn't.

A face-down secret shows its class. Every secret must go off when its condition is met, so if I
attack their hero and they gain no Armor, it is not Ice Barrier. Deck trackers have done this for
years: it uses only what both players see.

One wrong cross-out is worse than ten missing ones, so when it is not clear that a secret HAD to
go off, it stays on the list:
  * they need room: a secret that summons does nothing on a full board, one that gives cards does
    nothing with a full hand;
  * when any secret goes off, it may have changed what happened (a countered spell was never
    cast), so nothing is learned from that action;
  * what happens inside another card's effect is not judged, except minions that die.
"""
import re
from datetime import datetime
from functools import lru_cache
from types import SimpleNamespace

from hearthstone.enums import BlockType, CardClass, CardType, GameTag, Step, Zone

from . import cards

FULL_BOARD, FULL_HAND = 7, 10
always = lambda m: True
room = lambda m: m.room
hand = lambda m: m.hand_room

# name -> (what I did, when that is enough). `m` describes the moment, see Watch.
RULES = {
    # I attack
    "Explosive Trap": ("attack", lambda m: m.on_hero),
    "Ice Barrier": ("attack", lambda m: m.on_hero),
    "Bear Trap": ("attack", lambda m: m.on_hero and m.room),
    "Wandering Monster": ("attack", lambda m: m.on_hero and m.room),
    "Misdirection": ("attack", lambda m: m.on_hero and m.by_minion),        # my hero can be the new target
    "Vaporize": ("attack", lambda m: m.on_hero and m.by_minion),
    "Flame Ward": ("attack", lambda m: m.on_hero and m.by_minion and m.alive),
    "Vengeful Visage": ("attack", lambda m: m.on_hero and m.by_minion and m.alive and m.room),
    "Shadow Clone": ("attack", lambda m: m.on_hero and m.by_minion and m.alive and m.room),
    "Sudden Betrayal": ("attack", lambda m: m.on_hero and m.by_minion and m.neighbours),
    "Freezing Trap": ("attack", lambda m: m.by_minion),
    "Judgment of Justice": ("attack", lambda m: m.by_minion),
    "Mystic Misdirection": ("attack", lambda m: m.by_minion),
    "Noble Sacrifice": ("attack", room),
    "Snake Trap": ("attack", lambda m: m.on_minion and m.room),
    "Venomstrike Trap": ("attack", lambda m: m.on_minion and m.room),
    "Pack Tactics": ("attack", lambda m: m.on_minion and m.room),
    "Oasis Ally": ("attack", lambda m: m.on_minion and m.room),
    "Splitting Image": ("attack", lambda m: m.on_minion and m.room),
    "Bait and Switch": ("attack", lambda m: m.on_minion),
    "Bamboozle": ("attack", lambda m: m.on_minion),
    "Autodefense Matrix": ("attack", lambda m: m.on_minion and not m.shield),
    # I cast a spell
    "Counterspell": ("spell", always),
    "Ice Trap": ("spell", always),
    "Oh My Yogg!": ("spell", always),
    "Mana Bind": ("spell", hand),
    "Never Surrender!": ("spell", lambda m: m.theirs),
    "Spellbender": ("spell", lambda m: m.at_minion and m.room),
    "Cat Trick": ("spell", room),
    "Netherwind Portal": ("spell", room),
    "Sticky Situation": ("spell", room),
    "Dirty Tricks": ("spell", always),
    "Pressure Plate": ("spell", lambda m: m.mine),
    # I play a minion
    "Objection!": ("minion", always),
    "Explosive Runes": ("minion", lambda m: m.alive),
    "Snipe": ("minion", lambda m: m.alive),
    "Potion of Polymorph": ("minion", lambda m: m.alive),
    "Kidnap": ("minion", lambda m: m.alive),
    "Repentance": ("minion", lambda m: m.alive and m.health > 1),
    "Mirror Entity": ("minion", lambda m: m.alive and m.room),
    "ZOMBEEEES!!!": ("minion", lambda m: m.alive and m.room),
    "Ambush": ("minion", lambda m: m.alive and m.room),
    "Frozen Clone": ("minion", lambda m: m.alive and m.hand_room),
    "Sacred Trial": ("minion", lambda m: m.alive and m.others >= 3),
    # I play any card
    "Bargain Bin": ("card", lambda m: m.kind in ("Minion", "Spell", "Weapon") and m.hand_room),
    "Azerite Vein": ("card", lambda m: m.fresh and m.hand_room),
    "Motion Denied": ("card", lambda m: m.count == 3),
    "Rat Trap": ("card", lambda m: m.count == 3 and m.room),
    "Galloping Savior": ("card", lambda m: m.count == 3 and m.room),
    "Hidden Wisdom": ("card", lambda m: m.count == 3),
    "Double Cross": ("card", lambda m: m.paid and not m.mana_left),
    "Dart Trap": ("power", always),
    # something happens to them in my turn
    "Duplicate": ("death", hand),
    "Getaway Kodo": ("death", hand),
    "Cheat Death": ("death", hand),
    "Effigy": ("death", room),
    "Redemption": ("death", room),
    "Emergency Maneuvers": ("death", room),
    "Avenge": ("death", lambda m: m.theirs),
    "Untimely Death": ("death", lambda m: m.just_played and m.room),
    "Evasion": ("hurt", always),
    "Eye for an Eye": ("hurt", always),
    # turns begin and end
    "Rigged Faire Game": ("my turn ends", lambda m: not m.hurt),
    "Plagiarize": ("my turn ends", lambda m: m.count and m.hand_room),
    "Hidden Meaning": ("my turn ends", lambda m: not m.mana_left and m.room),
    "Flames of Infinity": ("my turn ends", lambda m: m.mine),
    "Competitive Spirit": ("their turn begins", lambda m: m.theirs),
    "Open the Cages": ("their turn begins", lambda m: m.theirs >= 2 and m.room),
    "Summoning Ward": ("their turn begins", lambda m: m.theirs and m.room),
    "Perjury": ("their turn begins", always),
}
# These stay on the list until they go off: Ice Block needs fatal damage, Reckoning depends on the
# damage really dealt, Shenanigans on every draw, Hidden Cache on cards in their hand.
CANT_TELL = {"Ice Block", "Reckoning", "Shenanigans", "Hidden Cache"}

WHY = {"attack": "I attacked", "spell": "I cast a spell", "minion": "I played a minion", "card": "I played a card",
       "power": "I used my Hero Power", "death": "their minion died", "hurt": "their hero took damage",
       "my turn ends": "my turn ended", "their turn begins": "their turn began"}


def plain(name):
    """Upgraded and reprinted versions follow the rule of the normal card."""
    return re.sub(r"^(?:\[[^\]]*\] |Improved )", "", name)


@lru_cache(maxsize=None)
def pool(card_class, fmt, day=None, old=False):
    """Every secret of a class that can be met in this format. `old`: made by a card that gives
    cards "from the past", so Standard's limits don't hold."""
    allowed = cards.standard_sets(day) if fmt == "STANDARD" and not old else None
    if allowed and day and allowed != cards.standard_sets():
        allowed.add("CORE_HIDDEN")        # the Core set of an earlier year is filed under this name today
    return tuple(sorted({c.name for c in cards._by_id().values()
                         if c.collectible and c.card_class == card_class and c.kind == "Spell"
                         and not c.name.startswith("[")
                         and cards.readable(cards.text_of(c.card_id)).startswith("Secret:")
                         and (allowed is None or c.card_set in allowed)}))


class Watch:
    """Follows one match through its recorder and keeps, per secret, what is ruled out and why."""

    def __init__(self, recorder):
        self.r = recorder
        self.out = {}                # secret entity id -> {name: why}
        self.pending = []            # (secret ids there at that time, {name: why})
        self.fired = False
        self.hurt = False            # did their hero take damage this turn of mine?
        self.their_plays = {}        # entity id of a minion -> turn number they played it in

    # ---- what is on the table --------------------------------------------
    def face_down(self):
        return [e for e in self.r.opp.in_zone(Zone.SECRET) if e.tags.get(GameTag.SECRET)]

    def _count(self, player, minions=False):
        kinds = (CardType.MINION,) if minions else (CardType.MINION, CardType.LOCATION)
        return sum(e.type in kinds for e in player.in_zone(Zone.PLAY))

    def _my_turn(self):
        return bool(self.r.me.tags.get(GameTag.CURRENT_PLAYER))

    def _turn_number(self):
        return self.r.game.tags.get(GameTag.TURN, 0)          # counts both players' turns

    def _table(self):
        r = self.r
        return SimpleNamespace(
            board=self._count(r.opp), theirs=self._count(r.opp, True), mine=self._count(r.me, True),
            hand=sum(1 for _ in r.opp.in_zone(Zone.HAND)), ids=[e.id for e in self.face_down()])

    # ---- events ----------------------------------------------------------
    def _saw(self, event, ids, **moment):
        """`event` happened while the secrets `ids` were face down."""
        if self.fired or not ids:
            return
        m = SimpleNamespace(**moment)
        names = {n: WHY[event] for n, (what, enough) in RULES.items() if what == event and enough(m)}
        self.pending.append((ids, names))

    def settle(self):
        """The action and everything it caused is over: whoever wanted to go off has done so."""
        if not self.fired:
            for ids, names in self.pending:
                for i in ids:
                    known = self.out.setdefault(i, {})
                    for name, why in names.items():
                        known.setdefault(name, why)
        self.pending, self.fired = [], False
        there = {e.id for e in self.face_down()}
        self.out = {i: names for i, names in self.out.items() if i in there}

    def before(self, packet):
        """Called for every block. Returns what `after` needs, for my own actions."""
        entity = self.r._entity(packet.entity)
        if entity is None or entity.type in (CardType.GAME, CardType.PLAYER):
            return None
        if packet.type == BlockType.TRIGGER and entity.zone == Zone.SECRET and \
                entity.tags.get(GameTag.SECRET) and not self.r._is_mine(entity):
            self.fired = True
        if self.r._depth or packet.type not in (BlockType.PLAY, BlockType.ATTACK):
            return None
        self.settle()
        if not self.r._is_mine(entity):
            if entity.type == CardType.MINION and packet.type == BlockType.PLAY:
                self.their_plays[entity.id] = self._turn_number()
            elif packet.type == BlockType.PLAY and not entity.card_id:
                self.their_plays[entity.id] = self._turn_number()       # we learn its type later
            return None
        if not self._my_turn():
            return None
        target = self.r._entity(packet.target)
        table = self._table()
        if not table.ids:
            return None
        row = sorted((e for e in self.r.me.in_zone(Zone.PLAY) if e.type == CardType.MINION),
                     key=lambda e: e.tags.get(GameTag.ZONE_POSITION, 0))
        return SimpleNamespace(
            entity=entity, table=table, used=entity.zone == Zone.PLAY, kind=entity.type, target=target,
            shield=bool(target is not None and target.tags.get(GameTag.DIVINE_SHIELD)),
            neighbours=len(row) > 1, fresh=self.r.arrived.get(entity.id) == self.r.turn,
            mana=self.r._mana_left(self.r.me))

    def after(self, packet, was):
        e, now, target = was.entity, self._table(), was.target
        ids = was.table.ids
        kind = was.kind or e.type                    # a card nobody had seen before it was played
        space = dict(room=max(was.table.board, now.board) < FULL_BOARD,
                     hand_room=max(was.table.hand, now.hand) < FULL_HAND,
                     theirs=min(was.table.theirs, now.theirs), mine=min(was.table.mine, now.mine))
        there = e.zone == Zone.PLAY and not e.tags.get(GameTag.DORMANT) and not e.tags.get(GameTag.IMMUNE) \
            and self.r._is_mine(e) and not e.tags.get(GameTag.TO_BE_DESTROYED) and self.r._health(e) > 0
        if packet.type == BlockType.ATTACK:
            hit = self.r.game.tags.get(GameTag.PROPOSED_DEFENDER)
            if target is None or hit and hit != target.id:
                return                                            # the attack went somewhere else
            self._saw("attack", ids, by_minion=kind == CardType.MINION, alive=there,
                      on_hero=target.type == CardType.HERO, on_minion=target.type == CardType.MINION,
                      shield=was.shield, neighbours=was.neighbours, **space)
            return
        if kind == CardType.HERO_POWER:
            self._saw("power", ids, **space)
            return
        if was.used:
            return                                                # a location or a titan
        text = cards.readable(cards.text_of(e.card_id))
        if kind == CardType.SPELL and not re.search(r"can't be (?:C|c)ountered", text):
            self._saw("spell", ids, at_minion=target is not None and target.type == CardType.MINION, **space)
        if kind == CardType.MINION:
            self._saw("minion", ids, alive=there, health=self.r._health(e) if there else 0,
                      others=min(was.table.mine, now.mine - 1), **space)
        left = self.r._mana_left(self.r.me)
        self._saw("card", ids, kind=e.type.name.capitalize(), fresh=was.fresh, paid=left < was.mana, mana_left=left,
                  count=self.r.me.tags.get(GameTag.NUM_CARDS_PLAYED_THIS_TURN, 0), **space)

    def minion_died(self, entity):
        if self._my_turn() and not self.r._is_mine(entity):
            t = self._table()
            self._saw("death", t.ids, room=t.board < FULL_BOARD, hand_room=t.hand < FULL_HAND, theirs=t.theirs,
                      just_played=self.their_plays.get(entity.id) == self._turn_number() - 1)

    def hero_hurt(self, health):
        if self._my_turn():
            self.hurt = True
            if health > 0:                 # a dead hero is past saving, Evasion stays face down
                self._saw("hurt", [e.id for e in self.face_down()])

    def step(self, step):
        """Turns have fixed steps; secrets of "when your turn starts" are done before MAIN_ACTION."""
        t = self._table()
        space = dict(room=t.board < FULL_BOARD, hand_room=t.hand < FULL_HAND, theirs=t.theirs, mine=t.mine)
        if step == Step.MAIN_END and self._my_turn():
            self.settle()
            self._saw("my turn ends", t.ids, hurt=self.hurt, mana_left=self.r._mana_left(self.r.me),
                      count=self.r.me.tags.get(GameTag.NUM_CARDS_PLAYED_THIS_TURN, 0), **space)
        elif step == Step.MAIN_READY:
            self.settle()
            if self._my_turn():
                self.hurt = False
            else:
                self._saw("their turn begins", t.ids, **space)
        elif step == Step.MAIN_ACTION:
            self.settle()

    def from_the_past(self, entity):
        maker = self.r._entity(entity.tags.get(GameTag.DISPLAYED_CREATOR))      # the game shows this one
        return "from the past" in cards.readable(cards.text_of(getattr(maker, "card_id", None)))

    # ---- the answer ------------------------------------------------------
    def report(self, fmt, chances=None, day=None):
        """[dict(cls, possible, out)] for every secret both players see only from the back.

        `possible`: what their deck probably holds comes first. `out`: {name: why}."""
        found = []
        shown = {plain(cards.card_name(e.card_id)) for e in self.face_down() if e.card_id}
        for e in self.face_down():
            if e.card_id:
                continue
            cls = e.tags.get(GameTag.CLASS, 0)
            names = pool(int(cls), fmt, day, self.from_the_past(e))
            out = {n: w for n, w in self.out.get(e.id, {}).items() if n in names}
            left = [n for n in names if n not in out and n not in shown]     # two of a kind is not allowed
            left.sort(key=lambda n: (-(chances or {}).get(n, 0), n))
            found.append(dict(cls=CardClass(cls).name.title(), possible=left, out=out))
        return found
