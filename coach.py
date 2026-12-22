"""Command line entry point.

python coach.py report  <replay file | session folder> [--game N] [--save FILE | --html FILE]
python coach.py review  [--game N]                      the last match (N = 2: the one before) in the browser
python coach.py dataset <HDT Replays folder> [--out data]
python coach.py evaluate [--data data]
python coach.py lethal  <HDT Replays folder> [--out data]
python coach.py turns   <HDT Replays folder> [--out data]
python coach.py secrets <HDT Replays folder> [--out data]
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
    k = sub.add_parser("lethal", help="find missed lethals in all saved replays")
    k.add_argument("path")
    k.add_argument("--out", default="data")
    k.add_argument("--workers", type=int)
    e = sub.add_parser("evaluate", help="measure how good the deck guesses are")
    e.add_argument("--data", default="data")
    d = sub.add_parser("dataset", help="build CSV files from all saved replays")
    d.add_argument("path")
    d.add_argument("--out", default="data")
    d.add_argument("--workers", type=int)
    t = sub.add_parser("turns", help="one row per enemy turn of all replays, and what they teach")
    t.add_argument("path", nargs="?", help="leave out to only repeat the questions on the last table")
    t.add_argument("--out", default="data")
    t.add_argument("--workers", type=int)
    x = sub.add_parser("secrets", help="check the secret elimination on all saved replays")
    x.add_argument("path")
    x.add_argument("--out", default="data")
    x.add_argument("--workers", type=int)
    args = ap.parse_args()

    if args.cmd == "live":
        return live(args)

    if args.cmd == "decks":
        print(decklists.overview(args.data))
        if not args.list:
            print("\nNow copy deck codes, one after another. Each one is added by itself. Ctrl+C when done.")
            try:
                decklists.watch(args.data, lambda text: print(text, flush=True))
            except KeyboardInterrupt:
                print("\n" + decklists.overview(args.data))
        return

    if args.cmd == "lethal":
        print(scan.run(args.path, args.out, args.workers))
        return

    if args.cmd == "review":
        from hscoach.visual import save_review
        import webbrowser
        saved = sorted((Path(args.data) / "saved").glob("*.zip"))
        if not args.path and not 1 <= args.game <= len(saved):
            sys.exit(f"{len(saved)} saved matches in {args.data}/saved. Give a replay file, or play one with `live` on.")
        try:
            page = save_review(parse(sources.read_replay(args.path or saved[-args.game])), args.data)
        except (MatchError, OSError, KeyError) as e:
            sys.exit(f"Could not read that match: {e}")
        print(f"Saved to {page}")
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
    main()
