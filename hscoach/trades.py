"""Was there a trade that was better in every way?

No win chance model is needed for this. The same minions attack, in another order or at other targets,
and the result must be at least as good everywhere:

  * every enemy minion that died still dies, and those that lived have no more health than before
  * every minion of mine that lived still lives, and my hero has no less health
  * the enemy hero takes no less damage
  * and at least one more minion of mine lives, or one more of theirs dies

Only the health my survivors have left may be lower, and the note says so by showing the final board.

It claims little on purpose. My real attacks are played through the same rules first. If the result is not
exactly what the game logged, some effect was at work that this file doesn't know, and nothing is claimed.
Minions whose text changes a fight are left out, and so are turns with an enemy secret in play.
"""
import copy
import re

from . import cards
from .race import race

FACE = MY_HERO = 0
MOST = 40000        # positions looked at per series of attacks

# Text that makes a fight more than attack against health.
_FIGHTS = re.compile(r"attack(?:s|ed|ing)?\b(?!\.)|damage|whenever|\bafter\b|surviv|deathrattle|overkill|honorable|frenzy|"
                     r"\bdies?\b|killed|destroy|adjacent|other friendly|your other|reborn|immune|infuse|spellburst", re.I)
# Effects of a play, a spell or a turn's end can't happen between two attacks. Unless a minion dies of it: then it is no gain to keep it.
_IDLE = re.compile(r"(?:At the (?:end|start) of (?:your|each|the|your opponent's) turn|(?:After|Whenever) you (?:play|cast|spend|draw|discard|use|summon)|"
                   r"Start of Game|Has Spell Damage|Dormant for)(?![^.]*(?:\bdies\b|destroy))[^.]*\.?", re.I)
_HERO = re.compile(r"(?:After|Whenever) your hero attacks[^.]*\.?", re.I)
# When an enemy minion dies in both lines, these change nothing on the table.
_HARMLESS = re.compile(r"Deathrattle:\W*(?:Draw|Get|Add|Gain \d+ Armor|Restore #?\d+ Health to your hero|Discard|Put)[^.]*\.?", re.I)
_WATCHES = re.compile(r"whenever|\bafter\b|\bdies?\b|adjacent|your other|other friendly|\bdied\b", re.I)
# Text that only matters when the card is played or while it is in hand.
_PLAYED = re.compile(r"\s*(?:(?:Rush|Taunt|Charge|Lifesteal|Divine Shield|Stealth|Windfury|Poisonous|Tradeable|Fabled|"
                     r"Colossal \+\d)[.,: ]*)*(?:Battlecry|Combo|Choose One|Costs|Outcast|Quickdraw|Kindred|Miniaturize|"
                     r"Forge|While (?:this is )?in your hand)")


def _text(u, hero_attacks=True, foe=False):
    """The part of a minion's text that could matter while minions attack."""
    if "silenced" in u["k"]:
        return ""
    text = re.sub(r"<[^>]+>|\[x\]", "", (cards.card_text(u["id"]) or "").replace("\n", " "))
    text = " ".join(p for p in re.split(r"(?<=[.!])\s+", text) if not _PLAYED.match(p))
    for idle in (_IDLE,) + (() if hero_attacks else (_HERO,)) + ((_HARMLESS,) if foe else ()):
        text = idle.sub("", text)
    return text


def _unit(u):
    return u["i"], u["a"], u["h"], "shield" in u["f"], "poison" in u["k"]


def position(state):
    """(my hero's health, my hero's attack, damage to their hero, my minions, their minions)"""
    me, opp = state["me"], state["opp"]
    board = lambda side: tuple(_unit(u) for u in side["board"] if not u["loc"])
    return me["hero"]["hp"] + me["hero"]["armor"], me["hero"]["atk"], 0, board(me), board(opp)


def _struck(unit, damage, poison):
    """The unit after taking damage, or None when it dies."""
    i, attack, health, shield, own = unit
    if damage <= 0:
        return unit
    if shield:
        return i, attack, health, False, own
    health = 0 if poison else health - damage
    return (i, attack, health, False, own) if health > 0 else None


def fight(pos, attacker, target):
    """The position after one attack. Raises KeyError when one of the two is gone."""
    health, hero_attack, face, mine, foes = pos
    mine, foes = {u[0]: u for u in mine}, {u[0]: u for u in foes}
    attack = hero_attack if attacker == MY_HERO else mine[attacker][1]
    poison = attacker != MY_HERO and mine[attacker][4]
    if target == FACE:
        face += attack
    else:
        foe = foes[target]
        foes[target] = _struck(foe, attack, poison)
        if attacker == MY_HERO:
            health -= foe[1]
        else:
            mine[attacker] = _struck(mine[attacker], foe[1], foe[4])
    return health, hero_attack, face, tuple(u for u in mine.values() if u), tuple(u for u in foes.values() if u)


def better(new, old):
    """(my minions saved, enemy minions killed on top, how much better), or None."""
    mine, was_mine = {u[0]: u for u in new[3]}, {u[0]: u for u in old[3]}
    foes, was_foes = {u[0]: u for u in new[4]}, {u[0]: u for u in old[4]}
    if new[0] < old[0] or new[2] < old[2] or not was_mine.keys() <= mine.keys() or not foes.keys() <= was_foes.keys():
        return None
    if any(u[2] > was_foes[i][2] or u[3] and not was_foes[i][3] for i, u in foes.items()):
        return None
    saved, killed = len(mine) - len(was_mine), len(was_foes) - len(foes)
    worth = lambda p: sum(u[1] + u[2] + 3 * u[3] for u in p[3]) - sum(u[1] + u[2] + 3 * u[3] for u in p[4])
    gain = worth(new) - worth(old)
    return (saved, killed, gain) if saved + killed and gain > 0 else None


def _search(start, attacks, can_hit_face, targets, taunts, judge):
    """The line ((attacker, target), ...) with the highest judge(position, line), or None when that says None to all."""
    left = {}
    for a, _ in attacks:
        left[a] = left.get(a, 0) + 1
    seen, best = set(), [None]

    def go(pos, left, line):
        if (pos, left) in seen or len(seen) > MOST:
            return
        seen.add((pos, left))
        rank = judge(pos, line)
        if rank and (best[0] is None or rank > best[0][0]):
            best[0] = rank, line
        alive, foes = {u[0] for u in pos[3]}, {u[0] for u in pos[4]}
        for i, (a, n) in enumerate(left):
            if a != MY_HERO and a not in alive:
                continue
            rest = left[:i] + (((a, n - 1),) if n > 1 else ()) + left[i + 1:]
            options = taunts & foes or (foes & targets) | ({FACE} if a in can_hit_face else set())
            for t in sorted(options & (targets | {FACE})):
                go(fight(pos, a, t), rest, line + ((a, t),))
    go(start, tuple(sorted(left.items())), ())
    return best[0] and best[0][1]


def _series(match):
    """My attacks that followed each other directly, with the step before the first."""
    undone = {id(a) for a, b in zip(match.steps, match.steps[1:]) if b.kind == "rewind"}
    run, before = [], None
    for s in match.steps:
        if s.mine and s.kind == "attack" and before is not None:
            run.append((before, s))
        else:
            if run and not any(id(x) in undone for _, x in run):
                yield run
            run = []
        before = s
    if run:
        yield run


def _film(start, line, units, heroes):
    """The better line as steps for the review's film: the same shape as visual.film gives."""
    steps = [dict(mine=True, kind="start", card="", name="", source=0, target=0, targetName="", hits=[], state=start, race=race(start))]
    pos = position(start)
    for a, t in line:
        after, state = fight(pos, a, t), copy.deepcopy(steps[-1]["state"])
        name = lambda i, hero: units[i]["n"] if i else hero
        ids = a or heroes[0], t or heroes[1]
        hits = []
        def hit(n, src, dst, src_name, dst_name, mine, back):
            if n > 0:
                hits.append(dict(kind="damage", n=n, attack=True, back=back, src=src, srcName=src_name, srcMine=mine,
                                 dst=dst, dstName=dst_name, dstMine=not mine))
        mine, foes = {u[0]: u for u in pos[3]}, {u[0]: u for u in pos[4]}
        me, foe = name(a, "my hero"), name(t, "enemy hero")
        hit(mine[a][1] if a else pos[1], ids[0], ids[1], me, foe, True, False)
        if t:
            hit(foes[t][1], ids[1], ids[0], foe, me, False, True)
        for side, left in (("me", after[3]), ("opp", after[4])):
            left = {u[0]: u for u in left}
            board = [u for u in state[side]["board"] if u["loc"] or u["i"] in left]
            for u in board:
                if not u["loc"]:
                    u["h"] = left[u["i"]][2]
                    u["f"] = [x for x in u["f"] if x != "shield" or left[u["i"]][3]]
            state[side]["board"] = board
        for side, lost in (("me", pos[0] - after[0]), ("opp", after[2] - pos[2])):
            hero = state[side]["hero"]
            armor = min(hero["armor"], lost)
            hero["armor"], hero["hp"] = hero["armor"] - armor, hero["hp"] - (lost - armor)
        steps.append(dict(mine=True, kind="attack", card=units[a]["id"] if a else "", name=me, source=ids[0], target=ids[1],
                          targetName=foe, hits=hits, state=state, race=race(state)))
        pos = after
    return steps


class _Case:
    """One series of attacks of mine that the rules here explain completely."""

    def __init__(self, run, line, start, real, units, heroes):
        self.turn, self.run, self.line, self.start, self.real = run[0][1].turn, run, line, start, real
        self.units, self.heroes, self.state = units, heroes, run[0][0].state
        foes = [u for u in self.state["opp"]["board"] if not u["loc"]]
        self.targets = {u["i"] for u in foes if not {"stealth", "dormant"} & set(u["f"]) and "immune" not in u["k"]
                        and not _FIGHTS.search(_text(u, foe=True))}
        self.taunts = {u["i"] for u in foes if "taunt" in u["f"] and not {"stealth", "dormant"} & set(u["f"])}
        # A minion that came this turn may only have Rush, unless it did hit the hero.
        self.can_hit_face = {a for a, t in line if t == FACE} | {MY_HERO} | {
            u["i"] for u in self.state["me"]["board"] if not {"fresh", "rush", "no face"} & set(u["k"])}

    def names(self, way):
        return [(self.units[a]["n"] if a else "My hero", self.units[t]["n"] if t else "their hero") for a, t in way]

    def film(self, way):
        return _film(self.state, way, self.units, self.heroes)

    def search(self, judge):
        return _search(self.start, self.line, self.can_hit_face, self.targets, self.taunts, judge)


def _cases(match, count):
    def note(why):
        count[why] = count.get(why, 0) + 1
    for run in _series(match):
        note("series")
        state = run[0][0].state
        heroes = state["me"]["hero"]["i"], state["opp"]["hero"]["i"]
        units = {u["i"]: u for side in ("me", "opp") for u in state[side]["board"]}
        foes = {u["i"] for u in state["opp"]["board"]}
        line = [(MY_HERO if s.source == heroes[0] else s.source, FACE if s.target == heroes[1] else s.target) for _, s in run]
        taking_part = {i for pair in line for i in pair if i}
        if any(i not in units or units[i]["loc"] for i in taking_part):
            note("unknown minion")
            continue
        hero = any(a == MY_HERO for a, _ in line)
        if (state["opp"]["secrets"] or any(_FIGHTS.search(_text(units[i], hero, i in foes)) for i in taking_part)
                or any(_WATCHES.search(_text(u, hero, u["i"] in foes)) for u in units.values())):
            note("special text or a secret")
            continue
        start = real = position(state)
        try:
            for a, t in line:
                real = fight(real, a, t)
        except KeyError:
            note("not as logged")
            continue
        logged = position(run[-1][1].state)
        face = sum(h["n"] for _, s in run for h in s.hits if h["kind"] == "damage" and h["dst"] == heroes[1])
        same = lambda p: (p[0], {u[0]: u[1:4] for u in p[3]}, {u[0]: u[1:4] for u in p[4]})
        if same(real) != same(logged) or real[2] != face:
            note("not as logged")
            continue
        note("checked")
        yield _Case(run, line, start, real, units, heroes)


def better_trades(match, count=None):
    """[(turn, saved, killed, real line, better line, film of the better line)], names in the lines.

    `count`: an optional Counter that learns how many series were checked and why others were not."""
    out = []
    for case in _cases(match, {} if count is None else count):
        def judge(pos, line):
            gain = better(pos, case.real)
            return gain and (gain[0] + gain[1], gain[2], -len(line))
        line = case.search(judge)
        if line:
            end = case.start
            for a, t in line:
                end = fight(end, a, t)
            saved, killed, _ = better(end, case.real)
            out.append((case.turn, saved, killed, case.names(case.line), case.names(line), case.film(line)))
    return out
