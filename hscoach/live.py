"""Follow a match while it is being played, by reading the log file as it grows.

Nothing here talks to the game. And only public information is used: if the log ever lets
slip what a face-down card is, we ignore it. A hidden card gets a name only when both
players saw it, for example when a minion is returned from the board to the hand.
"""
import logging
from collections import Counter
from datetime import datetime
from pathlib import Path

from hearthstone.enums import CardType, GameTag, State, Zone
from hslog import LogParser
from hslog.export import FriendlyPlayerExporter
from hslog.packets import Block, ChangeEntity, FullEntity, ShowEntity

from . import cards, effects
from .match import _Recorder
from .sources import _NEW_GAME, _line_time, read_decks_log

log = logging.getLogger("hscoach.live")


class LogTail:
    """Returns the new lines of the newest Power.log on every call."""

    def __init__(self, logs_folder):
        self.root = Path(logs_folder)
        self.path, self.position, self.rest = None, 0, b""

    def session(self):
        if (self.root / "Power.log").exists():
            return self.root
        folders = sorted(self.root.glob("Hearthstone_*"))     # the name is a timestamp
        return folders[-1] if folders else None

    def poll(self):
        folder = self.session()
        path = folder / "Power.log" if folder else None
        if path is None or not path.exists():
            return []
        if path != self.path or path.stat().st_size < self.position:
            self.path, self.position, self.rest = path, 0, b""
        with open(path, "rb") as f:
            f.seek(self.position)
            data = f.read()
        self.position += len(data)
        # The last line may be only half written; keep it for the next round.
        *lines, self.rest = (self.rest + data).split(b"\n")
        return [x.decode("utf-8", errors="replace").rstrip("\r") for x in lines]


class LiveRecorder(_Recorder):
    """The match recorder, minus lethal search, plus bookkeeping about the enemy hand."""

    def __init__(self, tree, my_id, deck):
        super().__init__(tree, my_id, deck)
        self.public = {}         # entity id -> card id that both players know
        self.my_hand_then = {}   # entity id -> my hand when that card arrived
        self._arrivals = []

    def handle_options(self, packet):
        pass                     # live play advice is deliberately left out

    def handle_block(self, packet):
        super().handle_block(packet)
        if self._depth == 0:
            self._settle()

    def _watch_draw(self, packet, handler):
        entity = self._entity(packet.entity)
        before = (entity.zone, self._is_mine(entity), entity.card_id) if entity is not None and \
            entity.type not in (CardType.GAME, CardType.PLAYER) else None
        result = super()._watch_draw(packet, handler)
        if before:
            self._follow(entity, *before)
        return result

    def handle_full_entity(self, packet):
        entity = super().handle_full_entity(packet)
        if entity.zone == Zone.HAND and not self._is_mine(entity):
            self._arrivals.append(entity.id)
        return entity

    def _follow(self, entity, zone, was_mine, card_id):
        now_enemy = entity.zone == Zone.HAND and not self._is_mine(entity)
        if entity.zone == Zone.DECK:
            self.public.pop(entity.id, None)          # shuffled away: nobody knows which it is
        elif now_enemy and card_id and (zone == Zone.PLAY or zone == Zone.HAND and was_mine):
            self.public[entity.id] = card_id          # bounced from the board, or taken from me
        if now_enemy and (zone != Zone.HAND or was_mine):
            self._arrivals.append(entity.id)

    def _settle(self):
        """After an effect is done, remember my hand: copies were made from it."""
        if self._arrivals:
            hand = tuple(dict.fromkeys(cards.card_name(e.card_id) for e in self.me.in_zone(Zone.HAND)
                                       if e.card_id and e.type != CardType.HERO_POWER))
            for i in self._arrivals:
                self.my_hand_then[i] = hand
            self._arrivals = []

    # ---- what the overlay shows ------------------------------------------
    def enemy_hand(self):
        out = []
        for e in sorted(self.opp.in_zone(Zone.HAND),
                        key=lambda e: e.tags.get(GameTag.ZONE_POSITION, 0)):
            slot = effects.HandSlot(self.arrived.get(e.id, 0), self._origin(e))
            if e.id in self.public:
                slot.card = cards.card_name(self.public[e.id])
            elif slot.origin == "created":
                maker = self._entity(e.tags.get(GameTag.DISPLAYED_CREATOR) or e.tags.get(GameTag.CREATOR))
                maker_id = getattr(maker, "card_id", None)
                slot.kind = effects.MADE
                if maker_id:
                    slot.source = cards.card_name(maker_id)
                    slot.kind = effects.kind_of(maker_id, not self._is_mine(maker))
                if slot.kind == effects.MY_HAND:
                    slot.candidates = self.my_hand_then.get(e.id, ())
            elif e.initial_controller is self.me:
                slot.origin, slot.kind = "created", effects.TAKEN
            out.append(slot)
        return out

    def my_deck(self):
        """(cards left, original cards gone without us seeing which, added cards)"""
        left, inside = self._deck_left()
        total = sum(1 for _ in self.me.in_zone(Zone.DECK))
        return left, max(sum(left.values()) - inside, 0) if left else 0, total - inside

    def enemy_turns_done(self):
        if self.opp.tags.get(GameTag.CURRENT_PLAYER) or self.me.tags.get(GameTag.FIRST_PLAYER):
            return max(self.turn - 1, 0)
        return self.turn


class LiveMatch:
    """Feed it log lines, ask it for the current picture."""

    def __init__(self, find_deck=lambda start: ("", {})):
        self.find_deck = find_deck
        self.parser = self.recorder = None
        self.done = 0

    def _new_game(self, line):
        self.parser, self.recorder, self.done = LogParser(), None, 0
        self.deck_name, self.deck = self.find_deck(_line_time(line))

    def feed(self, lines):
        # After a restart the file holds earlier matches too. Only the last one matters.
        starts = [i for i, x in enumerate(lines) if _NEW_GAME in x]
        for line in lines[starts[-1] if starts else 0:]:
            if " GameState." not in line:
                continue
            if _NEW_GAME in line:
                self._new_game(line)
            if self.parser:
                try:
                    self.parser.read_line(line)
                except Exception as e:     # one odd line must not end the session
                    log.warning("skipped a line: %s", e)
        self._advance(idle=not lines)

    def _advance(self, idle):
        """Replay finished packets. The newest one may still be growing, so it waits until
        the log has been quiet for a moment."""
        if not self.parser or not self.parser.games:
            return
        tree = self.parser.games[-1]
        ready = len(tree.packets)
        if ready:
            last = tree.packets[-1]
            # A card's details follow line by line, so such a packet is complete only once
            # something else comes after it, however quiet the log is.
            growing = isinstance(last, (FullEntity, ShowEntity, ChangeEntity))
            if not (last.ended if isinstance(last, Block) else idle and not growing):
                ready -= 1
        if ready <= self.done:
            return
        try:
            if self.recorder is None:
                my_id = FriendlyPlayerExporter(tree).export()
                if my_id is None:
                    return
                self.recorder, self.done = LiveRecorder(tree, my_id, self.deck), 0
            while self.done < ready:
                self.recorder.export_packet(tree.packets[self.done])
                self.done += 1
            self.recorder._settle()
        except Exception as e:
            # Early on the log has not named the players yet. Start over next time.
            log.info("not ready: %s", e)
            self.recorder, self.done = None, 0

    @property
    def playing(self):
        r = self.recorder
        return bool(r and r.game and len(r.game.players) == 2
                    and r.game.tags.get(GameTag.STATE) != State.COMPLETE)

    @property
    def format(self):
        value = (self.parser.game_meta if self.parser else {}).get("FormatType", 0)
        return getattr(value, "name", "").replace("FT_", "")

    def picture(self, guesser=None):
        """Plain data for the overlay, or None when there is no match to show."""
        r = self.recorder
        if not self.playing or not r.me.hero or not r.opp.hero:
            return None
        left, gone, added = r.my_deck()
        size = sum(1 for _ in r.me.in_zone(Zone.DECK))
        original = max(size - added, 0)
        # If some original cards vanished unseen, each listed card is a bit less likely.
        share = original / sum(left.values()) if left else 0
        costs = cards.collectible_costs()
        deck = [dict(name=n, count=c, cost=costs.get(n, 0), draw=c * share / size if size else 0)
                for n, c in left.items()]
        deck.sort(key=lambda c: (c["cost"], c["name"]))
        out = dict(turn=r.turn, deck_name=self.deck_name, deck=deck, deck_size=size, gone=gone,
                   added=added, enemy_class=cards.hero_class(r.opp.starting_hero.initial_card_id),
                   enemy_hand=r.enemy_hand(), enemy_deck=sum(1 for _ in r.opp.in_zone(Zone.DECK)),
                   guesses=[], unfamiliar=False)
        if guesser:
            seen = {cards.card_name(c.card_id) for c in r.opp_seen.values()}
            out["guesses"], out["unfamiliar"] = guesser.guess(
                self.format, out["enemy_class"], frozenset(seen), r.enemy_turns_done())
        return out


class Guesser:
    """Keeps the past decks in memory and answers "what comes next turn?"."""

    def __init__(self, data_dir, now=None):
        from .evaluate import PERIODS
        from .predict import Predictor, Timing, load_decks
        self.now, self.model, self.formats = now or datetime.now(), Predictor(), {}
        self.costs = cards.collectible_costs()
        if not (Path(data_dir) / "matches.csv").exists():
            return
        starts = {fmt: start for _, fmt, start, _, _ in PERIODS}
        for fmt, start in starts.items():
            decks = [d for d in load_decks(data_dir, fmt) if start <= d.date < self.now]
            self.formats[fmt] = decks, Timing(decks, self.costs)
        self._last = None, ([], False)

    def guess(self, fmt, enemy_class, seen, turns_done, top=6):
        from .evaluate import MIN_HISTORY
        from .predict import UNFAMILIAR, chance_to_appear, history
        key = fmt, enemy_class, seen, turns_done
        if fmt not in self.formats:
            return [], False
        if key == self._last[0]:
            return self._last[1]
        decks, timing = self.formats[fmt]
        past = history(decks, enemy_class, self.now)
        if len(past) < MIN_HISTORY:
            return [], False
        chance = {c: chance_to_appear(p) * timing.next_turn(c, turns_done)
                  for c, p in self.model.predict(past, seen, self.now).items() if c in self.costs}
        best = sorted(chance, key=lambda c: (-chance[c], c))[:top]
        result = ([(c, chance[c]) for c in best],
                  self.model.unfamiliar(past, seen, self.now) > UNFAMILIAR)
        self._last = key, result
        return result


def deck_finder(tail):
    """Looks up the deck we last queued with, in Decks.log next to Power.log."""
    def find(start):
        folder = tail.session()
        decks = read_decks_log(folder / "Decks.log") if folder else []
        queued = [d for d in decks if d[0] and start and d[0] <= start] or decks[-1:]
        return (queued[-1][1], queued[-1][2]) if queued else ("", {})
    return find
