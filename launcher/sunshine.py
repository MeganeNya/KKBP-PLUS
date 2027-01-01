"""Chara cards of Koikatsu Sunshine, written as the first Koikatsu reads them.

Both games keep the same pieces: face, body, hair, outfits and the data of each mod. What stops the first one is the name of
the card, the newer version of the character's data and, in the cards without mods for more, that it has 4 outfits and not 7.
Everything else is copied byte by byte. The values are MessagePack, and only the few that change are opened.
"""
import re
import struct

MARK, KOIKATSU = "【KoiKatuCharaSun】", "【KoiKatuChara】"
PARAMETER = "0.0.5"                 # the newest data of a character that the first Koikatsu accepts
PERSONALITIES = 39                  # 0 to 38: the ones after them only speak in Sunshine
OUTFITS = 7
RESOLVER = "com.bepis.sideloader.universalautoresolver"     # which mod each item of the card comes from

FIXED = {0xca: 4, 0xcb: 8, 0xcc: 1, 0xcd: 2, 0xce: 4, 0xcf: 8, 0xd0: 1, 0xd1: 2, 0xd2: 4, 0xd3: 8, 0xd4: 2, 0xd5: 3, 0xd6: 5, 0xd7: 9, 0xd8: 17}
BYTES = {0xc4: (1, 0), 0xc5: (2, 0), 0xc6: (4, 0), 0xc7: (1, 1), 0xc8: (2, 1), 0xc9: (4, 1), 0xd9: (1, 0), 0xda: (2, 0), 0xdb: (4, 0)}
ITEMS = {0xdc: (2, 1), 0xdd: (4, 1), 0xde: (2, 2), 0xdf: (4, 2)}        # size of the count, values of each item


def head(raw, at):
    """(where what it holds starts, bytes it holds, values it holds) of the value that starts there."""
    kind = raw[at]
    at += 1
    if 0x80 <= kind < 0xa0:
        return at, 0, (kind & 15) * (2 if kind < 0x90 else 1)
    if 0xa0 <= kind < 0xc0:
        return at, kind & 31, 0
    if kind in BYTES:
        size, more = BYTES[kind]
        return at + size, int.from_bytes(raw[at:at + size], "big") + more, 0
    if kind in ITEMS:
        size, each = ITEMS[kind]
        return at + size, 0, int.from_bytes(raw[at:at + size], "big") * each
    return at, FIXED.get(kind, 0), 0


def inside(raw):
    """The values of a list, or the keys and values of a map one after the other, without opening them."""
    at, _, count = head(raw, 0)
    found = []
    for _ in range(count):
        start, pending = at, 1
        while pending:
            at, size, more = head(raw, at)
            at, pending = at + size, pending - 1 + more
        if at > len(raw):
            raise ValueError("it is cut")
        found.append(raw[start:at])
    return found


def held(raw):
    """The bytes of a text or of a block of data."""
    at, size, _ = head(raw, 0)
    return raw[at:at + size]


def number(raw):
    return raw[0] if raw[0] < 0x80 else int.from_bytes(raw[1:], "big", signed=raw[0] >= 0xd0)


def read_map(raw):
    values = inside(raw)
    return {held(key).decode("utf-8"): value for key, value in zip(values[::2], values[1::2])}


def count(size, small, large):
    return bytes([small + size]) if size < 16 else bytes([large]) + size.to_bytes(4, "big")


def write_number(value):
    return bytes([value]) if value < 0x80 else b"\xce" + value.to_bytes(4, "big")


def write_text(value):
    data = value.encode("utf-8")
    return (bytes([0xa0 + len(data)]) if len(data) < 32 else b"\xdb" + len(data).to_bytes(4, "big")) + data


def write_bytes(data):
    return b"\xc6" + len(data).to_bytes(4, "big") + data


def write_list(values):
    return count(len(values), 0x90, 0xdd) + b"".join(values)


def write_map(values):
    return count(len(values), 0x80, 0xdf) + b"".join(write_text(key) + value for key, value in values.items())


def outfits(raw, mods):
    """At least the seven that the first Koikatsu has: the ones that are missing are the first one again, with its mods."""
    found = inside(raw)
    if not found:
        raise ValueError("it has no outfits")
    missing = range(len(found), OUTFITS)
    plugins = read_map(mods) if mods else {}
    if missing and RESOLVER in plugins and plugins[RESOLVER] != b"\xc0":
        version, data = inside(plugins[RESOLVER])
        data = read_map(data)
        items = [held(item) for item in inside(data["info"])]
        for item in list(items):
            item = read_map(item)
            what = re.fullmatch(r"outfit0(\..+)", held(item["Property"]).decode("utf-8"))
            items += [write_map({**item, "Property": write_text(f"outfit{number}{what[1]}")}) for number in missing] if what else []
        plugins[RESOLVER] = write_list([version, write_map({**data, "info": write_list([write_bytes(item) for item in items])})])
        mods = write_map(plugins)
    return write_list(found + [found[0]] * len(missing)), mods


def to_koikatsu(data, end):
    """The same card for the first Koikatsu. end: where its picture ends."""
    def take(size):
        nonlocal at
        at += size
        if size < 0 or at > len(data):
            raise ValueError("it is cut")
        return data[at - size:at]
    def whole():
        return struct.unpack("<i", take(4))[0]
    at = end
    product = take(4)
    if take(take(1)[0]).decode("utf-8") != MARK:
        raise ValueError("it is not of Koikatsu Sunshine")
    version, face = take(take(1)[0]), take(whole())
    listed, start = [read_map(one) for one in inside(read_map(take(whole()))["lstInfo"])], at + 8
    blocks = {held(one["name"]).decode("utf-8"): [held(one["version"]).decode("utf-8"), data[start + number(one["pos"]):start + number(one["pos"]) + number(one["size"])]]
              for one in listed}
    blocks.pop("About", None)                   # only Sunshine has it

    person = read_map(blocks["Parameter"][1])
    person.pop("interest", None)
    person["version"] = write_text(PARAMETER)
    if number(person["personality"]) not in range(PERSONALITIES):
        person["personality"] = write_number(0)
    blocks["Parameter"] = [PARAMETER, write_map(person)]
    now = read_map(blocks["Status"][1])
    now.update(coordinateType=write_number(0), backCoordinateType=write_number(0))         # the outfit that was on may not be there
    blocks["Status"][1] = write_map(now)
    blocks["Coordinate"][1], mods = outfits(blocks["Coordinate"][1], blocks.get("KKEx", ["", b""])[1])
    if mods:
        blocks["KKEx"][1] = mods

    rows, place = [], 0
    for name, (number_of, block) in blocks.items():
        rows.append(write_map({"name": write_text(name), "version": write_text(number_of), "pos": write_number(place), "size": write_number(len(block))}))
        place += len(block)
    index, mark = write_map({"lstInfo": write_list(rows)}), KOIKATSU.encode("utf-8")
    return b"".join((data[:end], product, bytes([len(mark)]), mark, bytes([len(version)]), version, struct.pack("<i", len(face)), face,
                     struct.pack("<i", len(index)), index, struct.pack("<q", place), *(block for _, block in blocks.values())))
