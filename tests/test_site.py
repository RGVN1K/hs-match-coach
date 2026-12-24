"""The lists of Hearthstone-Decks.net: read once a day, stop when refused, never mixed into my own file."""
import json
from datetime import date

import pytest

from hscoach import decklists, site
from hscoach.decklists import DeckFile, DeckList
from hscoach.predict import PastDeck, Predictor
from collections import Counter
from datetime import datetime

# Two made-up decks that `decode` pretends to know, so that no list of the site is in the tests.
CODE = {"AAE" + "a" * 30: ("MAGE", {"Frostbolt": 2}), "AAE" + "b" * 30: ("PRIEST", {"Holy Smite": 2})}
MAGE, PRIEST = CODE


@pytest.fixture(autouse=True)
def pretend(monkeypatch):
    def decode(code, name="", added=None):
        if code in CODE:
            hero, names = CODE[code]
            return DeckList(name or f"{hero.title()} with X", code, added or date.today(), hero, "STANDARD", Counter(names))
    monkeypatch.setattr(site, "decode", decode)
    monkeypatch.setattr(decklists, "decode", decode)


def feed(*items):
    row = "<item><title>{}</title><link>{}</link><pubDate>Thu, 24 Dec 2026 13:44:38 +0000</pubDate><description><![CDATA[{}]]></description></item>"
    return "<rss><channel>" + "".join(row.format(*i) for i in items) + "</channel></rss>"


TITLE = "Burn Mage #3 Legend &#8211; Unknown (Score: 37-14)"


def test_a_post_is_opened_only_when_the_feed_has_no_code(tmp_path):
    asked, waits = [], []
    pages = {site.FEED: feed((TITLE, "https://x/1", "Copy Deck Code"), ("Quest Priest #1 Legend", "https://x/2", f"tweet {PRIEST} end")),
             "https://x/1": f'<a href="https://h/?deckcode={PRIEST}">other</a><a href="https://h/?deckcode={MAGE}">Stats</a>'}
    get = lambda url: asked.append(url) or pages[url]
    assert site.update(tmp_path, lambda t: None, get, waits.append, date(2026, 12, 24)) == 2
    assert asked == [site.FEED, "https://x/1"] and waits == [site.PAUSE]
    saved = DeckFile(tmp_path).saved()
    assert saved[MAGE] == {"name": "Burn Mage", "fetchedAt": "2026-12-24"}               # the Priest deck on that page is not it
    assert site.update(tmp_path, lambda t: None, get, waits.append, date(2026, 12, 24)) == 0 and len(asked) == 2      # once a day
    assert site.update(tmp_path, lambda t: None, get, waits.append, date(2026, 12, 25)) == 0 and asked[2:] == [site.FEED]


def test_it_stops_when_the_site_refuses(tmp_path):
    said, asked = [], []

    def get(url):
        asked.append(url)
        if url != site.FEED:
            raise site.Refused("it answered with 403")
        return feed((TITLE, "https://x/1", ""), (TITLE, "https://x/2", ""))
    site.update(tmp_path, said.append, get, lambda s: None, date(2026, 12, 24))
    assert len(asked) == 2 and "neon31" in said[-1]
    site.update(tmp_path, said.append, lambda url: "<html>Are you human?</html>", lambda s: None, date(2026, 12, 25))
    assert "a page instead of the feed" in said[-1]
    # What was refused is tried again the next day.
    assert "https://x/1" not in json.loads((tmp_path / "site_state.json").read_text())["links"]


def test_the_file_of_the_owner_and_my_own_lists_stay_apart(tmp_path):
    file = tmp_path / "sent.json"
    file.write_text(json.dumps({MAGE: {"name": "Aya Rogue", "fetchedAt": "2026-12-20"}, PRIEST: {"name": "Quest Priest", "fetchedAt": "2026-07-28"},
                                "broken": {"name": "?", "fetchedAt": "2026-12-20"}}), encoding="utf-8")
    assert site.import_file(tmp_path, file) == (2, 2) and site.import_file(tmp_path, file) == (2, 0)
    lists = DeckFile(tmp_path)
    assert [(d.kind, d.site) for d in lists.load()] == [("Coin Rogue", True)]              # July is another meta
    assert len(lists.load(days=None)) == 2 and lists.own() == []
    lists.add(MAGE, "Burn Mage #1 Legend")
    assert [(d.kind, d.site) for d in lists.load()] == [("Burn Mage", False)]              # my own name wins
    assert "Quest Priest" not in lists.path.read_text(encoding="utf-8")


def test_a_list_of_the_site_counts_less_than_a_match():
    now, day = datetime(2026, 12, 24), datetime(2026, 12, 23)
    past = [PastDeck("m", day, "MAGE", 9, {"Fireball": 3}), PastDeck("list:x", day, "MAGE", 0, {"Frostbolt": 0}, .1)]
    p = Predictor().predict(past, set(), now)
    assert p["Fireball"] > 5 * p["Frostbolt"]
