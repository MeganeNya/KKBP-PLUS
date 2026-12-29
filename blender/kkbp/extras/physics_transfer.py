"""The physics of one exported character on another one.

What travels are the settings (damping, elasticity, stiffness, inertia, radius, gravity and force),
never the movement: the live physics works that out again on the bones, the colliders and the body
of the character that receives them, as CharaStudio does.

- Breasts and buttocks: every character has the same chains. The game works the ones of the bust out
  from its softness and its size, so they are carried to the size of the new body in the same way.
- Skirts: chain by chain, spread along the length of each one.
- Hair and accessories: only the pieces that both characters wear. The others keep their own settings,
  which came with the piece.
"""

import copy
import json
import re
from collections import defaultdict
from pathlib import Path

import bpy
import numpy as np

from . import export_previews
from . import studio_physics as source


TAKEN = "kkbp_live_physics_from"
KEYS = ("damping", "elasticity", "stiffness", "inert", "radius")
BUST = ("damping", "elasticity", "stiffness")
NUMBER = re.compile(r"(?: -?\d+)?(?:\.\d{3})?$")          # what KKBP adds to repeated names
SKIRT = re.compile(r"^cf_[jd]_sk_", re.I)


def plain(name):
    return NUMBER.sub("", name or "")


def bust_values(game, soft, size):
    """How loose the bust is, from its softness and its size (1 = 100 in the maker), with the numbers of the user's game."""
    rate = min(max(soft * size + game["more"], 0), 1)
    return {key: float(np.interp(rate, np.linspace(0, 1, len(game[key])), game[key])) for key in BUST}


def bust_gravity(game, soft, weight, size):
    """What the weight adds to the gravity of the bust."""
    low, high = game["gravity"]
    return (low + (high - low) * weight) * size * max(soft, 0) * game["part"]


def read(folder):
    """The settings of an exported character."""
    from . import character_sliders, studio_live
    folder = Path(folder)
    entries = source.read_export(folder / source.DYNAMIC_BONES)
    if not entries:
        raise ValueError("That character was exported without physics.")
    first = min(entry.get("CoordinateType", 0) for entry in entries)
    items = source.read_export(folder / source.EDIT_BONES)
    references, nested = {item["boneName"]: item for item in items}, defaultdict(list)
    for child, parent in studio_live.unity_parents(items).items():
        nested[parent].append(child)
    entries = [entry for entry in entries if entry.get("CoordinateType", 0) == first]
    chains, complete = [], {entry.get("Root") for entry in entries if entry.get("ParticleBones")}
    for entry in entries:
        if not entry.get("Weight"):
            continue
        if not entry.get("ParticleBones"):
            if entry.get("Root") in complete:           # the same rule as build_config: a repeated one is not simulated
                continue
            complete.add(entry.get("Root"))
            entry = {**entry, **(studio_live.rebuild_particles(entry, references, nested) or {})}
        names = entry.get("ParticleBones") or []
        lists = [entry.get("Particle" + key.capitalize()) or [] for key in KEYS]
        if not names or any(len(values) != len(names) for values in lists):
            continue
        chains.append({"names": [plain("" if name == "NULL" else name) for name in names], "root": names[0],
                       "values": [[round(value, 6) for value in values] for values in lists],
                       "gravity": list(studio_live.vector(entry.get("Gravity") or {})),
                       "force": list(studio_live.vector(entry.get("Force") or {}))})
    body = {}
    path = folder / studio_live.VER02
    if path.is_file():
        for chain in json.loads(path.read_text(encoding="utf-8")).get("chains", []):
            particles = chain.get("particles") or []
            if particles and particles[0].get("name"):
                body[particles[0]["name"]] = {
                    "particles": [{key: particle.get(key, 0.0) for key in KEYS} for particle in particles],
                    **{key: chain[key] for key in ("gravity", "force", "weight", "reflectSpeed") if key in chain}}
    info = character_sliders.read_json(folder / character_sliders.INFO)
    info = info[0] if isinstance(info, list) else info
    shape, extra = info.get("ShapeInfoBody") or [], character_sliders.read_extra(folder)
    return {"name": character_name(folder), "folder": str(folder), "chains": chains, "body": body,
            "size": shape[4] if len(shape) > 4 else None, "soft": extra.get("bust_soft", 50) / 100,
            "weight": extra.get("bust_weight", 50) / 100}


def character_name(folder):
    return re.sub(r"^\d{6,}_(?:Studio_)?", "", Path(folder).name).strip() or Path(folder).name


def taken(rig):
    text = rig.get(TAKEN)
    return json.loads(text) if text else None


def onto_body(rig, ver02):
    """KK_DynamicBoneVer02Data.json of this character with the settings that were taken, before fitting them to its body."""
    data = taken(rig)
    if not data or not ver02 or not data["body"]:
        return ver02
    ver02 = copy.deepcopy(ver02)
    for chain in ver02.get("chains", []):
        particles = chain.get("particles") or [{}]
        other = data["body"].get(particles[0].get("name"))
        if other is None or len(other["particles"]) != len(particles):
            continue
        for particle, values in zip(particles, other["particles"]):
            particle.update(values)
        chain.update({key: value for key, value in other.items() if key != "particles"})
    return ver02


def fit_bust(rig, chain, soft, weight, size):
    """The bust chain, already with the settings that were taken, on the size of this body. soft, weight and size are the
    ones of the panel now. True if there was something taken."""
    data = taken(rig)
    if not data or chain["particles"][0].get("name") not in data["body"]:
        return False
    if data["size"] is None:
        return True
    from . import character_sliders
    state = character_sliders.load(rig)
    if state is None:
        return True
    game = state["table"]["bust"]
    # moving the softness or the weight of the panel afterwards still counts
    new_soft = max(data["soft"] + soft - data["own_soft"], 0)
    new_weight = data["weight"] + weight - data["own_weight"]
    before, after = bust_values(game, data["soft"], data["size"]), bust_values(game, new_soft, size)
    for particle in chain["particles"]:
        for key in BUST:
            particle[key] = min(max(particle[key] * after[key] / before[key], 0), 1)
    gravity = list(chain.get("gravity") or (0, 0, 0))
    gravity[1] += bust_gravity(game, new_soft, new_weight, size) - bust_gravity(game, data["soft"], data["weight"], data["size"])
    chain["gravity"] = gravity
    return True


def spread(values, count):
    """The values of a chain along another one with a different number of bones."""
    if len(values) == count:
        return values
    return [float(value) for value in np.interp(np.linspace(0, 1, count), np.linspace(0, 1, len(values)), values)]


def match(chain, others, used):
    """The chain of the other character that is the same piece as this one."""
    names = [plain(particle.get("name")) for particle in chain["particles"]]
    same = [index for index, other in enumerate(others) if other["names"] == names]
    if not same and SKIRT.match(names[0]):
        same = [index for index, other in enumerate(others) if other["names"][0] == names[0]]
        if not same:
            same = [index for index, other in enumerate(others) if SKIRT.match(other["names"][0])][:1]
    if not same:
        return None
    # a piece worn twice: the same copy if it has the same name, or the next one that is free
    index = min(same, key=lambda i: (others[i]["root"] != chain["root"], i in used, i))
    used.add(index)
    return others[index]


def onto_chains(rig, config):
    """The simulation of this character with the settings that were taken for its skirt, hair and accessories."""
    data = taken(rig)
    if not data:
        return config
    used, count = set(), {"skirt": 0, "pieces": 0, "own": 0}
    body = any(chain["root"] in data["body"] for chain in config["chains"] if chain.get("kind") == "ver02")
    for chain in config["chains"]:
        if chain.get("kind") == "ver02":
            continue
        other = match(chain, data["chains"], used)
        if other is None:
            count["own"] += 1
            continue
        for key, values in zip(KEYS, other["values"]):
            for particle, value in zip(chain["particles"], spread(values, len(chain["particles"]))):
                particle[key] = value
        chain["gravity"], chain["force"] = list(other["gravity"]), list(other["force"])
        count["skirt" if SKIRT.match(chain["root"]) else "pieces"] += 1
    config["taken"] = {"from": data["name"], "body": body, **count}
    return config


def summary(config):
    done = config.get("taken") or {}
    parts = (["breasts and buttocks"] if done.get("body") else []) + (["skirt"] if done.get("skirt") else [])
    if done.get("pieces"):
        parts.append(f"{done['pieces']} hair and accessory chains")
    own = f" {done['own']} chains have no equivalent and keep their own." if done.get("own") else ""
    return (f"Physics of {done.get('from')}: " + (", ".join(parts) if parts else "nothing in common") + "." + own)


class take_physics(bpy.types.Operator):
    bl_idname = "kkbp.take_physics"
    bl_label = "Physics from another character"
    bl_description = ("Use the physics settings of another exported character on this one: breasts, buttocks, skirt and the "
                      "hair and accessories that both wear. They are worked out again on this body, as in CharaStudio. "
                      "Export that character from CharaStudio after changing its physics")
    bl_options = {"REGISTER", "UNDO"}

    directory: bpy.props.StringProperty(subtype="DIR_PATH")
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.pmx;*.json;*.png", options={"HIDDEN"})
    display_type: bpy.props.EnumProperty(items=export_previews.DISPLAY, options={"HIDDEN", "SKIP_SAVE"})
    sort_method: bpy.props.EnumProperty(items=export_previews.SORT, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        from . import studio_live
        return (context.object is not None and bool(context.object.get(studio_live.CONFIG))
                and context.mode in {"OBJECT", "POSE"})

    def invoke(self, context, _event):
        from .add_character import default_directory
        return export_previews.open_browser(self, context, default_directory(context))

    def draw(self, _context):
        export_previews.draw_help(self.layout)

    def execute(self, context):
        from . import character_sliders, studio_live
        from .add_character import export_folder
        rig, chosen = context.object, self.filepath or self.directory
        folder = export_previews.export_of(chosen) or export_folder(chosen)
        before, baked = rig.get(TAKEN), bool(rig.get(studio_live.BAKED))
        try:
            if folder is None:
                raise ValueError("That is not a character exported with KKBP.")
            data = read(folder)
            data["own_soft"], data["own_weight"] = data["soft"], data["weight"]
            if character_sliders.load(rig) is not None:
                data["own_soft"], data["own_weight"] = rig.kkbp_sliders.bust_soft / 100, rig.kkbp_sliders.bust_weight / 100
            rig[TAKEN] = json.dumps(data)
            if not studio_live.refit(context, rig):
                raise ValueError("The export of the selected character was not found. Press Live physics to choose it.")
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            restore(rig, before)
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, summary(json.loads(rig[studio_live.CONFIG])) + (" Bake again." if baked else ""))
        return {"FINISHED"}


def restore(rig, before):
    if before:
        rig[TAKEN] = before
    elif TAKEN in rig:
        del rig[TAKEN]


class own_physics(bpy.types.Operator):
    bl_idname = "kkbp.own_physics"
    bl_label = "Its own physics"
    bl_description = "Go back to the physics settings this character was exported with"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and bool(context.object.get(TAKEN)) and context.mode in {"OBJECT", "POSE"}

    def execute(self, context):
        from . import studio_live
        rig = context.object
        restore(rig, None)
        if rig.get(studio_live.CONFIG) and not studio_live.refit(context, rig):
            self.report({"WARNING"}, "The export of this character was not found. Press Live physics to choose it.")
        return {"FINISHED"}


def draw(layout, rig):
    row = layout.row(align=True)
    data = taken(rig)
    row.operator(take_physics.bl_idname, text=f"Physics of {data['name']}" if data else take_physics.bl_label, icon="PASTEDOWN")
    if data:
        row.operator(own_physics.bl_idname, text="", icon="X")
