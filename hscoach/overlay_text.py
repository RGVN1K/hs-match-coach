"""Longer texts for the panels. Apart from overlay.py because that one needs a screen."""
from .cards import describe


def secret_detail(secret):
    """What a face-down secret can still be, and why the others can't."""
    left, why = secret["possible"], {}
    for name, reason in sorted(secret["out"].items()):
        why.setdefault(reason, []).append(name)
    if not left:
        text = "None of this class's secrets fits what happened. It may have been made by another card."
    elif len(left) <= 4:
        text = " ".join(f"{n}: {describe(n)[1].removeprefix('Secret: ')}" for n in left)
    else:
        text = "Can be: " + ", ".join(left) + "."
    if why:
        text += " Ruled out: " + "; ".join(f"{', '.join(names)} ({reason})" for reason, names in why.items()) + "."
    return text


def race_row(race, answers=None):
    """(what stands on the right, the longer text, is it a warning) or None while nobody threatens anything.

    Counted from the table both players see. It says what is threatened, never what to do about it."""
    from .race import NEVER, THREAT, turns
    mine, theirs = race
    if min(mine, theirs) > THREAT or not mine or not theirs:
        return None
    draw = ""
    if theirs <= THREAT and answers and answers[1]:
        draw = (f" Still in my deck: {answers[0]} of {answers[1]} cards clear, remove, freeze, heal or have Taunt; "
                f"the next draw is one of them {answers[2]:.0%} of the time.")
    short = lambda n: "-" if n >= NEVER else str(n)
    say = lambda who, whom, n: f"{who} have nothing on board that threatens {whom}" if n >= NEVER else f"{who} need {turns(n)} to kill {whom}"
    return (f"me {short(mine)}, they {short(theirs)}",
            f"With what is on the table, if nobody answers: {say('I', 'them', mine)}, {say('they', 'me', theirs)}. "
            "Taunts, weapons and frozen minions are counted, cards in hand are not." + draw,
            theirs <= THREAT and theirs < mine)
