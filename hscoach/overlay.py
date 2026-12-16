"""Two small panels that float above the game window and move and scale with it.

They are ordinary windows of THIS program. The game is not modified, read or clicked: we
only ask Windows which window is in front and where it is.
"""
import ctypes
import json
import sys
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from typing import NamedTuple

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


class Panel:
    """One floating panel. Click the title to fold it; unlock to drag it."""

    def __init__(self, root, key, title, color, spot, settings, on_change, on_close):
        self.key, self.title, self.color = key, title, color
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
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self._keep_focus_in_game()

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

    def _keep_focus_in_game(self):
        """Clicking a panel must not take the keyboard away from the game (Windows only)."""
        if sys.platform != "win32":
            return
        self.win.update_idletasks()
        user32, style = ctypes.windll.user32, -20
        handle = ctypes.c_void_p(int(self.win.wm_frame(), 16))
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
        no_activate, tool_window = 0x08000000, 0x00000080
        user32.SetWindowLongW(handle, style, user32.GetWindowLongW(handle, style) | no_activate | tool_window)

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

    def _card_at(self, y):
        return next((name for top, bottom, name in self.links if top <= y < bottom), None)

    def _release(self, event):
        if not self.grab:
            if self.pressed and self.pressed == self._card_at(event.y):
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
        self.links = []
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

    def link(self, top, name):
        """Make everything drawn since `top` clickable, and show the card if it is open."""
        if not name or not cards.describe(name):
            return
        self.links.append((top, self.y, name))
        if name == self.opened:
            facts, text = cards.describe(name)
            c, top = self.canvas, self.y
            back = c.create_rectangle(0, 0, 0, 0, fill=RAISED, width=0)
            self.y += self.px(5)
            for line, font, color in ((facts, self.small, SOFT), (text, self.font, INK)):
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

    def row(self, left, name, right, bar=0.0, dim=False):
        c, h = self.canvas, self.px(20)
        if bar:
            c.create_rectangle(self.px(12), self.y + h - self.px(3),
                               self.px(12 + (WIDTH - 24) * min(bar, 1)), self.y + h, fill=self.color, width=0)
        x = self.px(12)
        if left is not None:
            c.create_text(x + self.px(8), self.y + h // 2 - 1, text=left, fill=SOFT, font=self.bold)
            x += self.px(24)
        c.create_text(self.px(WIDTH - 12), self.y + h // 2 - 1, text=right, fill=INK, font=self.bold, anchor="e")
        c.create_text(x, self.y + h // 2 - 1, anchor="w", font=self.font, fill=SOFT if dim else INK,
                      text=self.shorten(name, self.px(WIDTH - 50) - x))
        top, self.y = self.y, self.y + h + self.px(1)
        self.link(top, name)

    def rule(self):
        self.y += self.px(4)
        self.canvas.create_line(self.px(12), self.y, self.px(WIDTH - 12), self.y, fill=RULE)
        self.y += self.px(7)

    def slots(self, hand):
        """The enemy hand from left to right: the turn each card arrived."""
        gap, count = self.px(3), max(len(hand), 1)
        w = min(self.px(30), (self.px(WIDTH - 24) - gap * (count - 1)) // count)
        for i, slot in enumerate(hand):
            x, special = self.px(12) + i * (w + gap), bool(slot.note)
            self.canvas.create_rectangle(x, self.y, x + w, self.y + self.px(36), fill=RAISED,
                                         outline=ENEMY if special else RULE)
            self.canvas.create_text(x + w // 2, self.y + self.px(12), text=slot.turn, font=self.bold, fill=INK)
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

def draw_enemy(p, pic):
    hand = pic["enemy_hand"]
    p.begin(f"{len(hand)} in hand, {pic['enemy_deck']} in deck")
    if hand:
        p.text("Hand, by the turn each card arrived", SOFT, p.small, 4)
        p.slots(hand)
        notes = {}
        for slot in hand:
            if slot.note:
                notes.setdefault((slot.note, slot.card or slot.source), []).append(slot.turn)
        for (note, card), turns in notes.items():
            when = "Turn " + ", ".join(map(str, sorted(set(turns))))
            p.text(f"{when}{f' ({len(turns)} cards)' if len(turns) > 1 else ''}: {note}", INK, p.small, 4, card)
    if pic["guesses"]:
        p.rule()
        p.text("Best guesses for their next turn", SOFT, p.small, 4)
        if pic["unfamiliar"]:
            p.text("I don't know this deck. Don't trust these.", WARN, p.small, 4)
        for name, chance in pic["guesses"]:
            p.row(None, name, f"{chance:.0%}", bar=chance / .25, dim=pic["unfamiliar"])
    p.end()


def draw_deck(p, pic):
    size = pic["deck_size"]
    p.begin(f"{size} cards" + (f", 1 copy = {1 / size:.0%}" if size else ""))
    if not pic["deck"]:
        p.text("No deck list found for this match." if size else "The deck is empty.", SOFT, p.small)
    for card in pic["deck"]:
        p.row(card["cost"], card["name"], f"\u00d7{card['count']}" if card["count"] > 1 else "")
    if pic["added"] > 0:
        p.text(f"+ {pic['added']} cards that were shuffled in", SOFT, p.small)
    if pic["gone"]:
        p.text(f"{pic['gone']} of these left unseen (stolen or burned)", WARN, p.small)
    p.end()


def draw_waiting(p, message):
    p.begin()
    p.text(message, SOFT, p.small)
    p.end()


class Settings(dict):
    def __init__(self, path):
        super().__init__(size=None, locked=True, places={}, logs="")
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

    def __init__(self, tail, match, guesser, settings, always=False):
        if sys.platform == "win32":
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)      # sharp text on scaled screens
            except (AttributeError, OSError):
                pass
        self.root = tk.Tk()
        self.root.withdraw()
        self.tail, self.match, self.guesser = tail, match, guesser
        self.settings, self.always, self.last = settings, always, None
        self.game, self.found = GameWindow(self.root), False
        make = lambda *a: Panel(self.root, *a, settings, self._changed, self.root.destroy)
        self.enemy = make("enemy", "Enemy", ENEMY, (0.004, 0.17))
        self.deck = make("deck", "My deck", ME, (0.996, 0.012))
        self.panels = (self.enemy, self.deck)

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
            draw_waiting(self.deck, "Your deck appears here when a match starts.")

    def read(self):
        try:
            self.match.feed(self.tail.poll())
            self.draw()
        except Exception as e:          # keep the panels alive; the next log line may fix it
            print(f"overlay: {type(e).__name__}: {e}", file=sys.stderr)
        self.root.after(self.READ_MS, self.read)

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
        if any([p.set_zoom(zoom) for p in self.panels]):
            self.draw(force=True)
        for panel in self.panels:
            panel.show(self.always or front is not False)
            panel.follow(area)

    def run(self):
        self.draw(force=True)
        self.follow()
        self.read()
        self.root.mainloop()
