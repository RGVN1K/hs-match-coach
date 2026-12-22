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
