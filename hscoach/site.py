"""The deck lists of Hearthstone-Decks.net, with the permission of its owner (neon31, 24 December 2026).

He sent one file with all lists so far and pointed to the feed for new ones. What was agreed, and is built in here:

  * at most one check a day, and a pause between two pages
  * the program says who it is
  * when the site refuses, it stops. No second try, no other way in. Then I write to him
  * the lists stay on my computer (data/ is not in the repository), and the README links to the site

The feed names the newest decks, but most entries have no deck code. For those the post itself is opened, once.
"""
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from .decklists import DeckFile, archetype, decode

FEED = "https://hearthstone-decks.net/standard-decks/feed/"
AGENT = "hs-match-coach (personal project, github.com/RGVN1K/hs-match-coach; lists used with permission of neon31)"
PAUSE = 5           # seconds between two pages
PAGES = 4           # of the feed, when I did not look for a few days
_CODE = re.compile(r"AAE[A-Za-z0-9+/]{20,}={0,2}")


class Refused(Exception):
    """The site does not want this right now."""


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise Refused(f"it answered with {e.code}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise Refused(f"no connection ({e})") from e


def entries(feed):
    """[(title, link, date, deck code or "")] of a feed, newest first."""
    try:
        items = list(ET.fromstring(feed.strip()).iter("item"))
    except ET.ParseError:
        items = []
    if not items:                                   # for example a page that asks "are you human?"
        raise Refused("it sent a page instead of the feed")
    out = []
    for item in items:
        text = lambda tag: (item.findtext(tag) or "").strip()
        try:
            day = parsedate_to_datetime(text("pubDate")).date()
        except (TypeError, ValueError):
            day = date.today()
        out.append((html.unescape(text("title")), text("link"), day, code_in(text("description"), html.unescape(text("title")))))
    return out


def code_in(page, title):
    """The deck code on a page. It has to be a deck of the class in the title, so that no other deck is taken."""
    plain = html.unescape(urllib.parse.unquote(page))
    for code in dict.fromkeys(_CODE.findall(plain)):
        deck = decode(code)
        if deck and deck.hero_class in archetype(title).upper().replace(" ", ""):
            return code
    return ""


def _state(data_dir):
    return Path(data_dir) / "site_state.json"


def _load_state(data_dir):
    try:
        return json.loads(_state(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"day": "", "links": []}


def save(data_dir, found):
    """Add {code: {"name", "fetchedAt"}}. Returns how many were new. The first date stays: that is since when I could know it."""
    file = DeckFile(data_dir)
    saved = file.saved()
    new = {code: about for code, about in found.items() if code not in saved}
    if new:
        file.site.parent.mkdir(parents=True, exist_ok=True)
        unfinished = file.site.with_suffix(".tmp")
        unfinished.write_text(json.dumps({**saved, **new}, ensure_ascii=False, indent=1), encoding="utf-8")
        unfinished.replace(file.site)
    return len(new)


def import_file(data_dir, path):
    """The file the owner sent. Returns (decks in it that can be read, new ones)."""
    found = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    good = {code: {"name": about["name"], "fetchedAt": about["fetchedAt"]} for code, about in found.items() if decode(code)}
    return len(good), save(data_dir, good)


def update(data_dir, say=print, get=fetch, wait=time.sleep, today=None):
    """Fetch the decks that are new on the site. Returns how many were added."""
    today, state = str(today or date.today()), _load_state(data_dir)
    if state["day"] == today:
        say("Checked today already. Once a day is what I agreed on with the site.")
        return 0
    known, found, done, refused = set(state["links"]), {}, [], ""
    try:
        fresh = []
        for page in range(1, PAGES + 1):
            if page > 1:
                wait(PAUSE)
            some = entries(get(FEED if page == 1 else f"{FEED}?paged={page}"))
            fresh += [e for e in some if e[1] not in known]
            if not known or any(e[1] in known for e in some):
                break                               # the first time one page is enough: the file has the rest
        say(f"{len(fresh)} new posts.")
        for title, link, day, code in fresh:
            if not code:
                wait(PAUSE)
                code = code_in(get(link), title)
            done.append(link)
            if code:
                found[code] = {"name": archetype(title), "fetchedAt": str(day)}
                say(f"  {archetype(title)}")
            else:
                say(f"  no deck code found: {title}")
    except Refused as e:
        refused = str(e)
    known_decks = {frozenset(d.cards.items()) for d in DeckFile(data_dir).load(days=None)}
    fresh_decks = {frozenset(d.cards.items()) for d in map(decode, found)} - known_decks
    save(data_dir, found)                       # one deck can have several codes: count the decks
    new = len(fresh_decks)
    state = {"day": today, "links": (done + state["links"])[:2000]}
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    _state(data_dir).write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    say(f"{new} new deck lists saved.")
    if refused:
        say(f"The site stopped me: {refused}. I won't try again today. If it stays like this, write to neon31.")
    return new
