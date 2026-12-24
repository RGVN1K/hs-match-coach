"""Whole deck lists from deck codes, as extra knowledge for the guesses.

An opponent's deck is only partly visible, and a deck I never met can't be guessed. A deck code
gives all 30 cards. The codes live in data/decks.txt, in the format the game itself copies, so the
file can be edited by hand. It stays on my computer: lists from a website belong to that website.

One list I copied counts as much as one match of today. Tried on June-July 2026 with weights 0.3 to 4.

A second file, data/site_decks.json, holds the lists of Hearthstone-Decks.net, given by its owner for this project (see
site.py). There are over a thousand, so each of them counts as WEIGHT of a match, or they would drown what I really meet.
Chosen on August-October 2026, where 0.03 and 0.1 were equally good and 1 was worse.
"""
import json
import math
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


# Different names for one kind of deck. The first two as told by someone who plays them; the others because the very same
# lists carry one name in my file and the other on Hearthstone-Decks.net.
SAME = {"Thief Priest": "Azalina Priest", "Pure Paladin": "Holy Paladin",
        "Aya Rogue": "Coin Rogue", "Blood Death Knight": "BBB Control Death Knight",
        "Blood Vyranoth Death Knight": "BBB Control Death Knight", "Herald Blood Death Knight": "BBB Herald Death Knight",
        "Contraband Mage": "Burn Mage", "N'Zoth Mech Hunter": "Mech Hunter", "Infinity Paladin": "Egg Paladin", "Herald C'Thun Warlock": "C'Thun Warlock",
        "Warrior": "Cannon Warrior"}            # no name at all, but all 25 of them run Cannonmaster

# Some cards set a rule for the whole deck ("Your starting Health is 40", "If your deck only has cards that cost (3) or
# less"). Nobody plays them on the side, so they name the deck, whatever a page calls it: three of four "Hand Warlock"
# lists had all ten Rafaams.
NAMED_BY = {"Timethief Rafaam": "Rafaam Warlock", "Azalina Soulsever": "Azalina Priest", "Chef Neth'rek": "Chef Druid"}


def _mug_or_zee(names):
    """Mug'Zee looks at the deck: no other minions means Mug's Hero Power, no spells means Zee's."""
    kinds = {cards.type_of(c) for c in names if c != "Mug'Zee"}
    if "Mug'Zee" not in names or ("Minion" in kinds) == ("Spell" in kinds):
        return None
    if "Spell" in kinds:
        return "Mug Shaman"
    return "Zee C'Thun Shaman" if "C'Thun, Eye of the Empire" in names else "Zee Shaman"


# Only together do these cards say what the deck is. Irida Sinseeker sends the deck to the Void, which a Quest deck does too.
# "Pure" only means no Neutral cards, and both Holy and Aura decks can be that; these two auras are what the second is built on.
NAMED_BY_BOTH = {("C'Thun, Eye of the Empire", "Innervate"): "C'Thun Druid",
                 ("Irida Sinseeker", "C'Thun, Eye of the Empire"): "Void C'Thun Demon Hunter",
                 ("Gnomish Aura", "Mekkatorque's Aura"): "Aura Paladin"}


_CLASSES = ("Death Knight", "Demon Hunter", "Druid", "Hunter", "Mage", "Paladin", "Priest", "Rogue", "Shaman", "Warlock", "Warrior")


def archetype(title):
    """"Unholy N'Zoth Death Knight #127 Legend - Unknown (Score: 21-15)" -> "Unholy N'Zoth Death Knight"."""
    name = re.sub(r"[\u2018\u2019`]", "'", title).strip()
    name = re.split(r"\s+#\d|\s+(?:Top \d+ )?Legend\b|\s+\(Score|\s+[\u2013\u2014|]\s", name, maxsplit=1, flags=re.I)[0].strip()
    if name.isupper():                          # some pages show their titles in capitals
        name = re.sub(r"[A-Za-z']+", lambda m: "'".join(p.capitalize() if len(p) > 1 or i == 0 else p.lower()
                                                        for i, p in enumerate(m.group().split("'"))), name)
        name = re.sub(r"\b([bfu]{3})\b", lambda m: m.group().upper(), name, flags=re.I)        # Death Knight runes: BBB
    return name


def is_title(text):
    """Is this the title of a deck, copied from a page before its code?"""
    text = text.strip()
    return "\n" not in text and len(text) < 120 and not _CODE.search(text) and any(
        re.search(rf"\b{c}\b", text, re.I) for c in _CLASSES)


@dataclass
class DeckList:
    name: str
    code: str
    added: date
    hero_class: str = ""
    format: str = ""
    cards: Counter = field(default_factory=Counter)      # card name -> copies
    site: bool = False          # from Hearthstone-Decks.net, not copied by me
    since: datetime = None      # from when it may be used; tests on older matches must not see it

    @property
    def kind(self):
        ruled = next((kind for card, kind in NAMED_BY.items() if card in self.cards), None) or _mug_or_zee(self.cards) \
            or next((kind for both, kind in NAMED_BY_BOTH.items() if all(c in self.cards for c in both)), None)
        return ruled or SAME.get(self.name, self.name)

    @property
    def unnamed(self):
        """Only has the name `decode` made up."""
        return self.kind == self.name and self.name.startswith(self.hero_class.title() + " with ")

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


SAME_KIND = 0.7     # from this share of equal cards on, the name of the closest list was right for 78 of 81 lists


def name_from_others(deck, others):
    """(name, share of equal cards) of the list most like this one, or ("", share) when none is close enough."""
    size = sum(deck.cards.values())
    same = [(sum((deck.cards & d.cards).values()) / size, d.added, d.name) for d in others
            if (d.format, d.hero_class) == (deck.format, deck.hero_class) and d.cards != deck.cards and not d.unnamed]
    share, _, name = max(same, default=(0, None, ""))
    return (name, share) if share >= SAME_KIND else ("", share)


WEIGHT = 0.1        # what one list of the site counts, next to 1 for a match or a list of mine
DAYS = 45           # older lists of the site are from another meta


class DeckFile:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "decks.txt"
        self.site = Path(data_dir) / "site_decks.json"

    def load(self, days=DAYS):
        """My lists and the newer ones of the site. `days=None` gives all of them, for tests on older matches."""
        mine = self.own()
        have = {(d.format, frozenset(d.cards.items())) for d in mine}
        for d in self.from_site(days):
            key = d.format, frozenset(d.cards.items())
            if key not in have:
                have.add(key)
                mine.append(d)
        return mine

    def saved(self):
        """{deck code: {"name", "fetchedAt"}}, the form in which the site's owner sent it."""
        try:
            return json.loads(self.site.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def from_site(self, days=None):
        saved = self.saved()
        newest = max((about["fetchedAt"][:10] for about in saved.values()), default="")
        since = str(date.fromisoformat(newest) - timedelta(days=days)) if newest and days is not None else ""
        out = []
        for code, about in saved.items():
            if about["fetchedAt"] >= since:         # before reading the code: that is the slow part
                deck = decode(code, archetype(about["name"]), date.fromisoformat(about["fetchedAt"][:10]))
                if deck:
                    deck.site = True
                    out.append(deck)
        return out

    def own(self):
        """The lists I copied myself, from decks.txt."""
        if not self.path.exists():
            return []
        changed = datetime.fromtimestamp(self.path.stat().st_mtime)
        decks = read(self.path.read_text(encoding="utf-8-sig"), changed.date())
        for d in decks:
            if d.since is None and d.added == changed.date():
                d.since = changed           # older files kept only the day; the file says when
        return decks

    def add(self, text, title=""):
        """Add the decks in `text`. A deck that is there already gets today's date: still played.

        `title` names a bare code, and a deck that is there already.

        Returns (new decks, decks that were known)."""
        known = {frozenset(d.cards.items()): d for d in self.own()}
        new, again = [], []
        for deck in read(text):
            deck.name = archetype(title or deck.name)
            if deck.unnamed:
                deck.name = name_from_others(deck, self.load())[0] or deck.name
            key = frozenset(deck.cards.items())
            if key in known:
                known[key].name = deck.name if title else known[key].name
                known[key].added, known[key].since = date.today(), datetime.now().replace(microsecond=0)
                again.append(known[key])
            else:
                deck.since = datetime.now().replace(microsecond=0)
                known[key] = deck
                new.append(deck)
        if new or again:
            self._write(known.values())
        return new, again

    def rename(self, deck, title):
        """Give a saved deck the name of the page it came from."""
        decks = self.own()
        for d in decks:
            if d.cards == deck.cards:
                d.name = deck.name = archetype(title)
        self._write(decks)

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
            out.append(PastDeck("list:" + d.kind, d.known_from,
                                d.hero_class, 0, dict.fromkeys(names, 0), WEIGHT if d.site else 1))
    return out


def closest(decks, fmt, hero_class, seen, minimum=3, share=0.7):
    """(deck, how many of the cards seen are in it), or None when nothing fits well."""
    fitting = [(sum(c in d.cards for c in seen), d.added, d) for d in decks
               if d.format == fmt and d.hero_class == hero_class]
    if not fitting or len(seen) < minimum:
        return None
    hits, _, deck = max(fitting, key=lambda x: x[:2])
    return (deck, hits) if hits >= minimum and hits >= share * len(seen) else None


DOUBT = 0.1         # even when it is sure, about one in ten is wrong: many decks share their first cards
MISSING = 0.2       # a player may have swapped a few cards; 0.03 to 0.2 are equally often right, 0.2 is the least overconfident


def archetypes(lists, hero_class, seen, silent=True):
    """[(name, chance)] of what kind of deck this is, most likely first. [] when nothing speaks for one yet.

    `lists` as given by as_past_decks. Every list is a hypothesis, and lists with the same name add up. When a few
    cards were seen and no list has most of them, it is a kind of deck that the lists don't know (unless not `silent`)."""
    lists = [d for d in lists if d.opp_class == hero_class and d.match_id.startswith("list:")
             and not d.match_id.startswith(f"list:{hero_class.title()} with ")]
    known = {c for d in lists for c in d.first_seen}
    seen = [c for c in seen if c in known]
    if not lists or not seen:
        return []
    if silent and len(seen) >= MIN_SEEN and max(sum(c in d.first_seen for c in seen) for d in lists) < COVERED * len(seen):
        return []
    share = Counter(c for d in lists for c in d.first_seen)
    usual = Counter(d.match_id.removeprefix("list:") for d in lists)
    # One answer from the single lists: a player copied one of them and may have swapped a few cards.
    logs = [sum(math.log((1 - MISSING) * (c in d.first_seen) + MISSING * share[c] / len(lists)) for c in seen) for d in lists]
    top, copied = max(logs), Counter()
    for d, x in zip(lists, logs):
        copied[d.match_id.removeprefix("list:")] += math.exp(x - top)
    # And one from the kind as a whole: how many of its lists run each card? The class counts as one more list.
    runs = Counter((d.match_id.removeprefix("list:"), c) for d in lists for c in d.first_seen)
    whole = {k: math.log(n) + sum(math.log((runs[k, c] + share[c] / len(lists)) / (n + 1)) for c in seen) for k, n in usual.items()}
    top = max(whole.values())
    whole = {k: math.exp(x - top) for k, x in whole.items()}
    a, b = sum(copied.values()), sum(whole.values())
    mixed = {k: (1 - DOUBT) * (copied[k] / a + whole[k] / b) / 2 + DOUBT * usual[k] / len(lists) for k in usual}
    return sorted(mixed.items(), key=lambda x: -x[1])


def archetype_check(matches, lists):
    """How early is the kind of deck known? The right answer is the kind that fits all cards of the match best.

    Only matches where one kind fits clearly can be checked, so this is the easier part of all matches."""
    clear = []
    for m in matches:
        cards_seen = [c for c in m.first_seen if any(c in d.first_seen for d in lists if d.opp_class == m.opp_class)]
        best = Counter()
        for d in lists:
            if d.opp_class == m.opp_class and cards_seen:
                name = d.match_id.removeprefix("list:")
                best[name] = max(best[name], sum(c in d.first_seen for c in cards_seen) / len(cards_seen))
        ranked = best.most_common(2)
        if len(cards_seen) >= 6 and ranked[0][1] >= COVERED and (len(ranked) < 2 or ranked[1][1] < ranked[0][1]):
            clear.append((m, ranked[0][0]))
    if len(clear) < 10:
        return []
    kinds = Counter((d.opp_class, d.match_id) for d in lists)
    usual = {m.opp_class: max((k for k in kinds if k[0] == m.opp_class), key=lambda k: kinds[k])[1].removeprefix("list:") for m, _ in clear}
    out = [f"   kind of deck, {len(clear)} of {len(matches)} matches where one kind fits clearly"
           f" (always the most common kind: {sum(usual[m.opp_class] == a for m, a in clear) / len(clear):.0%}):"]
    right = lambda turn: sum((archetypes(lists, m.opp_class, m.seen_by(turn)) or [("", 0)])[0][0] == a for m, a in clear) / len(clear)
    out.append("     right after turn " + ", ".join(f"{t}: {right(t):.0%}" for t in (1, 2, 4, 6)))
    return out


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


class Collector:
    """What to do with each text that gets copied. The code holds all cards; a title is only the name for them.

    The title may come before or after its code. Without one the name comes from the most similar list."""

    def __init__(self, data_dir, say=print):
        self.file, self.say = DeckFile(data_dir), say
        self.title, self.waiting = "", None         # a title without a code yet; a deck without a name yet

    def take(self, text):
        if is_title(text):
            if self.waiting:
                self.file.rename(self.waiting, text)
                self.say(f"  named    {self.waiting.name}")
                self.waiting = None
            else:
                self.title = text.strip()
                self.say(f"  title    {archetype(text)}. Now copy its deck code; a title alone holds no cards.")
            return
        others = self.file.load()
        plain = {frozenset(d.cards.items()) for d in read(text) if d.unnamed}
        new, again = self.file.add(text, self.title)
        if new or again:
            self.waiting = None
        for d in new:
            about = f"{d.hero_class.title()}, {d.format.title()}, {sum(d.cards.values())} cards"
            self.say(f"  added    {d.name}  ({about})")
            if not self.title and frozenset(d.cards.items()) in plain:
                share = name_from_others(d, others)[1]
                if d.unnamed:
                    self.waiting = d
                    self.say("           No list is like it, so I don't know its name. Copy its title now and it gets that name.")
                else:
                    self.say(f"           Named after the most similar list, {share:.0%} the same cards. Wrong? Copy title, then code, again.")
        for d in again:
            self.say(f"  already  {d.name}  (date set to today)")
        if new or again:
            self.title = ""
        elif _CODE.search(text):
            self.say("  This deck code can't be read. Cards newer than the installed card list? Try:"
                     "  python -m pip install -U hearthstone_data")


def watch(data_dir, say=print, stop=lambda: False, take=None):
    """Every deck code that gets copied while this runs goes into the file. `take` does something else with the texts."""
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    last, take = None, take or Collector(data_dir, say).take
    try:
        while not stop():
            root.update()
            try:
                text = root.clipboard_get()
            except tk.TclError:             # empty, or a picture
                text = None
            if text and text != last:
                take(text)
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
