"""Whole deck lists from deck codes, as extra knowledge for the guesses.

An opponent's deck is only partly visible, and a deck I never met can't be guessed. A deck code
gives all 30 cards. The codes live in data/decks.txt, in the format the game itself copies, so the
file can be edited by hand. It stays on my computer: lists from a website belong to that website.

One list counts as much as one match of today. Tried on June-July 2026 with weights 0.3 to 4.
"""
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from hearthstone.deckstrings import Deck

from . import cards
from .predict import PastDeck, load_decks

_CODE = re.compile(r"(?<![\w+/=])AAE[A-Za-z0-9+/]{8,}={0,2}")
_FORMATS = {1: "WILD", 2: "STANDARD"}


@dataclass
class DeckList:
    name: str
    code: str
    added: date
    hero_class: str = ""
    format: str = ""
    cards: Counter = field(default_factory=Counter)      # card name -> copies
    since: datetime = None      # from when it may be used; tests on older matches must not see it

    @property
    def known_from(self):
        return self.since or datetime.combine(self.added + timedelta(days=1), datetime.min.time())


def decode(code, name="", added=None):
    """A DeckList, or None if this is not a deck we can read."""
    try:
        deck = Deck.from_deckstring(code)
        hero = cards.hero_class(cards.id_from_dbf(deck.heroes[0]))
    except Exception:                       # cut off or mistyped
        return None
    names = Counter()
    for dbf, copies in deck.cards:
        card = cards.name_from_dbf(dbf)
        if card.startswith("dbf:"):         # newer than the installed card list
            return None
        names[card] += copies
    if not names or hero == "UNKNOWN":
        return None
    if not name:
        name = f"{hero.title()} with {max(names, key=lambda n: (cards.cost_of(n) or 0, n))}"
    return DeckList(name, code, added or date.today(), hero, _FORMATS.get(int(deck.format), ""), names)


def read(text, default_date=None):
    """Every deck in a text: whole blocks as the game copies them, or bare codes."""
    out, name, added, since = [], "", None, None
    for line in text.splitlines():
        if line.startswith("###"):
            name, added, since = line.strip("# \t"), None, None
        elif line.startswith("# Added:"):
            try:
                value = line.split(":", 1)[1].strip()
                since = datetime.fromisoformat(value) if " " in value else None
                added = since.date() if since else date.fromisoformat(value)
            except ValueError:
                pass
        else:
            for code in _CODE.findall(line):
                deck = decode(code, name, added or default_date)
                if deck:
                    deck.since = since
                    out.append(deck)
                    name, added, since = "", None, None
    return out


class DeckFile:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "decks.txt"

    def load(self):
        if not self.path.exists():
            return []
        changed = datetime.fromtimestamp(self.path.stat().st_mtime)
        decks = read(self.path.read_text(encoding="utf-8-sig"), changed.date())
        for d in decks:
            if d.since is None and d.added == changed.date():
                d.since = changed           # older files kept only the day; the file says when
        return decks

    def add(self, text):
        """Add the decks in `text`. A deck that is there already gets today's date: still played.

        Returns (new decks, decks that were known)."""
        known = {frozenset(d.cards.items()): d for d in self.load()}
        new, again = [], []
        for deck in read(text):
            key = frozenset(deck.cards.items())
            if key in known:
                known[key].added, known[key].since = date.today(), datetime.now().replace(microsecond=0)
                again.append(known[key])
            else:
                deck.since = datetime.now().replace(microsecond=0)
                known[key] = deck
                new.append(deck)
        if new or again:
            self._write(known.values())
        return new, again

    def _write(self, decks):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        decks = sorted(decks, key=lambda d: (d.hero_class, d.name))
        blocks = [f"### {d.name}\n# Class: {d.hero_class.title()}, {d.format.title()}\n# Added: {d.since or d.added}\n{d.code}\n"
                  for d in decks]
        self.path.write_text("\n".join(blocks), encoding="utf-8")


def as_past_decks(decks, fmt, matches=()):
    """The lists as hypotheses for the predictor.

    Some legendaries bring extra cards that are not in the code (Timethief Rafaam brings nine).
    Their card ids start with the id of the legendary. Only pieces that were really seen in an
    opponent's starting deck are added, because other cards share that pattern.
    """
    started = {c for m in matches for c in m.first_seen}
    out = []
    for d in decks:
        if d.format == fmt:
            names = list(d.cards) + [p for c in d.cards for p in cards.package_of(c) if p in started]
            out.append(PastDeck("list:" + d.name, d.known_from,
                                d.hero_class, 0, dict.fromkeys(names, 0)))
    return out


def closest(decks, fmt, hero_class, seen, minimum=3, share=0.7):
    """(deck, how many of the cards seen are in it), or None when nothing fits well."""
    fitting = [(sum(c in d.cards for c in seen), d.added, d) for d in decks
               if d.format == fmt and d.hero_class == hero_class]
    if not fitting or len(seen) < minimum:
        return None
    hits, _, deck = max(fitting, key=lambda x: x[:2])
    return (deck, hits) if hits >= minimum and hits >= share * len(seen) else None


COVERED = 0.7       # below this share of the cards seen, the lists did not help the guesses
MIN_SEEN = 4


def fit(seen, decks):
    """(share of the cards seen that are in the best list, that list). `decks`: lists of one class."""
    if not seen or not decks:
        return 0.0, None
    best = max(decks, key=lambda d: (sum(c in d.cards for c in seen), d.added))
    return sum(c in best.cards for c in seen) / len(seen), best


def coverage(matches, decks, days=14, fmt="STANDARD"):
    """Which opponents of the last `days` days had a deck that no list knows?

    {class: (opponents, [(date, cards to look for)])}, most missing first. The days count back from
    the last match. An opponent who showed fewer than MIN_SEEN cards says nothing."""
    real, out = set(cards.collectible_costs()), {}
    if not matches:
        return {}
    since = max(m.date for m in matches) - timedelta(days=days)
    for m in matches:
        seen = [c for c in m.first_seen if c in real]
        if m.date < since or len(seen) < MIN_SEEN:
            continue
        lists = [d for d in decks if d.format == fmt and d.hero_class == m.opp_class]
        met = out.setdefault(m.opp_class, [0, []])
        met[0] += 1
        share, best = fit(seen, lists)
        if share < COVERED:
            nowhere = [c for c in seen if not any(c in d.cards for d in lists)]
            # First the cards no list has, then the others the closest list lacks.
            met[1].append((m.date, nowhere + [c for c in seen if best and c not in best.cards and c not in nowhere]))
    return dict(sorted(((k, tuple(v)) for k, v in out.items()), key=lambda x: (-len(x[1][1]), x[0])))


def what_to_copy(matches, decks, days=14):
    """The coverage as text: what to look for on the website next time."""
    found = coverage(matches, decks, days)
    if not found:
        return ""
    nice = lambda c: {"DEATHKNIGHT": "Death Knight", "DEMONHUNTER": "Demon Hunter"}.get(c, c.title())
    met, missing = sum(n for n, _ in found.values()), sum(len(x) for _, x in found.values())
    out = [f"Standard opponents of the last {days} days: {met - missing} of {met} had a deck like one of the lists."]
    if missing:
        out.append("  Worth copying next, if the site has a deck with these cards:")
    for cls, (n, gaps) in found.items():
        for day, names in gaps:
            out.append(f"    {nice(cls):<13} {day:%d %b}  {', '.join(names[:5])}")
    fine = [nice(c) for c, (_, gaps) in found.items() if not gaps]
    if missing and fine:
        out.append("  Nothing missing: " + ", ".join(fine))
    return "\n".join(out)


def watch(data_dir, say=print, stop=lambda: False):
    """Every deck code that gets copied while this runs goes into the file."""
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    last, file = None, DeckFile(data_dir)
    try:
        while not stop():
            root.update()
            try:
                text = root.clipboard_get()
            except tk.TclError:             # empty, or a picture
                text = None
            if text and text != last:
                new, again = file.add(text)
                for d in new:
                    say(f"  added    {d.name}  ({d.hero_class.title()}, {d.format.title()}, {sum(d.cards.values())} cards)")
                for d in again:
                    say(f"  already  {d.name}  (date set to today)")
                if not new and not again and _CODE.search(text):
                    say("  This deck code can't be read. Cards newer than the installed card list? Try:"
                        "  python -m pip install -U hearthstone_data")
            last = text
            time.sleep(.3)
    finally:
        root.destroy()


def overview(data_dir):
    decks = DeckFile(data_dir).load()
    if not decks:
        return "No deck lists yet."
    out = [f"{len(decks)} deck lists in {DeckFile(data_dir).path}"]
    for hero in sorted({d.hero_class for d in decks}):
        mine = [d for d in decks if d.hero_class == hero]
        out.append(f"  {hero.title():<12} {len(mine):>2}  " + ", ".join(d.name for d in mine))
    missing = sorted({"DEATHKNIGHT", "DEMONHUNTER", "DRUID", "HUNTER", "MAGE", "PALADIN", "PRIEST", "ROGUE",
                      "SHAMAN", "WARLOCK", "WARRIOR"} - {d.hero_class for d in decks if d.format == "STANDARD"})
    if missing:
        out.append("  no Standard list yet: " + ", ".join(m.title() for m in missing))
    if (Path(data_dir) / "matches.csv").exists():
        out += ["", what_to_copy(load_decks(data_dir), decks)]
    return "\n".join(out)
