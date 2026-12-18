"""Card pictures, kept on this computer.

They come from HearthstoneJSON, which HearthSim (the makers of Hearthstone Deck Tracker) offers
for free use. The pictures belong to Blizzard: they are downloaded once into data/art, which is
never published, and HearthstoneJSON asks for exactly that instead of loading them every time.

This is the only part of the program that goes online. --no-art turns it off. Downloads happen
one at a time in the background, so a slow connection never holds up the panels.
"""
import queue
import threading
import urllib.request
from pathlib import Path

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

    def download(self, kind, card_id):
        """One picture into the folder. False if it could not be had (not tried again this run)."""
        path = self.file(kind, card_id)
        try:
            data = self.fetch(ADDRESS[kind].format(card_id))
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_bytes(data)
            part.replace(path)
            return True
        except Exception:
            self.failed.add((kind, card_id))
            return False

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
