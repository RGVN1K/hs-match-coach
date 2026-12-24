"""Two small panels that float above the game window and move and scale with it.

They are ordinary windows of THIS program. The game is not modified, read or clicked: we
only ask Windows which window is in front and where it is.
"""
import ctypes
import json
import sys
import threading
import webbrowser
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from typing import NamedTuple

from .visual import card_ids, save_review
from . import cards

GAME_TITLE, GAME_PROGRAM = "Hearthstone", "hearthstone.exe"
INK, SOFT, RULE = "#eef5f3", "#9db6b0", "#35504b"
GROUND, RAISED = "#13211f", "#263f3a"
ME, ENEMY, WARN = "#4c9df3", "#f0813f", "#ff9d94"
WIDTH = 250
MARKS = {"kept": "kept", "coin": "coin", "created": "new", "replaced": "", "drawn": ""}


class Area(NamedTuple):
    """A rectangle on the screen: the inside of the game window."""
    x: int
    y: int
    width: int
    height: int


def place_in(area, spot, width, height):
    """Screen position for a spot given as fractions, so it survives moving and resizing.

    0 is the left/top edge and 1 the right/bottom edge, counted on the space that is left
    over. A panel at 1 therefore touches the right edge whatever the window size.
    """
    fx, fy = (min(max(f, 0.0), 1.0) for f in spot)
    return (round(area.x + fx * max(area.width - width, 0)),
            round(area.y + fy * max(area.height - height, 0)))


def spot_of(area, x, y, width, height):
    """The reverse of place_in."""
    fx = (x - area.x) / max(area.width - width, 1)
    fy = (y - area.y) / max(area.height - height, 1)
    return [round(min(max(f, 0.0), 1.0), 4) for f in (fx, fy)]


def automatic_zoom(height):
    """1.0 for a game window of 1080 pixels, 1.33 for 1440, smaller for a small window."""
    return round(min(max(height / 1080, 0.75), 2.5), 2)


def hold(user32, handle, at, lift):
    """Put a window back where it belongs if it isn't there; `lift` also puts it on top again.

    Never gives it the keyboard. True when something had to be done.
    """
    window, rect = ctypes.c_void_p(handle), (ctypes.c_long * 4)()
    user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.SetWindowPos.argtypes = [ctypes.c_void_p] * 2 + [ctypes.c_int] * 4 + [ctypes.c_uint]
    there = user32.GetWindowRect(window, rect) and (rect[0], rect[1]) == tuple(at)
    if there and not lift:
        return False
    topmost, keep_size, no_activate, show = ctypes.c_void_p(-1), 0x0001, 0x0010, 0x0040
    user32.SetWindowPos(window, topmost, at[0], at[1], 0, 0, keep_size | no_activate | show)
    return True


def float_above(win, see_through=False):
    """Clicking one of our windows must not take the keyboard away from the game (Windows only).

    `see_through` also lets the mouse pass, as if the window weren't there."""
    if sys.platform != "win32":
        return
    win.update_idletasks()
    user32, style = ctypes.windll.user32, -20
    handle = ctypes.c_void_p(int(win.wm_frame(), 16))
    user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
    no_activate, tool_window, transparent = 0x08000000, 0x00000080, 0x00000020
    user32.SetWindowLongW(handle, style, user32.GetWindowLongW(handle, style) | no_activate | tool_window
                          | (transparent if see_through else 0))


def hand_spots(count, width, height):
    """Where the enemy's cards are drawn: [(x, y)] inside the game window, left to right.

    Measured on screenshots. The game scales with the height of its window and centres the hand.
    Up to three cards lie flat, more are fanned out over a fixed width. Each card covers the
    right side of the one before, so the number goes on the strip that stays visible.
    """
    step = min(0.0971, 0.347 / max(count, 1))
    out = []
    for i in range(count):
        x = (i - (count - 1) / 2) * step - 0.0509 + step / 2       # from the middle, in window heights
        y = 0.054 if count <= 3 else 0.0617 - 1.88 * (x + 0.019) ** 2
        out.append((round(width / 2 + x * height), round(max(y, 0.0105) * height)))
    return out


class Marks:
    """Numbers on the enemy's cards: how many turns each one has been held. The mouse ignores them."""
    KEY = "#010203"                     # Windows leaves out everything painted in this colour

    def __init__(self, root):
        self.win = tk.Toplevel(root, bg=self.KEY)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-transparentcolor", self.KEY)
        except tk.TclError:             # elsewhere than Windows
            self.win.destroy()
            raise
        self.font = tkfont.Font(family="Segoe UI", weight="bold")
        self.canvas = tk.Canvas(self.win, bg=self.KEY, highlightthickness=0)
        self.canvas.pack()
        self.last, self.at, self.ticks = None, None, 0
        float_above(self.win, see_through=True)

    def update(self, area, held, visible):
        """`held` = [(turns, special?)] from left to right."""
        now = area, held, bool(visible and held)
        if now != self.last:
            self.last, self.ticks = now, 0
            self._draw(area, held)
            self.at = (area.x + area.width // 2 - self.size[0] // 2, area.y) if now[2] else (-10000, -10000)
            self.win.geometry(f"{self.size[0]}x{self.size[1]}+{self.at[0]}+{self.at[1]}")
        if now[2] and sys.platform == "win32":
            self.ticks += 1
            hold(ctypes.windll.user32, int(self.win.wm_frame(), 16), self.at,
                 self.ticks <= 10 or self.ticks % 10 == 0)

    def _draw(self, area, held):
        c, h = self.canvas, area.height
        self.size = round(0.46 * h), round(0.08 * h)
        self.font.configure(size=-max(round(0.0125 * h), 10))
        c.delete("all")
        c.configure(width=self.size[0], height=self.size[1])
        half = max(round(0.0095 * h), 8)
        for (x, y), (turns, special) in zip(hand_spots(len(held), self.size[0], h), held):
            c.create_rectangle(x - half, y - half, x + half, y + half, fill=GROUND, width=max(half // 6, 1),
                               outline=ENEMY if special else SOFT)
            c.create_text(x, y, text=turns, fill=INK, font=self.font)


class Panel:
    """One floating panel. Click the title to fold it; unlock to drag it."""

    def __init__(self, root, key, title, color, spot, settings, on_change, on_close, art=None, on_hover=None):
        self.key, self.title, self.color = key, title, color
        self.art, self.on_hover = art, on_hover or (lambda *a: None)
        self.pictures, self.under = {}, []        # drawn strips; (top, bottom, card) for the mouse
        self.settings, self.on_change, self.on_close = settings, on_change, on_close
        self.win = tk.Toplevel(root, bg=GROUND)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-alpha", 0.93)
        except tk.TclError:
            pass
        family = next((f for f in ("Bahnschrift SemiCondensed", "Segoe UI", "Liberation Sans Narrow")
                       if f in tkfont.families()), "TkDefaultFont")
        self.font, self.small = tkfont.Font(family=family), tkfont.Font(family=family)
        self.bold = tkfont.Font(family=family, weight="bold")
        self.canvas = tk.Canvas(self.win, bg=GROUND, highlightthickness=0)
        self.canvas.pack()
        saved = settings["places"].get(key, {})
        self.spot, self.folded = saved.get("spot", spot), saved.get("folded", False)
        self.area, self.at, self.zoom = None, None, 0
        self.set_zoom(1.0)
        self.grab, self.moved, self.visible = None, False, True
        self.ticks = 0                  # looks since the panel came back
        self.links, self.pressed, self.opened = [], None, None      # cards you can click to read
        self.actions = {}           # key of a line -> what a click on it does
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", lambda e: self.on_hover(None, self, 0))
        float_above(self.win)

    def set_zoom(self, zoom):
        """True when the size changed and the panel has to be drawn again."""
        if zoom == self.zoom:
            return False
        self.zoom = zoom
        for font, size in ((self.font, 14), (self.small, 12), (self.bold, 14)):
            font.configure(size=-round(size * zoom))        # negative = pixels
        return True

    def px(self, n):
        return round(n * self.zoom)

    def follow(self, area):
        """Stay at the same spot of the game window."""
        self.area = area
        if self.visible and not self.grab:
            # The title decides the place, so folding or a longer list doesn't make it jump.
            at = place_in(area, self.spot, self.px(WIDTH), self.px(28))
            if at != self.at:
                self.at = at
                self._move(*at)
            self._stay(at)

    def _stay(self, at):
        """Make sure the last move worked (Windows only).

        A single order to come back can get lost while Windows switches between programs, and
        the panel would stay away until the game window moves. So look, and repeat if needed.
        """
        if sys.platform == "win32":
            self.ticks += 1
            # Right after coming back on every look, later once a second.
            lift = self.ticks <= 10 or self.ticks % 10 == 0
            hold(ctypes.windll.user32, int(self.win.wm_frame(), 16), at, lift)

    def _move(self, x, y):
        self.win.geometry(f"+{x}+{y}")

    # ---- mouse -----------------------------------------------------------
    def _press(self, event):
        self.grab = (event.x, event.y) if event.y <= self.px(28) else None
        self.pressed = self._card_at(event.y)
        self.moved = False

    def _drag(self, event):
        if not self.grab:
            return
        # Once the mouse has travelled it is a drag, never a click, even on a locked panel.
        self.moved |= abs(event.x - self.grab[0]) + abs(event.y - self.grab[1]) > 4
        if self.moved and not self.settings["locked"]:
            self.at = event.x_root - self.grab[0], event.y_root - self.grab[1]
            self._move(*self.at)

    def _hover(self, event):
        if not self.grab:
            name = next((n for top, bottom, n in self.under if top <= event.y < bottom), None)
            self.on_hover(name, self, event.y_root)

    def _card_at(self, y):
        return next((name for top, bottom, name in self.links if top <= y < bottom), None)

    def _release(self, event):
        if not self.grab:
            if self.pressed and self.pressed == self._card_at(event.y):
                if self.pressed[0] == "#":          # the heading of a list
                    hidden = self.settings["hidden"]
                    hidden.remove(self.pressed) if self.pressed in hidden else hidden.append(self.pressed)
                    return self.on_change()
                if self.pressed in self.actions:
                    return self.actions[self.pressed]()
                self.opened = None if self.opened == self.pressed else self.pressed
                self.on_change()
            return
        self.grab = None
        if self.moved and self.settings["locked"]:
            return
        if self.moved:
            self.spot = spot_of(self.area, *self.at, self.px(WIDTH), self.px(28))
        elif event.x >= self.px(WIDTH - 24):
            return self.on_close()
        elif event.x >= self.px(WIDTH - 48):
            self.settings["locked"] = not self.settings["locked"]
        else:
            self.folded = not self.folded
        self.settings["places"][self.key] = {"spot": self.spot, "folded": self.folded}
        self.on_change()

    # ---- drawing ---------------------------------------------------------
    def begin(self, right=""):
        c = self.canvas
        c.delete("all")
        self.links, self.under = [], []
        c.create_rectangle(0, 0, self.px(WIDTH), self.px(28), fill=RAISED, width=0)
        c.create_rectangle(0, 0, self.px(3), self.px(28), fill=self.color, width=0)
        c.create_text(self.px(12), self.px(14), text=self.title, fill=INK, font=self.bold, anchor="w")
        c.create_text(self.px(WIDTH - 50), self.px(14), text=right, fill=SOFT, font=self.small, anchor="e")
        self._padlock(self.px(WIDTH - 36), self.px(14))
        c.create_text(self.px(WIDTH - 14), self.px(14), text="\u00d7", fill=SOFT, font=self.bold)
        self.y = self.px(36)

    def _padlock(self, x, y):
        """Closed: the panel stays put. Open, and in colour: it can be dragged."""
        c, u, locked = self.canvas, self.zoom, self.settings["locked"]
        color = SOFT if locked else self.color
        lift = 0 if locked else 4 * u
        c.create_arc(x - 3 * u, y - 5 * u - lift, x + 3 * u, y + 3.5 * u - lift, start=0, extent=180,
                     style="arc", outline=color, width=max(round(1.5 * u), 1))
        c.create_rectangle(x - 5 * u, y - 1 * u, x + 5 * u, y + 6 * u, fill=color, width=0)

    def link(self, top, name, detail="", key=None):
        """Make everything drawn since `top` clickable, and show the card (or `detail`) if it is open."""
        content = ("", detail) if detail else cards.describe(name) if name else None
        if not content:
            return
        key = key or name
        self.links.append((top, self.y, key))
        if key == self.opened:
            facts, text = content
            c, top = self.canvas, self.y
            back = c.create_rectangle(0, 0, 0, 0, fill=RAISED, width=0)
            self.y += self.px(5)
            for line, font, color in ((facts, self.small, SOFT), (text, self.font, INK)):
                if not line:
                    continue
                item = c.create_text(self.px(18), self.y, text=line, fill=color, font=font, anchor="nw",
                                     width=self.px(WIDTH - 36))
                self.y = c.bbox(item)[3] + self.px(2)
            self.y += self.px(4)
            c.coords(back, self.px(12), top, self.px(WIDTH - 12), self.y)
            self.y += self.px(4)

    def text(self, text, color=INK, font=None, gap=3, card=None):
        item = self.canvas.create_text(self.px(12), self.y, text=text, fill=color, anchor="nw",
                                       font=font or self.font, width=self.px(WIDTH - 24))
        top, self.y = self.y, self.canvas.bbox(item)[3] + self.px(gap)
        self.link(top, card)

    def shorten(self, text, width, font=None):
        font = font or self.font
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "\u2026") > width:
            text = text[:-1]
        return text.rstrip() + "\u2026"

    def row(self, left, name, right, bar=0.0, dim=False, detail="", key=None):
        c, h = self.canvas, self.px(20)
        if bar:
            c.create_rectangle(self.px(12), self.y + h - self.px(3),
                               self.px(12 + (WIDTH - 24) * min(bar, 1)), self.y + h, fill=self.color, width=0)
        x = self.px(12)
        if left is not None:
            c.create_text(x + self.px(8), self.y + h // 2 - 1, text=left, fill=SOFT, font=self.bold)
            x += self.px(24)
        card = cards._by_name().get(name)
        strip = card and self._strip(card.card_id, x - self.px(4), h, dim)
        if card:
            self.under.append((self.y, self.y + h, name))
        if strip:
            c.create_image(x - self.px(4), self.y, image=strip, anchor="nw")
        for dx, color in (((1, "#000000"),) if strip else ()) + ((0, None),):
            c.create_text(self.px(WIDTH - 12) + dx, self.y + h // 2 - 1 + dx, text=right, fill=color or INK,
                          font=self.bold, anchor="e")
            c.create_text(x + dx, self.y + h // 2 - 1 + dx, anchor="w", font=self.font,
                          fill=color or (SOFT if dim else INK), text=self.shorten(name, self.px(WIDTH - 12) - x
                                          - max(self.bold.measure(str(right)) + self.px(8), self.px(38))))
        top, self.y = self.y, self.y + h + self.px(1)
        self.link(top, name, detail, key)

    def _strip(self, card_id, x, h, dim):
        """The card's picture behind its row, or None (no picture yet, or pictures are off)."""
        width = self.px(WIDTH - 12) - x
        key = card_id, width, h, dim
        if key not in self.pictures:
            tile = self.art.get("tile", card_id) if self.art else None
            if tile is None:
                return None
            from PIL import ImageTk
            from .art import tile_picture
            self.pictures[key] = ImageTk.PhotoImage(tile_picture(self.art.Image, tile, width, h, GROUND, dim))
        return self.pictures[key]

    def heading(self, key, text):
        """The title of a list that a click hides or shows. True when the list is open."""
        top, hidden = self.y, key in self.settings["hidden"]
        self.canvas.create_text(self.px(WIDTH - 12), self.y, text="show" if hidden else "hide", fill=SOFT,
                                font=self.small, anchor="ne")
        self.text(text, SOFT, self.small, 4)
        self.links.append((top, self.y, key))
        return not hidden

    def totals(self, totals):
        """Running totals such as "Rafaams played 4 / 9". A click shows what is behind the number."""
        for t in totals:
            self.row(None, t.title, f"{t.value} / {t.goal}" if t.value <= t.goal else t.value, detail=t.detail)

    def played(self, key, title, played, free):
        """The cards one side played, as many as fit above the lowest `free` part of the game window."""
        if not played:
            return
        self.rule()
        if not self.heading(key, f"{title} ({sum(c['count'] for c in played)})"):
            return
        room = len(played)
        if self.area:
            top = place_in(self.area, self.spot, self.px(WIDTH), self.px(28))[1] - self.area.y
            room = int((self.area.height * (1 - free) - top - self.y) // self.px(21)) - 1
        shown = played if len(played) <= room + 1 else played[:max(room, 0)]
        for c in shown:
            self.row("" if c["cost"] is None else c["cost"], c["name"],
                     f"\u00d7{c['count']}" if c["count"] > 1 else "", dim=not c["own"])
        if len(shown) < len(played):
            self.text(f"+ {len(played) - len(shown)} more", SOFT, self.small)

    def rule(self):
        self.y += self.px(4)
        self.canvas.create_line(self.px(12), self.y, self.px(WIDTH - 12), self.y, fill=RULE)
        self.y += self.px(7)

    def slots(self, hand, turn):
        """The enemy hand from left to right: how many turns each card has been held."""
        gap, count = self.px(3), max(len(hand), 1)
        w = min(self.px(30), (self.px(WIDTH - 24) - gap * (count - 1)) // count)
        for i, slot in enumerate(hand):
            x, special = self.px(12) + i * (w + gap), bool(slot.note)
            self.canvas.create_rectangle(x, self.y, x + w, self.y + self.px(36), fill=RAISED,
                                         outline=ENEMY if special else RULE)
            self.canvas.create_text(x + w // 2, self.y + self.px(12), text=slot.held(turn), font=self.bold, fill=INK)
            self.canvas.create_text(x + w // 2, self.y + self.px(27), fill=SOFT, font=self.small,
                                    text=self.shorten(MARKS.get(slot.origin, ""), w + gap, self.small))
        self.y += self.px(43)

    def end(self):
        height = self.px(28) if self.folded else self.y + self.px(6)
        self.canvas.configure(height=height, width=self.px(WIDTH))

    def show(self, visible):
        """Hide by moving off screen. Re-opening a window on Windows gives it the keyboard,
        which would pull you out of the game."""
        if visible != self.visible:
            self.visible = visible
            self.at, self.ticks = None, 0
            if visible and self.area:
                self.follow(self.area)
            elif not visible:
                self._move(-10000, -10000)

class Preview:
    """The whole card, next to the panel, while the mouse is over its name."""

    def __init__(self, root, art):
        self.art, self.shown, self.photo = art, None, None
        self.win = tk.Toplevel(root, bg=Marks.KEY)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-transparentcolor", Marks.KEY)     # the round corners of the card
        except tk.TclError:
            pass
        self.label = tk.Label(self.win, bg=Marks.KEY, bd=0)
        self.label.pack()
        self.win.geometry("+-10000+-10000")
        float_above(self.win, see_through=True)

    def show(self, name, panel, y):
        """`name` None hides it. Comes back with False when the picture is still on its way."""
        card = cards._by_name().get(name) if name else None
        picture = self.art.get("card", card.card_id) if card else None
        if picture is None:
            self.shown = None
            self.win.geometry("+-10000+-10000")
            return card is None
        width = panel.px(230)
        height = round(picture.height * width / picture.width)
        if self.shown != (name, width):
            from PIL import ImageTk
            Image = self.art.Image
            small = picture.resize((width, height), Image.LANCZOS)
            flat = Image.new("RGB", small.size, Marks.KEY)
            # Windows leaves out the key colour exactly; half see-through edges would show a rim.
            flat.paste(small.convert("RGB"), (0, 0), small.getchannel("A").point(lambda a: 255 if a > 110 else 0))
            self.photo = ImageTk.PhotoImage(flat)
            self.label.configure(image=self.photo)
            self.shown = name, width
        # Beside the panel, on the side facing the middle of the game.
        left = panel.at[0] if panel.at else 0
        middle = (panel.area.x + panel.area.width / 2) if panel.area else self.win.winfo_screenwidth() / 2
        x = left + panel.px(WIDTH) + panel.px(6) if left < middle else left - width - panel.px(6)
        top = min(max(y - height // 2, 0), self.win.winfo_screenheight() - height)
        self.win.geometry(f"{width}x{height}+{round(x)}+{round(top)}")
        return True


def draw_attention(p, a):
    """Facts to keep in mind. Never a move to make."""
    rows = []
    from .attention import SHOW_CLEAR, STRONG_CLEAR
    from .overlay_text import race_row, secret_detail
    if a["clear"] and a["clear"][0] >= SHOW_CLEAR:
        chance, which, lead = a["clear"]
        ahead = f" I am {lead} minion{'s' if lead > 1 else ''} ahead, which makes it more likely." if lead > 0 else ""
        rows.append(("Board clear next turn", f"{chance:.0%}",
                     "Most likely first: " + ", ".join(c for c, _ in which) + "." + ahead, chance >= STRONG_CLEAR))
    race = a.get("race") and race_row(a["race"], a.get("answers"))
    if race:
        rows.append(("Turns to kill", *race))
    d = a["damage"]
    if d["board"] or d["lethal"]:
        power = f", {d['power']} of it from their Hero Power" if d.get("power") else ""
        detail = (f"Their board can attack for {d['board']} next turn{power}; I have {d['health']} with Armor. "
                  "Taunts not counted.")
        if d["burn"]:
            detail += " Burn they may have: " + ", ".join(f"{c} {dmg} ({p:.0%})" for c, dmg, p in d["burn"]) + "."
        warn = d["board"] >= d["health"] or bool(d["lethal"])
        right = "lethal on board" if d["board"] >= d["health"] else \
            f"{d['board']} + burn" if d["lethal"] else f"{d['board']} / {d['health']}"
        rows.append(("Their damage", right, detail, warn))
    for i, secret in enumerate(a["secrets"], 1):
        n, left = len(a["secrets"]), secret["possible"]
        title = f"{secret['cls']} secret" + (f" {i}" if n > 1 else "")
        rows.append((title, "unknown" if not left else left[0] if len(left) == 1 else f"{len(left)} possible",
                     secret_detail(secret), False, ", ".join(left) if 2 <= len(left) <= 3 else ""))
    k = a.get("decks")
    if k:
        rows.append(("Cards in deck", f"{k['mine']} / {k['theirs']}",
                     f"I have {k['mine']} cards left, they have {k['theirs']}. With one draw a turn, "
                     f"fatigue starts for me in {k['mine'] + 1} turns and for them in {k['theirs'] + 1}.",
                     k["low"]))
    if not rows:
        return
    p.rule()
    p.text("Keep in mind", SOFT, p.small, 4)
    for title, right, detail, warn, *names in rows:
        top = p.y
        p.row(None, title, right, detail=detail, key="att:" + title)
        if names and names[0]:                      # few enough to read without a click
            p.text(names[0], SOFT, p.small, 2)
        if warn:                                    # a mark at the left edge, not a colour on the text
            p.canvas.create_rectangle(p.px(4), top + p.px(2), p.px(7), top + p.px(19), fill=WARN, width=0)


def _plan_row(plan):
    return plan[0], f"{plan[1]:.0%}"


SURE_PLAN = 0.6
SURE_KIND = 0.4     # below this the first cards fit many kinds of deck


def draw_enemy(p, pic):
    hand = pic["enemy_hand"]
    p.begin(f"{len(hand)} in hand, {pic['enemy_deck']} in deck")
    if hand:
        p.text("Hand: turns each card has been held", SOFT, p.small, 4)
        p.slots(hand, pic["turn"])
        notes = {}
        for i, slot in enumerate(hand, 1):
            if slot.note:
                notes.setdefault((slot.note, slot.card or slot.source), []).append(str(i))
        for (note, card), places in notes.items():
            p.text(f"Card{'s' if len(places) > 1 else ''} {', '.join(places)}: {note}", INK, p.small, 4, card)
    if pic.get("mode"):
        p.rule()
        p.text(f"{pic['mode']}: no deck guesses, these aren't normal decks. Not saved.", SOFT, p.small)
    if pic["copied"]:
        p.rule()
        p.row(None, "Azalina: 20 copies from my deck", "",
              detail="Random cards from: " + ", ".join(sorted(pic["copied"])) + ". My own deck is unchanged.")
    if pic["enemy_totals"]:
        p.rule()
        p.totals(pic["enemy_totals"])
    if pic.get("attention"):
        draw_attention(p, pic["attention"])
    if pic.get("wants") and pic["wants"][0][1] >= SURE_PLAN:
        p.rule()
        p.text("Their plan", SOFT, p.small, 4)
        for plan in pic["wants"]:
            if plan[1] >= SURE_PLAN:                # two rows for a deck that can win in two ways
                p.row(None, *_plan_row(plan))
    if pic.get("kinds") and pic["kinds"][0][1] >= SURE_KIND:
        p.rule()
        p.text("Kind of deck", SOFT, p.small, 4)
        look = dict(pic.get("tells") or [])
        for name, chance in pic["kinds"][:3]:
            if chance >= 0.1:
                p.row(None, name, f"{chance:.0%}", bar=chance,
                      detail="Would show it is this one: " + "; ".join(look[name]) + "." if look.get(name) else "")
    if pic["closest"]:
        c = pic["closest"]
        p.rule()
        p.text(f"Closest deck list: {c['hits']} of {c['seen']} cards fit", SOFT, p.small, 4)
        p.row(None, c["name"], "", detail="Not shown yet: " + ", ".join(c["rest"]) + ".")
    if pic["guesses"]:
        p.rule()
        p.text("Best guesses for their next turn", SOFT, p.small, 4)
        if pic["unfamiliar"]:
            p.text("I don't know this deck. Don't trust these.", WARN, p.small, 4)
        for name, chance in pic["guesses"]:
            copy = "my card, " if name in pic["copied"] else ""
            p.row(None, name, f"{copy}{chance:.0%}", bar=chance / .25, dim=pic["unfamiliar"])
    p.played("#enemy", "They played", pic["enemy_played"], 0.19)
    p.end()


def draw_deck(p, pic):
    size = pic["deck_size"]
    p.begin(f"{size} cards" + (f", 1 copy = {1 / size:.0%}" if size else ""))
    if pic["my_totals"]:
        p.totals(pic["my_totals"])
        p.rule()
    # When a card that draws is open, the list below shows what it can get.
    reach = {"hand:" + name: chances for name, _, chances in pic["hand_draws"]}
    reach.update(pic["draws"])
    reach = reach.get(p.opened)
    if pic["hand_draws"]:
        if p.heading("#draws", "My hand can get from the deck"):
            for name, short, chances in pic["hand_draws"]:
                hint = "Only cards that were shuffled in later." if not chances and "added" in short else \
                    "No card for this is left in my deck." if not chances else \
                    "Bright below: what it can offer." if None in chances.values() else \
                    "Bright below, with the chance to get at least one."
                p.row(None, name, short, detail=hint, key="hand:" + name)
        p.rule()
    if not pic["deck"]:
        p.text(f"{pic['mode']}: the game doesn't log this deck." if pic.get("mode") and size else
               "No deck list found for this match." if size else "The deck is empty.", SOFT, p.small)
    for card in pic["deck"]:
        right = f"\u00d7{card['count']}" if card["count"] > 1 else ""
        if reach and reach.get(card["name"]) is not None:
            right = f"{right}   {reach[card['name']]:.0%}".strip()
        p.row(card["cost"], card["name"], right,
              dim=reach is not None and card["name"] not in reach and card["name"] != p.opened)
    if pic["added"] > 0:
        by = ", ".join(f"{n} \u00d7{k}" if k > 1 else n for n, k in pic["added_by"].items() if n != "?")
        p.text(f"+ {pic['added']} shuffled in{f' (by {by})' if by else ''}", SOFT, p.small)
    if pic["gone"]:
        p.text(f"{pic['gone']} of these left unseen (stolen or burned)", WARN, p.small)
    p.played("#mine", "I played", pic["my_played"], 0.06)
    p.end()


def draw_waiting(p, message, review=None):
    p.begin()
    p.text(message, SOFT, p.small)
    if review:
        top = p.y
        p.text("Open the review of this match", INK, p.bold)
        p.links.append((top, p.y, "!review"))
        p.actions["!review"] = lambda: webbrowser.open(Path(review).resolve().as_uri())
    p.end()


class Settings(dict):
    def __init__(self, path):
        super().__init__(size=None, locked=True, places={}, hidden=[], logs="")
        self.path = Path(path)
        try:
            self.update(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass                        # first run, or a damaged file: start fresh

    def save(self):
        self.path.write_text(json.dumps(self, indent=1), encoding="utf-8")


def is_game(title, program):
    return title == GAME_TITLE or program.lower() == GAME_PROGRAM


class Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def uncovered(user32, window, area):
    """Can the game be seen although another program has the keyboard?

    That happens after closing or minimising a window above it, or while working on a second
    monitor. Five places away from the edges, where the panels are, have to belong to the game.
    """
    user32.WindowFromPoint.restype = user32.GetAncestor.restype = ctypes.c_void_p
    user32.WindowFromPoint.argtypes = [Point]
    user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    whole_window = 2
    return all(
        user32.GetAncestor(user32.WindowFromPoint(
            Point(area.x + round(fx * area.width), area.y + round(fy * area.height))), whole_window) == window
        for fx, fy in ((.5, .5), (.35, .25), (.65, .25), (.35, .75), (.65, .75)))


class GameWindow:
    """Where is the game, and can it be seen? Elsewhere than Windows: the whole screen."""

    def __init__(self, root):
        self.root, self.window = root, None

    def look(self):
        """(in front or uncovered?, Area or None). The first is None where we can't ask."""
        if sys.platform != "win32":
            return None, Area(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
        window, title = user32.GetForegroundWindow(), ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(window, title, 200)
        front = title.value == GAME_TITLE or is_game(title.value, _program_of(window))
        if front:
            self.window = window
        area = self._inside(user32)
        return front or bool(area and uncovered(user32, self.window, area)), area

    def _inside(self, user32):
        """The game's picture without title bar and borders, in screen coordinates."""
        if not self.window:
            return None
        rect, corner = (ctypes.c_long * 4)(), (ctypes.c_long * 2)()
        user32.GetClientRect.argtypes = user32.ClientToScreen.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        if not (user32.GetClientRect(self.window, rect) and user32.ClientToScreen(self.window, corner)):
            return None                     # the game was closed
        width, height = rect[2], rect[3]
        return Area(corner[0], corner[1], width, height) if width > 300 and height > 200 else None


def _program_of(window):
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    number, size, path = ctypes.c_ulong(), ctypes.c_ulong(500), ctypes.create_unicode_buffer(500)
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    user32.GetWindowThreadProcessId(window, ctypes.byref(number))
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p,
                                                    ctypes.POINTER(ctypes.c_ulong)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    only_basic_information = 0x1000          # can't read the program's memory, only its name
    handle = kernel32.OpenProcess(only_basic_information, False, number)
    if not handle:
        return ""
    found = kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
    kernel32.CloseHandle(handle)
    return path.value.rsplit("\\", 1)[-1] if found else ""


class Overlay:
    READ_MS, FOLLOW_MS = 500, 100       # read the log twice a second, follow the window faster

    def __init__(self, tail, match, guesser, settings, always=False, marks=True, archive=None, art=None):
        if sys.platform == "win32":
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)      # sharp text on scaled screens
            except (AttributeError, OSError):
                pass
        self.root = tk.Tk()
        self.root.withdraw()
        self.tail, self.match, self.guesser = tail, match, guesser
        self.settings, self.always, self.last = settings, always, None
        self.archive, self.news, self.review = archive, "", None
        self.game, self.found = GameWindow(self.root), False
        self.art = art if art and art.ok else None
        self.preview = Preview(self.root, self.art) if self.art else None
        self.hovered = None
        make = lambda *a: Panel(self.root, *a, settings, self._changed, self.root.destroy, self.art, self._hover)
        self.enemy = make("enemy", "Enemy", ENEMY, (0.004, 0.17))
        self.deck = make("deck", "My deck", ME, (0.996, 0.012))
        self.panels = (self.enemy, self.deck)
        try:
            self.marks = Marks(self.root) if marks else None
        except tk.TclError:
            self.marks = None           # no see-through windows here

    def _hover(self, name, panel, y):
        self.hovered = (name, panel, y) if name else None
        if self.preview:
            self.preview.show(name, panel, y)

    def _changed(self):
        self.settings.save()
        self.draw(force=True)

    def draw(self, force=False):
        pic = self.match.picture(self.guesser)
        if pic == self.last and not force:
            return
        self.last = pic
        if pic:
            draw_enemy(self.enemy, pic)
            draw_deck(self.deck, pic)
        else:
            draw_waiting(self.enemy, "Waiting for a match. Click a card to read it, a title to fold a panel, the padlock to move it.")
            draw_waiting(self.deck, self.news or "Your deck appears here when a match starts.", self.review)

    def read(self):
        try:
            self.match.feed(self.tail.poll())
            self._save_finished()
            self.draw()
            if self.art and self.art.fresh:         # pictures arrived in the background
                self.art.fresh = False
                self.draw(force=True)
                if self.hovered:
                    self._hover(*self.hovered)
        except Exception as e:          # keep the panels alive; the next log line may fix it
            print(f"overlay: {type(e).__name__}: {e}", file=sys.stderr)
        self.root.after(self.READ_MS, self.read)

    def _save_finished(self):
        done = self.match.take_finished() if self.archive else None
        if not done:
            return
        clock, *rest = done
        match = self.archive.save(self.archive.started(self.tail.path.parent.name, clock), *rest)
        if match:
            self.guesser.reload()
            self.news = (f"Saved: {match.my_class.title()} vs {match.opp_class.title()}, "
                         f"{match.result.lower()} on turn {match.turns}. The next guesses use it.")
            print(self.news)
            try:
                self.review = save_review(match, self.archive.data_dir)
                print(f"Review: {self.review}")
                if self.art:        # its pictures, while the page is not open yet
                    threading.Thread(target=self.art.fetch_all, args=("card", card_ids(match)), daemon=True).start()
            except Exception as e:      # the match is saved already; only its page is missing
                self.review = None
                print(f"No review page: {type(e).__name__}: {e}", file=sys.stderr)
            self.draw(force=True)

    def follow(self):
        try:
            self._follow()
        except Exception as e:          # one failed look must not stop the following
            print(f"overlay: {type(e).__name__}: {e}", file=sys.stderr)
        self.root.after(self.FOLLOW_MS, self.follow)

    def _follow(self):
        front, area = self.game.look()
        if front and not self.found:
            self.found = True
            print("Game window found.")
        area = area or Area(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        zoom = self.settings["size"] or automatic_zoom(area.height)
        resized = any([p.set_zoom(zoom) for p in self.panels]) \
            or not self.enemy.area or area[2:] != self.enemy.area[2:]
        visible = self.always or front is not False
        for panel in self.panels:
            panel.show(visible)
            panel.follow(area)
        if resized:
            self.draw(force=True)       # after `follow`, which tells the panels how much room there is
        if self.marks:
            hand = self.last["enemy_hand"] if self.last and not self.last["mulligan"] else []
            self.marks.update(area, [(s.held(self.last["turn"]), bool(s.note)) for s in hand], visible)

    def run(self):
        self.draw(force=True)
        self.follow()
        self.read()
        self.root.mainloop()
