"""Runs the compiled D3D11 programs (shader model 4) of the user's own game with whatever stands for a number: Python
floats, numpy arrays or nodes of a Blender material. game_shaders.py gives it the nodes, so the material is drawn with the
game's own maths, read from the game.

decode() turns the bytes into instructions and run() follows them. The arithmetic is asked of a "maths" object, one method
for each operation, so this file knows nothing of Blender."""

import struct

NAMES = {0: "add", 1: "and", 11: "deriv_rtx", 12: "deriv_rty", 13: "discard", 14: "div", 15: "dp2", 16: "dp3", 17: "dp4", 18: "else",
         21: "endif", 24: "eq", 25: "exp", 26: "frc", 27: "ftoi", 28: "ftou", 29: "ge", 30: "iadd", 31: "if", 32: "ieq", 33: "ige",
         34: "ilt", 39: "ine", 40: "ineg", 43: "itof", 47: "log", 49: "lt", 50: "mad", 51: "min", 52: "max", 54: "mov", 55: "movc",
         56: "mul", 57: "ne", 58: "nop", 59: "not", 60: "or", 62: "ret", 64: "round_ne", 65: "round_ni", 66: "round_pi", 67: "round_z",
         68: "rsq", 69: "sample", 72: "sample_l", 74: "sample_b", 75: "sqrt", 77: "sincos", 86: "utof"}
DECLARATIONS = range(88, 107)
FILES = {0: "r", 1: "v", 2: "o", 4: "l", 6: "s", 7: "t", 8: "cb", 13: "null"}
WRITES = {"sincos": 2, "discard": 0, "if": 0, "else": 0, "endif": 0, "ret": 0, "nop": 0}


class Unsupported(Exception):
    """Something in a shader that cannot be drawn with nodes."""


class Operand:
    """file: r, v, o, l (numbers), s, t, cb or null; index: its numbers; lanes: the component read, or written, by each of
    the four places."""
    __slots__ = ("file", "index", "lanes", "negative", "absolute", "values", "mask")


def operand(words, at):
    token = words[at]
    at += 1
    out = Operand()
    out.file = FILES.get(token >> 12 & 255)
    if out.file is None:
        raise Unsupported(f"register file {token >> 12 & 255}")
    out.negative = out.absolute = False
    out.values, out.mask, out.lanes = None, (), (0, 1, 2, 3)
    if token >> 31:
        extra = words[at]
        at += 1
        if extra & 63 == 1:
            out.negative, out.absolute = bool(extra >> 6 & 1), bool(extra >> 7 & 1)
    size, how, comps = token & 3, token >> 2 & 3, token >> 4 & 255
    if size == 2:
        if how == 0:
            out.mask = tuple(i for i in range(4) if comps >> i & 1)
        elif how == 1:
            out.lanes = tuple(comps >> 2 * i & 3 for i in range(4))
        else:
            out.lanes = (comps & 3,) * 4
    else:
        out.lanes = (0,) * 4
        out.mask = (0,)
    if out.file == "l":
        count = 4 if size == 2 else 1
        out.values = tuple(words[at:at + count]) * (1 if count == 4 else 4)
        out.lanes = (0, 1, 2, 3)
        return out, at + count
    index = []
    for i in range(token >> 20 & 3):
        if token >> 22 + 3 * i & 7:
            raise Unsupported("an index that changes")
        index.append(words[at])
        at += 1
    out.index = tuple(index)
    return out, at


def chunks(code):
    if code[:4] != b"DXBC":
        raise Unsupported("not a D3D11 program")
    count = struct.unpack_from("<I", code, 28)[0]
    out = {}
    for at in struct.unpack_from(f"<{count}I", code, 32):
        out[code[at:at + 4].decode()] = code[at + 8:at + 8 + struct.unpack_from("<I", code, at + 4)[0]]
    return out


def signature(data):
    """{register: [(name with its number, mask)]} of what goes in or out of a program."""
    count, out = struct.unpack_from("<I", data)[0], {}
    for i in range(count):
        name, number, _, _, register, mask = struct.unpack_from("<6I", data, 8 + 24 * i)
        end = data.index(b"\0", name)
        out.setdefault(register, []).append((data[name:end].decode().upper() + str(number), tuple(c for c in range(4) if mask >> c & 1)))
    return out


def decode(code):
    """(instructions, inputs, outputs): each instruction is (name, saturate, test for not zero, operands)."""
    parts = chunks(code)
    body = parts.get("SHDR")
    if body is None:
        raise Unsupported("a program of another shader model")
    words = struct.unpack(f"<{len(body) // 4}I", body)
    if words[0] >> 4 & 15 != 4:
        raise Unsupported("a program of another shader model")
    at, end, out = 2, words[1], []
    while at < end:
        token = words[at]
        number = token & 2047
        if number == 53:                # tables of numbers
            raise Unsupported("a table inside the program")
        length = token >> 24 & 127
        if number not in DECLARATIONS:
            name = NAMES.get(number)
            if name is None:
                raise Unsupported(f"instruction {number}")
            place, operands = at + 1, []
            while words[place - 1] >> 31:           # offsets of a sample and the like
                place += 1
            while place < at + length:
                one, place = operand(words, place)
                operands.append(one)
            out.append((name, bool(token >> 13 & 1), bool(token >> 18 & 1), operands))
        at += length
    return out, signature(parts["ISGN"]), signature(parts["OSGN"])


def number(word):
    """The float that a word of the program stands for. A word with every bit set is only used as "true"."""
    return 1.0 if word == 0xFFFFFFFF else struct.unpack("<f", struct.pack("<I", word))[0]


def run(program, inputs, constant, sample, maths):
    """Follows a program. inputs[(register, component)], constant(slot, register, component) and
    sample(texture, [u, v], swizzle) give what it reads. Returns ({(output register, component): value}, what is thrown away:
    1 where the pixel is discarded)."""
    registers, outputs, thrown = {}, {}, 0.0
    paths = []                  # of each open if: (what it was before, its condition, the values of its first half)
    live = 1.0

    def read(source, lane):
        lane = source.lanes[lane]
        if source.file == "r":
            value = registers.get((source.index[0], lane), 0.0)
        elif source.file == "v":
            value = inputs.get((source.index[0], lane), 0.0)
        elif source.file == "cb":
            value = constant(source.index[0], source.index[1], lane)
        elif source.file == "l":
            value = number(source.values[lane])
        elif source.file == "o":
            value = outputs.get((source.index[0], lane), 0.0)
        else:
            raise Unsupported("reading " + source.file)
        if source.absolute:
            value = maths.absolute(value)
        return maths.negative(value) if source.negative else value

    def write(target, values, saturate):
        if target.file == "null":
            return
        bank = registers if target.file == "r" else outputs
        for lane, value in values.items():
            bank[target.index[0], lane] = maths.saturate(value) if saturate else value

    skipped = 0                 # ifs open inside a part that is never reached
    for name, saturate, nonzero, operands in program:
        if skipped:
            skipped += {"if": 1, "endif": -1}.get(name, 0)
            if skipped > 1 or name not in ("else", "endif"):
                continue
            if name == "else" and paths[-1] is True:            # the other half of an if that was followed
                continue
            skipped = 0
            if name == "else":
                continue
            paths.pop()
            continue
        if name == "ret":
            if paths:
                raise Unsupported("leaving in the middle")
            break
        if name == "nop":
            continue
        if name == "if":
            condition = maths.truth(read(operands[0], 0), nonzero)
            if isinstance(condition, float):
                paths.append(bool(condition))
                skipped = 0 if condition else 1
                continue
            paths.append((dict(registers), dict(outputs), condition, live, None))
            live = maths.both(live, condition)
            continue
        if name == "else" and paths[-1] is True:
            skipped = 1
            continue
        if name == "endif" and isinstance(paths[-1], bool):
            paths.pop()
            continue
        if name == "else":
            before, before_out, condition, outer, _ = paths.pop()
            paths.append((dict(registers), dict(outputs), condition, outer, True))
            registers, outputs = before, before_out
            live = maths.both(outer, maths.truth(condition, False))
            continue
        if name == "endif":
            other, other_out, condition, live, swapped = paths.pop()
            for bank, was in ((registers, other), (outputs, other_out)):
                for key in {*bank, *was}:
                    now, then = bank.get(key, 0.0), was.get(key, 0.0)
                    if now is not then:
                        bank[key] = maths.choose(condition, then, now) if swapped else maths.choose(condition, now, then)
            continue
        if name == "discard":
            thrown = maths.either(thrown, maths.both(live, maths.truth(read(operands[0], 0), nonzero)))
            continue
        if name == "sincos":
            for target, method in zip(operands, (maths.sin, maths.cos)):
                if target.file != "null":
                    write(target, {lane: method(read(operands[2], lane)) for lane in target.mask}, saturate)
            continue
        target, sources = operands[0], operands[1:]
        if name.startswith("sample"):
            got = sample(sources[1].index[0], [read(sources[0], 0), read(sources[0], 1)])
            write(target, {lane: got[sources[1].lanes[lane]] for lane in target.mask}, saturate)
            continue
        if name in ("dp2", "dp3", "dp4"):
            size = int(name[2])
            value = maths.dot([read(sources[0], i) for i in range(size)], [read(sources[1], i) for i in range(size)])
            write(target, dict.fromkeys(target.mask, value), saturate)
            continue
        method = getattr(maths, name + "_" if name in ("and", "or", "not") else name, None)
        if method is None:
            raise Unsupported("instruction " + name)
        maths.step(target.mask)
        write(target, {lane: method(*(read(source, lane) for source in sources)) for lane in target.mask}, saturate)
    return outputs, thrown
