"""Find matches on disk and hand each one over as plain log lines.

Three sources contain the same kind of text:
  * HDT replays  (*.hdtreplay) - a zip holding the log of ONE match
  * the game's own session folder (Power.log) - MANY matches in one file,
    next to Decks.log, which tells us the exact deck we queued with
  * data/saved/*.zip - matches the live view kept, see archive.py
"""
import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path

from hearthstone.deckstrings import Deck

_NEW_GAME = "GameState.DebugPrintPower() - CREATE_GAME"
_TIME = re.compile(r"^[A-Z] (\d\d):(\d\d):(\d\d)")
_REPLAY_DATE = re.compile(r"(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})\.hdtreplay$")
_SAVED_DATE = re.compile(r"(\d{4}-\d\d-\d\d)_(\d\d)(\d\d)\d\d\.zip$")     # written by archive.py
_SESSION_DATE = re.compile(r"Hearthstone_(\d{4})_(\d\d)_(\d\d)_")


@dataclass
class RawMatch:
    source: str
    date: str
    lines: list
    # {dbf_id: copies}. Empty when the source does not tell us our own deck.
    deck: dict = field(default_factory=dict)
    deck_name: str = ""


def _line_time(line):
    m = _TIME.match(line)
    return time(*map(int, m.groups())) if m else None


def read_replay(path):
    path = Path(path)
    with zipfile.ZipFile(path) as z:
        text = z.read("output_log.txt").decode("utf-8", errors="replace")
        mine = json.loads(z.read("deck.json")) if "deck.json" in z.namelist() else {}
    m = _REPLAY_DATE.search(path.name)
    date = ""
    if m:
        hh, mm, day, month, year = m.groups()
        date = f"20{year}-{month}-{day} {hh}:{mm}"
    m = _SAVED_DATE.match(path.name)
    if m:
        date = "{} {}:{}".format(*m.groups())
    deck = {int(card): n for card, n in mine.get("cards", {}).items()}
    return RawMatch(path.name, date, text.splitlines(), deck, mine.get("name", ""))


def split_games(lines):
    """Cut a session log at every CREATE_GAME so one broken game can't spoil the rest.

    The game writes every change twice: "GameState" when the server sends it and
    "PowerTaskList" when its animation plays. We only need the first copy.
    """
    games, current = [], None
    for line in lines:
        if " GameState." not in line:
            continue
        if _NEW_GAME in line:
            current = []
            games.append(current)
        if current is not None:
            current.append(line)
    return games


def read_decks_log(path):
    """[(time, name, {dbf: copies})] for every 'Finding Game With Deck' entry."""
    path = Path(path)
    if not path.exists():
        return []
    entries, name, waiting = [], "", False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        body = line.split(" ", 2)[-1].strip()
        if body.startswith("Finding Game With Deck"):
            waiting = True
        elif waiting and body.startswith("###"):
            name = body.lstrip("# ").strip()
        elif waiting and body.startswith("AA"):
            deck = Deck.from_deckstring(body)
            entries.append((_line_time(line), name, dict(deck.cards)))
            waiting = False
    return entries


def read_session(folder):
    folder = Path(folder)
    m = _SESSION_DATE.search(folder.name)
    day = "-".join(m.groups()) if m else ""
    decks = read_decks_log(folder / "Decks.log")
    matches = []
    # The game renames Power.log to Power_old.log when it grows too large.
    for name in ("Power_old.log", "Power.log"):
        path = folder / name
        if not path.exists():
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            games = split_games(f.read().splitlines())
        for i, lines in enumerate(games, 1):
            start = _line_time(lines[0])
            # Our deck is the last one we queued with before this game started.
            queued = [d for d in decks if d[0] and start and d[0] <= start]
            _, deck_name, deck = queued[-1] if queued else (None, "", {})
            stamp = f"{day} {start:%H:%M}" if start else day
            matches.append(RawMatch(f"{folder.name}/{name}#{i}", stamp, lines, deck, deck_name))
    return matches


def load(path):
    """A replay file, a session folder, or a folder full of either."""
    path = Path(path)
    if path.suffix in (".hdtreplay", ".zip"):
        return [read_replay(path)]
    if (path / "Power.log").exists() or (path / "Power_old.log").exists():
        return read_session(path)
    raise FileNotFoundError(f"No match found in {path}")


def replay_files(folder=None, data_dir=None):
    """All saved replays: Hearthstone Deck Tracker's own folder and the matches the live view kept.

    Without a folder the usual place is used. A folder that doesn't exist is an error: reading only the few matches of
    the live view instead would look like a complete answer."""
    import os
    usual = Path(os.environ.get("APPDATA", "")) / "HearthstoneDeckTracker" / "Replays"
    place = Path(folder) if folder else usual
    if not place.is_dir():
        hint = f' Yours seems to be "{usual}"; leave the folder out to use it.' if folder and usual.is_dir() else ""
        raise FileNotFoundError(f"There is no folder {place}.{hint}")
    files = sorted(place.glob("*.hdtreplay"))
    if data_dir:
        files += sorted((Path(data_dir) / "saved").glob("*.zip"))
    if not files:
        raise FileNotFoundError(f"There are no replays in {place}")
    return files
