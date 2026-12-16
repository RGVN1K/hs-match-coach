# hs-match-coach

Post-match analysis for Hearthstone. It reads the log files the game writes while you play,
rebuilds the match turn by turn, and turns your old matches into a dataset for predicting the
opponent's deck.

It never clicks, never plays, and never touches the game's memory or network traffic. It only
reads text files after the match.

![Match report: health of both players by turn, a missed lethal of 15 damage against 14 health, and the board at that moment](docs/report.png)

*A match I lost. On turn 9 the enemy had 14 health and I had 15 damage, but I used part of it on
minions. Reports are single HTML files that open in any browser.*

## What works today

| Step | Status |
|---|---|
| 1. Rebuild a match: hand, boards, mana, cards left in my deck, every action | done |
| 1b. Mulligan choices of both players; when each enemy hand card arrived | done |
| 2. Predict the opponent's deck from the cards seen so far | first version, measured below |
| 3. Find turns where I could have won but did not (missed lethal) | done |
| 4. Suggest better lines in turns without lethal | planned |

## Usage

```bash
pip install -r requirements.txt

# the last match of a play session (a folder inside Hearthstone/Logs)
python coach.py report "D:/Games/Battlenet/Hearthstone/Logs/Hearthstone_2026_11_04_16_40_03"

# one match saved by Hearthstone Deck Tracker
python coach.py report "path/to/match.hdtreplay"

# the same as a visual page, like the picture above
python coach.py report "path/to/match.hdtreplay" --html reports/match.html

# every saved match -> matches.csv, opponent_cards.csv and mulligans.csv in data/
python coach.py dataset "%APPDATA%/HearthstoneDeckTracker/Replays"

# how good are the deck guesses?
python coach.py evaluate

# turns where I had lethal and missed it, over all saved matches
python coach.py lethal "%APPDATA%/HearthstoneDeckTracker/Replays"

pytest
```

Once `data/` exists, `report` also shows which cards the opponent would probably show next.

`Power.log` is only written when `[Power]` logging is on in
`%LOCALAPPDATA%/Blizzard/Hearthstone/log.config`. Installing any deck tracker turns it on.

## How it works

The log does not describe the board. It is a stream of changes such as
"entity 42: ZONE -> PLAY". [hslog](https://github.com/HearthSim/python-hslog) applies them and
`hscoach/match.py` takes a snapshot at the start of each of my turns.

- `sources.py` finds matches on disk and splits a session into single matches
- `match.py` rebuilds a match
- `report.py` prints it, `visual.py` turns it into a web page
- `dataset.py` converts many matches into CSV
- `predict.py` guesses the rest of the opponent's deck
- `evaluate.py` measures the guesses
- `lethal.py` finds the most damage I could do; `scan.py` runs it over all matches

## Can we predict the opponent's deck?

Each past opponent of the same class is a hypothesis: "this one plays the same deck". Cards seen
now make some hypotheses more believable (Bayes' rule), recent matches count more, and a card's
score is the total belief in the past decks that contain it.

Test: 153 ranked Standard matches from August to December 2026. After each turn, how many of the
new cards the opponent showed **next turn** were in the top 10 guesses?

| Method | Hit rate | 95% interval |
|---|---|---|
| Most common cards of the class | 51.3% | 47-56% |
| Copy the most similar past deck | 58.7% | 55-63% |
| Bayes | **60.3%** | 56-64% |
| Ceiling: cards ever seen from that class before | 87.0% | |

- Bayes beats the class average by 9.1 points (paired 95% interval 5.4 to 12.8).
- Its lead over copying the most similar deck is small: 1.6 points (0.2 to 3.2).
- It fails on Druid (31%) and Warrior (28%), where my history is too small or too varied.

How the test stays honest: only matches older than the one being predicted are used; settings
were chosen on June-July and the later months were scored afterwards; cards that come as part of
a package are not scored; intervals resample whole matches, because turns of one match are not
independent.

Raw scores were overconfident: cards scored around 85% appeared 41% of the time. The report
therefore shows calibrated numbers, meaning the chance that the card appears before the match ends.

## Missed lethal

At each of my decisions the program searches all ways to spend mana, clear taunts and attack, and
compares the best damage with the enemy's health.

- **Legality comes from the game, not from my rules.** The log lists every playable card, its
  targets, and why a target is refused (`REQ_TARGET_TAUNTER`, frozen, ...).
- **It promises only what needs no luck.** Attacks, weapons, hero powers and cards that plainly
  say "Deal N damage". Draws, random targets and combos are ignored, so it misses some lethals on
  purpose rather than inventing them. Deathrattle taunts are never assumed to be gone.
- **It checks itself.** Every hit I really made is compared with what the math predicted: 4188 of
  4443 were exact (94.3%). Most misses were too low, which is harmless. 54 were too high.
- **The search is tested against brute force.** In 400 random positions it never promised more than
  a simple simulator that tries every order of actions.

### What it found, and what it got wrong at first

The first full scan (964 matches) flagged 32 turns. Each one was replayed from its log and compared
with what really happened. 10 were false alarms:

- 8 times I did attack for lethal and Ice Block saved the enemy. Nothing was missed.
- 2 times the enemy had an effect that resurrects the hero.

Both are handled now. 22 turns remain, 3 of them with an enemy secret in play. In the 2026 Standard
season that is 10 turns in 461 matches, one of them in a match I lost. In all 10 I had used an
attack or a spell on a minion instead of the hero.

Known gaps: it can't see lethals that need buffs on minions, card draw, locations or spell combos,
so the real number is higher. Special minion effects can still surprise it.

## Decisions worth explaining

- **Generated cards are excluded from the opponent's deck.** Many cards create other cards.
  Training on those would teach the model cards that were never in the deck.
- **Rewind cards.** They restore an earlier game state, and the log re-creates both players by
  name instead of id, which crashes the parser. The recorder handles that and removes minions
  that belong to the undone future.
- **The decklist is checked against the game.** Cards left = decklist minus cards that left the
  deck. The game separately tells us how many are left. A test requires both to match.
- **Face-down cards still carry information.** The log shows which opening-hand slots the
  opponent kept and when every other card arrived. When such a card is finally played, we learn
  how long it was held, which says a lot about what similar cards in hand might be.

## Known limits

- HDT replays do not include my own decklist, so "cards left in my deck" needs a session folder.
- In the one match I compared that had two rewinds, the HDT replay showed the wrong enemy board
  while the original log was right.
- The opponent's deck is only partly visible: we see the cards they played, not all 30.

## Privacy

Logs contain other players' BattleTags. They are ignored by git, the CSV files use hashed ids,
and the test match has names and account ids replaced. Visual reports never include the opponent's
name.

The report font is Barlow, under the SIL Open Font License (`hscoach/assets/FONT-LICENSE.txt`).
