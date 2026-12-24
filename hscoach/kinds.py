"""Kinds of deck: which cards tell them apart, how reliably they are recognised, and what they want.

A kind is a name that several copied lists share. The idea behind the signatures comes from play: many decks share most
of their cards, and one card, often a legendary, gives the deck its name and its way of playing. A legendary that every
deck of the class runs says nothing. So a card is judged by how many lists of this kind have it and how few of the others.

Some kinds are one deck in two versions: Burn and Contraband Mage share 87% of their cards. `twins` finds those, and `tells`
the few cards that make the difference.

Giving the telling cards extra weight in the guess was tried in 30 repeated tests and did not help: a card that few lists have is
strong evidence in Bayes' rule already, and a card that all have changes nothing.
"""
import json
import math
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

ENOUGH = 5          # lists of a kind; from there on it was recognised 87% of the time from 8 cards, with one list 58%
PLANS = {
    "hit": ("Hits my hero", "Damage as fast as possible"),
    "board": ("Wins with the board", "Takes the board and kills with minions"),
    "outlast": ("Outlasts me", "Removes everything, wins the long game"),
    "condition": ("Fulfils a condition", "A quest, a combo or a card that wins once it is ready"),
}


def by_kind(decks, fmt="STANDARD"):
    """{(class, kind): [DeckList]} without the decks that have no real name."""
    out = defaultdict(list)
    for d in decks:
        if d.format == fmt and not d.unnamed:
            out[d.hero_class, d.kind].append(d)
    return dict(out)


def signature(kind, kinds, most=4):
    """[(card, share of this kind, share of the other lists of the class)], the most telling first."""
    mine = kinds[kind]
    others = [d for k, ds in kinds.items() if k[0] == kind[0] and k != kind for d in ds]
    found = []
    for card in {c for d in mine for c in d.cards}:
        here = sum(card in d.cards for d in mine) / len(mine)
        there = sum(card in d.cards for d in others) / len(others) if others else 0
        found.append((here - there, _legendary(card), card, here, there))
    return [(card, here, there) for gain, _, card, here, there in sorted(found, key=lambda x: (-x[0], -x[1], x[2]))[:most] if gain > .3]


def common(kinds):
    """Without the kinds that are only one list of the site: often a deck of one player, or a slip in its name."""
    return {k: ds for k, ds in kinds.items() if len(ds) > 1 or not ds[0].site}


TWINS = 0.75        # kinds that share this much of their cards are one deck in two versions
GAP = 0.5           # a card tells two kinds apart when this many more of one kind's lists run it


def twins(kinds):
    """[(share of equal cards, one, other)] for kinds of one class that are nearly the same deck, most alike first."""
    same = lambda a, b: sum((a.cards & b.cards).values()) / max(sum(a.cards.values()), sum(b.cards.values()))
    out = []
    for i, (k, mine) in enumerate(sorted(kinds.items())):
        for o, others in sorted(kinds.items())[:i]:
            if o[0] == k[0]:
                share = sum(same(a, b) for a in mine for b in others) / (len(mine) * len(others))
                if share >= TWINS:
                    out.append((share, o, k))
    return sorted(out, reverse=True)


def tells(ones, others, everyone, most=3):
    """The cards to look for when a deck is one of two kinds: ([cards that mean the first], [cards that mean the second]).

    Each argument is a list of card collections: the lists of the one kind, of the other, and of the whole class. The class
    counts as one more list, so that a card of a single list does not look like a certain sign."""
    share = lambda c, lists: (sum(c in d for d in lists) + sum(c in d for d in everyone) / len(everyone)) / (len(lists) + 1)
    gaps = {c: share(c, ones) - share(c, others) for d in [*ones, *others] for c in d}
    pick = lambda sign: [c for c in sorted(gaps, key=lambda c: (-sign * gaps[c], not _legendary(c), c)) if sign * gaps[c] >= GAP][:most]
    return pick(1), pick(-1)


def _legendary(name):
    from .cards import _by_name
    return name in _by_name() and _by_name()[name].legendary


# ---- how reliable is it? -----------------------------------------------------

def _copies(decks, same=.9):
    """Lists that are nearly the same get one number: they must not be in the training and the test part at once."""
    group = list(range(len(decks)))
    for i, a in enumerate(decks):
        for j, b in enumerate(decks[:i]):
            if a.hero_class == b.hero_class and sum((a.cards & b.cards).values()) >= same * sum(a.cards.values()):
                old, new = group[i], group[j]
                group = [new if g == old else g for g in group]
    return group


def test(decks, cards_seen=(2, 4, 8), repeats=20, folds=5, fmt="STANDARD", plans=None, planned=None, extra=None):
    """Repeated cross-validation. {cards seen: {lists of the kind that were known: [right?]}}, the mistakes,
    and the lists whose name may be wrong. With `plans`, what each deck wants is guessed too and added to `planned`.
    `extra` counts how often it was among the first two, right when twins count as one, and right about a telling card.

    When there are lists of the site too, only my own are hidden: those I named myself. The others help to recognise them.
    Each list is hidden once per repeat and recognised from a few of its cards, cheap ones more likely, as in a match."""
    from .cards import cost_of
    from .decklists import archetypes, as_past_decks
    decks = [d for d in decks if d.format == fmt and not d.unnamed]
    hyps, group = as_past_decks(decks, fmt), _copies(decks)
    pairs = {frozenset((a[1], b[1])) for _, a, b in twins(by_kind(decks, fmt))}
    out, mistakes, taken = {n: defaultdict(list) for n in cards_seen}, Counter(), defaultdict(Counter)
    for repeat in range(repeats):
        rng, where = random.Random(repeat), {}
        members = defaultdict(list)
        for i, g in enumerate(group):
            members[decks[i].hero_class, decks[i].kind, g].append(i)
        spread = defaultdict(lambda: rng.randrange(folds))
        for key in sorted(members, key=lambda k: (k[0], k[1], rng.random())):
            for i in members[key]:
                where[i] = spread[key[:2]] % folds
            spread[key[:2]] += 1
        for i, deck in enumerate(decks):
            if deck.site:
                continue
            train = [hyps[j] for j in range(len(decks)) if where[j] != where[i]]
            known = sum(where[j] != where[i] and decks[j].hero_class == deck.hero_class and decks[j].kind == deck.kind
                        for j in range(len(decks)))
            names = sorted(deck.cards)
            order = sorted(names, key=lambda c: rng.random() ** (1 / math.exp(-.22 * (cost_of(c) or 0))), reverse=True)
            for n in cards_seen:
                found = archetypes(train, deck.hero_class, set(order[:n]), silent=False)
                right = bool(found) and found[0][0] == deck.kind
                if plans and known and deck.kind in plans:
                    guess = plan_chances(found, plans)
                    planned.append((n, plans[deck.kind], bool(guess) and guess[0][0] in [PLANS[p][0] for p in both(plans[deck.kind])]))
                if extra is not None and known and found:
                    two = [k for k, _ in found[:2]]
                    extra["two", n].append(deck.kind in two)
                    extra["twins", n].append(right or frozenset((deck.kind, two[0])) in pairs)
                    if deck.kind in two and len(two) == 2 and n == 4:
                        mine = [d for d in train if d.opp_class == deck.hero_class]
                        of = lambda k: [d.first_seen for d in mine if d.match_id == "list:" + k]
                        for k, telling in zip(two, tells(of(two[0]), of(two[1]), [d.first_seen for d in mine])):
                            extra["tells", n] += [k == deck.kind for c in telling if c in deck.cards and c not in order[:n]]
                        extra["between", n].append(right)
                out[n][min(known, ENOUGH)].append(right)
                if known and found and n == max(cards_seen):
                    taken[i][found[0][0]] += 1
                    mistakes[deck.kind, found[0][0]] += not right
    # Nearly always taken for the same other kind: then it may be the name that is wrong, not the guess.
    odd = []
    for i, names in taken.items():
        name, times = names.most_common(1)[0]
        if name != decks[i].kind and times >= .8 * repeats:
            odd.append((decks[i], name, times / repeats))
    return out, mistakes, odd


def report(decks, plans=None, repeats=None):
    """The test as text, and the kinds that need more lists."""
    repeats = repeats or (20 if any(d.site for d in decks) else 100)        # the big collection takes longer
    kinds, planned, extra = by_kind(decks), [], defaultdict(list)
    out, mistakes, odd = test(decks, repeats=repeats, plans=plans, planned=planned, extra=extra)
    share = lambda v: f"{sum(v) / len(v):.0%}" if v else "-"
    text = [f"{sum(map(len, kinds.values()))} lists, {len(kinds)} kinds of deck. Each {'list of mine' if any(d.site for d in decks) else 'list'} was hidden {repeats} times and recognised from some of its cards.",
            "", "lists of that kind it knew   " + "".join(f"{n:>4} cards seen" for n in out)]
    for known in range(ENOUGH + 1):
        if any(out[n][known] for n in out):
            name = "none (can't be right)" if not known else f"{known} or more" if known == ENOUGH else str(known)
            text.append(f"  {name:<27}" + "".join(f"{share(out[n][known]):>15}" for n in out))
    known_all = {n: [x for k, v in out[n].items() if k for x in v] for n in out}
    text.append(f"  {'all with at least one':<27}" + "".join(f"{share(known_all[n]):>15}" for n in out))
    text.append(f"  {'... one of the first two':<27}" + "".join(f"{share(extra['two', n]):>15}" for n in out))
    text.append(f"  {'... twins count as one':<27}" + "".join(f"{share(extra['twins', n]):>15}" for n in out))
    if extra["tells", 4]:
        text += ["", f"Between the first two after 4 cards the first is right {share(extra['between', 4])} of the time. When one of the cards that",
                 f"tell them apart is shown, that card is right {share(extra['tells', 4])} of the time."]
    if planned:
        text += ["", "What it wants (kinds it knew)" + "".join(f"{n:>4} cards seen" for n in out)]
        for plan, (name, _) in PLANS.items():
            rows = {n: [ok for m, p, ok in planned if m == n and plan in both(p)] for n in out}
            if any(rows.values()):
                text.append(f"  {name:<27}" + "".join(f"{share(rows[n]):>15}" for n in out))
        text.append(f"  {'all':<27}" + "".join(f"{share([ok for m, _, ok in planned if m == n]):>15}" for n in out))
        most = Counter(p for _, plan, _ in planned for p in both(plan)).most_common(1)[0]
        text.append(f"  Always saying \"{PLANS[most[0]][0]}\" would be right {most[1] / len(planned):.0%}.")
    close = twins(kinds)
    if close:
        text += ["", "Twins, nearly the same deck, and the cards that make the difference:"]
        for same, a, b in close:
            left, right = tells([d.cards for d in kinds[a]], [d.cards for d in kinds[b]], [d.cards for k, v in kinds.items() if k[0] == a[0] for d in v])
            say = lambda name, cards_: f"{name}: {'; '.join(cards_) or 'no card of its own'}"
            text.append(f"  {same:.0%} the same  {say(a[1], left)} | {say(b[1], right)}")
    text += ["", "Most often mixed up:"] + [f"  {a} taken for {b}" for (a, b), n in mistakes.most_common(8) if n]
    if odd:
        text += ["", "Lists whose cards look like another kind. Is the name right?"]
        for d, name, share_of in sorted(odd, key=lambda x: (-x[2], x[0].name)):
            here = [c for c, *_ in signature((d.hero_class, name), kinds, 6) if c in d.cards]
            text.append(f"  {d.name} looks like {name} ({share_of:.0%} of the tests)" + (f": {', '.join(here[:4])}" if here else ""))
    few = sorted(((len(v), k[1]) for k, v in kinds.items() if len(v) < ENOUGH))
    if few:
        text += ["", f"More lists would help here (fewer than {ENOUGH}):", "  " + ", ".join(f"{name} {n}" for n, name in few)]
    return "\n".join(text)


# ---- what does it want? --------------------------------------------------------

def _file(data_dir):
    return Path(data_dir) / "enemy_plans.json"


def both(plan):
    """The keys of PLANS in an answer. A deck can win in two ways: "board+outlast" is the board first, outlasting me second."""
    return tuple(p for p in dict.fromkeys(plan.split("+")) if p in PLANS)[:2]


def say(plan):
    """ "board+outlast" -> "Wins with the board or outlasts me"."""
    return " or ".join(name if i == 0 else name[0].lower() + name[1:] for i, name in enumerate(PLANS[p][0] for p in both(plan)))


def load_plans(data_dir):
    """{kind: one key of PLANS or two with a +}, as told by the player."""
    try:
        return {k: "+".join(both(v)) for k, v in json.loads(_file(data_dir).read_text(encoding="utf-8")).items() if both(v)}
    except (OSError, ValueError, AttributeError):
        return {}


def read_plans(text):
    """The answers copied from the page: one line per kind, "Chef Druid = hit" or "Azalina Priest = board+outlast"."""
    if not text.startswith("Plans of decks"):
        return {}
    found = re.findall(r"^(.+?) = ([\w+]+)\s*$", text, re.M)
    return {name: "+".join(both(plan)) for name, plan in found if both(plan)}


def save_plans(data_dir, plans):
    known = {**load_plans(data_dir), **plans}
    _file(data_dir).write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
    return known


def plan_chances(found, plans):
    """[(name of the plan, chance)] from [(kind, chance)]. Kinds that want the same add up, so this is known earlier and
    more surely than the kind itself. A kind the player gave no plan for counts as unknown and is left out.
    A kind that can win in two ways counts for both, so the chances can add up to more than 1."""
    out = Counter()
    for name, chance, *_ in found:
        if name in plans:
            for plan in both(plans[name]):
                out[PLANS[plan][0]] += chance
    return out.most_common()


SURE_PLAN = 0.6


def save_plan_page(data_dir, decks):
    """A page that asks for the plan of every kind of deck. Returns (path, number of kinds, card ids of its pictures)."""
    from .cards import _by_name
    from .visual import ASSETS, PICTURES, _json, _with_fonts
    kinds, known = common(by_kind(decks)), load_plans(data_dir)
    nice = {"DEATHKNIGHT": "Death Knight", "DEMONHUNTER": "Demon Hunter"}
    items = [dict(kind=k[1], cls=nice.get(k[0], k[0].title()), lists=len(ds), plan=known.get(k[1], ""),
                  cards=[dict(name=c, here=h, there=t) for c, h, t in signature(k, kinds, 5)]) for k, ds in sorted(kinds.items())]
    ids = {c["name"]: _by_name()[c["name"]].card_id for i in items for c in i["cards"] if c["name"] in _by_name()}
    style = re.search(r"<style>.*?</style>", (ASSETS / "report.html").read_text(encoding="utf-8"), re.S).group()
    page = (ASSETS / "plans.html").read_text(encoding="utf-8").replace("{{style}}", _with_fonts(style))
    page = page.replace("{{board}}", (ASSETS / "board.html").read_text(encoding="utf-8")).replace("{{art}}", PICTURES)
    path = Path(data_dir) / "reviews" / "plans.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page.replace("{{data}}", _json({"kinds": items, "plans": PLANS, "cards": ids})), encoding="utf-8")
    return path, len(items), set(ids.values())
