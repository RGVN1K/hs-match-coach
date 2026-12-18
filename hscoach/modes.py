"""Which game modes use normal decks.

Ranked and Casual are played with decks built from one's collection, the kind the guesses learn
from. In Arena the deck is drafted, in Tavern Brawl the rules change every week, and Practice is
against the computer. Those matches are followed in the panels but never saved or learned from,
and no deck guesses are made for them. The game writes the mode at the start of every match.
"""
NORMAL_DECKS = {"RANKED", "CASUAL"}
NAMES = {"ARENA": "Arena", "UNDERGROUND_ARENA": "Underground Arena", "TAVERNBRAWL": "Tavern Brawl",
         "FSG_BRAWL": "Tavern Brawl", "TB_1P_VS_AI": "Tavern Brawl", "TB_2P_COOP": "Tavern Brawl",
         "FSG_BRAWL_VS_FRIEND": "Tavern Brawl", "FSG_BRAWL_1P_VS_AI": "Tavern Brawl",
         "FSG_BRAWL_2P_COOP": "Tavern Brawl", "VS_AI": "Practice", "VS_FRIEND": "Friendly match",
         "ARENA_PLAYER_VS_AI": "Arena", "UNDERGROUND_ARENA_PLAYER_VS_AI": "Underground Arena",
         "TUTORIAL": "Tutorial", "RANKED": "Ranked", "CASUAL": "Casual"}


def clean(game_type):
    """'GT_ARENA', GameType.GT_ARENA or 'ARENA' -> 'ARENA'."""
    return getattr(game_type, "name", str(game_type or "")).replace("GT_", "")


def normal(game_type):
    """True for modes with normal decks. Unknown counts as normal: old logs don't say."""
    kind = clean(game_type)
    return kind in NORMAL_DECKS or kind in ("", "UNKNOWN", "0")


def name(game_type):
    kind = clean(game_type)
    return NAMES.get(kind, kind.replace("_", " ").title())
