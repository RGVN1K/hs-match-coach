# hs-match-coach

Match analysis for Hearthstone, after the match and live. It reads the log files the game writes while you play,
rebuilds the match turn by turn, and turns your old matches into a dataset for predicting the
opponent's deck.

It never clicks, never plays, and never touches the game's memory or network traffic. It only
reads the text files the game writes. The one thing it downloads is card pictures, see below.

![Match report: health of both players by turn, a missed lethal of 15 damage against 14 health, and the board at that moment](docs/report.png)

*A match I lost. On turn 9 the enemy had 14 health and I had 15 damage, but I used part of it on
minions. Reports are single HTML files that open in any browser.*

## What works today

| Step | Status |
|---|---|
| 1. Rebuild a match: hand, boards, mana, cards left in my deck, every action | done |
| 1b. Mulligan choices of both players; when each enemy hand card arrived | done |
| 2. Predict the opponent's next cards, and say when the deck is unknown | done, measured below |
| 3. Find turns where I could have won but did not (missed lethal) | done |
| 4. Live panels above the game: my deck, what is known about the enemy hand, next-turn guesses, cards played by both sides, running totals, every finished match saved | done |
| 5. After the match, a review page with the turns worth a second look | done, see "Match review" |

## Usage

```bash
pip install -r requirements.txt

# the last match of a play session (a folder inside Hearthstone/Logs)
python coach.py report "D:/Games/Battlenet/Hearthstone/Logs/Hearthstone_2026_11_04_16_40_03"

# one match saved by Hearthstone Deck Tracker
python coach.py report "path/to/match.hdtreplay"

# the same as a visual page, like the picture above
python coach.py report "path/to/match.hdtreplay" --html reports/match.html

# the review of the last match the live panels saved, in the browser (--game 2: the one before)
python coach.py review

# every saved match -> matches.csv, opponent_cards.csv and mulligans.csv in data/
python coach.py dataset "%APPDATA%/HearthstoneDeckTracker/Replays"

# popular deck lists as extra knowledge: run this, then copy deck codes one after another
python coach.py decks

# how good are the deck guesses?
python coach.py evaluate

# turns where I had lethal and missed it, over all saved matches
python coach.py lethal "%APPDATA%/HearthstoneDeckTracker/Replays"

# one row per enemy turn of all matches, and which ideas about board clears hold up
python coach.py turns "%APPDATA%/HearthstoneDeckTracker/Replays"

# is the true secret ever crossed out? Checked on all matches
python coach.py secrets "%APPDATA%/HearthstoneDeckTracker/Replays"

# panels above the running game (the folder is remembered after the first time)
python coach.py live "D:/Games/Battlenet/Hearthstone/Logs"

pytest
```

Once `data/` exists, `report` also shows the best guesses for the opponent's next turn.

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
- `decklists.py` reads deck codes and uses them as extra hypotheses
- `evaluate.py` measures the guesses
- `live.py` follows a running match, `effects.py` reads card text, `counters.py` keeps running
  totals, `overlay.py` draws the panels, `archive.py` saves finished matches
- `lethal.py` finds the most damage I could do; `scan.py` runs it over all matches

## Can we predict the opponent's deck?

Each past opponent of the same class is a hypothesis: "this one plays the same deck". Cards seen
now make some hypotheses more believable (Bayes' rule), recent matches count more, and a card's
score is the total belief in the past decks that contain it. The score is then multiplied by
timing: how often a card of that mana cost, if it comes at all, comes on that turn.

The question: of the new cards the opponent shows **next turn**, how many were in the top 10?

| Method | Standard, Aug-Dec 2026 (151 matches) | Wild, Sep 2024-Apr 2025 (221 matches) |
|---|---|---|
| Most common cards of the class | 51.8% | 20.9% |
| Copy the most similar past deck | 59.2% | 28.5% |
| Bayes (first version) | 60.9% | 31.7% |
| **Bayes + timing** | **63.9%** | **32.5%** |
| Ceiling: cards ever seen from that class before | 87% | 62% |

- In Standard, timing adds 3.0 points (paired 95% interval 1.7 to 4.3). In Wild the gain is 0.8
  points and could be zero (-0.1 to 1.8).
- Wild is much harder: far more cards are legal, and 38% of what came had never been seen before.

**Knowing when it does not know.** An extra hypothesis says "this deck is like none I have met".
It did not make the guesses better, but it shows when not to trust them:

| | Deck recognised | Not recognised |
|---|---|---|
| Standard | 67% | 31% |
| Wild | 40% | 12% |

### Deck lists as extra knowledge

A deck I never met can't be guessed, and I only ever see part of an opponent's deck. A deck code has
all the cards, so each list in `data/decks.txt` becomes one more hypothesis.

How much could that help? I simulated it on June-July 2026: for each match, the model also got decks
of the same class that I met in other matches during the next 45 days. Two extra decks gave +3.0
points, five +4.6, ten +5.1. Counting a list as one match of today worked best. This is an optimistic
stand-in, because those decks come from my own later opponents. The real effect is measured by
`evaluate` on matches played after the lists were added: on the first 29 such matches, 51.0% without
the lists and 70.0% with them (+18.9 points, interval +13 to +26). A list counts only from the moment
`decks.txt` was saved, so no test match can know a list from its own future.

A list only helps against the deck it describes. Where one fitted at least 90% of the cards seen, the hit rate
was 84% (59% without lists, 17 matches); where none fitted 70%, the lists changed almost nothing (6 matches).
So `decks` and `evaluate` name the recent opponents whose deck no list knows, and the cards to look for.

The lists are not in this repository: they belong to the sites they come from. Mine are copied by hand
from HSReplay.net, for personal use and with their written permission. Thanks!

### Ideas about turns

A match gives one result but about nine enemy turns, so `turns.py` writes one row per enemy turn and
`study.py` asks the questions: does the board clear warning beat always saying the average, and do
ideas from play (who is ahead, cards held for long, unused mana) improve it? Each idea is compared
with the same model without it, always predicting later matches from earlier ones. The rule was fixed
before the results: it is added only when the whole 95% interval is on the better side. Otherwise it
is closed.

First round, 799 matches and 4,875 enemy turns with minions on my board (Brier score, below 0 = better):

| Idea | Change | 95% interval | |
|---|---|---|---|
| The side with more minions doesn't clear | -0.0028 | -0.0040 to -0.0015 | added |
| The same with attack + health | -0.0028 | -0.0041 to -0.0016 | says the same thing, not needed twice |
| Cards held for 3+ turns | -0.0002 | -0.0009 to +0.0006 | closed |
| Unused mana | -0.0001 | -0.0004 to +0.0002 | closed |
| Timing by mana instead of turn (extra mana) | +0.3 points in top 10 | -1.3 to +1.9 | closed |

Opponents cleared in 22% of their turns when I was three or more minions ahead, and in 6% when I was
not ahead. Most of that is about big boards: "how many minions I have" does almost as well, and with one to three minions being ahead made no
difference. An earlier try on 137 matches had rejected board size; that was too few to tell.
Held cards look convincing in a plain table (3% to 17%), but the game simply gets later.

### How the test stays honest

- Only matches older than the one being predicted are used.
- Every choice was made on June-July 2026. The Standard test period had scored the first version
  once before; nothing was tuned on it. The Wild matches were untouched until the model was final.
- `evaluate` also scores matches played after 16 December 2026, once there are 50 of them.
- One bug was fixed after these results were first measured: 23 cards share a name with a hero
  portrait that costs 0, and the timing model used that cost. It moved Standard from 63.7% to 63.9%.
- Cards that come as part of a package are not scored. Intervals resample whole matches, because
  turns of one match are not independent.
- Raw scores were overconfident: cards scored around 85% appeared 41% of the time. They are
  calibrated before they are shown. Above 10% they are still slightly high (12% said, 10% real).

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

## Match review

When a match ends, the live view writes a page to `data/reviews/` and the panel offers to open it. It
lists the turns worth a second look:

- **Mana left over** while a card could be played. The game's own list of legal plays says what was possible.
  Cards that are often held on purpose are left out: a Rush minion with nothing to attack, a board clear.
- **More minions on a big board** although a clear was likely, whether or not it came.
- **Good order**: enemy minions removed before an effect that hits a random enemy.
- **Big swings** in health and board.

It asks instead of judging, for a reason. A win chance model on 970 matches (health, board, hand, turn)
was right 56% of the time on later matches, barely better than a coin, so it can't tell whether a play was a
mistake. Each note can be marked useful or not; the marks decide which kinds of notes stay.

## Live panels

![Two small panels: how long each enemy card has been held, next-turn guesses with one card opened to read, what both sides played, and the cards left in my deck](docs/live.png)

The panels are ordinary windows that float above the game. The program reads the log as it grows.

- **Card text is used to narrow down hidden cards.** When an effect puts a card in the enemy's hand,
  the text of the card that did it says where it came from: "Copy a card in your opponent's deck"
  means it is one of mine. `effects.py` tells apart copies from my deck or hand, stolen cards,
  discovered, random and fixed ones.
- **Only public information is shown.** The log sometimes still knows what a face-down card is, for
  example a stolen card that I revealed earlier. No player could know which one it is, so the panels
  don't say. A test guards this.
- **Numbers on the enemy's cards** show how many turns each one has been held; an orange frame means
  that an effect made it. The places come from screenshots and scale with the window height. The
  mouse passes through them. `--no-marks` turns them off.
- **Played cards** of both sides. Grey ones did not start in the deck. Using a location again or
  replaying a card after a rewind does not count twice. A face-down secret stays unnamed.
- **Game modes.** Arena, Tavern Brawl and Practice don't use normal decks. Those matches are followed
  in the panels (hand, played cards, totals) but make no deck guesses and are never saved, so they
  can't teach the model wrong decks. My own deck is not shown there, because the game only logs
  decks of Ranked and Casual. The guesses learn from Ranked only.
- **Card pictures** sit behind each card name, and the whole card appears beside the panel while the
  mouse is over a name. They come from [HearthstoneJSON](https://hearthstonejson.com/), which
  HearthSim offers for free use, and are downloaded once into `data/art`, never published: the
  pictures belong to Blizzard. This is the only thing the program does online; `--no-art` turns it off.
- **What can this card draw?** Cards in my hand that take something from my deck are listed on top. A
  click dims everything in the deck list that they can't get and shows the chance for the rest. It
  works for cards in the deck list too. The rule comes from the card's text ("Draw a spell that costs
  (5) or more"); a text that isn't fully understood is left out instead of guessed. In real
  matches, 95 of 99 cards really drawn fit the rule.
- **Keep in mind** lists facts about the opponent, never a move: the chance of a board clear next
  turn (only when I have minions it can reach), what their board and Hero Power can hit me for (plus
  burn they may have, if their mana allows), and what a face-down secret can still be. A board clear is told apart from slower effects by its text. The
  chance comes from the cards they may have, how late it is, and who has more minions; see "Ideas
  about turns". It shows from 10%.
- **Secrets** are crossed out one by one. The game shows the class of a face-down secret, and every
  secret must go off when its condition is met: I attack their hero and they gain no Armor, so it is
  not Ice Barrier. Click for what is left and why the others are out. When it isn't clear that a secret had
  to go off (full board, another secret went off first), it stays on the list. `coach.py secrets`
  checks this on real matches, read from both sides. In 1,013 matches 468 secrets were shown in the
  end: the true one was never crossed out, and all 363 that went off and have a rule did so when the rule
  said so. The first run had found one mistake: Evasion, crossed out by the blow that killed the hero.
- **Closest deck list** names the saved list that fits the cards shown so far, once three cards are known
  and at least 70% fit. A click shows which of its cards have not appeared yet.
- **Azalina** fills half of the opponent's deck with copies of random cards from mine, and the game
  shows her before turn 1. The panel says so and lets those cards into the guesses. It does not say
  which cards in their hand are copies: only the log knows that, the screen doesn't.
- **Running totals** appear when a card in my deck, or one the enemy showed, depends on them: Heralds,
  Imbues, Rafaams (and which are still missing), cards played for 2 Mana, dead minions with a
  Deathrattle, completed Rituals, the size of the next Void Soul and others, for both players. Every
  collectible Standard card was searched for text that depends on the match so far. Where the game logs the number itself, it is read, not counted. The counted ones were
  compared with the number the game prints on the card in my hand: 1,454 comparisons in 88 matches,
  no difference.
- **Finished matches are saved** to `data/saved/`, with my deck list, and the guesses learn from them
  at once. The game deletes its logs after a few sessions, so at the start the program also picks up
  finished matches that were missed. BattleTags are replaced before anything is written, and a match
  that HDT saved too is counted once. `--no-save` turns it off.
- **No play advice during a match.** The panels track and estimate, the way you could with pen and
  paper. Lethal search is switched off live.
- **Live equals afterwards.** Tests cut a real log into random pieces, feed them one by one, and
  require the same events and boards as reading the finished file.

Run the game in windowed or borderless mode. The panels stick to the game window: they move and
scale with it and hide while another window covers it. They are locked in place; open the padlock
in a title to drag them. Click a title to fold a panel. Click a card name to read its cost, stats
and text, and again to close it; the numbers are the printed ones, without buffs. `--zoom 1.5` sets a fixed size.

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
