"""Follow a match while it is being played, by reading the log file as it grows.

Nothing here talks to the game. And only public information is used: if the log ever lets
slip what a face-down card is, we ignore it. A hidden card gets a name only when both
players saw it, for example when a minion is returned from the board to the hand.
"""
import logging
from collections import Counter
from datetime import datetime
from pathlib import Path

from hearthstone.enums import CardType, GameTag, Mulligan, State, Zone
from hslog import LogParser
from hslog.export import FriendlyPlayerExporter
from hslog.packets import Block, ChangeEntity, FullEntity, ShowEntity

from . import answers, attention, cards, counters, draws, effects, kinds, modes, secrets
from .match import _Recorder
from .race import race
from .sources import _NEW_GAME, _line_time, read_decks_log

log = logging.getLogger("hscoach.live")


AZALINA = "Azalina Soulsever"
# Her deck has 40 cards, so each one comes more slowly. In five matches 42 copies came where the
# normal formula expected 76.
COPIES_COME = 0.55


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


def next_mana(player):
    """Mana the player will have next turn. The cap is usually 10, but cards can raise it
    (Ysera, Emerald Aspect: +5 for both players), and the game logs the cap as MAXRESOURCES."""
    t = player.tags
    return min(t.get(GameTag.RESOURCES, 0) + 1, t.get(GameTag.MAXRESOURCES, 10) or 10)


class LiveRecorder(_Recorder):
    """The match recorder, minus lethal search, plus bookkeeping about the enemy hand."""

    def __init__(self, tree, my_id, deck):
        super().__init__(tree, my_id, deck)
        self.public = {}         # entity id -> card id that both players know
        self.my_hand_then = {}   # entity id -> my hand when that card arrived
        self._arrivals = []
        self.undone = False
        self.plays = []          # counters.Play, in order
        self.died = []           # (mine?, name) of every minion that died
        self.died_before = 0
        self.facts = {True: Counter(), False: Counter()}        # mine / theirs, see counters.Side
        self.facts_before = {}
        self.spent = {}          # player -> mana spent before the current action
        self.secrets = secrets.Watch(self)

    def handle_reset_game(self, packet):
        self.undone = True
        del self.died[self.died_before:]             # those deaths never happened
        self.facts = {mine: Counter(f) for mine, f in self.facts_before.items()} or self.facts
        return super().handle_reset_game(packet)

    def _acted(self, event, entity):
        undone, self.undone = self.undone, False
        if event.kind == "play" and not undone:      # a rewound card is played again right after
            deck = (self.me if event.mine else self.opp).initial_deck
            own = any(entity is e for e in deck) and self._origin(entity) not in ("coin", "created")
            paid = self._mana_spent(event.mine) - self.spent.get(event.mine, 0)
            self.plays.append(counters.Play(entity, event.mine, own, event.card, paid))

    def played(self, mine):
        """What one side played so far: [{name, count, cost, own}], own cards first, then by cost."""
        count = Counter()
        for play in self._plays_of(mine):
            count["Unknown secret" if play.name == "?" else play.name, play.own] += 1
        out = [dict(name=n, count=c, own=own, cost=cards.cost_of(n)) for (n, own), c in count.items()]
        return sorted(out, key=lambda c: (not c["own"], c["cost"] is None, c["cost"] or 0, c["name"]))

    def _plays_of(self, mine):
        for play in self.plays:
            if play.mine != mine:
                continue
            if not mine and play.entity.zone == Zone.SECRET and play.entity.tags.get(GameTag.SECRET):
                play = play._replace(name="?")            # face down: nobody but them knows it
            elif play.name == "?":                        # a secret that has been revealed since
                play = play._replace(name=cards.card_name(play.entity.card_id))
            yield play

    def totals(self, mine):
        """The running totals that matter for one side, see counters.py."""
        plays = list(self._plays_of(mine))
        known, hand = {p.name for p in plays}, frozenset()
        if mine:
            hand = frozenset(cards.card_name(e.card_id) for e in self.me.in_zone(Zone.HAND))
            known |= hand | {cards.name_from_dbf(d) for d in self.deck}
            known |= {cards.card_name(e.initial_card_id) for e in self.me.initial_deck if e.initial_card_id}
        else:
            known |= {cards.card_name(c.card_id) for c in self.opp_seen.values()}
        return counters.totals(counters.Side(
            (self.me if mine else self.opp).tags, plays, [n for m, n in self.died if m == mine],
            frozenset(known), sum(e.kind == "attack" and e.mine == mine for e in self.events), hand,
            {**self.facts[mine], "hero attacks": sum(e.kind == "attack" and e.card == ("my hero" if mine else "enemy hero")
                                                     for e in self.events)},
            self._quests(self.me if mine else self.opp)))

    def _mana_spent(self, mine):
        return (self.me if mine else self.opp).tags.get(GameTag.NUM_RESOURCES_SPENT_THIS_GAME, 0)

    def _table(self):
        return {}                # the film of the match is made afterwards, not while playing

    def handle_options(self, packet):
        self.secrets.settle()    # I may act again, so everything is over. No play advice here.

    def handle_block(self, packet):
        if self._depth == 0:
            self.spent = {mine: self._mana_spent(mine) for mine in (True, False)}
            self.died_before = len(self.died)
            self.facts_before = {mine: Counter(f) for mine, f in self.facts.items()}
        action = self.secrets.before(packet)
        super().handle_block(packet)
        if action:
            self.secrets.after(packet, action)
        if self._depth == 0:
            self._settle()

    def handle_tag_change(self, packet):
        hero = self.opp.hero if packet.tag in (GameTag.DAMAGE, GameTag.ARMOR) else None
        hit = hero is not None and self._entity(packet.entity) is hero
        health = self._health(hero) if hit else 0
        result = super().handle_tag_change(packet)
        if hit and self._health(hero) < health:
            self.secrets.hero_hurt(self._health(hero))
        if packet.tag == GameTag.STEP:
            self.secrets.step(packet.value)
        return result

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
        if self._depth:             # not while a rewind or the start lays out the table
            self._note_move(entity, None)
        if entity.zone == Zone.HAND and not self._is_mine(entity):
            self._arrivals.append(entity.id)
        return entity

    def _note_move(self, entity, before):
        """Count what happened to a card that went from zone `before` to where it is now."""
        now, facts = entity.zone, self.facts[self._is_mine(entity)]
        if now == before or not self.game.setup_done:
            return
        if now == Zone.PLAY and entity.type == CardType.MINION:
            facts["deathrattles"] += "Deathrattle:" in cards.text_of(entity.card_id)
        elif now == Zone.DECK:
            facts["shuffles"] += 1
        elif now == Zone.GRAVEYARD and before == Zone.HAND:
            facts["discards"] += 1
        elif now == Zone.GRAVEYARD and before == Zone.SECRET:
            facts["rituals"] += cards.card_name(entity.card_id).startswith("Ritual of")

    def _follow(self, entity, zone, was_mine, card_id):
        self._note_move(entity, zone)
        if zone == Zone.PLAY and entity.zone == Zone.GRAVEYARD and entity.type == CardType.MINION:
            self.died.append((self._is_mine(entity), cards.card_name(entity.card_id)))
            self.secrets.minion_died(entity)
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
            elif slot.origin == "created" and e.initial_zone == Zone.DECK:
                # Made inside their deck (Azalina's copies, shuffled cards) and drawn later. The log
                # knows, but on the screen it looks like any other draw. So say nothing.
                slot.origin = "drawn"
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

    def copied_from_me(self):
        """{card: chance that it is in their deck} when they play Azalina, else {}.

        The game shows her to both players before turn 1: 20 of their cards are copies of random
        cards of my deck. Which ones is hidden. My deck stays as it is."""
        if AZALINA not in {cards.card_name(c.card_id) for c in self.opp_seen.values()}:
            return {}
        mine = Counter()
        for dbf, copies in self.deck.items():
            mine[cards.name_from_dbf(dbf)] += copies
        size = sum(mine.values())
        each = min(1, 20 / size) if size else 0
        return {name: 1 - (1 - each) ** copies for name, copies in mine.items()}

    def added_to_my_deck(self):
        """{card that shuffled something in: how many of those are still in my deck}"""
        out = Counter()
        for e in self.me.in_zone(Zone.DECK):
            maker = self._entity(e.initial_creator or e.tags.get(GameTag.CREATOR, 0)) if e.initial_creator > 1 else None
            if maker is not None:
                out[cards.card_name(getattr(maker, "card_id", None))] += 1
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
        self.done, self.lines, self.start, self.taken, self.quiet = 0, [], None, False, False

    def _new_game(self, line):
        self.parser, self.recorder, self.done = LogParser(), None, 0
        self.deck_name, self.deck = self.find_deck(_line_time(line))
        self.lines, self.start, self.taken = [], _line_time(line), False

    def feed(self, lines):
        self.quiet = not lines
        # After a restart the file holds earlier matches too. Only the last one matters.
        starts = [i for i, x in enumerate(lines) if _NEW_GAME in x]
        for line in lines[starts[-1] if starts else 0:]:
            if " GameState." not in line:
                continue
            if _NEW_GAME in line:
                self._new_game(line)
            if self.parser:
                self.lines.append(line)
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
                if not modes.normal(self.game_type):
                    # Decks.log only names decks of Ranked and Casual: the last one would be wrong here.
                    self.deck_name, self.deck = "", {}
                self.recorder, self.done = LiveRecorder(tree, my_id, self.deck), 0
            while self.done < ready:
                self.recorder.export_packet(tree.packets[self.done])
                self.done += 1
            self.recorder._settle()
        except Exception as e:
            # Early on the log has not named the players yet. Start over next time.
            log.info("not ready: %s", e)
            self.recorder, self.done = None, 0

    def take_finished(self):
        """(start, lines, deck, deck name) once, when a match is over. Otherwise None."""
        r = self.recorder
        if not (self.quiet and not self.taken and r and r.game and r.game.tags.get(GameTag.STATE) == State.COMPLETE):
            return None
        self.taken = True
        return self.start, self.lines, self.deck, self.deck_name

    @property
    def playing(self):
        r = self.recorder
        return bool(r and r.game and len(r.game.players) == 2
                    and r.game.tags.get(GameTag.STATE) != State.COMPLETE)

    @property
    def format(self):
        value = (self.parser.game_meta if self.parser else {}).get("FormatType", 0)
        return getattr(value, "name", "").replace("FT_", "")

    @property
    def game_type(self):
        return modes.clean((self.parser.game_meta if self.parser else {}).get("GameType", 0))

    def attention(self, guesser):
        """See attention.py. Only public facts go in: the boards, health, mana, what secrets can't be."""
        r = self.recorder
        chances = guesser.chances
        board, power = 0, 0
        mana = next_mana(r.opp)
        for e in r.opp.in_zone(Zone.PLAY):
            if e.type == CardType.HERO_POWER and e.card_id:
                power = attention.hero_power(cards.card_name(e.card_id))
                if (cards.cost_of(cards.card_name(e.card_id)) or 0) > mana:
                    power = 0
            t = e.tags
            if e.type == CardType.MINION and not (t.get(GameTag.FROZEN) or t.get(GameTag.DORMANT)
                                                 or t.get(GameTag.CANT_ATTACK)):
                board += t.get(GameTag.ATK, 0) * (2 if t.get(GameTag.WINDFURY) else 1)
            elif e.type == CardType.WEAPON:
                board += t.get(GameTag.ATK, 0)
        hero = r.me.hero.tags
        health = hero.get(GameTag.HEALTH, 30) - hero.get(GameTag.DAMAGE, 0) + hero.get(GameTag.ARMOR, 0)
        mine = [e.tags.get(GameTag.ATK, 0) for e in r.me.in_zone(Zone.PLAY) if e.type == CardType.MINION]
        clear = attention.board_clear(chances, mine)
        if clear:
            theirs = sum(1 for e in r.opp.in_zone(Zone.PLAY) if e.type == CardType.MINION)
            clear = (attention.clear_chance(clear[0], r.enemy_turns_done() + 1, len(mine), theirs),
                     clear[1], len(mine) - theirs)
        return dict(clear=clear, race=race(_Recorder._table(r)),
                    damage=attention.damage(board, health, chances, mana, power=power),
                    secrets=r.secrets.report(self.format, chances),
                    decks=attention.decks(sum(1 for _ in r.me.in_zone(Zone.DECK)),
                                          sum(1 for _ in r.opp.in_zone(Zone.DECK))))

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
        deck = [dict(name=n, count=c, cost=cards.cost_of(n) or 0, draw=c * share / size if size else 0)
                for n, c in left.items()]
        deck.sort(key=lambda c: (c["cost"], c["name"]))
        mulligan = any(p.tags.get(GameTag.MULLIGAN_STATE) != Mulligan.DONE for p in (r.me, r.opp))
        out = dict(turn=r.turn, mulligan=mulligan, deck_name=self.deck_name, deck=deck, deck_size=size, gone=gone,
                   added=added, enemy_class=cards.hero_class(r.opp.starting_hero.initial_card_id),
                   enemy_hand=r.enemy_hand(), enemy_deck=sum(1 for _ in r.opp.in_zone(Zone.DECK)),
                   enemy_played=r.played(False), my_played=r.played(True),
                   enemy_totals=r.totals(False), my_totals=r.totals(True), guesses=[], unfamiliar=False, closest=None, kinds=[], tells=[], wants=[], attention=None,
                   copied=r.copied_from_me())
        out["added_by"] = r.added_to_my_deck() if added > 0 else {}
        left_now = {c["name"]: c["count"] for c in deck}
        hand = {}
        for e in sorted(r.me.in_zone(Zone.HAND), key=lambda e: e.tags.get(GameTag.ZONE_POSITION, 0)):
            name = cards.card_name(e.card_id)
            if name not in hand:
                hand[name] = draws.describe(name, left_now, e.tags.get(GameTag.ATK, 0), added)
        out["hand_draws"] = [(n, *d) for n, d in hand.items() if d]     # (card, "6 Beasts", {card: chance})
        found = {n: draws.describe(n, left_now, added=added) for n in left_now}
        out["draws"] = {n: d[1] for n, d in found.items() if d}
        out["mode"] = "" if modes.normal(self.game_type) else modes.name(self.game_type)
        if guesser and not out["mode"]:
            seen = {cards.card_name(c.card_id) for c in r.opp_seen.values()}
            out["guesses"], out["unfamiliar"] = guesser.guess(
                self.format, out["enemy_class"], frozenset(seen), r.enemy_turns_done())
            if out["copied"]:
                shown = {c["name"] for c in out["enemy_played"]}
                extra = guesser.copies({c: p for c, p in out["copied"].items() if c not in shown},
                                       self.format, r.enemy_turns_done())
                best = {**dict(out["guesses"]), **extra}
                out["guesses"] = sorted(best.items(), key=lambda x: (-x[1], x[0]))[:6]
            out["attention"] = dict(self.attention(guesser), answers=answers.chance_to_draw(deck))
            out["kinds"] = guesser.kinds(self.format, out["enemy_class"], seen)
            out["tells"] = guesser.tells(self.format, out["enemy_class"], out["kinds"], seen)
            out["wants"] = kinds.plan_chances(out["kinds"], guesser.plans)[:2]
            out["closest"] = guesser.closest_list(self.format, out["enemy_class"], seen & set(guesser.costs))
        return out


class Guesser:
    """Keeps the past decks in memory and answers "what comes next turn?"."""

    def __init__(self, data_dir, now=None):
        from .predict import Predictor
        self.fixed, self.model, self.formats, self.chances = now, Predictor(), {}, {}
        self.costs = cards.collectible_costs()
        self.data_dir = data_dir
        self.reload()

    def reload(self):
        """Read the past decks again, for example after a match was added."""
        from .evaluate import PERIODS
        from .decklists import DeckFile, as_past_decks
        from .predict import Timing, load_decks
        data_dir, self._last = self.data_dir, (None, ([], False))
        self.lists, self.plans = DeckFile(data_dir).load(), kinds.load_plans(data_dir)
        if not (Path(data_dir) / "matches.csv").exists():
            return
        starts = {fmt: start for _, fmt, start, _, _ in PERIODS}
        for fmt, start in starts.items():
            decks = [d for d in load_decks(data_dir, fmt) if start <= d.date < self.now]
            self.formats[fmt] = decks, Timing(decks, self.costs), as_past_decks(self.lists, fmt, decks)

    @property
    def now(self):
        return self.fixed or datetime.now()

    def kinds(self, fmt, enemy_class, seen):
        """What kind of deck they play: [(name, chance)], see decklists.archetypes."""
        from .decklists import archetypes
        if fmt not in self.formats:
            return []
        return archetypes(self.formats[fmt][2], enemy_class, seen)

    def tells(self, fmt, enemy_class, found, seen):
        """[(kind, cards not shown yet that would mean it is that one)] for the two most likely kinds."""
        if len(found) < 2 or found[1][1] < .1:
            return []
        lists = [d for d in self.formats[fmt][2] if d.opp_class == enemy_class]
        of = lambda name: [d.first_seen for d in lists if d.match_id == "list:" + name]
        two = [name for name, _ in found[:2]]
        cards_ = kinds.tells(of(two[0]), of(two[1]), [d.first_seen for d in lists], most=6)
        return [(name, [c for c in some if c not in seen][:3]) for name, some in zip(two, cards_)]

    def closest_list(self, fmt, enemy_class, seen):
        """{name, hits, seen, rest} for the known deck list that fits best, or None."""
        from .decklists import closest
        found = closest(self.lists, fmt, enemy_class, seen)
        if not found:
            return None
        deck, hits = found
        rest = sorted((c for c in deck.cards if c not in seen), key=lambda c: (cards.cost_of(c) or 0, c))
        return dict(name=deck.name, hits=hits, seen=len(seen),
                    rest=[f"{c} \u00d72" if deck.cards[c] > 1 else c for c in rest])

    def copies(self, copied, fmt, turns_done):
        """{card: chance to come next turn} for Azalina's copies of my cards."""
        from .predict import chance_to_appear
        if fmt not in self.formats:
            return {}
        timing = self.formats[fmt][1]
        return {c: COPIES_COME * chance_to_appear(p) * timing.next_turn(c, turns_done)
                for c, p in copied.items()}

    def guess(self, fmt, enemy_class, seen, turns_done, top=6):
        from .evaluate import MIN_HISTORY
        from .predict import UNFAMILIAR, chance_to_appear, history
        key = fmt, enemy_class, seen, turns_done
        if fmt not in self.formats:
            return [], False
        if key == self._last[0]:
            return self._last[1]
        self.chances = {}
        decks, timing, lists = self.formats[fmt]
        past = history(decks, enemy_class, self.now) + history(lists, enemy_class, self.now)
        if len(past) < MIN_HISTORY:
            return [], False
        chance = {c: chance_to_appear(p) * timing.next_turn(c, turns_done)
                  for c, p in self.model.predict(past, seen, self.now).items() if c in self.costs}
        self.chances = chance                 # all of them, for attention.py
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
