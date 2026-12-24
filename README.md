# hs-match-coach

Match analysis for Hearthstone, after the match and live. It reads the log files the game writes while you play,
rebuilds the match turn by turn, and turns your old matches into a dataset for predicting the
opponent's deck.

It never clicks, never plays, and never touches the game's memory or network traffic. It only
reads the text files the game writes. It only goes online when asked to: for card pictures and for new deck lists, see below.

![Match report: health of both players by turn, a missed lethal of 15 damage against 14 health, and the board at that moment](docs/report.png)

*A match I lost. On turn 9 the enemy had 14 health and I had 15 damage, but I used part of it on
minions. Reports are single HTML files that open in any browser.*

## Results in short

Every number comes from replaying old matches in order: a match only sees what was known before it. The ranges are 95%
intervals over whole matches.

| Question | Result |
|---|---|
| Of the cards the opponent shows next turn, how many were in the 10 guesses? (55 newest matches) | 75.7%; 53.1% without deck lists (+22.6 points, +16.9 to +28.4) |
| And if a saved list fits their deck to 90%? (38 matches) | 84%; knowing that list from the start would give 92% |
| Is the name of the deck right after 4 cards? | 61% of my 174 lists, each hidden and recognised again; 54% before the big collection |
| Is it clear by then how the deck wants to win? | 90%; always giving the most common answer: 63% |
| Did I miss a win I had on the board? | In 10 turns of 461 Standard matches in 2026, one of them in a match I lost |

What was tried and did not help is listed too, see "Tried and left out".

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

# the lists of Hearthstone-Decks.net, with permission: the file its owner sent me once, then the new decks once a day
python coach.py decks --import decks.json
python coach.py decks --update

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

The lists are not in this repository: they belong to the sites they come from. 175 of mine are copied by hand
from HSReplay.net, for personal use and with their written permission. Thanks!

**The big collection.** neon31, who runs [Hearthstone-Decks.net](https://hearthstone-decks.net/), sent me his deck codes with
their names for this project: 2,712 of them are Standard decks since July 2026. Thank you! As every list has a date, old matches
can be replayed with only the lists that were out before that match:

| Standard matches | Without lists | With the lists of that day | Difference |
|---|---|---|---|
| 1 Aug to 15 Dec 2026, 151 matches | 63.9% | 66.5% | +2.6 points (+0.5 to +4.8) |
| From 16 Dec 2026, 55 matches | 53.1% | 75.7% | +22.6 points (+16.9 to +28.4) |

They help most when my own matches know little: in the 13 matches between a new set and 16 December, 41% became 80%. With
over a thousand lists each one has to count less than a match I played, or they drown what I really meet. The weight 0.1 comes
from August to October, where 0.03 and 0.1 were equally good and 1 was no better than having no lists. Next to the lists I had
copied myself, the gain on the newest 42 matches is small (72.9% to 74.3%), too few matches to be sure.

`hscoach/site.py` fetches new decks as agreed with him: one check a day, a pause between pages, the program says who it is, and
when the site refuses it stops and does not look for another way in.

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
plays every turn as a film: both boards, my hand and the card that was played, with the result of each step
(who was hit, who left, what came). Arrows show who hit whom and for how much, solid for an
attack and dotted for a card effect; the amounts are the ones the game
logs, not guesses. Step through it with the arrow keys, or press Play match and it runs to the end. The card pictures come from
`data/art`, the page only points at them;
`coach.py art` brings the pictures of all cards in the saved matches and deck lists and names the ones that don't exist. 

**My plan** says what the deck was trying to do and whether it worked. The same turn means different things to different decks:
one that only hits the hero is late on turn 10, one with a quest to survive ten turns is just getting there. A deck is
recognised by the card it is built around (`hscoach/plans.py`). A few numbers of the match stand next to what is usual in my
own wins and losses with that plan, from 3 of each on. They compare and don't explain: a match that goes well also lasts
long enough to finish a quest.

**Who was ahead** sums up the match in three rows after every round: the race, cards in hand and the board.
In turns 6 to 9 the player with more cards won 64%, the one with fewer 36%. For the board in turns 3 to 5 it is less clear:
8 or more behind won 36%, but the interval goes from 25% to 49%.

**What decided it** names at most three turns, told with the end in mind: only turns that went the winner's way. One is the
turning point, after which the winner stayed ahead for good; nothing after it is listed. **Every turn** lists the whole match.

The idea is what players call the clock: in how many turns does a board kill the enemy hero, if nobody answers? At 20 health
each, my 11 attack needs 2 turns and their 4 attack needs 5, so they have to answer and I don't. The first version called
every big hit critical. Measured on 147 of my matches, the race says more than the size:

| A player who faced death within 3 turns and then | Won |
|---|---|
| made a big play that bought 2 turns or more | 58% (54% to 63%) |
| made a big play, but was still the slower one | 18% (8% to 30%) |
| made no big play and was still the slower one | 26% (18% to 32%) |

Big: 8+ damage, 4+ minions removed (or 3 at once), 10+ health gained, or 30+ attack and health added. From 4 turns on, an
answer made no difference. Two warnings: a player who can't answer is often losing already, so this doesn't prove that an
answer would have won, and the rule was found on these same matches. `coach.py race <Replays folder>` asks all saved matches.

Below the film are the notes worth a second look:

- **A better trade**: the same attackers in another order or at other targets, with everything that died still dead, no less
  damage to the hero and at least one more minion kept or killed. The page plays the better attacks and shows the board they leave.
  My real attacks run through the same rules first, and if the result is not exactly what the game logged, nothing is claimed.
  On 151 matches it could check 424 of 996 series of attacks and found 4 better trades. All 4 were checked by hand.
  The rest had cards whose text changes a fight, or an enemy secret in play.

- **Mana left over** while a card could be played. The game's own list of legal plays says what was possible.
  Cards that are often held on purpose are left out: a Rush minion with nothing to attack, a board clear.
- **A card stayed in my hand** although it would have slowed down a threat. Whether a card is an answer depends on the table, so
  the program plays it there: a clear, removal, freeze, Taunt or healing I could pay for, alone and aimed as well as possible,
  and counts the race again. A small Taunt wins a turn against small minions and nothing against big ones. 22 times in 151 matches.
- **More minions on a big board** although a clear was likely, whether or not it came.
- **Good order**: enemy minions removed before an effect that hits a random enemy.

`coach.py review` makes pages for the last 20 saved matches, with a list to pick from at the top.
Each note opens the film at the play it is about. "Where the health went" adds up all damage by the card that dealt it.

It asks instead of judging, for a reason. A win chance model on 970 matches (health, board, hand, turn)
was right 56% of the time on later matches, barely better than a coin, so it can't tell whether a play was a
mistake. `coach.py review --rate` puts notes of every
kind from many matches on one page, to be marked useful or not; the marks decide which kinds stay.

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
- **Kind of deck**: what the enemy most likely plays ("Chef Druid 86%"), from the names of the copied deck lists. Lists with
  the same name count together. On 36 matches where one kind fits clearly it was right 69% of the time after turn 1, 78%
  after turns 2 and 4, and 89% after turn 6; always saying the most common kind is right 58%. When a few cards were
  seen and no list has most of them, it says nothing. While `coach.py decks` runs, the deck code is enough: a new
  list gets the name of the most similar one when 70% of the cards are the same (right for 78 of 81 lists). Otherwise it asks
  for the title, which can be copied before or after the code.
- **Keep in mind** lists facts about the opponent, never a move: the chance of a board clear next
  turn (only when I have minions it can reach), what their board and Hero Power can hit me for (plus
  burn they may have, if their mana allows), and what a face-down secret can still be. A board clear is told apart from slower effects by its text. The
  chance comes from the cards they may have, how late it is, and who has more minions; see "Ideas
  about turns". It shows from 10%.
- **Turns to kill** in the same list: how many turns each board needs if nobody answers, shown once one side needs 3 or less.
  Only what lies on the table counts, which both players can see. It names the threat, not a move.
  Click it for the chance that my next draw is an answer (clear, removal, freeze, Taunt or healing).
- **Quests** of both sides with their progress and text, next to the other totals.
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

## Kinds of deck

Many decks share most of their cards, and one card, often a legendary, gives the deck its name and its way of playing. A
legendary that every deck of the class runs says nothing. `hscoach/kinds.py` finds the cards that set a kind apart: many lists
of this kind have them, few others do. Of the best such cards 36% are legendaries, while legendaries are 23% of all cards.

`coach.py decks --test` hides every copied list 100 times and recognises it from some of its cards. Lists that are 90% the same
are hidden together, because a near copy in the training part would make the test too easy. On my own 173 lists of 59 kinds, before the big collection:

| Lists of that kind it knew | 2 cards seen | 4 | 8 |
|---|---|---|---|
| 1 | 40% | 55% | 65% |
| 3 | 56% | 69% | 78% |
| 5 or more | 83% | 88% | 94% |
| All with at least one | 57% | 68% | 76% |
| ... one of the first two | 80% | 86% | 89% |

With the 1,263 newest lists of Hearthstone-Decks.net to learn from, my lists were named correctly in 61% of the tests after 4
cards instead of 54%, and in 69% instead of 63% after 8. Here a kind that no other list shows counts as wrong, so these numbers are lower than the
table. The site's lists of the last week went from 52% to 69%.

The two sources often name the same deck differently. The 120 lists that are in both say which names belong together: Aya Rogue
is Coin Rogue, Blood Death Knight is BBB Control Death Knight.

More lists help more than a better model. Eleven models were compared in repeated tests: single lists, whole kinds, a trained
classifier, mixes of them, extra weight for legendaries, and borrowing from decks of other classes with the same word in their
name (C'Thun, Herald). None names more decks correctly than the simplest one by more than the noise. The average of "one of these lists,
a few cards swapped" and "the kind as a whole" gives the same first answers but more honest chances, so that one is used.

What did help is the names. Some cards set a rule for the whole deck, and the text of the card then says what the deck is:
Timethief Rafaam, Azalina Soulsever (40 Health, 20 cards), Chef Neth'rek (only cards for 3 or less), and Mug'Zee, which gives
another Hero Power to a deck without spells than to one without minions. Three lists called "Herald Shaman" had no spells and are
Zee decks. Some names need two cards together: Irida Sinseeker with C'Thun is the Void version of the Demon Hunter deck, and
"Pure" (no Neutral cards) Paladins with Gnomish and Mekkatorque's Aura are Aura decks. After 4 cards the kind is right in 68% of
the tests instead of 64%, after 8 in 76% instead of 71%.

Some kinds are one deck in two versions. The test lists these twins with the few cards that make the difference, and the live
panel shows which card would settle it between the two most likely kinds. When such a card is shown it is right 82% of the time.
As a check from outside, the rules of [d0nkey.top](https://github.com/borisbabic/d0nkey.top) (AGPL-3.0, not
copied here), pointed out by neon31 of Hearthstone-Decks.net, split the same lists the same way in 90% of the cases.

`coach.py decks --plans` opens a page that asks what each kind wants: hit my hero, win with the board, outlast me or fulfil a
condition. The answers stay in `data/enemy_plans.json`. While playing, kinds that want the same add up, so the plan is
known earlier and more surely than the kind: decks that get mixed up mostly want the same thing.

A deck can win in two ways: Azalina Priest takes the board, and it can also outlast me. Such a deck gets two answers, the main
one first, and counts for both. The panel then shows both plans, and the chances can add up to more than 100%.

| Plan (my labels) | 2 cards seen | 4 | 8 |
|---|---|---|---|
| Hits my hero | 62% | 81% | 90% |
| Wins with the board | 90% | 92% | 93% |
| Outlasts me | 75% | 82% | 90% |
| Fulfils a condition | 75% | 91% | 96% |
| All | 83% | 89% | 93% |

39 of the 60 kinds win with the board, so always saying that is right 64% of the time; the rows matter more than the last line.
For a kind of deck that no list knows the plan can't be read from its cards yet. Hiding whole kinds, the best model was right 77%
against 65% for always saying "board", but found only 40% of the decks with a condition. So nothing is shown for those.

## Deck against deck

`coach.py decks --matchups` puts any two decks next to each other, and every match page has the same for that match. The facts
come from the card texts (`hscoach/deck_text.py`): starting Health, clears, removal, Taunt, healing, damage from the hand. My own
matches turn some of them into turns: in the 7 matches I lost to decks that hit my hero, the last 10 damage took them 2 turns, so
the 40 Health of Azalina Soulsever buy about that much. `coach.py race` fills the record from old replays.

| Check | Result |
|---|---|
| Damage cards in the text against damage those cards did per turn, 110 matches | correlation 0.36 |
| Chance to have drawn a clear by turn 7: said 49%, 68%, 90% | seen in 24%, 47%, 62%; an unplayed one in hand stays unseen |
| Does a score from the texts say who wins? 38 published statements | right 34% to 61%; naming the generally stronger deck: 68% |

Some decks don't care about my Health: Timethief Rafaam destroys my hero, a finished quest changes the match. For those the match
page tells the time I had: on which turn it came, how much damage I did until then, and when it came in other matches of mine.

So the page describes and names no favourite. The statements came from the
[Data Reaper Reports](https://www.vicioussyndicate.com/vs-data-reaper-report-363/) and [HS Pulse](https://hspulse.net/hs) and were
only used for this check.

## Tried and left out

- **Completing half-seen decks** from similar ones before guessing. On the matches used for choosing it was worth +2.4 points in the
  top 10 (+1.3 to +3.6). On later matches: +0.6 (-0.7 to +1.8) for August to 15 December, +4.5 (+1.9 to +7.3) since then, +0.4 in Wild.
  With my copied deck lists it adds nothing (0.0 on 29 matches), and I use those, so it stays out.
- **Ranking the guesses with a trained model** (mana, card type, timing per card): +1 point at best, inside the noise.
- **Attacks left unused** at the end of a turn: 59 of 1,625 turns, nearly all for 3 damage or less.
- **Things guides warn about that made no difference in my matches**: mana left over, a skipped Hero Power, the turn the Coin is
  played, more or fewer cards in the deck. The notes about left-over mana stay, because they only ask.
- **A win chance from the race, hand, health and board**: right 58% of the time, still too weak to judge a play.
- **Attacking minions instead of the hero while they threaten to kill me**: of 122 turns where I left a threat standing I hit
  the hero in 8, so there was no habit to point out.
- **When a quest will be done**, from its pace so far: 143 guesses, 24% right within a turn. Only the progress is shown.

- **Swapped cards, judged by the kind of deck.** Players change a few cards of a list. The model asks how common an unknown card is
  in the class; asking how common it is in that kind of deck looked better on hidden lists (71.6% to 73.0% when at least a fifth of the
  cards differ). On real matches it was +0.4 points on the 55 newest (-0.9 to +1.7) and +0.3 on the 151 before them.
- **One copy or two.** A card that is in the deck twice should come sooner. Counting single copies as 85% to 40% of a pair never helped.
- **Timing of each card, not only of its mana cost.** The best of 24 settings gained 1.0 point on the matches it was chosen on (+0.1 to
  +2.0), then +0.6 on 195 untouched matches (-0.2 to +1.4) and nothing on the 55 newest. That is how a lucky setting looks.

**How much is left?** With the best fitting list known from the start, the 10 guesses would hold 92% of the next cards. The model reaches
84% on the same matches. The rest is mostly luck of the draw, so more tuning has little to win.
