"""What does a card's text say about the cards it creates?

When an opponent's effect puts a card in their hand we can't see it, but we did see which
card did it, and its text often narrows things down a lot: "Copy a card in your opponent's
deck" means the hidden card is one of MINE.
"""
import re
from dataclasses import dataclass

from . import cards

MY_DECK, MY_HAND, MY_CLASS = "my deck", "my hand", "my class"
DISCOVER, RANDOM, MADE, GIVEN = "discover", "random", "made", "given"
EITHER_DECK, TAKEN = "either deck", "taken"

# Order matters: "Discover a copy of a card in your opponent's hand" is about my hand first.
_RULES = [
    (EITHER_DECK, re.compile(r"from your deck and one from your opponent's", re.I)),
    (MY_HAND, re.compile(r"opponent's hand|opponent draws|entered your opponent's", re.I)),
    (MY_DECK, re.compile(r"opponent's deck|(?:from|and one from) your opponent's\b", re.I)),
    (MY_CLASS, re.compile(r"opponent's class", re.I)),
    (DISCOVER, re.compile(r"\bdiscover\b", re.I)),
    (RANDOM, re.compile(r"\brandom\b|from another class", re.I)),
]
# These move cards INTO my deck or only look at it. Nothing is copied from there.
_NOT_A_SOURCE = re.compile(r"(?:on (?:the )?(?:top|bottom) of|into|look at \w+ cards in) your "
                           r"(?:opponent|enemy)'s (?:deck|hand)", re.I)
LABELS = {
    TAKEN: "taken from my deck", MY_DECK: "copy from my deck", MY_HAND: "copy from my hand", MY_CLASS: "card of my class",
    EITHER_DECK: "copy from my deck or theirs", DISCOVER: "discovered", RANDOM: "random card", MADE: "created", GIVEN: "given by me",
}


def plain(text):
    text = re.sub(r"<[^>]+>|\[x\]", "", (text or "").split("@")[0]).replace("’", "'")
    return re.sub(r"\s+", " ", text.replace("\n", " ").replace("_", " ")).strip()


def kind_of(card_id, owner_is_enemy=True):
    """Where a card created by `card_id` comes from, judged by that card's text."""
    if not owner_is_enemy:
        return GIVEN
    text = _NOT_A_SOURCE.sub("", plain(cards.card_text(card_id)))
    for kind, pattern in _RULES:
        if pattern.search(text):
            return kind
    return MADE


@dataclass
class HandSlot:
    """One card in the opponent's hand, as far as a careful player could know it."""
    turn: int
    origin: str                 # kept | replaced | drawn | created | coin
    card: str = ""              # name, when it is public knowledge
    source: str = ""            # the card that created it
    kind: str = ""
    candidates: tuple = ()      # what it could be, when that list is short enough to be useful

    def held(self, now):
        """How many turns it has been in the hand."""
        return max(now - self.turn, 0)

    @property
    def note(self):
        if self.card:
            return self.card
        if not self.kind:
            return ""
        text = LABELS[self.kind] + (f" ({self.source})" if self.source else "")
        if self.candidates:
            text += ", one of: " + ", ".join(self.candidates)
        return text
