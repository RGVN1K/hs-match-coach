"""Rebuild a match from its log, turn by turn.

The log never says "the board looks like this". It only says what CHANGED
("entity 42: ZONE -> PLAY"). hslog applies those changes for us; this module
stops the tape at interesting moments and writes down what a player could see.
"""
import logging
from collections import Counter
from dataclasses import dataclass, field

from hearthstone.enums import (
    BlockType, CardType, ChoiceType, FormatType, GameTag, GameType, MetaDataType, PlayState, Step as GameStep, Zone,
)
from hslog import LogParser
from hslog.export import EntityTreeExporter, FriendlyPlayerExporter
from hslog.player import coerce_to_entity_id

from . import cards, lethal

# hslog warns about harmless unmatched block endings in almost every game.
logging.getLogger().setLevel(logging.ERROR)


class MatchError(Exception):
    """The log is incomplete or is not a normal 1v1 match."""


@dataclass
class Event:
    turn: int        # 1, 2, 3... per player, the way players count turns
    mine: bool
    kind: str        # draw | play | use | power | attack | rewind
    card: str
    target: str = ""
    foes: int = 0       # enemy minions on the board when it began


@dataclass
class MulliganCard:
    mine: bool
    card_id: str     # None for an opponent card we never saw later
    kept: bool


@dataclass
class HandCard:
    """One face-down card in the opponent's hand. We can't see it, but we know its story."""
    turn: int        # turn it arrived, 0 = opening hand
    origin: str      # kept | replaced | drawn | created | coin


@dataclass
class SeenCard:
    """A card from the opponent's starting deck that was revealed at some point."""
    turn_seen: int
    card_id: str
    turn_drawn: int  # None if it never passed through their hand
    origin: str


@dataclass
class Snapshot:
    """What I could see at the start of one of my turns, after drawing."""
    turn: int
    mana: int
    my_health: int
    opp_health: int
    hand: list                # [(name, cost)]
    my_board: list            # [(name, attack, health)]
    opp_board: list
    opp_hand: list            # [HandCard], left to right
    my_deck_count: int
    opp_deck_count: int
    deck_left: Counter        # my original cards still in the deck, if the list is known
    unseen_in_deck: int       # how many original cards the log says are still in there


@dataclass
class EnemyTurn:
    """What both players could see when one of the ENEMY's turns began, after their draw."""
    turn: int
    my_board: list            # [(name, attack, health)], minions only
    opp_board: list
    my_health: int
    opp_health: int
    my_hand: int
    opp_hand: list            # [HandCard]
    my_deck: int
    opp_deck: int
    opp_mana: int
    my_unspent: int           # mana I left on the table in the turn before
    opp_unspent: int          # and what they left in THEIR turn before; None on their first


@dataclass
class Step:
    """One thing that happened and the table right after it settled. The review page plays these."""
    turn: int
    mine: bool
    kind: str        # start | play | use | power | attack | rewind | end
    card_id: str = ""
    name: str = ""
    source: int = 0          # entity ids, to light up who attacked whom
    target: int = 0
    target_name: str = ""
    hits: list = field(default_factory=list)     # every damage and healing the game logged in it, see _hit
    state: dict = None


@dataclass
class Match:
    source: str
    date: str
    format: str
    game_type: str
    my_class: str
    opp_class: str
    going_first: bool
    result: str
    turns: int
    deck_name: str
    events: list = field(default_factory=list)
    snapshots: list = field(default_factory=list)
    opp_deck_seen: list = field(default_factory=list)    # [SeenCard]
    mulligan: list = field(default_factory=list)         # [MulliganCard], both players
    decisions: list = field(default_factory=list)        # [lethal.Decision], one per choice I had
    won_on_my_turn: bool = False
    saved_turns: set = field(default_factory=set)        # turns when Ice Block etc. triggered
    final_health: tuple = (0, 0)                         # (mine, enemy) when the match ended
    # (what I did, damage we predicted, damage the enemy hero really took)
    damage_checks: list = field(default_factory=list)
    enemy_turns: list = field(default_factory=list)      # [EnemyTurn]
    steps: list = field(default_factory=list)            # [Step]
    playable: dict = field(default_factory=dict)         # my turn -> (enemy minions, [(card, cost)] I could still play) at its end


class _Recorder(EntityTreeExporter):
    def __init__(self, tree, my_id, deck):
        super().__init__(tree, tolerate_missing_entities=True)
        self.my_id = my_id
        self.deck = Counter(deck)
        self.events, self.snapshots = [], []
        self.opp_seen = {}      # entity id -> SeenCard
        self.arrived = {}       # entity id -> turn it entered a hand
        self.offered = {}       # choice id -> entity ids shown in the mulligan
        self.kept = {}          # choice id -> entity ids the player chose to keep
        self._depth = 0
        self.decisions, self.damage_checks = [], []
        self.won_on_my_turn = False
        self.saved_turns = set()
        self.enemy_turns = {}   # turn -> EnemyTurn; after a rewind the later one is real
        self._my_unspent, self._opp_unspent = None, None
        self.playable = {}
        self.steps, self._open = [], None
        self._hits, self._sources = [], []       # damage in this step; whose effects are running

    # ---- small helpers -------------------------------------------------
    @property
    def me(self):
        return next(p for p in self.game.players if p.player_id == self.my_id)

    @property
    def opp(self):
        return next(p for p in self.game.players if p.player_id != self.my_id)

    @property
    def turn(self):
        # The game counts both players' turns: 1,2,3,4 -> players say 1,1,2,2.
        return (self.game.tags.get(GameTag.TURN, 0) + 1) // 2

    def _entity(self, ref):
        return self.game.find_entity_by_id(int(coerce_to_entity_id(ref))) if ref else None

    def _is_mine(self, entity):
        return entity.tags.get(GameTag.CONTROLLER) == self.my_id

    def _label(self, entity):
        if entity is None:
            return ""
        if entity.type == CardType.HERO:
            return "my hero" if self._is_mine(entity) else "enemy hero"
        return cards.card_name(getattr(entity, "card_id", None))

    # ---- listening to the log ------------------------------------------
    def handle_block(self, packet):
        record = None
        if self._depth == 0 and packet.type in (BlockType.PLAY, BlockType.ATTACK):
            entity = self._entity(packet.entity)
            foes = self._targets()
            if entity is not None and entity.type != CardType.GAME:
                self._settle_step()
                record = (self.turn, self._is_mine(entity), entity,
                          getattr(entity, "card_id", None), packet)
                on_board = entity.zone == Zone.PLAY
        position = len(self.events)
        expected = self._expected_damage(packet) if record and record[1] else None
        health = self._health(self.opp.hero) if expected else 0
        self._depth += 1
        self._sources.append(packet)
        super().handle_block(packet)
        self._sources.pop()
        self._depth -= 1
        if expected:
            self.damage_checks.append((*expected, health - self._health(self.opp.hero)))
        if record:
            # Put the action BEFORE the draws it caused.
            event = self._action(*record)
            event.foes = foes
            if event.kind == "play" and on_board:
                event.kind = "use"       # a location or titan that was already on the board
            self.events.insert(position, event)
            self._acted(event, entity)
            target = self._entity(packet.target)
            if packet.type == BlockType.ATTACK:
                target = self._entity(self.game.tags.get(GameTag.PROPOSED_DEFENDER)) or target
            self._step(event.mine, event.kind, record[3] or entity.card_id or "", event.card,
                       entity.id, target.id if target is not None else 0, event.target)
        self._note_opponent_cards()

    def _targets(self):
        """Enemy minions something can hit; permanents such as portals can't be touched."""
        return sum(e.type == CardType.MINION and not e.tags.get(GameTag.UNTOUCHABLE)
                   for e in self.opp.in_zone(Zone.PLAY))

    def _acted(self, event, entity):
        """Called after every action; the live view keeps lists of played cards."""

    def handle_options(self, packet):
        if self.me.tags.get(GameTag.CURRENT_PLAYER):
            d = lethal.read_decision(self.game, self.me, self.opp, self.turn, packet.options)
            if d:
                self.decisions.append(d)
            # The game itself says what can be played. The last list of a turn is what I left.
            hand = [self.game.find_entity_by_id(o.entity) for o in packet.options
                    if isinstance(o.entity, int) and o.error is None]
            self.playable[self.turn] = self._targets(), [
                (cards.card_name(e.card_id), e.tags.get(GameTag.COST, 0))
                for e in hand if e is not None and e.zone == Zone.HAND]

    def _expected_damage(self, packet):
        """What our lethal math says this action does to the enemy hero, if anything."""
        entity = self._entity(packet.entity)
        if not self.decisions or self.decisions[-1].turn != self.turn:
            return None
        hero = self.opp.hero
        if self.decisions[-1].saved_by:
            return None          # damage is capped or prevented; we claim nothing here
        target = self._entity(packet.target)
        if packet.type == BlockType.ATTACK:
            if target is hero:
                return self._label(entity), entity.tags.get(GameTag.ATK, 0)
            return None
        burn = lethal.read_burn(entity, self.me, target is hero, True)
        if burn and burn.face and not burn.mana and (target is hero or target is None):
            return self._label(entity), burn.damage
        return None

    def _action(self, turn, mine, entity, card_before, packet):
        # An opponent's card is face down until the block reveals it, so we look at
        # the id from before the action and fall back to what it turned out to be.
        name = cards.card_name(card_before or entity.card_id)
        if packet.type == BlockType.ATTACK:
            defender = self._entity(self.game.tags.get(GameTag.PROPOSED_DEFENDER)) \
                or self._entity(packet.target)
            if entity.type == CardType.HERO:
                name = "my hero" if mine else "enemy hero"
            return Event(turn, mine, "attack", name, self._label(defender))
        kind = "power" if entity.type == CardType.HERO_POWER else "play"
        return Event(turn, mine, kind, name, self._label(self._entity(packet.target)))

    # The log tells us WHICH SLOTS both players kept, even though the opponent's cards
    # are face down. If such a card is played later, we learn what they chose to keep.
    def handle_choices(self, packet):
        if packet.type == ChoiceType.MULLIGAN:
            self.offered[packet.id] = [int(e) for e in packet.choices]

    def handle_chosen_entities(self, packet):
        if packet.id in self.offered:
            self.kept[packet.id] = {int(e) for e in packet.choices}

    def mulligan(self):
        from_deck = {e.id: p is self.me for p in (self.me, self.opp) for e in p.initial_deck}
        return [MulliganCard(from_deck[i], self.game.find_entity_by_id(i).initial_card_id or None,
                             i in self.kept[choice])
                for choice, ids in self.offered.items() if choice in self.kept
                for i in ids if i in from_deck]        # skips The Coin

    def _origin(self, entity):
        turn = self.arrived.get(entity.id)
        if entity.initial_creator > 1 or not entity.is_initial_entity \
                or entity.initial_zone == Zone.HAND:
            return "coin" if turn == 0 else "created"
        if turn == 0:
            return "kept" if any(entity.id in k for k in self.kept.values()) else "replaced"
        return "drawn"

    def _watch_draw(self, packet, handler):
        entity = self._entity(packet.entity)
        before = entity.zone if entity is not None else None
        result = handler(packet)
        if entity is not None and before != Zone.HAND and entity.zone == Zone.HAND:
            self.arrived[entity.id] = self.turn if self.game.setup_done else 0
        if (entity is not None and before == Zone.DECK and entity.zone == Zone.HAND
                and self._is_mine(entity) and self.game.setup_done):   # skip the mulligan
            self.events.append(Event(self.turn, True, "draw", cards.card_name(entity.card_id)))
        return result

    def handle_show_entity(self, packet):
        return self._watch_draw(packet, super().handle_show_entity)

    def handle_tag_change(self, packet):
        result = self._watch_draw(packet, super().handle_tag_change)
        if packet.tag == GameTag.ZONE and packet.value == Zone.GRAVEYARD:
            card = self._entity(packet.entity)
            if (card is not None and card.tags.get(GameTag.SECRET) and not self._is_mine(card)
                    and self.me.tags.get(GameTag.CURRENT_PLAYER)
                    and lethal.stops_fatal_damage(card.card_id)):
                self.saved_turns.add(self.turn)
        if (packet.tag == GameTag.PLAYSTATE and packet.value == PlayState.WON
                and self._entity(packet.entity) is self.me):
            self.won_on_my_turn = bool(self.me.tags.get(GameTag.CURRENT_PLAYER))
        if packet.tag == GameTag.STEP and packet.value in (GameStep.MAIN_END, GameStep.MAIN_ACTION):
            if self.me.hero and self.opp.hero:
                mine = bool(self.me.tags.get(GameTag.CURRENT_PLAYER))
                self._settle_step()
                self._step(mine, "end" if packet.value == GameStep.MAIN_END else "start")
        # MAIN_ACTION = the draw is over and the player may act.
        if packet.tag == GameTag.STEP and packet.value == GameStep.MAIN_ACTION:
            if self.me.tags.get(GameTag.CURRENT_PLAYER):
                self.snapshots.append(self._snapshot())
            elif self.me.hero and self.opp.hero:
                self.enemy_turns[self.turn] = self._enemy_turn()
        # MAIN_END = the player pressed the button; what is left of the mana stays unused.
        if (packet.tag == GameTag.STEP and packet.value == GameStep.MAIN_END
                and self.opp.tags.get(GameTag.CURRENT_PLAYER)):
            self._opp_unspent = self._mana_left(self.opp)
        elif packet.tag == GameTag.STEP and packet.value == GameStep.MAIN_END:
            self._my_unspent = self._mana_left(self.me)
        return result

    def handle_full_entity(self, packet):
        # Rewind cards really reset the game, and the log then re-creates both players
        # by NAME instead of by id. hslog expects an id here, so translate it.
        packet.entity = int(coerce_to_entity_id(packet.entity))
        entity = super().handle_full_entity(packet)
        if entity.zone == Zone.HAND:
            # setdefault: a card restored by a rewind keeps its original arrival turn
            self.arrived.setdefault(entity.id, self.turn if self.game.setup_done else 0)
        return entity

    def handle_reset_game(self, packet):
        self._settle_step()                 # the last table of the future that is now undone
        # Choices from an undone future were never really on offer.
        self.decisions = [d for d in self.decisions if d.turn != self.turn]
        # Everything that still exists is re-created right after this line. Whatever is
        # not re-created belonged to the undone future, so take it off the table first.
        for entity in self.game.entities:
            if entity is not self.game and entity not in self.game.players:
                entity.tags[GameTag.ZONE] = Zone.INVALID
        self.events.append(Event(self.turn, bool(self.me.tags.get(GameTag.CURRENT_PLAYER)),
                                 "rewind", "game state restored"))
        self._step(self.events[-1].mine, "rewind")

    def handle_change_entity(self, packet):
        entity = self._entity(packet.entity)
        if entity is not None and not entity.card_id:
            return None   # transformed before we ever saw it: nothing to learn
        return super().handle_change_entity(packet)

    def _note_opponent_cards(self):
        """Keep only cards from the starting deck; generated cards would mislead us."""
        for entity in self.opp.initial_deck:
            if entity.initial_card_id and entity.id not in self.opp_seen:
                self.opp_seen[entity.id] = SeenCard(
                    max(self.turn, 1), entity.initial_card_id, self.arrived.get(entity.id),
                    self._origin(entity) if entity.id in self.arrived else "")

    # ---- steps: the match as a film --------------------------------------
    def _step(self, mine, kind, card_id="", name="", source=0, target=0, target_name=""):
        self._open = Step(self.turn, mine, kind, card_id, name, source, target, target_name, self._hits)
        self.steps.append(self._open)

    def _settle_step(self):
        """The next thing is about to happen, so the table now shows the result of the last one."""
        if self._open is not None:
            self._open.state = self._table()
            self._open = None
        self._hits = []

    def handle_metadata(self, packet):
        """The game notes every damage and healing with its amount; the running block says by whom."""
        kind = {MetaDataType.DAMAGE: "damage", MetaDataType.HEALING: "heal"}.get(packet.meta)
        amount = int(packet.data) if str(packet.data).isdigit() else 0
        if kind and amount and self._sources:
            for ref in packet.info:
                self._hit(kind, self._sources[-1], self._entity(ref), amount)

    def _hit(self, kind, block, target, amount):
        if target is None or target.type not in (CardType.HERO, CardType.MINION, CardType.LOCATION):
            return                      # a weapon losing durability is no hit
        source = self._entity(block.entity)
        back = block.type == BlockType.ATTACK and target is source      # the defender strikes back
        if back:
            source = self._entity(self.game.tags.get(GameTag.PROPOSED_DEFENDER)) or self._entity(block.target)
        if source is None or source.type in (CardType.GAME, CardType.PLAYER):
            source = target             # fatigue
        label = lambda e: self._label(e) if e.type == CardType.HERO else cards.card_name(e.card_id)
        self._hits.append(dict(kind=kind, n=amount, attack=block.type == BlockType.ATTACK, back=back, src=source.id, srcName=label(source), srcMine=self._is_mine(source),
                               dst=target.id, dstName=label(target), dstMine=self._is_mine(target)))

    def _quests(self, player):
        """Quests on the table and how far they are; the game shows both players the same."""
        return [dict(id=e.card_id, n=cards.card_name(e.card_id), done=e.tags.get(GameTag.QUEST_PROGRESS, 0), of=e.tags.get(GameTag.QUEST_PROGRESS_TOTAL, 0))
                for e in player.in_zone(Zone.SECRET) if e.card_id and (e.tags.get(GameTag.QUEST) or e.tags.get(GameTag.QUESTLINE))]

    def _table(self):
        shield = ((GameTag.TAUNT, "taunt"), (GameTag.DIVINE_SHIELD, "shield"), (GameTag.FROZEN, "frozen"),
                  (GameTag.STEALTH, "stealth"), (GameTag.DORMANT, "dormant"))
        # What the trade check needs to know; the page doesn't show it.
        rules = ((GameTag.POISONOUS, "poison"), (GameTag.VENOMOUS, "poison"), (GameTag.IMMUNE, "immune"), (GameTag.RUSH, "rush"),
                 (GameTag.JUST_PLAYED, "fresh"), (GameTag.CANNOT_ATTACK_HEROES, "no face"), (GameTag.SILENCED, "silenced"),
                 (GameTag.WINDFURY, "windfury"), (GameTag.CANT_ATTACK, "no attack"))

        def side(p):
            board = sorted((e for e in p.in_zone(Zone.PLAY) if e.type in (CardType.MINION, CardType.LOCATION)),
                           key=lambda e: e.tags.get(GameTag.ZONE_POSITION, 0))
            weapon = next((e for e in p.in_zone(Zone.PLAY) if e.type == CardType.WEAPON), None)
            hero = p.hero
            out = dict(
                hero=dict(i=hero.id, id=hero.card_id or "", hp=hero.tags.get(GameTag.HEALTH, 0) - hero.tags.get(GameTag.DAMAGE, 0), full=hero.tags.get(GameTag.HEALTH, 0),
                          armor=hero.tags.get(GameTag.ARMOR, 0), atk=hero.tags.get(GameTag.ATK, 0)),
                board=[dict(i=e.id, id=e.card_id or "", n=cards.card_name(e.card_id), a=e.tags.get(GameTag.ATK, 0),
                            h=self._health(e), hurt=e.tags.get(GameTag.DAMAGE, 0) > 0, loc=e.type == CardType.LOCATION,
                            f=[word for tag, word in shield if e.tags.get(tag)], k=[word for tag, word in rules if e.tags.get(tag)]) for e in board],
                deck=sum(1 for _ in p.in_zone(Zone.DECK)), mana=self._mana_left(p), max=self._mana(p),
                secrets=sum(1 for e in p.in_zone(Zone.SECRET) if e.tags.get(GameTag.SECRET)), quests=self._quests(p))
            if weapon is not None:
                out["weapon"] = dict(id=weapon.card_id or "", n=cards.card_name(weapon.card_id),
                                     a=weapon.tags.get(GameTag.ATK, 0), h=self._health(weapon))
            return out

        me, opp = side(self.me), side(self.opp)
        hand = sorted(self.me.in_zone(Zone.HAND), key=lambda e: e.tags.get(GameTag.ZONE_POSITION, 0))
        me["hand"] = [dict(i=e.id, id=e.card_id or "", n=cards.card_name(e.card_id), c=e.tags.get(GameTag.COST, 0))
                      for e in hand]
        opp["hand"] = [h.turn for h in self._opponent_hand()]
        return dict(me=me, opp=opp)

    # ---- freezing a moment ---------------------------------------------
    def _board(self, player):
        minions = [e for e in player.in_zone(Zone.PLAY)
                   if e.type in (CardType.MINION, CardType.LOCATION)]
        minions.sort(key=lambda e: e.tags.get(GameTag.ZONE_POSITION, 0))
        return [(cards.card_name(e.card_id), e.tags.get(GameTag.ATK, 0), self._health(e))
                for e in minions]

    @staticmethod
    def _health(entity):
        t = entity.tags
        return t.get(GameTag.HEALTH, 0) - t.get(GameTag.DAMAGE, 0) + t.get(GameTag.ARMOR, 0)

    def _deck_left(self):
        """Decklist minus every original card that has left the deck."""
        left = Counter({cards.name_from_dbf(d): n for d, n in self.deck.items()})
        inside = 0
        for entity in self.me.initial_deck:
            if entity.zone == Zone.DECK:
                inside += 1
            elif entity.initial_card_id:
                left[cards.card_name(entity.initial_card_id)] -= 1
        return +left, inside

    def _opponent_hand(self):
        hand = sorted(self.opp.in_zone(Zone.HAND),
                      key=lambda e: e.tags.get(GameTag.ZONE_POSITION, 0))
        return [HandCard(self.arrived.get(e.id, 0), self._origin(e)) for e in hand]

    @staticmethod
    def _mana(player):
        t = player.tags
        return (t.get(GameTag.RESOURCES, 0) + t.get(GameTag.TEMP_RESOURCES, 0)
                - t.get(GameTag.OVERLOAD_LOCKED, 0))

    def _mana_left(self, player):
        return max(self._mana(player) - player.tags.get(GameTag.RESOURCES_USED, 0), 0)

    def _enemy_turn(self):
        me, opp = self.me, self.opp
        minions = lambda p: [(cards.card_name(e.card_id), e.tags.get(GameTag.ATK, 0), self._health(e))
                             for e in p.in_zone(Zone.PLAY) if e.type == CardType.MINION]
        return EnemyTurn(
            turn=self.turn, my_board=minions(me), opp_board=minions(opp),
            my_health=self._health(me.hero), opp_health=self._health(opp.hero),
            my_hand=sum(1 for _ in me.in_zone(Zone.HAND)), opp_hand=self._opponent_hand(),
            my_deck=sum(1 for _ in me.in_zone(Zone.DECK)),
            opp_deck=sum(1 for _ in opp.in_zone(Zone.DECK)),
            opp_mana=self._mana(opp), my_unspent=self._my_unspent, opp_unspent=self._opp_unspent)

    def _snapshot(self):
        me, opp = self.me, self.opp
        hand = sorted(me.in_zone(Zone.HAND), key=lambda e: e.tags.get(GameTag.ZONE_POSITION, 0))
        deck_left, inside = self._deck_left()
        return Snapshot(
            turn=self.turn,
            mana=me.tags.get(GameTag.RESOURCES, 0) + me.tags.get(GameTag.TEMP_RESOURCES, 0)
            - me.tags.get(GameTag.OVERLOAD_LOCKED, 0),
            my_health=self._health(me.hero), opp_health=self._health(opp.hero),
            hand=[(cards.card_name(e.card_id), e.tags.get(GameTag.COST, 0)) for e in hand],
            my_board=self._board(me), opp_board=self._board(opp),
            opp_hand=self._opponent_hand(),
            my_deck_count=sum(1 for _ in me.in_zone(Zone.DECK)),
            opp_deck_count=sum(1 for _ in opp.in_zone(Zone.DECK)),
            deck_left=deck_left, unseen_in_deck=inside,
        )


def _enum_name(enum, value):
    try:
        return enum(value).name.split("_", 1)[-1]
    except ValueError:
        return "UNKNOWN"


def parse(raw):
    """RawMatch -> Match. Raises MatchError if the log can't be used."""
    parser = LogParser()
    try:
        for line in raw.lines:
            parser.read_line(line)
        parser.flush()
        if not parser.games:
            raise MatchError("no game in log")
        tree = parser.games[0]
        my_id = FriendlyPlayerExporter(tree).export()
        meta = parser.game_meta or {}
        if my_id is None:
            raise MatchError("could not tell which player is me")
        rec = _Recorder(tree, my_id, raw.deck)
        rec.export()
        rec._settle_step()
    except MatchError:
        raise
    except Exception as e:     # a truncated log can fail anywhere inside hslog
        raise MatchError(f"{type(e).__name__}: {e}") from e

    if len(rec.game.players) != 2:
        raise MatchError("not a 1v1 match")
    rec._note_opponent_cards()
    me, opp = rec.me, rec.opp
    state = _state(me)
    if state not in ("WON", "LOST", "TIED"):
        raise MatchError(f"match did not finish ({state})")
    return Match(
        source=raw.source, date=raw.date,
        format=_enum_name(FormatType, meta.get("FormatType", 0)),
        game_type=_enum_name(GameType, meta.get("GameType", 0)),
        my_class=cards.hero_class(me.starting_hero.initial_card_id),
        opp_class=cards.hero_class(opp.starting_hero.initial_card_id),
        going_first=bool(me.tags.get(GameTag.FIRST_PLAYER)),
        result=state, turns=rec.turn, deck_name=raw.deck_name,
        events=rec.events, snapshots=rec.snapshots,
        opp_deck_seen=sorted(rec.opp_seen.values(), key=lambda c: c.turn_seen),
        mulligan=rec.mulligan(), decisions=rec.decisions,
        won_on_my_turn=rec.won_on_my_turn, saved_turns=rec.saved_turns,
        damage_checks=rec.damage_checks,
        playable=rec.playable, steps=[x for x in rec.steps if x.state],
        enemy_turns=[t for _, t in sorted(rec.enemy_turns.items())],
        final_health=(max(rec._health(me.hero), 0), max(rec._health(opp.hero), 0)),
    )


def _state(player):
    try:
        name = PlayState(player.tags.get(GameTag.PLAYSTATE, 0)).name
    except ValueError:
        return "UNKNOWN"
    return {"WINNING": "WON", "LOSING": "LOST", "CONCEDED": "LOST"}.get(name, name)
