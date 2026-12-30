"""Koikatsu's own shaders in a scene, as nodes made from the programs of the user's game.

The first time a shader is needed it is read from the game's files (game_bundle.py). Its vertex and pixel programs are then
followed once (game_program.py) with formulas instead of numbers: what a material fixes is worked out here, and what changes
from point to point (UVs, normals, textures, light) becomes nodes. Materials that share a shader each get their own graph,
without the parts that their values switch off.

A program works on Unity's axes and with the point at the origin, looking along the camera's direction."""

import math
from functools import lru_cache

from . import character_face, escenario_xukmi as xk
from .escenario import NO_TILING, UNITY_TO_BLENDER, UV_SETS, linear_color, tiling
from .escenario_luz import MORE_LIGHTS
from .rutas import game_folder
from .game_program import Unsupported, decode, run

# the files of the game that have each shader, inside abdata
PLACES = {
    "chara/bo_head_00": ("main_skin", "main_item", "toon_eye_lod0", "toon_eyew_lod0", "toon_nose_lod0", "toon_glasses_lod0"),
    "chara/co_top_00": ("main_opaque", "main_alpha", "main_opaque_low", "main_emblem"),
    "chara/bo_hair_b_00": ("main_hair", "main_hair_low", "main_item_low"),
    "chara/bo_hair_f_00": ("main_hair_front",),
    "chara/ao_head_00": ("main_color",),
    "chara/ao_head_09": ("main_item_ditherd",),
    "chara/ao_neck_08": ("main_item_emission",),
    "studio/00": ("main_item_studio",),
    "studio/mat/00": ("main_item_studio_alpha", "main_item_studio_add", "main_StandardMDK_studio", "main_texture_studio"),
}
PREFIX = "Shader Forge/"
WHITE = {"white": (1.0, 1.0, 1.0, 1.0), "black": (0.0, 0.0, 0.0, 0.0), "gray": (0.5, 0.5, 0.5, 0.5), "bump": (0.5, 0.5, 1.0, 0.5)}
EDITED = ("_Color", "_Color2", "_Color3")      # always a node, to change them by hand in the material
NOWHERE = float("inf")
SCREEN = (1920, 1080)                          # the size of the dots: those of a game at this size


@lru_cache(1)
def library():
    """{shader: file of the game that has it}, or nothing without the game."""
    root = game_folder() / "abdata"
    return {PREFIX + name: root / (place + ".unity3d") for place, names in PLACES.items() for name in names if (root / (place + ".unity3d")).is_file()}


@lru_cache(None)
def shader(name):
    """The shader as game_bundle reads it, or None if it is not in the game or cannot be read."""
    path = library().get(name)
    if path is None:
        return None
    from .game_bundle import shaders
    try:
        return shaders(path, {name}).get(name)
    except (OSError, ValueError, KeyError, IndexError) as error:
        print(f"KKBridge: {name} could not be read from {path.name}: {error}")
        return None


@lru_cache(None)
def program(name, number, stage, words):
    found = shader(name)["passes"][number][stage].get(words)
    if found is None:
        raise Unsupported(f"no {words or 'plain'} program")
    return decode(found["code"]), found["constants"], found["textures"]


# ---------------------------------------------------------------- formulas

class Formula:
    """A number that is not known until the material is drawn."""
    __slots__ = ("op", "args", "number", "group", "place", "low", "high", "socket", "vector")

    def __repr__(self):
        return f"{self.op}#{self.number}"


def known(*values):
    return all(isinstance(v, float) for v in values)


def limits(value):
    return (value, value) if isinstance(value, float) else (value.low, value.high)


def product(a, b):
    return 0.0 if a == 0 or b == 0 else a * b


TRUTHS = {"lt", "ge", "eq", "ne", "no", "both", "either", "front"}


class Maths:
    """The operations of game_program.run() on floats and formulas. Equal formulas are the same object."""

    def __init__(self):
        self.all, self.groups, self.now, self.times, self.lane, self.place = {}, {}, 0, {}, 0, ()

    def step(self, mask=()):
        """A new instruction: what it does to x, y and z can be one node."""
        self.now += 1
        self.times, self.place, self.lane = {}, tuple(mask), 0

    def make(self, op, *args, low=-NOWHERE, high=NOWHERE):
        key = (op, *(a if isinstance(a, (float, str)) else id(a) for a in args))
        found = self.all.get(key)
        if found is None:
            found = Formula()
            found.op, found.args, found.number, found.low, found.high = op, args, len(self.all), low, high
            found.socket = found.vector = None
            turn = self.times[op] = self.times.get(op, -1) + 1
            found.group, found.place = (self.now, op, turn), None
            self.all[key] = found
        return found

    # each method makes one lane; when()'s lanes are given their place afterwards
    def negative(self, a):
        if known(a):
            return -a
        if a.op == "negative":
            return a.args[0]
        return self.make("negative", a, low=-a.high, high=-a.low)

    def absolute(self, a):
        if known(a):
            return abs(a)
        low, high = limits(a)
        if low >= 0:
            return a
        return self.make("absolute", a, low=0.0, high=max(-low, high))

    def saturate(self, a):
        if known(a):
            return 0.0 if math.isnan(a) else min(max(a, 0.0), 1.0)
        low, high = limits(a)
        if low >= 0 and high <= 1:
            return a
        if high <= 0:
            return 0.0
        if low >= 1:
            return 1.0
        return self.make("saturate", a, low=min(max(low, 0.0), 1.0), high=min(max(high, 0.0), 1.0))

    def mov(self, a):
        return a

    def add(self, a, b):
        if known(a, b):
            return a + b
        for one, other in ((a, b), (b, a)):
            if known(one):
                if one == 0:
                    return other
                if math.isnan(one) or math.isinf(one):
                    return one
        if isinstance(a, Formula) and a.op == "negative" and a.args[0] is b or isinstance(b, Formula) and b.op == "negative" and b.args[0] is a:
            return 0.0
        (al, ah), (bl, bh) = limits(a), limits(b)
        return self.make("add", a, b, low=al + bl if -NOWHERE < min(al, bl) else -NOWHERE, high=ah + bh if max(ah, bh) < NOWHERE else NOWHERE)

    def mul(self, a, b):
        if known(a, b):
            return a * b
        for one, other in ((a, b), (b, a)):
            if known(one):
                if one == 0:
                    return 0.0
                if one == 1:
                    return other
                if one == -1:
                    return self.negative(other)
                if math.isnan(one):
                    return one
        (al, ah), (bl, bh) = limits(a), limits(b)
        ends = [product(x, y) for x in (al, ah) for y in (bl, bh)]
        return self.make("mul", a, b, low=0.0 if a is b else min(ends), high=max(ends))

    def mad(self, a, b, c):
        if known(a, b) or known(a) and a in (0.0, 1.0, -1.0) or known(b) and b in (0.0, 1.0, -1.0):
            return self.add(self.mul(a, b), c)
        if known(c) and c == 0:
            return self.mul(a, b)
        if any(known(v) and math.isnan(v) for v in (a, b, c)):
            return math.nan
        (al, ah), (bl, bh), (cl, ch) = limits(a), limits(b), limits(c)
        ends = [product(x, y) for x in (al, ah) for y in (bl, bh)]
        low, high = min(ends) + cl if min(ends) > -NOWHERE < cl else -NOWHERE, max(ends) + ch if max(ends) < NOWHERE > ch else NOWHERE
        # t * (1 - s) + s stays between s and 1: what the shaders do with their masks
        return self.make("mad", a, b, c, low=low, high=high)

    def div(self, a, b):
        if known(a, b):
            return a / b if b else math.nan if a == 0 or math.isnan(a) else math.copysign(NOWHERE, a)
        if known(b) and b and not math.isnan(b):
            return self.mul(a, 1.0 / b)
        if known(a) and a == 0:
            return 0.0
        low = 0.0 if limits(a)[0] >= 0 and limits(b)[0] >= 0 else -NOWHERE
        return self.make("div", a, b, low=low)

    def min(self, a, b):
        return self.end("min", a, b)

    def max(self, a, b):
        return self.end("max", a, b)

    def end(self, op, a, b):
        smaller = op == "min"
        if known(a, b):
            return b if math.isnan(a) else a if math.isnan(b) else (min if smaller else max)(a, b)
        if a is b or known(b) and math.isnan(b):
            return a
        if known(a) and math.isnan(a):
            return b
        (al, ah), (bl, bh) = limits(a), limits(b)
        if ah <= bl:
            return a if smaller else b
        if bh <= al:
            return b if smaller else a
        pick = min if smaller else max
        return self.make(op, a, b, low=pick(al, bl), high=pick(ah, bh))

    def dot(self, a, b):
        self.step((0,))
        total = 0.0
        if len(a) == 4:
            total, a, b = self.mul(a[3], b[3]), a[:3], b[:3]
        live = [i for i in range(len(a)) if not any(known(v) and v == 0 for v in (a[i], b[i]))]
        if any(known(v) and math.isnan(v) for v in (*a, *b)):
            return math.nan
        if known(*a, *b):
            return self.add(sum(x * y for x, y in zip(a, b)), total)
        if len(live) == 0:
            return total
        if len(live) == 1:
            return self.mad(a[live[0]], b[live[0]], total)
        same = all(x is y or x == y for x, y in zip(a, b))
        if same and len(a) == 3 and all(isinstance(v, Formula) and v.op == "unit" and v.args == (a[0].args[0], str(i)) for i, v in enumerate(a)):
            return self.add(1.0, total)
        a, b = [*a, 0.0][:3], [*b, 0.0][:3]
        for i in range(3):                      # what is multiplied by 0 can be anything: ""
            if known(a[i]) and a[i] == 0:
                b[i] = ""
            elif known(b[i]) and b[i] == 0:
                a[i] = ""
        return self.add(self.make("dot", *a, *b, low=0.0 if same else -NOWHERE), total)

    def rsq(self, a):
        if known(a):
            return 1.0 / math.sqrt(a) if a > 0 else NOWHERE if a == 0 else math.nan
        return self.make("rsq", a, low=0.0)

    def sqrt(self, a):
        if known(a):
            return math.sqrt(a) if a >= 0 else math.nan
        return self.make("sqrt", a, low=0.0, high=max(1.0, limits(a)[1]))

    def log(self, a):
        if known(a):
            return math.log2(a) if a > 0 else -NOWHERE if a == 0 else math.nan
        return self.make("log", a, high=math.log2(limits(a)[1]) if 0 < limits(a)[1] < NOWHERE else NOWHERE)

    def exp(self, a):
        """2 to the a. A power is written as exp(log(x) * y)."""
        if known(a):
            return math.nan if math.isnan(a) else 0.0 if a == -NOWHERE else 2.0 ** min(a, 1000.0)
        base, power = 2.0, a
        if a.op == "log":
            return a.args[0]
        if a.op == "mul":
            for one, other in (a.args, a.args[::-1]):
                if isinstance(one, Formula) and one.op == "log":
                    base, power = one.args[0], other
                    break
        (bl, bh), (pl, _) = limits(base), limits(power)
        return self.make("power", base, power, low=0.0, high=1.0 if 0 <= bl and bh <= 1 and pl >= 0 else NOWHERE)

    def one(self, op, a, rule, low=-NOWHERE, high=NOWHERE):
        if known(a):
            return a if math.isnan(a) or math.isinf(a) else float(rule(a))
        return self.make(op, a, low=low, high=high)

    def frc(self, a):
        return self.one("fraction", a, lambda v: v - math.floor(v), 0.0, 1.0)

    def round_ni(self, a):
        return self.one("floor", a, math.floor)

    def round_pi(self, a):
        return self.one("ceil", a, math.ceil)

    def round_ne(self, a):
        low, high = limits(a)
        return self.one("round", a, round, round(low) if abs(low) < 1e9 else low, round(high) if abs(high) < 1e9 else high)

    def round_z(self, a):
        return self.one("trunc", a, math.trunc)

    ftoi = ftou = round_z

    def itof(self, a):
        return a

    utof = itof

    def sin(self, a):
        return self.one("sin", a, math.sin, -1.0, 1.0)

    def cos(self, a):
        return self.one("cos", a, math.cos, -1.0, 1.0)

    # yes and no are 1 and 0
    def lt(self, a, b):
        if known(a, b):
            return float(a < b)
        if any(known(v) and math.isnan(v) for v in (a, b)):
            return 0.0
        (al, ah), (bl, bh) = limits(a), limits(b)
        if ah < bl:
            return 1.0
        if al >= bh:
            return 0.0
        return self.make("lt", a, b, low=0.0, high=1.0)

    def ge(self, a, b):
        if any(known(v) and math.isnan(v) for v in (a, b)):
            return 0.0
        return self.not_(self.lt(a, b))

    def eq(self, a, b):
        if known(a, b):
            return float(a == b)
        if isinstance(a, Formula) and a.op in TRUTHS and known(b) and b in (0.0, 1.0):
            return a if b else self.not_(a)
        return self.make("eq", a, b, low=0.0, high=1.0)

    ieq = eq

    def ne(self, a, b):
        return self.not_(self.eq(a, b))

    ine = ne

    def truth(self, a, yes):
        if known(a):
            return float((a != 0) == yes)
        if a.op not in TRUTHS:
            a = self.ne(a, 0.0)
        return a if yes or known(a) else self.not_(a)

    def not_(self, a):
        if known(a):
            return float(a == 0)
        if a.op == "no":
            return a.args[0]
        return self.make("no", a, low=0.0, high=1.0)

    def both(self, a, b):
        if known(a):
            return b if a else 0.0
        if known(b):
            return a if b else 0.0
        return a if a is b else self.make("both", a, b, low=0.0, high=1.0)

    def either(self, a, b):
        if known(a):
            return 1.0 if a else b
        if known(b):
            return 1.0 if b else a
        return a if a is b else self.make("either", a, b, low=0.0, high=1.0)

    def and_(self, a, b):
        """Of two answers, or of an answer and the number that it lets through."""
        truth = [known(v) and v in (0.0, 1.0) or isinstance(v, Formula) and v.op in TRUTHS for v in (a, b)]
        if all(truth):
            return self.both(a, b)
        if any(truth):
            return self.choose(a, b, 0.0) if truth[0] else self.choose(b, a, 0.0)
        raise Unsupported("bits of two numbers")

    def or_(self, a, b):
        return self.either(self.truth(a, True), self.truth(b, True))

    def movc(self, condition, a, b):
        return self.choose(self.truth(condition, True), a, b)

    def choose(self, condition, a, b):
        if known(condition):
            return a if condition else b
        if a is b or known(a, b) and a == b:
            return a
        if known(a, b) and (a, b) == (1.0, 0.0):
            return condition
        if known(a, b) and (a, b) == (0.0, 1.0):
            return self.not_(condition)
        if any(known(v) and (math.isnan(v) or math.isinf(v)) for v in (a, b)):
            raise Unsupported("a value without limit")
        (al, ah), (bl, bh) = limits(a), limits(b)
        return self.make("choose", condition, a, b, low=min(al, bl), high=max(ah, bh))


# ---------------------------------------------------------------- formulas into nodes

ONE = {"absolute": "ABSOLUTE", "rsq": "INVERSE_SQRT", "sqrt": "SQRT", "fraction": "FRACT", "floor": "FLOOR", "ceil": "CEIL",
       "round": "ROUND", "trunc": "TRUNC", "sin": "SINE", "cos": "COSINE"}
TWO = {"add": "ADD", "mul": "MULTIPLY", "min": "MINIMUM", "max": "MAXIMUM", "div": "DIVIDE", "power": "POWER", "lt": "LESS_THAN",
       "both": "MULTIPLY", "either": "MAXIMUM"}
VECTOR = {"add": "ADD", "mul": "MULTIPLY", "min": "MINIMUM", "max": "MAXIMUM", "div": "DIVIDE", "mad": "MULTIPLY_ADD", "absolute": "ABSOLUTE",
          "fraction": "FRACTION", "floor": "FLOOR", "negative": "SCALE", "saturate": None, "choose": None}


class Writer:
    """Makes the nodes of the formulas that something asks for."""

    def __init__(self, g, maths, sources):
        self.g, self.sources, self.split = g, sources, {}
        self.mates = {}
        for formula in maths.all.values():
            self.mates.setdefault(formula.group, []).append(formula)

    def reach(self, roots):
        """Every formula behind roots, each after the ones it is made of."""
        seen, order, stack = set(), [], [(r, False) for r in roots if isinstance(r, Formula)]
        while stack:
            formula, ready = stack.pop()
            if ready:
                order.append(formula)
                continue
            if formula.number in seen:
                continue
            seen.add(formula.number)
            stack.append((formula, True))
            stack.extend((a, False) for a in formula.args if isinstance(a, Formula) and a.number not in seen)
        return order

    def write(self, roots):
        order = [f for f in self.reach(roots) if f.socket is None and f.vector is None]
        wanted = {f.number for f in order}
        for formula in order:
            if formula.socket is None and formula.vector is None:
                self.together(formula, wanted) or self.alone(formula)

    def ready(self, formula):
        return all(isinstance(a, (float, str)) or a.socket is not None or a.vector is not None for a in formula.args)

    def together(self, formula, wanted):
        """x, y and z of one instruction as a vector node, if that takes fewer nodes."""
        if formula.op not in VECTOR:
            return False
        lanes = [f for f in self.mates[formula.group] if f.number in wanted and f.socket is None and f.vector is None][:3]
        if len(lanes) < 2 or not all(self.ready(f) for f in lanes):
            return False
        if formula.op == "choose" and any(f.args[0] is not formula.args[0] for f in lanes):
            return False
        # each lane goes in the place where most of its parts already are
        places = {}
        for f in lanes:
            votes = [a.vector[1] for a in f.args if isinstance(a, Formula) and a.vector]
            free = [i for i in range(3) if i not in places.values()]
            places[f.number] = next((v for v in sorted(set(votes), key=votes.count, reverse=True) if v in free), free[0])
        columns = [[None] * 3 for _ in formula.args]
        for f in lanes:
            for column, value in zip(columns, f.args):
                column[places[f.number]] = value
        if formula.op == "choose":
            columns = columns[1:]
        if sum(self.joined(c) is None for c in columns) > (2 if len(lanes) == 3 else 0):
            return False
        g = self.g
        parts = [self.vector(c) for c in columns]
        if formula.op == "saturate":
            out = g.clamp(parts[0])
        elif formula.op == "negative":
            out = g.v("SCALE", parts[0], scale=-1.0)
        elif formula.op == "choose":
            node = g.n.new("ShaderNodeMix")
            node.data_type = "VECTOR"
            g._set(node.inputs[0], self.scalar(formula.args[0]))
            g._set(node.inputs[4], parts[1])
            g._set(node.inputs[5], parts[0])
            out = node.outputs[1]
        else:
            out = g.v(VECTOR[formula.op], *parts)
        for f in lanes:
            f.vector = (out, places[f.number])
        return True

    def alone(self, formula):
        g, op = self.g, formula.op
        if op in ("unit", "point", "texture"):
            formula.vector = (self.sources[formula.args[0]](self), int(formula.args[1]))
            return
        if op in ("value", "front"):
            formula.socket = self.sources[formula.args[0]](self)
            return
        if op == "dot":
            formula.socket = g.v("DOT_PRODUCT", *(self.vector([None if a == "" else a for a in side]) for side in (formula.args[:3], formula.args[3:])))
            return
        parts = [self.scalar(a) for a in formula.args]
        if op in ONE:
            formula.socket = g.f(ONE[op], parts[0])
        elif op in TWO:
            formula.socket = g.f(TWO[op], *parts)
        elif op == "mad":
            formula.socket = g.f("MULTIPLY_ADD", *parts)
        elif op == "negative":
            formula.socket = g.f("MULTIPLY", parts[0], -1.0)
        elif op == "saturate":
            formula.socket = g.f("ADD", parts[0], 0.0, clamp=True)
        elif op == "no":
            formula.socket = g.f("SUBTRACT", 1.0, parts[0])
        elif op == "eq":
            formula.socket = g.f("COMPARE", parts[0], parts[1], 0.0)
        elif op == "log":
            formula.socket = g.f("LOGARITHM", parts[0], 2.0)
        elif op == "choose":
            node = g.n.new("ShaderNodeMix")
            for socket, value in zip((node.inputs[0], node.inputs[3], node.inputs[2]), parts):
                g._set(socket, value)
            formula.socket = node.outputs[0]
        else:
            raise Unsupported("operation " + op)

    def scalar(self, value):
        if isinstance(value, float):
            return value
        if value.socket is None:
            socket, lane = value.vector
            key = socket.as_pointer()
            if key not in self.split:
                self.split[key] = self.g.sep(socket)
            value.socket = self.split[key][lane]
        return value.socket

    def joined(self, values):
        """Three values that need no new node to be a vector: numbers, or a vector as it is. None otherwise."""
        some = [v for v in values if v is not None]
        if known(*some):
            return tuple(0.0 if v is None else v for v in values)
        if all(v is some[0] for v in some) and some[0].socket is not None:
            return some[0].socket
        homes = [isinstance(v, Formula) and v.vector for v in values]
        first = next((h for h in homes if h), None)
        if first and all(v is None or h and h[0] == first[0] and h[1] == i for i, (v, h) in enumerate(zip(values, homes))):
            return first[0]
        return None

    def vector(self, values):
        found = self.joined(values)
        if found is not None:
            return found
        node = self.g.n.new("ShaderNodeCombineXYZ")
        for socket, value in zip(node.inputs, values):
            if value is not None:
                self.g._set(socket, self.scalar(value))
        return node.outputs[0]


# ---------------------------------------------------------------- what a program reads

class Lamp:
    """The light that a pass draws: towards it and its colour, whether it is on, its shadow, and near for one with a place."""

    def __init__(self, key, towards, colour, on, shade=None, near=None):
        self.key, self.towards, self.colour, self.on, self.shade, self.near = key, towards, colour, on, shade, near


class Material(xk.Inputs):
    """The geometry, the light and the values of a material, for the programs of its shader."""

    def __init__(self, builder, material, info, g, props):
        xk.MaterialInputs.__init__(self, builder, material.node_tree, info, g)
        self.material, self.props = material, props
        self.settings = xk.settings(builder.data)
        self.maths, self.sources, self.made = Maths(), {}, {}
        self.lit = bool(builder.xukmi_light)
        # the iris of a character: the take moves its pictures and shows the drawings inside it (character_face)
        self.eye = hasattr(builder, "eye_drawings") and character_face.is_iris(info)
        self.drawings = builder.eye_drawings if self.eye else {}
        self.L, self.light_color, self.light_on = (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 0.0
        if self.lit:
            light = g.n.new("ShaderNodeGroup")
            light.node_tree, light.label = xk.light_group(builder.tag, builder.sun_index), "Main light"
            self.L, self.light_color, self.light_on = light.outputs["L"], light.outputs["Color"], light.outputs["Activa"]
        self.ramp_tree = xk.ramp_group(builder, self.settings)
        self.lamp = self.main = Lamp("", self.L, self.light_color, self.light_on, self.shadow_factor()) if self.lit else None

    def another(self, index):
        """The light with that number in the scene, for its own pass."""
        g, node = self.g, self.g.n.new("ShaderNodeGroup")
        source = self.builder.sources[index]
        node.label = source.name
        if source.data.type == "SUN":
            node.node_tree = xk.light_group(self.builder.tag, index)
            towards, on = node.outputs["L"], node.outputs["Activa"]
            channels = self.builder.shadow_channels
            shade = self.shadow_factor(lamp=source, towards=towards, on=on, channel=channels.index(index)) if index in channels and source.data.use_shadow else None
            return Lamp(f" {index}", towards, node.outputs["Color"], on, shade)
        node.node_tree = xk.point_group(self.builder, index)
        offset = g.sub(node.outputs["P"], self.geometry().outputs["Position"])
        reach = g.f("MULTIPLY", g.f("SQRT", node.outputs["A"]), 0.2)        # 1 / range, from Unity's 25 / range^2
        cone = 1.0
        if source.data.type == "SPOT":
            from .escenario_atenuacion import cone as spot
            cone = spot(g, source, g.v("NORMALIZE", offset))[1]
        return Lamp(f" {index}", offset, node.outputs["C"], node.outputs["E"], near=(reach, cone))

    def once(self, name, make):
        """A source of nodes: made when the first formula that uses it is written."""
        self.sources[name] = lambda writer: self.made[name] if name in self.made else self.made.setdefault(name, make(writer))
        return name

    def lanes(self, kind, name, make, low=-NOWHERE, high=NOWHERE):
        name = self.once(name, make)
        return [self.maths.make(kind, name, str(i), low=low, high=high) for i in range(3)]

    def number(self, name, make, low=-NOWHERE, high=NOWHERE):
        return self.maths.make("value", self.once(name, make), low=low, high=high)

    # -------------------------------------------- geometry, on Unity's axes

    def geometry(self):
        if "geometry" not in self.made:
            self.made["geometry"] = self.g.n.new("ShaderNodeNewGeometry")
        return self.made["geometry"]

    def turned(self, socket, back=False):
        """A vector of Blender's axes on Unity's. back: Blender had turned it towards the camera on back faces."""
        g = self.g
        lanes = g.sep(socket)
        node = g.n.new("ShaderNodeCombineXYZ")
        signs = []
        for unity in range(3):
            blender = max(range(3), key=lambda i: abs(UNITY_TO_BLENDER[i][unity]))
            g._set(node.inputs[unity], lanes[blender])
            signs.append(UNITY_TO_BLENDER[blender][unity])
        out = g.v("MULTIPLY", node.outputs[0], tuple(signs)) if signs != [1.0] * 3 else node.outputs[0]
        if back:
            out = g.v("SCALE", out, scale=g.f("MULTIPLY_ADD", self.geometry().outputs["Backfacing"], -2.0, 1.0))
        return out

    def dot(self, _):
        place = self.g.n.new("ShaderNodeTexCoord").outputs["Window"]
        return self.g.v("MULTIPLY", place, (2.0 * SCREEN[0], 2.0 * SCREEN[1], 0.0))

    def axis(self, color):
        node = self.g.n.new("ShaderNodeNormalMap")
        node.uv_map = "UVMap"
        node.inputs["Color"].default_value = color
        return self.turned(node.outputs["Normal"], back=True)

    def vertex(self, name):
        """The four lanes of something that a mesh has at each point."""
        kind, number = name.rstrip("0123456789"), int(name[len(name.rstrip("0123456789")):] or 0)
        if kind == "POSITION":
            return [0.0, 0.0, 0.0, 1.0]
        if kind == "NORMAL":
            return [*self.lanes("unit", "normal", lambda _: self.turned(self.geometry().outputs["Normal"], back=True), -1.0, 1.0), 0.0]
        if kind == "TANGENT":
            tangent = lambda _: self.axis((1.0, 0.5, 0.5, 1.0))

            def sign(writer):
                g = self.g
                normal, along = (self.sources[k](writer) for k in ("normal", "tangent"))
                return g.v("DOT_PRODUCT", g.v("CROSS_PRODUCT", normal, along), self.axis((0.5, 1.0, 0.5, 1.0)))
            self.vertex("NORMAL0")
            return [*self.lanes("unit", "tangent", tangent, -1.0, 1.0), self.number("tangent sign", sign, -1.0, 1.0)]
        if kind == "TEXCOORD" and number < len(UV_SETS):
            def uv(_):
                node = self.g.n.new("ShaderNodeUVMap")
                node.uv_map = UV_SETS[number]
                return node.outputs[0]
            return [*self.lanes("point", f"uv{number}", uv)[:2], 0.0, 0.0]
        if kind == "COLOR":
            def color(_):
                node = self.made["color node"] = self.g.n.new("ShaderNodeVertexColor")
                node.layer_name = "Color"
                return node.outputs["Color"]
            alpha = self.number("color alpha", lambda w: (self.sources["color"](w), self.made["color node"].outputs["Alpha"])[1], 0.0, 1.0)
            return [*self.lanes("point", "color", color, 0.0, 1.0), alpha]
        raise Unsupported("mesh data " + name)

    # -------------------------------------------- numbers of the material and of Studio

    def constant(self, name, lane):
        info = self.info
        if name in self.props:
            kind, default = self.props[name]
            if kind == "Color" or kind == "Vector" and name in info["colores"]:
                rgba = info["colores"].get(name, default)
                if lane == 3:
                    return self.animated(name + ".a", float(rgba[3]))
                value = linear_color(rgba)[:3] + [1.0]
                if name in info.get("kk_animado", ()) or name in EDITED:
                    def node(_):
                        socket = self.builder.color_node(self.tree, info, name, value, always=True)
                        socket.node.label = socket.node.label or name
                        return socket
                    return self.lanes("point", name, node, 0.0)[lane]
                return float(value[lane])
            if name == "_exppower" and self.drawings:
                return 1.0 if lane == 0 else 0.0
            if kind in ("Float", "Range"):
                return self.animated(name, float(info["valores"].get(name, default))) if lane == 0 else 0.0
            if kind == "Vector":
                return float(info["vectores"].get(name, default)[lane])
        if name.endswith("_ST"):
            if name == "_RampG_ST":                 # ramp_group does it
                return (1.0, 1.0, 0.0, 0.0)[lane]
            entry = tiling(info, name[:-3])
            value = float((*entry["escala"], *entry["desplazamiento"])[lane])
            if self.eye and name[:-3] in character_face.IRIS_TEXTURES and name[:-3] in info["texturas"]:
                return self.number(f"{name}.{lane}", lambda _: character_face.gaze_node(self.g, name[:-3], lane, value))
            return value
        if name in ("_ambientshadowG", "_ambientshadow", "_LineColorG"):
            return float((self.settings.get(name) or (0.0, 0.0, 0.0, 0.0))[lane])
        if name in ("_linewidthG", "_FaceNormalG", "_FaceShadowG"):
            return float(self.settings.get(name) or 0.0) if lane == 0 else 0.0
        lamp = self.lamp
        if name == "_LightColor0":
            if lamp is None:
                return 0.0
            return 1.0 if lane == 3 else self.lanes("point", "light colour" + lamp.key, lambda _: lamp.colour, 0.0)[lane]
        if name == "_WorldSpaceLightPos0":
            if lamp is None or lane == 3:
                return float(lamp is not None and lamp.near is not None)
            if lamp.near:
                return self.lanes("point", "way to the light" + lamp.key, lambda _: self.turned(lamp.towards))[lane]
            return self.lanes("unit", "light direction" + lamp.key, lambda _: self.turned(lamp.towards), -1.0, 1.0)[lane]
        if name == "unity_WorldToLight":            # the point, which is the origin, in ranges of the light
            if lane < 12 or lane == 15:
                return float(lane // 4 == lane % 4)
            return self.lanes("point", "place in the light" + lamp.key, lambda _: self.g.v("SCALE", self.turned(lamp.towards), scale=lamp.near[0]))[lane - 12]
        if name == "_WorldSpaceCameraPos":
            return 0.0 if lane == 3 else self.lanes("unit", "view", lambda _: self.turned(self.geometry().outputs["Incoming"]), -1.0, 1.0)[lane]
        if name == "_Time":
            return float(self.builder.data.get("tiempo", 0.0)) * (0.05, 1.0, 2.0, 3.0)[lane]
        if name == "_TimeEditor":
            return float(info["vectores"].get(name, (0.0,) * 4)[lane])
        if name in ("unity_ObjectToWorld", "unity_WorldToObject"):
            return float(lane // 4 == lane % 4)
        if name == "unity_WorldTransformParams":
            return float(lane == 3)
        if name == "_ScreenParams":
            # What is drawn as a mesh of dots asks which dot of the screen this is. For the program every point is in the
            # middle of the screen, so the size of the screen carries the dot.
            return self.lanes("point", "dot", self.dot, 0.0, 2.0 * max(SCREEN))[lane] if lane < 2 else 1.0
        if name == "unity_MatrixVP":
            return float(lane == 15)
        if name in ("_ProjectionParams", "unity_LightmapST", "unity_DynamicLightmapST", "unity_ProbeVolumeParams"):
            return 0.0                              # the place on the screen, which only the shadow asks for, and what Studio does not use
        ambient = self.builder.data.get("ambiente") or {}
        if name == "glstate_lightmodel_ambient":
            return 0.0 if lane == 3 else linear_color(ambient.get("color", (0, 0, 0, 1)))[lane] * 0.5
        if name.startswith("unity_SH"):
            sh = ambient.get("sh") or [0.0] * 27
            if name == "unity_SHC":
                return 1.0 if lane == 3 else float(sh[9 * lane + 8])
            c = sh[9 * "rgb".index(name[-1]):][:9]
            return float((c[3], c[1], c[2], c[0] - c[6])[lane] if name[-2] == "A" else (c[4], c[5], 3 * c[6], c[7])[lane])
        raise Unsupported("the value " + name)

    def animated(self, name, value):
        if name not in self.info.get("kk_animado", ()):
            return value
        return self.number(name, lambda _: self.builder.value_node(self.tree, self.info, name, value))

    # -------------------------------------------- textures

    def sample(self, name, uv):
        if name == "_ShadowMapTexture":
            lamp = self.lamp
            return [1.0 if lamp is None or lamp.shade is None else self.number("shadow" + lamp.key, lambda _: lamp.shade, 0.0, 1.0)] * 4
        if name == "_LightTexture0":                # how a light with a place fades: Unity's table by the square of the distance
            from .escenario_atenuacion import unity_radial
            lamp, key = self.lamp, "fading" + self.lamp.key

            def fading(writer):
                fade = unity_radial(self.g, writer.scalar(uv[0]))
                return fade if known(lamp.near[1]) else self.g.f("MULTIPLY", fade, lamp.near[1])
            faded = self.number(key, fading, 0.0, 1.0)
            faded.args = (key, uv[0])
            return [faded] * 4
        if name.startswith("unity_SpecCube"):
            return [0.0] * 4
        uv = [0.0 if known(v) and math.isnan(v) else v for v in uv]     # D3D11 reads there
        key = f"{name} {[v if known(v) else v.number for v in uv]}"
        if name == "_RampG":
            ramp = self.number(key, lambda w: self.ramp(w.scalar(uv[0])), 0.0, 1.0)
            ramp.args = (key, uv[0])                # what has to be written first
            return [ramp] * 4
        if name == "_expression" and self.drawings:
            return self.drawing(key, uv)
        entry = self.info["texturas"].get(name)
        kind = self.props.get(name, ("Texture", "white"))[1]
        if entry is None:
            if name not in self.props:
                raise Unsupported("the picture " + name)
            return list(WHITE.get(kind, WHITE["gray"]))
        image = key + " image"

        def make(writer):
            where = writer.vector([uv[0], uv[1], None])
            if not hasattr(where, "is_output"):
                node = self.g.n.new("ShaderNodeCombineXYZ")
                node.inputs[0].default_value, node.inputs[1].default_value = where[:2]
                where = node.outputs[0]
            self.made[image] = self.builder.texture(self.tree, self.info, name, vector=where, st=NO_TILING)
            return self.made[image].outputs["Color"]
        colour = self.lanes("texture", key, make, 0.0, 1.0)
        alpha = self.maths.make("value", self.once(key + " alpha", lambda w: (self.sources[key](w), self.made[image].outputs["Alpha"])[1]), low=0.0, high=1.0)
        for formula in (*colour, alpha):            # its coordinates have to be written first
            formula.args = (formula.args[0], *(formula.args[1:2] or ("0",)), *uv)
        if kind == "bump":                          # Unity keeps x in the alpha; the exported picture has it in the red
            return [1.0, colour[1], 1.0, colour[0]]
        return [*colour, alpha]


    def drawing(self, key, uv):
        """The drawings of the eye patterns as one picture: the one that is shown now, or nothing."""
        drawn = self.info["texturas"].get("_expression")
        now = self.builder.data["texturas"][drawn["textura"]]["nombre"] if drawn else ""

        def make(writer):
            colour = alpha = None
            for picture, part, weight in character_face.drawing_nodes(self.g, self.material, self.drawings, writer.vector([uv[0], uv[1], None]), now):
                picture = self.g.v("SCALE", picture, scale=weight)
                colour = picture if colour is None else self.g.add(colour, picture)
                alpha = part if alpha is None else self.g.f("ADD", alpha, part)
            self.made[key + " alpha socket"] = alpha
            return colour
        colour = self.lanes("texture", key, make, 0.0, 1.0)
        alpha = self.maths.make("value", self.once(key + " alpha", lambda w: (self.sources[key](w), self.made[key + " alpha socket"])[1]), low=0.0, high=1.0)
        for formula in (*colour, alpha):            # its coordinates have to be written first
            formula.args = (formula.args[0], *(formula.args[1:2] or ("0",)), *uv)
        return [*colour, alpha]


def follow(x, name, number, words):
    """The outputs of a pass of a shader for a material, and where it draws nothing."""
    (code, goes_in, goes_out), constants, textures = program(name, number, "vertex", words)
    maths = x.maths

    def constant_of(table):
        def constant(slot, register, lane):
            entry = table.get((slot, register, lane))
            return x.constant(*entry) if entry else 0.0
        return constant

    def picture(table):
        return lambda register, uv: x.sample(table[register], uv)
    inputs = {}
    for register, parts in goes_in.items():
        for semantic, _ in parts:
            for lane, value in enumerate(x.vertex(semantic)):
                inputs[register, lane] = value
    passed, _ = run(code, inputs, constant_of(constants), picture(textures), maths)
    meanings = {(semantic, lane): passed.get((register, lane), 0.0) for register, parts in goes_out.items() for semantic, mask in parts for lane in mask}
    (code, goes_in, _), constants, textures = program(name, number, "fragment", words)
    inputs = {}
    for register, parts in goes_in.items():
        for semantic, mask in parts:
            for lane in mask:
                if semantic.startswith(("SV_ISFRONTFACE", "VFACE")):
                    inputs[register, lane] = maths.make("front", x.once("front", lambda _: x.g.f("SUBTRACT", 1.0, x.geometry().outputs["Backfacing"])), low=0.0, high=1.0)
                else:
                    inputs[register, lane] = meanings.get((semantic, lane), 0.0)
    out, thrown = run(code, inputs, constant_of(constants), picture(textures), maths)
    return [out.get((0, lane), 0.0) for lane in range(4)], thrown


def pass_of(name, light):
    """Number of the pass with that light mode; the outline is the one without any."""
    for number, one in enumerate(shader(name)["passes"]):
        if one["light"] == light:
            return number
    raise Unsupported("no such pass")


def add_lights(x, name):
    """What the lights after the main one add, each with its pass of the shader: [(colour, whether it is on)]."""
    added = []
    for index in x.builder.more_lights if name in MORE_LIGHTS else ():
        try:
            x.lamp = x.another(index)
            words = "POINT" if x.lamp.near else "DIRECTIONAL SHADOWS_SCREEN" if x.lamp.shade is not None else "DIRECTIONAL"
            out, _ = follow(x, name, pass_of(name, "FORWARDADD"), words)
            added.append(([0.0 if known(v) and math.isnan(v) else v for v in out[:3]], x.lamp.on))
        except Unsupported as reason:
            print(f"KKBridge: {name} without the light {index}: {reason}")
    x.lamp = x.main
    return added


def draw(builder, material, info, name=None, outline=False, then=None):
    """Fills material with the shader's colour pass, or its outline; then(x, colour) can still change the colour. Raises Unsupported, with nothing done to the material
    but its nodes, if that cannot be."""
    name = name or info["shader"]
    found = shader(name)
    if found is None:
        raise Unsupported("the shader is not in the game")
    number = pass_of(name, "" if outline else "FORWARDBASE")
    one = found["passes"][number]
    material.node_tree.nodes.clear()
    g = xk.Graph(material.node_tree)
    x = Material(builder, material, info, g, found["props"])
    have = one["fragment"]
    wanted = [w for w in have if "VERTEXLIGHT_ON" not in w.split()]
    shadowed = [w for w in wanted if "SHADOWS_SCREEN" in w.split()]
    plain = [w for w in wanted if w not in shadowed]
    off = lambda words: (-sum(w.endswith("_OFF") for w in words.split()), len(words))
    words = min(shadowed if x.main is not None and x.main.shade is not None and shadowed and not outline else plain or wanted, key=off)
    out, thrown = follow(x, name, number, words)
    out = [0.0 if known(v) and math.isnan(v) else v for v in out]
    blend = [int(info["valores"].get(v, 0) if isinstance(v, str) else v) for v in one["blend"]]
    if blend == [1, 10] and known(out[3]) and out[3] == 1:
        blend = [1, 0]
    if blend not in ([1, 0], [5, 10], [1, 10], [1, 1]):
        raise Unsupported(f"blending {blend}")
    added = [] if outline else add_lights(x, name)
    writer = Writer(g, x.maths, x.sources)
    writer.write([*out, thrown, *(v for light, _ in added for v in light)])
    colour = writer.vector(out[:3])
    if not hasattr(colour, "is_output"):
        colour = g.rgb(colour)
    for light, on in added:
        colour = g.add(colour, g.v("SCALE", writer.vector(light), scale=on))
    if then:
        colour = then(x, colour)
    kept = 1.0 if known(thrown) and not thrown else g.f("SUBTRACT", 1.0, writer.scalar(thrown))
    writes = bool(one["zwrite"])
    material.use_backface_culling = outline or one["cull"] == 2     # the outline's hull is already turned inside out
    holes = hasattr(kept, "is_output")
    if holes:
        info = dict(info, valores=dict(info["valores"], _Cutoff=0.5))
    if blend == [1, 0]:
        return xk.finish(builder, material, info, g, colour, kept, "cut" if holes else "opaque")
    if blend == [1, 1]:
        if holes:
            colour = g.v("SCALE", colour, scale=kept)
        return xk.finish(builder, material, info, g, colour, 1.0, "add")
    alpha = writer.scalar(out[3])
    if blend == [5, 10]:
        alpha = g.f("MULTIPLY", alpha, kept) if holes else alpha if hasattr(alpha, "is_output") else g.f("ADD", alpha, 0.0)
        return xk.finish(builder, material, info, g, colour, alpha, "blend", dithered=writes)
    through = g.f("SUBTRACT", 1.0, alpha)
    if holes:
        return xk.finish(builder, material, info, g, colour, kept, "cut", through=None if builder.illustration else through)
    return xk.finish(builder, material, info, g, colour, g.f("ADD", 1.0, 0.0), "blend", through=through)


def bones():
    """{number that Studio saves: (bone, group)} of the bones that a scene can pose, from Studio's own list."""
    from .game_bundle import table
    rows = table(game_folder() / "abdata" / "studio" / "info" / "00.unity3d", "Bone_00")
    return {row[0]: (row[1], int(row[3])) for row in rows[1:]}
