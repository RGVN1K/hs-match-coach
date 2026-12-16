"""The parts of the overlay that need no screen."""
import pytest

pytest.importorskip("tkinter")
from hscoach.overlay import Area, Settings, automatic_zoom, hand_spots, hold, is_game, place_in, spot_of, uncovered


def test_only_the_game_counts_not_other_trackers():
    assert is_game("Hearthstone", "")
    assert is_game("a translated title", "Hearthstone.exe")
    assert not is_game("Hearthstone Deck Tracker", "HearthstoneDeckTracker.exe")
    assert not is_game("", "")


def test_panels_keep_their_apparent_size_on_big_screens():
    assert [automatic_zoom(h) for h in (768, 1080, 1440, 2160)] == [0.75, 1.0, 1.33, 2.0]


def test_a_panel_keeps_its_spot_when_the_game_moves_and_shrinks():
    big, small = Area(0, 0, 2560, 1440), Area(300, 100, 1280, 720)
    spot = spot_of(big, 2227, 40, 333, 37)
    assert place_in(big, spot, 333, 37) == (2227, 40)
    x, y = place_in(small, spot, 188, 21)
    assert x + 188 == 300 + 1280                    # still touching the right edge
    assert 100 <= y <= 130


def test_a_panel_can_never_leave_the_game_window():
    area = Area(-1920, 0, 1920, 1080)               # a monitor on the left has negative places
    for x, y in ((-9999, -9999), (9999, 9999)):
        px, py = place_in(area, spot_of(area, x, y, 250, 28), 250, 28)
        assert -1920 <= px <= -250 and 0 <= py <= 1052


def test_settings_survive_a_damaged_file(tmp_path):
    path = tmp_path / "overlay.json"
    path.write_text("{broken", encoding="utf-8")
    settings = Settings(path)
    settings["logs"] = "D:/Logs"
    settings.save()
    assert Settings(path)["logs"] == "D:/Logs"


class FakeWindows:
    """Stands in for user32, and loses the first few orders like a busy Windows does."""

    def __init__(self, lost=0):
        self.at, self.lost, self.orders = (-10000, -10000), lost, []
        self.GetWindowRect = lambda window, rect: self._rect(rect)
        self.SetWindowPos = lambda *order: self._move(*order)

    def _rect(self, rect):
        rect[0], rect[1] = self.at
        return 1

    def _move(self, window, after, x, y, width, height, flags):
        self.orders.append((after.value, flags))
        if len(self.orders) > self.lost:
            self.at = (x, y)


def test_a_panel_comes_back_even_if_windows_loses_the_order():
    windows = FakeWindows(lost=2)
    for _ in range(5):
        hold(windows, 1, (40, 60), lift=False)
    assert windows.at == (40, 60)
    assert len(windows.orders) == 3                 # and then it stops asking


def test_lifting_a_panel_never_takes_the_keyboard():
    windows = FakeWindows()
    windows.at = (40, 60)
    assert not hold(windows, 1, (40, 60), lift=False)
    assert hold(windows, 1, (40, 60), lift=True)
    assert all(flags & 0x0010 for _, flags in windows.orders)       # no-activate


def test_the_panels_stay_while_the_game_is_visible_without_the_keyboard():
    game, browser, area = 7, 9, Area(100, 100, 1000, 800)

    class Screen:
        def __init__(self, browser_from_x):
            self.WindowFromPoint = lambda p: browser if p.x >= browser_from_x else game
            self.GetAncestor = lambda window, flag: window

    assert uncovered(Screen(browser_from_x=5000), game, area)       # on the second monitor
    assert not uncovered(Screen(browser_from_x=0), game, area)      # above the whole game
    assert not uncovered(Screen(browser_from_x=700), game, area)    # above half of it


def test_the_numbers_sit_on_the_cards():
    # Where another tracker put its marks for nine cards, read from a screenshot (window height 1297).
    theirs = [(891, 14), (941, 38), (993, 59), (1040, 72), (1089, 81), (1137, 79), (1189, 72), (1240, 58), (1291, 38)]
    ours = hand_spots(9, 2281, 1297)
    assert all(abs(x - a) <= 13 and abs(y - b) <= 8 for (x, y), (a, b) in zip(ours, theirs))
    for count in range(1, 11):
        spots = hand_spots(count, 1920, 1080)
        assert len(spots) == count and all(b[0] - a[0] >= 30 for a, b in zip(spots, spots[1:]))
