"""Keep every finished match, because the game deletes its own logs after a few sessions.

A match is saved as a small zip with the same content as an HDT replay (output_log.txt), plus
my deck list. So everything that reads replays can read it too. BattleTags are replaced first.
"""
import json
import re
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from . import dataset, modes, sources
from .match import MatchError, parse

_NAME = re.compile(r"(?:PlayerName|Entity|Player)=([^\[\]=]+#\d+)")      # a BattleTag: name#1234
_SESSION = re.compile(r"Hearthstone_(\d{4}_\d\d_\d\d_\d\d_\d\d_\d\d)")


def without_names(lines):
    """The log names both players in many lines. Replace them everywhere, the same way."""
    names = list(dict.fromkeys(m.group(1) for x in lines if "#" in x for m in _NAME.finditer(x)))
    for i, name in enumerate(sorted(names, key=len, reverse=True), 1):
        # After a rewind the log uses the name without its number: "Updating Name CardID=".
        bare = re.compile(rf"(Updating |Entity=|Player=){re.escape(name.rsplit('#', 1)[0])}(?= |$)")
        lines = [bare.sub(rf"\g<1>Player{i}", x.replace(name, f"Player{i}#1")) for x in lines]
    return lines


def started(session_name, clock):
    """Full date of a match: the folder has the day, the log only the time. Handles midnight."""
    m = _SESSION.search(session_name)
    if not m or not clock:
        return None
    opened = datetime.strptime(m.group(1), "%Y_%m_%d_%H_%M_%S")
    start = datetime.combine(opened.date(), clock)
    return start if start >= opened - timedelta(minutes=5) else start + timedelta(days=1)


class Archive:
    started = staticmethod(started)

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.folder = self.data_dir / "saved"

    def file(self, start):
        return self.folder / f"{start:%Y-%m-%d_%H%M%S}.zip"

    def save(self, start, lines, deck, deck_name):
        """Returns the parsed match, or None if it was saved before or is not a normal match."""
        path = self.file(start) if start else None
        if not path or path.exists():
            return None
        raw = sources.RawMatch(path.name, f"{start:%Y-%m-%d %H:%M}", without_names(lines), deck, deck_name)
        try:
            match = parse(raw)
        except MatchError:
            return None                         # Battlegrounds, or the log is incomplete
        if not modes.normal(match.game_type):
            return None                         # Arena, Brawl...: not decks to learn from
        dataset.add(match, self.data_dir)       # first: if it fails, the match is tried again next time
        self.folder.mkdir(parents=True, exist_ok=True)
        unfinished = path.with_suffix(".tmp")   # never leave half a file under the real name
        with zipfile.ZipFile(unfinished, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("output_log.txt", "\n".join(raw.lines))
            z.writestr("deck.json", json.dumps({"name": deck_name, "cards": deck}))
        unfinished.replace(path)
        return match

    def catch_up(self, logs_folder):
        """Save finished matches that are still in the game's logs but were never saved."""
        out = []
        for session in sorted(Path(logs_folder).glob("Hearthstone_*")):
            for raw in sources.read_session(session):
                start = started(session.name, sources._line_time(raw.lines[0]))
                over = any("Entity=GameEntity tag=STATE value=COMPLETE" in x for x in reversed(raw.lines))
                if start and over:
                    try:
                        out.append(self.save(start, raw.lines, raw.deck, raw.deck_name))
                    except Exception as e:      # one odd match must not stop the others
                        print(f"Could not save the match of {start}: {e}", file=sys.stderr)
        return [m for m in out if m]
