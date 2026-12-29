"""Reads shaders out of the user's own Koikatsu files (abdata/*.unity3d): their properties, how each pass blends, and
the compiled D3D11 program of each variant, which game_program.py runs. Nothing is written in the game, and this add-on
comes with none of it.

Only what is needed of Unity 5.6's formats: the UnityFS container (stored, LZ4 or LZMA blocks, opened one by one as they
are read) and a serialized file with its type trees."""

import lzma
import struct
from bisect import bisect_right
from functools import lru_cache

SHADER = 48                 # Unity's number for the class
LIST = 114
# Unity keeps the usual names of its type trees in a table of its own; these are the places in it that a Shader uses
COMMON = {49: "Array", 55: "Base", 76: "bool", 81: "char", 106: "data", 155: "first", 161: "float", 222: "int", 241: "map",
          387: "m_Index", 427: "m_Name", 519: "m_Type", 543: "pair", 778: "second", 795: "size", 814: "SInt64", 821: "SInt8",
          840: "string", 907: "UInt16", 928: "UInt8", 934: "unsigned int", 981: "vector"}


def lz4(data, size):
    """One LZ4 block."""
    out, at, end = bytearray(), 0, len(data)
    while at < end:
        token = data[at]
        at += 1
        count = token >> 4
        if count == 15:
            while True:
                more = data[at]
                at += 1
                count += more
                if more != 255:
                    break
        out += data[at:at + count]
        at += count
        if at >= end:
            break
        back = data[at] | data[at + 1] << 8
        at += 2
        count = (token & 15) + 4
        if count == 19:
            while True:
                more = data[at]
                at += 1
                count += more
                if more != 255:
                    break
        start = len(out) - back
        if back >= count:
            out += out[start:start + count]
        else:                                       # it repeats what it is writing
            piece = bytes(out[start:])
            out += (piece * (count // back + 1))[:count]
    if len(out) != size:
        raise ValueError("a damaged block")
    return bytes(out)


def unpack(data, size, method):
    if method == 0:
        return data
    if method == 1:
        properties, dictionary = data[0], struct.unpack_from("<I", data, 1)[0]
        rule = {"id": lzma.FILTER_LZMA1, "dict_size": dictionary, "lc": properties % 9, "lp": properties // 9 % 5, "pb": properties // 45}
        return lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[rule]).decompress(data[5:], size)
    if method in (2, 3):
        return lz4(data, size)
    raise ValueError("a compression that Koikatsu does not use")


class Reader:
    """Numbers and text one after another."""

    def __init__(self, data, order="<", at=0):
        self.data, self.order, self.at = data, order, at

    def __call__(self, kind):
        size = struct.calcsize(self.order + kind)
        values = struct.unpack(self.order + kind, self.take(size))
        return values[0] if len(values) == 1 else values

    def take(self, size):
        piece = self.data[self.at:self.at + size]
        if len(piece) != size:
            raise ValueError("the file ends too soon")
        self.at += size
        return piece

    def text(self):
        end = self.data.index(b"\0", self.at)
        piece = self.data[self.at:end].decode("utf-8", "replace")
        self.at = end + 1
        return piece

    def align(self, start=0):
        self.at += -(self.at - start) % 4


class Container:
    """A UnityFS file as the bytes it holds, without opening more blocks than needed."""

    def __init__(self, path):
        self.file = open(path, "rb")
        head = Reader(self.file.read(256), ">")
        if head.text() != "UnityFS":
            raise ValueError("not a UnityFS file")
        head("I")
        head.text(), head.text()
        head("q")
        packed, size, flags = head("III")
        if flags & 0x80:                            # the index can be at the end
            self.file.seek(-packed, 2)
            index = self.file.read(packed)
            data = head.at
        else:
            self.file.seek(head.at)
            index = self.file.read(packed)
            data = head.at + packed
        index = Reader(unpack(index, size, flags & 0x3F), ">", 16)
        self.blocks, self.starts, inside = [], [], 0
        for _ in range(index("i")):
            full, packed, kind = index("IIH")
            self.blocks.append((data, packed, full, kind & 0x3F))
            self.starts.append(inside)
            data, inside = data + packed, inside + full
        self.files = []
        for _ in range(index("i")):
            offset, size, _ = index("qqI")
            self.files.append((index.text(), offset, size))
        self.block = lru_cache(4)(self._block)

    def _block(self, number):
        at, packed, full, method = self.blocks[number]
        self.file.seek(at)
        return unpack(self.file.read(packed), full, method)

    def read(self, offset, size):
        out = bytearray()
        number = bisect_right(self.starts, offset) - 1
        while len(out) < size:
            at, skip = self.blocks[number], offset + len(out) - self.starts[number]
            if at[3] == 0:                          # stored: only the part that is asked for
                self.file.seek(at[0] + skip)
                piece = self.file.read(min(size - len(out), at[2] - skip))
            else:
                piece = self.block(number)[skip:skip + size - len(out)]
            if not piece:
                raise ValueError("the file ends too soon")
            out += piece
            number += 1
        return bytes(out)

    def close(self):
        self.file.close()


class Node:
    __slots__ = ("kind", "name", "size", "aligned", "array", "children")


def tree(reader):
    """The type tree of a class: what fields it has, in order."""
    count, letters = reader("ii")
    raw = [struct.unpack("<HBBIIiiI", reader.take(24)) for _ in range(count)]
    table = reader.take(letters)

    def name(at):
        if at & 0x80000000:
            return COMMON.get(at & 0x7FFFFFFF, "?")
        return table[at:table.index(b"\0", at)].decode()

    levels = []
    for _, level, array, kind, field, size, _, flags in raw:
        node = Node()
        node.kind, node.name, node.size, node.aligned, node.array, node.children = name(kind), name(field), size, bool(flags & 0x4000), array & 1, []
        del levels[level:]
        if levels:
            levels[-1].children.append(node)
        levels.append(node)
    return levels[0]


NUMBERS = {"float": "f", "double": "d", "bool": "?", "SInt8": "b", "UInt8": "B", "char": "B", "SInt16": "h", "UInt16": "H"}


def value(node, reader):
    """The data of a field, as its type tree says."""
    if node.array:
        item = node.children[1]
        count = reader("i")
        if item.size == 1 and not item.children:
            out = reader.take(count)
        else:
            out = [value(item, reader) for _ in range(count)]
        if node.aligned:
            reader.align()
        return out
    if node.children:
        out = {child.name: value(child, reader) for child in node.children}
        if list(out) == ["Array"]:
            out = out["Array"]
            if node.kind == "string":
                out = out.decode("utf-8", "replace")
    else:
        out = reader(NUMBERS.get(node.kind) or {1: "b", 2: "h", 4: "i", 8: "q"}[node.size])
    if node.aligned:
        reader.align()
    return out


def objects(container, wanted):
    """The objects of a class in every serialized file of the container."""
    for name, offset, size in container.files:
        if name.endswith((".resS", ".resource")) or size < 20:
            continue
        head = struct.unpack(">IIII", container.read(offset, 16))
        meta, _, version, start = head
        if not 16 <= version <= 21:
            continue
        reader = Reader(container.read(offset + 16, meta + 4))
        if reader("B3x"):
            continue
        reader.text()
        platform, typed = reader("i?")
        classes = []
        for _ in range(reader("i")):
            number, _, script = reader("i?h")
            reader.take(32 if number == 114 or version < 16 and number < 0 else 16)
            classes.append((number, tree(reader) if typed else None))
        for _ in range(reader("i")):
            reader.align()
            _, at, length, kind = reader("qIIi")
            number, shape = classes[kind]
            if number == wanted and shape:
                yield value(shape, Reader(container.read(offset + start + at, length)))


def pairs(items):
    for item in items:
        yield (item["first"], item["second"])


def state(field):
    """A number of the pass state, or the property that decides it."""
    return field["val"] if field["name"] in ("", "<noninit>") else field["name"]


def shader(raw):
    """{name, props {name: (type, default)}, passes} with the D3D11 programs of each pass:
    {keywords: {code, constants {(slot, register, component): (name, component)}, textures {register: name}}}."""
    form = raw["m_ParsedForm"]
    kinds = ("Color", "Vector", "Float", "Range", "Texture")
    props = {}
    for prop in form["m_PropInfo"]["m_Props"]:
        kind = kinds[prop["m_Type"]]
        numbers = [prop[f"m_DefValue[{i}]"] for i in range(4)]
        props[prop["m_Name"]] = (kind, prop["m_DefTexture"]["m_DefaultName"] if kind == "Texture" else numbers if kind in ("Color", "Vector") else numbers[0])
    if 4 not in raw["platforms"]:
        raise ValueError("no D3D11 program")
    at = raw["platforms"].index(4)
    offset, packed, full = (raw[k][at] for k in ("offsets", "compressedLengths", "decompressedLengths"))
    blob = lz4(bytes(raw["compressedBlob"][offset:offset + packed]), full)
    places = [struct.unpack_from("<II", blob, 4 + 8 * i) for i in range(struct.unpack_from("<I", blob)[0])]

    def program(number):
        start, length = places[number]
        at = blob.index(b"DXBC", start, start + length)
        return blob[at:at + struct.unpack_from("<I", blob, at + 24)[0]]

    passes = []
    for one in form["m_SubShaders"][0]["m_Passes"]:
        if one["m_Type"] != 0:
            continue
        names = {number: name for name, number in pairs(one["m_NameIndices"])}
        now = one["m_State"]
        tags = dict(pairs(now["m_Tags"]["tags"]))
        tags.update(pairs(one["m_Tags"]["tags"]))
        found = {"name": now["m_Name"], "light": tags.get("LIGHTMODE", ""), "blend": [state(now["rtBlend0"][k]) for k in ("srcBlend", "destBlend")],
                 "cull": state(now["culling"]), "zwrite": state(now["zWrite"])}
        for key, field in (("vertex", "progVertex"), ("fragment", "progFragment")):
            found[key] = {}
            for sub in one[field]["m_SubPrograms"]:
                words, tier = " ".join(sorted(names[i] for i in sub["m_KeywordIndices"])), sub["m_ShaderHardwareTier"]
                if words in found[key] and found[key][words]["tier"] > tier:        # the one of the best computers
                    continue
                slots = {names[b["m_NameIndex"]]: b["m_Index"] for b in sub["m_ConstantBufferBindings"]}
                constants = {}
                for buffer in sub["m_ConstantBuffers"]:
                    slot = slots.get(names[buffer["m_NameIndex"]])
                    for vector in buffer["m_VectorParams"]:
                        first = vector["m_Index"] // 4
                        for i in range(max(vector["m_ArraySize"], 1) * 4 if vector["m_ArraySize"] else vector["m_Dim"]):
                            constants[slot, (first + i) // 4, (first + i) % 4] = (names[vector["m_NameIndex"]], i)
                    for matrix in buffer["m_MatrixParams"]:
                        first = matrix["m_Index"] // 4
                        for i in range(16 * max(matrix["m_ArraySize"], 1)):
                            constants[slot, (first + i) // 4, (first + i) % 4] = (names[matrix["m_NameIndex"]], i)
                found[key][words] = {"tier": tier, "code": program(sub["m_BlobIndex"]), "constants": constants,
                                     "textures": {t["m_Index"]: names[t["m_NameIndex"]] for t in sub["m_TextureParams"]}}
        passes.append(found)
    return {"name": form["m_Name"], "props": props, "passes": passes}


def shaders(path, wanted):
    """{name: shader} of those of a game file that are in wanted."""
    container, found = Container(path), {}
    try:
        for raw in objects(container, SHADER):
            name = raw["m_ParsedForm"]["m_Name"]
            if name in wanted and name not in found:
                found[name] = shader(raw)
    finally:
        container.close()
    return found


def table(path, name):
    """The rows of one of the game's lists (the first one has the names of its columns)."""
    container = Container(path)
    try:
        for raw in objects(container, LIST):
            if raw["m_Name"] == name:
                rows = next(v for v in raw.values() if isinstance(v, list) and v and isinstance(v[0], dict))
                return [next(iter(row.values())) for row in rows]
    finally:
        container.close()
    return []
