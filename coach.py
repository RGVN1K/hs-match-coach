"""Command line entry point.

python coach.py report  <replay file | session folder> [--game N] [--save FILE | --html FILE]
python coach.py review  [--game N]                      the last match (N = 2: the one before) in the browser
python coach.py review  --rate                          notes from many matches on one page, to rate them
python coach.py art                                    the pictures of all cards in my matches and deck lists
python coach.py dataset [HDT Replays folder] [--out data]
python coach.py evaluate [--data data]
python coach.py lethal  [HDT Replays folder] [--out data]
python coach.py turns   <HDT Replays folder> [--out data]
python coach.py secrets [HDT Replays folder] [--out data]
python coach.py race    [HDT Replays folder] [--out data]     who kills whom first, asked to all matches
python coach.py live    [Hearthstone Logs folder]        panels above the running game
"""
import argparse
import sys
from pathlib import Path

from hscoach import dataset, decklists, evaluate, predict, scan, sources, study, turns
from hscoach.match import MatchError, parse
from hscoach.report import guess_by_turn, render
from hscoach.visual import render_html


def live(args):
    from hscoach.live import Guesser, LiveMatch, LogTail, deck_finder
    from hscoach.archive import Archive
    from hscoach.overlay import Overlay, Settings
    settings = Settings("overlay.json")
    if args.path:
        settings["logs"] = args.path
    if args.zoom:
        settings["size"] = args.zoom
    default = Path("C:/Program Files (x86)/Hearthstone/Logs")
    folder = Path(settings["logs"] or default)
    if not folder.is_dir():
        sys.exit(f"No Logs folder at {folder}.\nGive it once: python coach.py live \"D:/.../Hearthstone/Logs\"")
    settings["logs"] = str(folder)
    settings.save()
    tail = LogTail(folder)
    print("Loading cards and past decks...", flush=True)
    archive = None if args.no_save else Archive(args.data)
    if archive:
        old = archive.catch_up(folder)
        if old:
            print(f"Saved {len(old)} finished matches that were only in the game's own logs.", flush=True)
    art = None
    if not args.no_art:
        from hscoach.art import Art
        art = Art(Path(args.data) / "art")
        if not art.ok:
            print("Card pictures need Pillow:  python -m pip install pillow   (or use --no-art)", flush=True)
    overlay = Overlay(tail, LiveMatch(deck_finder(tail)), Guesser(args.data), settings, args.always,
                      not args.no_marks, archive, art)
    print("Ready. The panels appear when the game is the window in front.\n"
          "Close them with the x in a title, or Ctrl+C here. Nothing to see? Try --always.", flush=True)
    try:
        overlay.run()
    except KeyboardInterrupt:
        pass


def pictures_for(data_dir, ids, again=False):
    """Bring the card pictures a page needs and say honestly which ones don't exist."""
    from hscoach.art import Art
    from hscoach.cards import card_name
    left = Art(Path(data_dir) / "art", background=False).fetch_all("card", ids, print, again)
    if left:
        names = sorted({card_name(c) for c in left})
        print(f"{len(ids) - len(left)} of {len(ids)} card pictures are here. Shown by name only: "
              + ", ".join(names[:15]) + (f" and {len(names) - 15} more" if len(names) > 15 else ""))
    else:
        print(f"All {len(ids)} card pictures are here.")


def main():
    ap = argparse.ArgumentParser(description="Post-match Hearthstone analysis")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("report", help="turn-by-turn report of one match")
    r.add_argument("path")
    r.add_argument("--game", type=int, default=-1,
                   help="which match of a session folder (1 = first, default = last)")
    r.add_argument("--save", help="write to a file instead of the screen")
    r.add_argument("--html", metavar="FILE", help="write a visual report you can open in a browser")
    r.add_argument("--data", default="data",
                   help="folder made by `dataset`; adds deck guesses when it exists")
    w = sub.add_parser("review", help="open the review of a match the live view saved")
    w.add_argument("path", nargs="?", help="a replay file; left out: the matches saved in data/")
    w.add_argument("--game", type=int, default=1, help="1 = the last saved match, 2 = the one before, ...")
    w.add_argument("--data", default="data")
    w.add_argument("--last", type=int, default=20, help="how many matches to pick from on the page (default 20)")
    w.add_argument("--rate", action="store_true", help="one page with notes from many matches, to say which ones help")
    w.add_argument("--no-art", action="store_true", help="no card pictures, never go online")
    w.add_argument("--no-open", action="store_true", help="only write the page")
    v = sub.add_parser("live", help="show the live panels above the game")
    v.add_argument("path", nargs="?", help="the game's Logs folder; remembered after the first time")
    v.add_argument("--data", default="data")
    v.add_argument("--zoom", type=float, help="panel size, e.g. 1.5; chosen from your screen when left out")
    v.add_argument("--always", action="store_true", help="stay visible when another window is in front")
    v.add_argument("--no-save", action="store_true", help="don't keep finished matches in the data folder")
    v.add_argument("--no-art", action="store_true", help="no card pictures (the only thing that goes online)")
    v.add_argument("--no-marks", action="store_true", help="no numbers on the enemy's cards")
    c = sub.add_parser("decks", help="collect deck codes: copy them while this runs")
    c.add_argument("--data", default="data")
    c.add_argument("--list", action="store_true", help="only show what is there")
    c.add_argument("--test", action="store_true", help="how reliably each kind of deck is recognised, and where more lists help")
    c.add_argument("--plans", action="store_true", help="a page that asks what each kind of deck wants")
    c.add_argument("--update", action="store_true", help="fetch the newest decks of Hearthstone-Decks.net, at most once a day")
    c.add_argument("--import", dest="file", help="add the file with all decks that the owner of the site sent")
    c.add_argument("--matchups", action="store_true", help="a page that puts any two decks next to each other")
    k = sub.add_parser("lethal", help="find missed lethals in all saved replays")
    k.add_argument("path", nargs="?", help="left out: the usual folder of Hearthstone Deck Tracker")
    k.add_argument("--out", default="data")
    k.add_argument("--workers", type=int)
    e = sub.add_parser("evaluate", help="measure how good the deck guesses are")
    e.add_argument("--data", default="data")
    d = sub.add_parser("dataset", help="build CSV files from all saved replays")
    d.add_argument("path", nargs="?", help="left out: the usual folder of Hearthstone Deck Tracker")
    d.add_argument("--out", default="data")
    d.add_argument("--workers", type=int)
    t = sub.add_parser("turns", help="one row per enemy turn of all replays, and what they teach")
    t.add_argument("path", nargs="?", help="leave out to only repeat the questions on the last table")
    t.add_argument("--out", default="data")
    t.add_argument("--workers", type=int)
    a = sub.add_parser("art", help="download the pictures of every card in the saved matches and deck lists")
    a.add_argument("--data", default="data")
    x = sub.add_parser("secrets", help="check the secret elimination on all saved replays")
    x.add_argument("path", nargs="?", help="left out: the usual folder of Hearthstone Deck Tracker")
    x.add_argument("--out", default="data")
    x.add_argument("--workers", type=int)
    y = sub.add_parser("race", help="does it matter who kills whom first? asked to all saved replays")
    y.add_argument("path", nargs="?", help="left out: the usual folder of Hearthstone Deck Tracker")
    y.add_argument("--out", default="data")
    y.add_argument("--workers", type=int)
    args = ap.parse_args()

    if args.cmd == "live":
        return live(args)

    if args.cmd == "decks" and args.test:
        from hscoach import kinds
        print(kinds.report(decklists.DeckFile(args.data).load(), kinds.load_plans(args.data)))
        return

    if args.cmd == "decks" and (args.update or args.file):
        from hscoach import site
        if args.file:
            good, new = site.import_file(args.data, args.file)
            print(f"{good} decks read, {new} of them new.")
        if args.update:
            site.update(args.data, lambda text: print(text, flush=True))
        lists = decklists.DeckFile(args.data).load()
        print(f"{len(lists)} lists in use: {sum(not d.site for d in lists)} of mine, {sum(d.site for d in lists)} of Hearthstone-Decks.net.")
        return

    if args.cmd == "decks" and args.matchups:
        from hscoach import matchup
        import webbrowser
        path, n, ids = matchup.save_page(args.data, decklists.DeckFile(args.data).load())
        pictures_for(args.data, ids)
        print(f"{n} kinds of deck: {path}")
        webbrowser.open(path.resolve().as_uri())
        return

    if args.cmd == "decks" and args.plans:
        from hscoach import kinds
        import webbrowser
        path, n, ids = kinds.save_plan_page(args.data, decklists.DeckFile(args.data).load())
        pictures_for(args.data, ids)
        print(f"{n} kinds of deck: {path}")
        webbrowser.open(path.resolve().as_uri())
        print("Pick the plans, press \"Copy my answers\" while this runs, and they are saved here. Ctrl+C when done.", flush=True)

        def take(text):
            found = kinds.read_plans(text)
            if found:
                print(f"  saved    {len(found)} plans, {len(kinds.save_plans(args.data, found))} in all", flush=True)
        try:
            decklists.watch(args.data, take=take)
        except KeyboardInterrupt:
            pass
        return

    if args.cmd == "decks":
        print(decklists.overview(args.data))
        if not args.list:
            print("\nNow copy deck codes, one after another. Each one is added by itself. Ctrl+C when done.\n"
                  "The code is enough: it holds all cards, and the name comes from the most similar list.\n"
                  "When no list is similar I say so. Then copy the title of the deck as well.")
            try:
                decklists.watch(args.data, lambda text: print(text, flush=True))
            except KeyboardInterrupt:
                print("\n" + decklists.overview(args.data))
        return

    if args.cmd == "lethal":
        print(scan.run(args.path, args.out, args.workers))
        return

    if args.cmd == "race":
        from hscoach import race_study
        text = race_study.run(args.path, args.out, args.workers)
        if Path(args.out).exists():
            (Path(args.out) / "race_report.txt").write_text(text, encoding="utf-8")
        print(text)
        return

    if args.cmd == "art":
        from hscoach.cards import _by_name
        from hscoach.visual import card_ids
        ids = set()
        for file in sorted((Path(args.data) / "saved").glob("*.zip")):
            try:
                ids |= card_ids(parse(sources.read_replay(file)))
            except (MatchError, OSError, KeyError):
                continue
        names = {c for d in decklists.DeckFile(args.data).load() for c in d.cards}
        ids |= {_by_name()[n].card_id for n in names if n in _by_name()}
        pictures_for(args.data, ids, again=True)
        return

    if args.cmd == "review":
        from hscoach.visual import card_ids, have_review, knowledge, review_list, save_rating_page, save_review
        import webbrowser
        saved = sorted((Path(args.data) / "saved").glob("*.zip"))
        if args.rate:
            def newest():
                for file in reversed(saved):
                    try:
                        m = parse(sources.read_replay(file))
                    except (MatchError, OSError, KeyError):
                        continue
                    if m.game_type == "RANKED":
                        yield m
            print("Reading the saved matches...", flush=True)
            page, n, pictures = save_rating_page(newest(), args.data)
            if not n:
                sys.exit(f"No notes yet: {len(saved)} saved matches in {args.data}/saved.")
            if not args.no_art:
                pictures_for(args.data, pictures)
            print(f"{n} notes to rate: {page}")
            if not args.no_open:
                webbrowser.open(page.resolve().as_uri())
            return
        if not args.path and not 1 <= args.game <= len(saved):
            sys.exit(f"{len(saved)} saved matches in {args.data}/saved. Give a replay file, or play one with `live` on.")
        # The asked match and the last ones, so that the page can lead from one to the next.
        files = [Path(args.path)] if args.path else [saved[-args.game]]
        files += [f for f in reversed(saved[-args.last:]) if f not in files]
        page, ids = None, set()
        todo = [f for f in files if not have_review(args.data, f.name)]
        if len(todo) > 1:
            print(f"Making {len(todo)} match pages (only the first time and after an update)...", flush=True)
        for f in files:
            done = have_review(args.data, f.name)
            if not done:
                try:
                    match = parse(sources.read_replay(f))
                    done = save_review(match, args.data, f.name)
                    ids |= card_ids(match, knowledge(match, args.data)[0])
                except (MatchError, OSError, KeyError) as e:
                    if f is files[0]:
                        sys.exit(f"Could not read that match: {e}")
                    print(f"  left out {f.name}: {e}")
                    continue
            page = page or done
        if ids and not args.no_art:
            pictures_for(args.data, ids)
        print(f"Saved to {page}. {len(review_list(args.data))} matches to pick from at the top of the page.")
        if not args.no_open:
            webbrowser.open(page.resolve().as_uri())
        return

    if args.cmd == "secrets":
        from hscoach import secret_check
        try:
            text = secret_check.run(args.path, args.out, args.workers)
        except FileNotFoundError as e:
            sys.exit(str(e))
        if Path(args.out).is_dir():
            (Path(args.out) / "secrets_report.txt").write_text(text, encoding="utf-8")
        print(text)
        return

    if args.cmd == "turns":
        if not (Path(args.out) / "matches.csv").exists():
            sys.exit(f"No data in {args.out}/ yet. Run `python coach.py dataset ...` first.")
        if args.path:
            try:
                total, used, n, errors = turns.build(args.path, args.out, args.workers)
            except FileNotFoundError as e:
                sys.exit(str(e))
            print(f"{n} enemy turns from {used} of {total} matches written to {args.out}/turns.csv")
            for reason, k in sorted(errors.items(), key=lambda x: -x[1]):
                print(f"  skipped {k}: {reason}")
        elif not (Path(args.out) / "turns.csv").exists():
            sys.exit("No turns.csv yet. Give the replays folder once.")
        print("Asking the questions (a minute or two)...\n", flush=True)
        text = study.run(args.out)
        (Path(args.out) / "turns_report.txt").write_text(text, encoding="utf-8")
        print(text)
        return

    if args.cmd == "evaluate":
        if not (Path(args.data) / "matches.csv").exists():
            sys.exit(f"No data in {args.data}/ yet. Run `python coach.py dataset ...` first.")
        print(evaluate.run(args.data))
        return

    if args.cmd == "dataset":
        total, ok, errors = dataset.build(args.path, args.out, args.workers)
        print(f"{ok} of {total} replays written to {args.out}/")
        for reason, n in sorted(errors.items(), key=lambda x: -x[1]):
            print(f"  skipped {n}: {reason}")
        return

    try:
        games = sources.load(args.path)
        raw = games[args.game - 1 if args.game > 0 else args.game]
        match, guesses = parse(raw), None
        # Guesses are learned from ranked Standard games, so only show them there.
        if ((Path(args.data) / "matches.csv").exists()
                and (match.format, match.game_type) == ("STANDARD", "RANKED")):
            past = predict.load_decks(args.data)
            lists = decklists.as_past_decks(decklists.DeckFile(args.data).load(), "STANDARD", past)
            guesses = guess_by_turn(match, past, lists=lists)
        if args.html:
            Path(args.html).parent.mkdir(parents=True, exist_ok=True)
            Path(args.html).write_text(render_html(match, guesses), encoding="utf-8")
            print(f"Saved to {args.html}")
            return
        text = render(match, guesses)
    except (MatchError, FileNotFoundError, IndexError) as e:
        sys.exit(f"Could not read that match: {e}")
    if args.save:
        Path(args.save).write_text(text, encoding="utf-8")
        print(f"Saved to {args.save}")
    else:
        sys.stdout.reconfigure(encoding="utf-8")   # card names break the default Windows codepage
        print(text)


if __name__ == "__main__":
    try:
        main()
    except FileNotFoundError as problem:        # a wrong folder: one clear line instead of a page of code
        sys.exit(str(problem))
