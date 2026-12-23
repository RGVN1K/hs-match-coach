"""Card pictures, kept on this computer.

They come from HearthstoneJSON, which HearthSim (the makers of Hearthstone Deck Tracker) offers
for free use. The pictures belong to Blizzard: they are downloaded once into data/art, which is
never published, and HearthstoneJSON asks for exactly that instead of loading them every time.

This is the only part of the program that goes online. --no-art turns it off. Downloads happen
a few at a time in the background, so a slow connection never holds up the panels.
"""
import queue
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import cards

ADDRESS = {
    "tile": "https://art.hearthstonejson.com/v1/tiles/{}.png",                 # the strip behind a name
    "card": "https://art.hearthstonejson.com/v1/render/latest/enUS/256x/{}.png",  # the whole card
}


def _fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "hs-match-coach (personal use)"})
    with urllib.request.urlopen(request, timeout=10) as answer:
        return answer.read()


class Art:
    def __init__(self, folder, fetch=_fetch, background=True):
        try:
            from PIL import Image
        except ImportError:             # Anaconda has it; elsewhere: python -m pip install pillow
            Image = None
        self.Image, self.folder, self.fetch = Image, Path(folder), fetch
        self.loaded, self.failed, self.asked = {}, set(), set()
        self.fresh = False              # set when a picture arrived; the panels then redraw
        self.todo = queue.Queue()
        if background and Image:
            threading.Thread(target=self._work, daemon=True).start()

    @property
    def ok(self):
        return self.Image is not None

    def file(self, kind, card_id):
        return self.folder / kind / f"{card_id}.png"

    def get(self, kind, card_id):
        """The picture as a Pillow image, or None while it is not here (it is then asked for)."""
        key = kind, card_id
        if not self.ok or not card_id or key in self.failed:
            return None
        if key not in self.loaded:
            path = self.file(kind, card_id)
            if not path.exists():
                if key not in self.asked:
                    self.asked.add(key)
                    self.todo.put(key)
                return None
            try:
                self.loaded[key] = self.Image.open(path).convert("RGBA")
            except Exception:           # damaged file: fetch it again next run
                path.unlink(missing_ok=True)
                self.failed.add(key)
                return None
        return self.loaded[key]

    def download(self, kind, card_id, source=None):
        """One picture into the folder. False if it could not be had (not tried again this run).

        `source`: take the picture of this id, for a card that has none under its own."""
        path = self.file(kind, card_id)
        try:
            data = self.fetch(ADDRESS[kind].format(source or card_id))
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_bytes(data)
            part.replace(path)
            return True
        except Exception:
            self.failed.add((kind, card_id))
            return False

    def _bring(self, kind, card_id):
        """The card itself, or else another version of it: reprints and tokens share their picture."""
        return self.download(kind, card_id) or any(self.download(kind, card_id, v) for v in cards.versions(card_id)[:6])

    def missing(self, kind, card_ids):
        return [c for c in sorted(card_ids) if not self.file(kind, c).exists()]

    def fetch_all(self, kind, card_ids, progress=None, again=False):
        """Bring the missing pictures, a few at a time. Returns the ids that have none anywhere.

        Those are noted in a file and not asked for again, unless `again`."""
        note = self.folder / f"no_{kind}.txt"
        known = set(note.read_text(encoding="utf-8").split()) if note.exists() and not again else set()
        missing = [c for c in self.missing(kind, card_ids) if c not in known]
        if missing and progress:
            progress(f"Downloading {len(missing)} card pictures (once, into {self.folder})...")
        with ThreadPoolExecutor(4) as pool:
            came = list(pool.map(lambda c: self._bring(kind, c), missing))
        if any(came):                   # when nothing at all came, we are offline: note nothing
            known |= {c for c, ok in zip(missing, came) if not ok}
            note.write_text("\n".join(sorted(known)), encoding="utf-8")
        return self.missing(kind, card_ids)

    def _work(self):
        while True:
            kind, card_id = self.todo.get()
            if self.download(kind, card_id):
                self.fresh = True


def tile_picture(Image, tile, width, height, ground, dim=False):
    """The strip of a card behind its name: fades in from the left, darker so text stays readable."""
    scaled = tile.resize((max(round(tile.width * height / tile.height), 1), height), Image.LANCZOS)
    base = Image.new("RGB", (width, height), ground)
    x = width - scaled.width
    fade = Image.linear_gradient("L").rotate(90).resize((scaled.width, height))    # dark left, bright right
    alpha = scaled.getchannel("A").point(lambda a: round(a * (0.35 if dim else 0.8)))
    mask = Image.composite(alpha, Image.new("L", alpha.size, 0), fade)
    base.paste(scaled.convert("RGB"), (x, 0), mask)
    return base
