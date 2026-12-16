"""Could I have won this turn?

We only claim a lethal that needs no luck: attacks plus cards whose text plainly says
"Deal N damage". Draws, random targets, buffs and combos are ignored, so the true maximum
can be higher, but a lethal we report should really have been there.

What is LEGAL is not guessed. At every decision the game logs which cards are playable,
what each can target, and why a target is refused (REQ_TARGET_TAUNTER, frozen, ...).
"""
import re
from dataclasses import dataclass, field, replace
from itertools import combinations
from functools import lru_cache

from hearthstone.enums import CardType, GameTag, SpellSchool, Zone

from . import cards

NOW, AFTER_TAUNTS, NEVER = "now", "after taunts", "never"
HERO = "my hero"

_FACE = (r"(?: to (?:the enemy hero|your opponent|an enemy|a character|all enemies|"
         r"all enemy characters|all characters|all other characters))?")
_DAMAGE = re.compile(r"^deal \$?(\d+) damage(" + _FACE + r")(?: and draw a card)?(?:\.|$)", re.I)
_REMOVAL = re.compile(r"^deal \$?(\d+) damage to (?:a|an enemy) minion(?:\.|$| and)", re.I)
_MANA = re.compile(r"^gain (\d) mana crystals? this turn only", re.I)
_HERO_ATTACK = re.compile(r"^(?:give your hero )?\+\$?a?(\d) attack this turn", re.I)
_KEYWORDS = re.compile(r"^(?:(?:rush|taunt|charge|lifesteal|stealth|windfury|divine shield|"
                       r"poisonous|reborn|elusive|tradeable|battlecry)[.:,]?\s*)+", re.I)


_BENDS_DAMAGE = re.compile(r"divine shields? takes?|hits to break|can only take|takes? only|"
                           r"can't take more|damage at a time|less damage|instead of (?:your|this)|"
                           r"(?:takes?|dealt) .*damage.* instead", re.I)


# Effects that keep a hero alive or cap the damage: Solid Alibi ("only takes 1 damage at a
# time"), Eternal Life ("resurrect"), The Immovable Object ("takes half damage"), ...
_SAVES_HERO = re.compile(r"hero (?:can )?only takes?|takes? half damage|to resurrect|fatal damage|"
                         r"your hero would (?:take|lose)", re.I)


@dataclass(frozen=True)
class Attacker:
    name: str
    attack: int
    health: int
    swings: int
    face: str               # NOW | AFTER_TAUNTS | NEVER
    poisonous: bool = False


@dataclass(frozen=True)
class Burn:
    name: str
    cost: int
    damage: int
    face: bool = True       # can hit the enemy hero
    aimed: bool = True      # can be pointed at a taunt minion
    mana: int = 0           # The Coin: no damage, but gives mana
    needs_space: bool = False


@dataclass(frozen=True)
class Setup:
    """Something that costs mana and gives an attack: a weapon, +Attack, a Charge minion."""
    name: str
    cost: int
    attacker: Attacker      # what we can swing with afterwards
    hero: bool              # True: replaces the hero's current attack


@dataclass(frozen=True)
class Taunt:
    name: str
    attack: int
    health: int
    shield: bool = False
    tricky: bool = False    # deathrattle or reborn: may leave something behind


@dataclass
class Decision:
    """Everything that matters for lethal at one moment of my turn."""
    turn: int
    enemy_health: int
    mana: int
    attackers: tuple
    burns: tuple
    taunts: tuple
    space: int = 7
    enemy_secrets: int = 0
    saved_by: str = ""      # an active effect that would have kept the enemy hero alive
    damage: int = 0
    plan: list = field(default_factory=list)

    @property
    def lethal(self):
        return self.damage >= self.enemy_health > 0 and not self.saved_by


# ---- the search ------------------------------------------------------------
def best_damage(attackers, burns, taunts, mana, space=7):
    """(most face damage, list of steps). Exhaustive, so it can't overlook a line."""
    attackers, burns, taunts = tuple(attackers), tuple(burns), tuple(taunts)

    @lru_cache(maxsize=None)
    def spells(hand, mana, space):
        """Best use of the remaining cards against the hero only."""
        best = (0, ())
        for i in hand:
            b = burns[i]
            if b.cost > mana or (b.needs_space and not space) or not (b.face or b.mana):
                continue
            rest = tuple(j for j in hand if j != i)
            dmg, plan = spells(rest, mana - b.cost + b.mana, space - b.needs_space)
            dmg += b.damage if not b.mana else 0
            if dmg > best[0]:
                step = b.name if b.mana else f"{b.name} -> face ({b.damage})"
                best = (dmg, (step,) + plan)
        return best

    @lru_cache(maxsize=None)
    def solve(left, hand, mana, space, t, health, shield):
        """left: swings per attacker. t: index of the taunt being cleared now."""
        hit_now = [(i, n) for i, n in enumerate(left)
                   if n and (attackers[i].face == NOW
                             or attackers[i].face == AFTER_TAUNTS and t == len(taunts))]
        face = sum(attackers[i].attack * n for i, n in hit_now)
        steps = tuple(f"{attackers[i].name} -> face ({attackers[i].attack}"
                      f"{f' x{n}' if n > 1 else ''})" for i, n in hit_now)
        dmg, plan = spells(hand, mana, space)
        best = (face + dmg, steps + plan)
        if t == len(taunts) or taunts[t].tricky:
            return best

        def after(new_left, new_hand, new_mana, hit, kills, step):
            nonlocal best
            nt, nh, ns = t, health, shield
            if shield:
                ns = False
            else:
                nh = 0 if kills else health - hit
            if nh <= 0:
                nt = t + 1
                nh, ns = (taunts[nt].health, taunts[nt].shield) if nt < len(taunts) else (0, False)
            d, p = solve(new_left, new_hand, new_mana, space, nt, nh, ns)
            if d > best[0]:
                best = (d, (step,) + p)

        for i, n in enumerate(left):
            a = attackers[i]
            if n and a.attack > 0:
                # After hitting a taunt, an extra swing is only left if we survive the hit.
                remaining = n - 1 if a.health > taunts[t].attack else 0
                after(left[:i] + (remaining,) + left[i + 1:], hand, mana, a.attack, a.poisonous,
                      f"{a.name} -> {taunts[t].name}")
        for i in hand:
            b = burns[i]
            if b.aimed and not b.mana and b.cost <= mana and not b.needs_space:
                after(left, tuple(j for j in hand if j != i), mana - b.cost, b.damage, False,
                      f"{b.name} -> {taunts[t].name}")
            elif b.mana and b.cost <= mana:
                d, p = solve(left, tuple(j for j in hand if j != i), mana - b.cost + b.mana,
                             space, t, health, shield)
                if d > best[0]:
                    best = (d, (b.name,) + p)
        return best

    first = (taunts[0].health, taunts[0].shield) if taunts else (0, False)
    damage, plan = solve(tuple(a.swings for a in attackers), tuple(range(len(burns))),
                         mana, space, 0, *first)
    return damage, list(plan)


def best_line(attackers, burns, taunts, mana, space=7, setups=()):
    """Like best_damage, but also tries up to two Setups before attacking."""
    best = best_damage(attackers, burns, taunts, mana, space)
    for count in (1, 2):
        for group in combinations(setups, count):
            cost = sum(s.cost for s in group)
            bodies = sum(not s.hero for s in group)
            if cost > mana or sum(s.hero for s in group) > 1 or bodies > space:
                continue
            team = [a for a in attackers if not (a.name == HERO and any(s.hero for s in group))]
            used = {s.name for s in group}
            left = [b for b in burns if b.name not in used]
            damage, plan = best_damage(team + [s.attacker for s in group], left, taunts,
                                       mana - cost, space - bodies)
            if damage > best[0]:
                best = damage, [s.name for s in group] + plan
    return best


# ---- reading the situation from the log -------------------------------------
def _clean(text):
    text = (text or "").split("@")[0]          # after @ comes an alternative wording
    text = re.sub(r"<[^>]+>|\[x\]", "", text).replace("\n", " ").replace("_", " ")
    return re.sub(r"^Hero Power\s*", "", re.sub(r"\s+", " ", text).strip())


def _spell_bonus(player, entity):
    t = player.tags
    bonus = t.get(GameTag.CURRENT_SPELLPOWER, 0) - t.get(GameTag.CURRENT_NEGATIVE_SPELLPOWER, 0)
    try:
        school = SpellSchool(entity.tags.get(GameTag.SPELL_SCHOOL, 0)).name
        bonus += t.get(GameTag[f"CURRENT_SPELLPOWER_{school}"], 0)
    except (ValueError, KeyError):
        pass
    return bonus


def read_burn(entity, me, hero_is_target, playable):
    """A Burn if the card's text is plain damage (or The Coin), otherwise None."""
    text = _clean(cards.card_text(entity.card_id))
    spell = entity.type == CardType.SPELL
    minion = entity.type == CardType.MINION
    if not (spell or minion or entity.type == CardType.HERO_POWER):
        return None
    if minion:
        if "Battlecry:" not in text:
            return None
        text = _KEYWORDS.sub("", text)
    cost, name = entity.tags.get(GameTag.COST, 0), cards.card_name(entity.card_id)
    m = _MANA.match(text)
    if m and spell:
        return Burn(name, cost, 0, face=False, aimed=False, mana=int(m.group(1)))
    bonus = _spell_bonus(me, entity) if spell else 0
    if entity.type == CardType.HERO_POWER:
        bonus = me.tags.get(GameTag.CURRENT_HEROPOWER_DAMAGE_BONUS, 0)
    m = _DAMAGE.match(text)
    if m and "characters" in m.group(2).lower() and not minion \
            and _life(me.hero) <= int(m.group(1)) + bonus:
        return None                            # it would kill me as well
    if m:
        aimed = not m.group(2) or m.group(2).lower().strip() in ("to an enemy", "to a character")
        # A targeted card must list the enemy hero as a legal target. The game lists no
        # targets for a card we can't afford yet, so then we trust the text.
        if aimed and playable and not hero_is_target:
            return Burn(name, cost, int(m.group(1)) + bonus, face=False, needs_space=minion)
        return Burn(name, cost, int(m.group(1)) + bonus, aimed=aimed, needs_space=minion)
    m = _REMOVAL.match(text)
    if m and playable:
        return Burn(name, cost, int(m.group(1)) + bonus, face=False, needs_space=minion)
    return None


def _swings(entity):
    t = entity.tags
    total = 4 if t.get(GameTag.MEGA_WINDFURY) else 2 if t.get(GameTag.WINDFURY) else 1
    return max(total + t.get(GameTag.EXTRA_ATTACKS_THIS_TURN, 0)
               - t.get(GameTag.NUM_ATTACKS_THIS_TURN, 0), 1)


def _life(entity):
    t = entity.tags
    return t.get(GameTag.HEALTH, 0) - t.get(GameTag.DAMAGE, 0) + t.get(GameTag.ARMOR, 0)


def _read_setup(entity, me, has_taunts):
    """Weapons, "+N Attack this turn" and Charge minions in hand."""
    hero, t = me.hero, entity.tags
    face = AFTER_TAUNTS if has_taunts else NOW
    cost, name = t.get(GameTag.COST, 0), cards.card_name(entity.card_id)
    if entity.type == CardType.MINION:
        if t.get(GameTag.CHARGE):
            return Setup(name, cost, Attacker(name, t.get(GameTag.ATK, 0), _life(entity),
                                              _swings(entity), face), hero=False)
        return None
    if hero.tags.get(GameTag.NUM_ATTACKS_THIS_TURN, 0) or hero.tags.get(GameTag.FROZEN):
        return None
    now = hero.tags.get(GameTag.ATK, 0)
    if entity.type == CardType.WEAPON:
        old = sum(e.tags.get(GameTag.ATK, 0) for e in me.in_zone(Zone.PLAY)
                  if e.type == CardType.WEAPON)
        attack = now - old + t.get(GameTag.ATK, 0)
    else:
        m = _HERO_ATTACK.match(_clean(cards.card_text(entity.card_id)))
        if not m:
            return None
        attack = now + int(m.group(1))
    return Setup(name, cost, Attacker(HERO, attack, _life(hero), 1, face), hero=True)


def stops_fatal_damage(card_id):
    """Ice Block and friends."""
    return bool(re.search(r"fatal damage", _clean(cards.card_text(card_id)), re.I))


def hero_protection(game, opp):
    """Name of an active effect that would save the enemy hero, or ''."""
    owner = (opp.id, opp.hero.id)
    for e in game.in_zone(Zone.PLAY):
        mine = (e.type == CardType.ENCHANTMENT and e.tags.get(GameTag.ATTACHED) in owner
                or e.type in (CardType.MINION, CardType.WEAPON) and e.controller is opp)
        if not mine:
            continue
        text = _clean(cards.card_text(e.card_id))
        # "on your turn" protects the owner only during the owner's turn, not during mine
        if _SAVES_HERO.search(text) and "on your turn" not in text.lower():
            return cards.card_name(e.card_id)
    return ""


def read_decision(game, me, opp, turn, options):
    """Build a Decision from the current game state and the game's own list of options."""
    hero = opp.hero
    if hero is None or hero.tags.get(GameTag.IMMUNE) or hero.tags.get(GameTag.DIVINE_SHIELD):
        return None
    attackers, burns, taunt_ids, givers = [], [], set(), []
    for option in options:
        entity = game.find_entity_by_id(option.entity) if isinstance(option.entity, int) else None
        if entity is None or entity.controller is not me:
            continue
        targets = {o.entity: o.error for o in option.options if o.optype == "target"}
        error = option.error
        in_play = entity.zone == Zone.PLAY
        if in_play and entity.type in (CardType.MINION, CardType.HERO):
            if error is not None or entity.tags.get(GameTag.ATK, 0) <= 0:
                continue
            reason = targets.get(hero.id, "no target")
            face = NOW if reason is None else \
                AFTER_TAUNTS if reason == "REQ_TARGET_TAUNTER" else NEVER
            if "REQ_TARGET_TAUNTER" in targets.values():
                taunt_ids |= {i for i, e in targets.items() if e is None}
            attackers.append(Attacker(
                HERO if entity.type == CardType.HERO else cards.card_name(entity.card_id),
                entity.tags[GameTag.ATK], _life(entity), _swings(entity), face,
                bool(entity.tags.get(GameTag.POISONOUS))))
        elif entity.zone == Zone.HAND or entity.type == CardType.HERO_POWER:
            if error not in (None, "REQ_ENOUGH_MANA"):
                continue
            burn = read_burn(entity, me, targets.get(hero.id, "no target") is None, error is None)
            if burn:
                burns.append(burn)
            givers.append(entity)
    if not attackers:
        # Nobody can attack, so the game listed no attack targets: use the Taunt keyword.
        taunt_ids = {e.id for e in opp.in_zone(Zone.PLAY) if e.type == CardType.MINION
                     and e.tags.get(GameTag.TAUNT) and not e.tags.get(GameTag.STEALTH)
                     and not e.tags.get(GameTag.DORMANT) and not e.tags.get(GameTag.IMMUNE)}
    # Some minions bend the rules of damage ("Divine Shields take three hits to break",
    # "can't take more than..."). We can't simulate each one, so we promise nothing then.
    bent = any(_BENDS_DAMAGE.search(_clean(cards.card_text(e.card_id)))
               for e in opp.in_zone(Zone.PLAY) if e.type == CardType.MINION)
    taunts = []
    for i in sorted(taunt_ids):
        e = game.find_entity_by_id(i)
        taunts.append(Taunt(cards.card_name(e.card_id), e.tags.get(GameTag.ATK, 0), _life(e),
                            bool(e.tags.get(GameTag.DIVINE_SHIELD)),
                            bool(bent or e.tags.get(GameTag.DEATHRATTLE)
                                 or e.tags.get(GameTag.REBORN))))
    t = me.tags
    mana = (t.get(GameTag.RESOURCES, 0) + t.get(GameTag.TEMP_RESOURCES, 0)
            - t.get(GameTag.RESOURCES_USED, 0) - t.get(GameTag.OVERLOAD_LOCKED, 0))
    board = sum(1 for e in me.in_zone(Zone.PLAY) if e.type in (CardType.MINION, CardType.LOCATION))
    secrets = sum(1 for e in opp.in_zone(Zone.SECRET) if e.tags.get(GameTag.SECRET))
    setups = [s for s in (_read_setup(e, me, bool(taunts)) for e in givers) if s]
    d = Decision(turn, _life(hero), mana, tuple(attackers), tuple(burns), tuple(taunts),
                 max(7 - board, 0), secrets, hero_protection(game, opp))
    # Clearing taunts makes the search big. Skip it when even everything together can't kill.
    most = (sum(a.attack * a.swings for a in attackers) + sum(b.damage for b in burns)
            + sum(s.attacker.attack * s.attacker.swings for s in setups))
    if most < d.enemy_health:
        d.damage, d.plan = best_damage(d.attackers, d.burns,
                                       d.taunts and (replace(d.taunts[0], tricky=True),),
                                       d.mana, d.space)
        return d
    d.damage, d.plan = best_line(d.attackers, d.burns, d.taunts, d.mana, d.space, setups)
    return d


def missed(match):
    """The first moment of every turn where I had lethal but the game went on.

    Turns where I did attack for lethal and a secret such as Ice Block saved the enemy are
    skipped: nothing was missed there.
    """
    out, done = [], set(match.saved_turns)
    for d in match.decisions:
        if match.won_on_my_turn and d.turn == match.turns:
            continue
        if d.lethal and d.turn not in done:
            done.add(d.turn)
            out.append(d)
    return out
