"""Guess what else is in the opponent's deck from the cards seen so far.

Idea: people rarely invent decks, they play lists that others play too. So every past
opponent of the same class is a HYPOTHESIS: "this one has the same deck as that one".

  1. Prior       recent matches count more, because the meta changes
  2. Likelihood  a past deck that contains the cards seen now becomes more believable
  3. Posterior   Bayes: prior x likelihood, scaled to sum to 1
  4. Prediction  P(card in deck) = total belief in the past decks that contain it

Two additions, both chosen on June-July 2026 matches:

  * Timing. A 7-mana card rarely shows up on turn 3, and a 1-mana card still hidden on
    turn 8 is probably not coming. `Timing` learns this from older matches.
  * "I don't know this deck". One extra hypothesis says the opponent plays something new.
    It does not improve the guesses, but it tells us when not to trust them.

We never saw a past deck completely, so "not seen there" must not mean "impossible".
MISSING is the share of belief kept for that: a card is then as likely as it is in the
class in general.
"""
import csv
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class PastDeck:
    match_id: str
    date: datetime
    opp_class: str
    turns: int
    first_seen: dict = field(default_factory=dict)    # card name -> turn first seen
    weight: float = 1.0                               # how many matches of today it counts for

    def seen_by(self, turn):
        return {c for c, t in self.first_seen.items() if t <= turn}


def load_decks(data_dir, fmt="STANDARD", game_type="RANKED"):
    """Opponent decks from the CSV files made by `coach.py dataset`, oldest first."""
    decks = {}
    with open(Path(data_dir) / "matches.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r["format"] == fmt and r["game_type"] == game_type:
                decks[r["match_id"]] = PastDeck(
                    r["match_id"], datetime.strptime(r["date"], "%Y-%m-%d %H:%M"),
                    r["opp_class"], int(r["turns"]))
    with open(Path(data_dir) / "opponent_cards.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            deck = decks.get(r["match_id"])
            if deck:
                turn = int(r["turn_seen"])
                deck.first_seen[r["card"]] = min(turn, deck.first_seen.get(r["card"], turn))
    return sorted(decks.values(), key=lambda d: d.date)


NEW_DECK_PRIOR = 0.1        # how likely a new deck is, before seeing any card
UNFAMILIAR = 0.5            # above this we say "I don't recognise this deck"


class Timing:
    """Chance that a card is shown next turn, given that it will be shown at some point.

    Learned per mana cost and turn. Rare combinations lean on the average of that turn.
    """
    SMOOTH, LAST_TURN, TOP_COST, UNKNOWN_COST = 20, 12, 10, 5

    def __init__(self, older_matches, costs):
        self.costs = costs
        shown, waiting = defaultdict(int), defaultdict(int)
        for d in older_matches:
            for card, first in d.first_seen.items():
                if card not in costs:
                    continue
                cost = min(costs[card], self.TOP_COST)
                for turn in range(0, min(first, self.LAST_TURN)):
                    waiting[cost, turn] += 1
                    waiting["all", turn] += 1
                if first <= self.LAST_TURN:
                    shown[cost, first - 1] += 1
                    shown["all", first - 1] += 1
        self.shown, self.waiting = shown, waiting

    def next_turn(self, card, turn):
        cost = min(self.costs.get(card, self.UNKNOWN_COST), self.TOP_COST)
        average = (self.shown["all", turn] + 1) / (self.waiting["all", turn] + 3)
        return ((self.shown[cost, turn] + self.SMOOTH * average)
                / (self.waiting[cost, turn] + self.SMOOTH))


class Predictor:
    # Chosen on matches up to July 2026 only; see evaluate.py.
    def __init__(self, half_life_days=30, missing=0.3, floor=0.002):
        self.half_life, self.missing, self.floor = half_life_days, missing, floor

    def _prior(self, past, now):
        return [d.weight * 0.5 ** ((now - d.date).total_seconds() / 86400 / self.half_life) for d in past]

    def _popularity(self, past, weights):
        total = sum(weights) + 1
        share = defaultdict(float)
        for d, w in zip(past, weights):
            for card in d.first_seen:
                share[card] += w / total
        return share

    def popularity(self, past, now):
        """Baseline: ignore what we saw, just list the class's most common cards."""
        return dict(self._popularity(past, self._prior(past, now)))

    def posterior(self, past, seen, now):
        prior = self._prior(past, now)
        common = self._popularity(past, prior)
        logs = []
        for d, w in zip(past, prior):
            score = math.log(max(w, 1e-12))
            for card in seen:
                has = 1.0 if card in d.first_seen else 0.0
                general = max(common.get(card, 0.0), self.floor)
                score += math.log((1 - self.missing) * has + self.missing * general)
            logs.append(score)
        top = max(logs)                                    # avoids numeric underflow
        raw = [math.exp(x - top) for x in logs]
        total = sum(raw)
        return [x / total for x in raw], common

    def unfamiliar(self, past, seen, now):
        """Belief (0 to 1) that this deck is like none of the past ones.

        The extra hypothesis knows nothing except how common each card is in the class.
        It wins only when the cards seen fit no past deck much better than that.
        """
        if not past:
            return 1.0
        prior = self._prior(past, now)
        common = self._popularity(past, prior)
        new = math.log(NEW_DECK_PRIOR * sum(prior))
        logs = [math.log(max(w, 1e-12)) for w in prior]
        for card in seen:
            general = max(common.get(card, 0.0), self.floor)
            new += math.log(general)
            for i, d in enumerate(past):
                has = card in d.first_seen
                logs[i] += math.log((1 - self.missing) * has + self.missing * general)
        top = max(logs + [new])
        known = sum(math.exp(x - top) for x in logs)
        return math.exp(new - top) / (known + math.exp(new - top))

    def predict(self, past, seen, now):
        """{card: probability} for cards NOT seen yet. `past` must be older than `now`."""
        if not past:
            return {}
        belief, common = self.posterior(past, seen, now)
        out = {c: self.missing * p for c, p in common.items()}
        for d, b in zip(past, belief):
            for card in d.first_seen:
                out[card] += (1 - self.missing) * b
        return {c: p for c, p in out.items() if c not in seen}


# Raw belief is overconfident: similar past decks are not independent evidence, and many
# cards stay hidden. These (belief, how often the card really showed up) pairs were
# measured on June-July 2026 and confirmed on August-December 2026.
CALIBRATION = [(0, 0), (.02, .02), (.07, .06), (.14, .11), (.25, .20), (.35, .24),
               (.45, .32), (.55, .34), (.65, .38), (.75, .41), (.85, .44)]


def chance_to_appear(belief):
    """Belief -> chance that the opponent SHOWS this card before the match ends.

    It tops out near 44%: not because the card is unlikely to be in the deck, but because
    matches end before most decks are fully seen.
    """
    for (x0, y0), (x1, y1) in zip(CALIBRATION, CALIBRATION[1:]):
        if belief <= x1:
            return y0 + (y1 - y0) * (belief - x0) / (x1 - x0)
    return CALIBRATION[-1][1]


def history(decks, opp_class, before):
    """Only what we could have known at that moment."""
    return [d for d in decks if d.opp_class == opp_class and d.date < before]
