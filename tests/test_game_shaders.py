"""Draws every shader of your own Koikatsu that KKBridge reads, as nodes, and compares it with following its program in
plain numbers, on random points, lights, views and materials. Nothing is rendered.

KKBP_GAME=/path/to/Koikatsu blender -b --factory-startup -P tests/test_game_shaders.py [-- NAME ...]"""
import importlib
import math
import random
import sys
import tempfile
import types
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parent
ADDON = next(p for p in (ROOT.parent / "blender" / "kkbridge_blender", ROOT / "kkbridge_blender") if p.is_dir())
sys.path[:0] = [str(ROOT)]
package = types.ModuleType("kkbridge_blender")          # its modules, without turning the add-on on
package.__path__ = [str(ADDON)]
sys.modules["kkbridge_blender"] = package
import node_values
S, E, P, xk = (importlib.import_module("kkbridge_blender." + n) for n in ("game_shaders", "studio_scenery", "game_program", "scenery_xukmi"))

POINTS, rng = 60, random.Random(5)
AXES = np.array([[E.UNITY_TO_BLENDER[i][j] for j in range(3)] for i in range(3)])
SETTINGS = {"_ambientshadow": [.31, .49, .64, .08], "_ambientshadowG": [.56, .5, .63, .74], "_LineColorG": [.52, .47, .44, .63], "_linewidthG": .307}
AMBIENT = {"color": [.34, .37, .42, 1], "sh": [rng.uniform(-.1, .3) for _ in range(27)]}


def picture(folder):
    image = bpy.data.images.new("grey", 4, 4)
    image.filepath_raw, image.file_format = str(folder / "grey.png"), "PNG"
    image.save()
    return "grey.png"


def wave(seed):
    r = np.random.default_rng(seed)
    f, phase, low, high = r.integers(1, 3, (4, 2)), r.random(4) * 6.28, r.random(4) * .25, .65 + r.random(4) * .35
    return lambda uv: low + (high - low) * (.5 + .5 * np.sin(6.28318530718 * (uv[:, :1] * f[:, 0] + uv[:, 1:2] * f[:, 1]) + phase))


def unit(v):
    return v / np.linalg.norm(v, axis=1, keepdims=True)


class Numbers(S.Material):
    """The same questions as S.Material, answered with the numbers of one point."""

    def __init__(self, x, at, points, pictures, light):
        self.__dict__.update(x.__dict__)
        self.maths, self.at, self.points, self.pictures, self.light = S.Maths(), at, points, pictures, light

    def pick(self, name):
        return [float(v) for v in np.atleast_1d(self.points[name][self.at])]

    def vertex(self, name):
        kind = name.rstrip("0123456789")
        if kind == "NORMAL":
            return [*self.pick("N"), 0.0]
        if kind == "TANGENT":
            return [*self.pick("T"), *self.pick("w")]
        if kind == "TEXCOORD":
            return [*self.pick("uv" + name[8:]), 0.0, 0.0]
        return [1.0] * 4 if kind == "COLOR" else super().vertex(name)

    def constant(self, name, lane):
        if name == "_LightColor0" and self.light:
            return [*self.pick("light"), 1.0][lane]
        if name in ("_WorldSpaceLightPos0", "_WorldSpaceCameraPos") and lane < 3 and (self.light or name[11] == "C"):
            return self.pick("L" if name[11] == "L" else "V")[lane]
        if name == "_ScreenParams" and lane < 2:
            return self.pick("dot")[lane] * 2.0 * S.SCREEN[lane]
        value = super().constant(name, lane)
        if not isinstance(value, float):            # a colour that is a node
            value = float(E.linear_color(self.info["colores"][name])[lane])
        return value

    def sample(self, name, uv):
        if name == "_ShadowMapTexture" or name.startswith("unity_SpecCube") or name != "_RampG" and name not in self.info["texturas"]:
            return super().sample(name, uv)
        uv = [0.0 if math.isnan(v) else v for v in uv]
        if name == "_RampG":
            return [float(v) for v in self.pictures[name](np.clip([[uv[0]] * 2], 0, 1))[0][:1]] * 4
        r, g, b, a = (float(v) for v in self.pictures[name](np.array([uv]) % 1.0)[0])
        return [1.0, g, 1.0, r] if self.props[name][1] == "bump" else [r, g, b, a]


def follow_numbers(numbers, name, number, words, front):
    make = numbers.maths.make
    numbers.maths.make = lambda op, *a, **k: front if op == "front" else make(op, *a, **k)
    return S.follow(numbers, name, number, words)


def check(name, outline, full, light, folder, file):
    found = S.shader(name)
    props = found["props"]
    textures = [p for p, (kind, _) in props.items() if kind == "Texture"] if full else []
    values = {p: v if not full else rng.uniform(.1, .9) for p, (kind, v) in props.items() if kind in ("Float", "Range")}
    values.update({p: float(rng.random() < .5) for p in values if full and p in ("_alpha_a", "_alpha_b", "_outline")})
    if outline or full:
        values["_outline"] = 0.0
    data = {"texturas": [{"nombre": p, "archivo": file, "uso": "data", "ancho": 4, "alto": 4, "alfa": True, "repetir": "Repeat", "filtro": "Bilinear"} for p in [*textures, "_RampG"]],
            "tiempo": 12.5, "luces": [], "sombreado": dict(SETTINGS, _RampG=len(textures)), "ambiente": AMBIENT}
    info = {"nombre": "TEST", "shader": name, "cola": 2450, "palabras": [], "valores": values,
            "colores": {p: [rng.uniform(.2, 1) for _ in range(4)] if full else v for p, (kind, v) in props.items() if kind == "Color"},
            "vectores": {p: v for p, (kind, v) in props.items() if kind == "Vector"},
            "texturas": {p: {"textura": i, "escala": [rng.uniform(.5, 1.5), 1.2], "desplazamiento": [.1, rng.uniform(0, .4)]} for i, p in enumerate(textures)}}
    builder = E.MaterialBuilder(folder, data, mode="original", tag="TEST")
    builder.xukmi_light, builder.xukmi_points = light, []
    material = bpy.data.materials.new("TEST")
    material.use_nodes = True
    S.draw(builder, material, info, outline=outline)

    r = np.random.default_rng(7)
    N = unit(r.normal(size=(POINTS, 3)))
    T = r.normal(size=(POINTS, 3))
    T = unit(T - (T * N).sum(1, keepdims=True) * N)
    number = S.pass_of(name, "" if outline else "FORWARDBASE")
    one = found["passes"][number]
    front = np.ones(POINTS, bool) if material.use_backface_culling else r.random(POINTS) < .6
    V = unit(r.normal(size=(POINTS, 3)))
    V = np.where((((V * N).sum(1) > 0) == front)[:, None], V, -V)
    points = {"N": N, "T": T, "w": np.where(r.random(POINTS) < .5, 1., -1.), "V": V, "L": unit(r.normal(size=(POINTS, 3))), "light": .25 + r.random((POINTS, 3)) * .9,
              "dot": r.random((POINTS, 2))}
    points.update({f"uv{i}": r.random((POINTS, 2)) for i in range(4)})
    pictures = {p: wave(100 + i) for i, p in enumerate([*textures, "_RampG"])}
    turn = lambda v: v @ AXES.T
    samples = {"N": turn(N), "T": turn(T), "w": -points["w"], "front": front, "V": turn(V), "dot": points["dot"], "uv": {k: points[f"uv{i}"] for i, k in enumerate(E.UV_SETS)}}
    values = node_values.Evaluator(samples, pictures, {xk.LIGHT_GROUP: {"L": turn(points["L"]), "Color": points["light"], "Activa": np.ones(POINTS)}, "KK · Velos": {}, "KK · Proyectores": {}}, POINTS)
    colour, alpha = values.shade(material)

    words = min((w for w in one["fragment"] if "VERTEXLIGHT_ON" not in w and "SHADOWS_SCREEN" not in w), key=lambda w: (-sum(k.endswith("_OFF") for k in w.split()), len(w)))
    holder = bpy.data.materials.new("TEST numbers")
    holder.use_nodes = True
    x = S.Material(builder, holder, info, xk.Graph(holder.node_tree), props)
    source, target = one["blend"]
    worst = 0.0
    for at in range(POINTS):
        out, thrown = follow_numbers(Numbers(x, at, points, pictures, light), name, number, words, float(front[at]))
        out = np.nan_to_num(np.array(out))
        want = np.zeros(3) if thrown else out[:3] * (out[3] if source == 5 else 1)
        cover = 0.0 if thrown else {0: 1.0, 10: out[3], 1: 0.0}[int(target)]
        worst = max(worst, np.abs(colour[at] - want).max(), abs(alpha[at] - cover))
    nodes = len(material.node_tree.nodes)
    for m in (material, holder):
        bpy.data.materials.remove(m)
    return worst, nodes, values.warnings


asked = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
assert S.library(), "Koikatsu was not found: set KKBP_GAME"
wrong = []
with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    file = picture(folder)
    for name in sorted(S.library()):
        if asked and name.removeprefix(S.PREFIX) not in asked:
            continue
        for outline in (False, True):
            if outline and not any(p["light"] == "" for p in S.shader(name)["passes"]):
                continue
            try:
                result = [check(name, outline, full, light, folder, file) for full, light in ((True, True), (False, True), (True, False))]
            except P.Unsupported as problem:
                print(f"BAD {name}: {problem}")
                wrong.append(name)
                continue
            worst = max(r[0] for r in result)
            print(f"{'ok ' if worst < 1e-3 else 'BAD'} {name.removeprefix(S.PREFIX)}{' (outline)' if outline else ''}: largest difference {worst:.6f}, {result[0][1]} nodes", *result[0][2])
            if not worst < 1e-3:
                wrong.append(name)
if wrong:
    raise SystemExit("Different: " + ", ".join(wrong))
print("OK")
