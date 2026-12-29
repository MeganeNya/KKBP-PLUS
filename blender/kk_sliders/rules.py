"""How the sliders of the maker move the bones, read from the user's own game.

The Studio plugin KKBP Studio Poses writes KK_SliderTable.json next to every export: the key tables of the sliders and,
bone by bone, the sums and products that the installed game does with them. Nothing of the game comes with this add-on."""

import json
from pathlib import Path

FILE = "KK_SliderTable.json"
SIGNS = {"+", "-", "*", "/"}
MISSING = ("This export does not have the sliders of your game. Install the Studio plugins with KKBP Plus, export the "
           "character again and import it")


def written(rule):
    """One rule as Python, made only of numbers and known signs."""
    if isinstance(rule, (int, float)):
        return repr(float(rule))
    sign, *rest = rule
    if sign in ("S", "C"):
        return f"{sign}[{int(rest[0])}][{int(rest[1])}]"
    if sign == "P":
        return f"P[{int(rest[0])}]"
    if sign == "<":
        first, second, yes, no = map(written, rest)
        return f"({yes} if {first} < {second} else {no})"
    if sign in SIGNS:
        return f"({written(rest[0])} {sign} {written(rest[1])})"
    raise ValueError(f"unknown rule {sign!r}")


def function(bones):
    rows = (f"{str(bone)!r}: {{{', '.join(f'{int(channel)}: {written(rule)}' for channel, rule in channels.items())}}}"
            for bone, channels in bones.items())
    return eval(compile(f"lambda S, C, P: {{{', '.join(rows)}}}", FILE, "eval"), {"__builtins__": {}})


def read(folder):
    """The tables of an export. Raises ValueError if it was made without the plugin."""
    try:
        table = json.loads((Path(folder) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(MISSING) from None
    if table.get("format") != 1:
        raise ValueError("KK_SliderTable.json is from a newer version. Update KKBP Plus")
    return table


def ready(table):
    """The same tables with the rules turned into functions. The first ones are of the body most characters have."""
    return {**table, **{part + "_rules": [function(rules) for rules in table["rules"][part]] for part in ("body", "face")}}


def body_bones(table, S, C, T):
    """{bone: {channel: value}}: 0-2 position, 3-5 turn in degrees and 6-8 scale, in the axes of the game."""
    return table["body_rules"][1 if T else 0](S, C, ())


def face_bones(table, S, T, PX, PY, PZ):
    """The same for the head; PX, PY, PZ is the scale of the bone above cf_J_FaceBase."""
    return table["face_rules"][1 if T else 0](S, (), (PX, PY, PZ))
