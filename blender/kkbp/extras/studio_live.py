"""Koikatsu's DynamicBone running live on a KKBP rig, for any Blender animation.

The simulation itself lives in strand_physics.py. This module feeds it the animated pose of the
rig, converted to the Unity frames recorded in KK_EditBoneInfo.json, and writes the
simulated transforms back to the bones that deform the mesh.
"""

from collections import defaultdict
import json
from pathlib import Path

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector

from . import arm_collision, body_collision
from . import character_sliders
from . import fast_outline
from . import motion_adapt
from . import physics_transfer
from . import strand_physics
from . import studio_physics as source
from .studio_motion import (UNITY_TO_BLENDER, capture_bone, kkbp_name, rigify_deform_names,
                            set_connected, start_physics, weighted_groups)


CONFIG = "kkbp_live_physics"
SOURCE = "kkbp_live_source"
COLLECTION = "kkbp_live_targets"
VER02 = "KK_DynamicBoneVer02Data.json"
PREVIOUS_MUTES = "kkbp_live_previous_mutes"
DISCONNECTED = "kkbp_live_disconnected"
BAKED = "kkbp_live_baked"
STALE = "kkbp_live_stale"            # the body changed after baking
CONSTRAINT = "KKBP · Físicas en vivo"
UNITY = UNITY_TO_BLENDER
UNITY_INVERSE = UNITY_TO_BLENDER.inverted()
_states = {}
_configs = {}


def matrix(values):
    return Matrix([values[index:index + 4] for index in range(0, 16, 4)])


def vector(values):
    return Vector(tuple(values.get(axis, 0.0) for axis in "xyz")) if isinstance(values, dict) else Vector(values)


def unity_parents(items):
    """KK_EditBoneInfo has no hierarchy; a transform's parent is the one whose world
    matrix times the child's local matrix gives the child's world matrix."""
    worlds = {item["boneName"]: matrix(item["worldTransform"]) for item in items}
    # KKBP writes parents before children. Accepting only earlier transforms as parents
    # keeps transforms that share a place (BodyTop and p_cf_body_bone) from forming cycles.
    order = {item["boneName"]: index for index, item in enumerate(items)}
    cells = defaultdict(list)
    for name, world in worlds.items():
        cells[tuple(round(value, 3) for value in world.translation)].append(name)
    parents, orphans = {}, []
    for item in items:
        name = item["boneName"]
        local = matrix(item["transform"])
        if abs(local.determinant()) < 1e-12:
            continue
        expected = worlds[name] @ local.inverted()
        key = tuple(round(value, 3) for value in expected.translation)
        best, best_error = None, 2e-3
        for dx in (-0.001, 0, 0.001):
            for dy in (-0.001, 0, 0.001):
                for dz in (-0.001, 0, 0.001):
                    for candidate in cells.get((round(key[0] + dx, 3), round(key[1] + dy, 3),
                                                round(key[2] + dz, 3)), ()):
                        if order[candidate] >= order[name]:
                            continue
                        other = worlds[candidate]
                        error = max(abs(a - b) for row_a, row_b in zip(other, expected) for a, b in zip(row_a, row_b))
                        # Two transforms in the same place (cf_d_sk_04_00 and its child cf_j_sk_04_00):
                        # the parent is the last one written, because children follow their parent.
                        tie = best is not None and abs(error - best_error) < 2e-6
                        if (order[candidate] > order[best]) if tie else error < best_error:
                            best, best_error = candidate, error
        if best is not None:
            parents[name] = best
        else:
            orphans.append((name, local))
    # Under a joint with a different scale per axis (a head stretched with the sliders) the exported
    # world matrix loses its skew and nothing matches exactly: long hair was left without a parent.
    for name, local in orphans:
        world, best, best_error = worlds[name], None, 0.03
        for candidate in worlds:
            if order[candidate] >= order[name]:
                break
            guess = worlds[candidate] @ local
            distance = (guess.translation - world.translation).length
            if distance > 0.004:
                continue
            error = max(abs(a - b) for row_a, row_b in zip(guess.to_3x3(), world.to_3x3()) for a, b in zip(row_a, row_b))
            if error + distance <= best_error:
                best, best_error = candidate, error + distance
        if best is not None:
            parents[name] = best
            continue
        # KKBP goes down each branch before the next one: the parent is the bone written just before or one of its
        # ancestors. The thumbs of a character with stretched hands were left behind when the arm changed.
        before = items[order[name] - 1]["boneName"] if order[name] else None
        chain = [before, *ancestors(parents, before)] if before in worlds and order[before] < order[name] else []
        errors = []
        for candidate in chain:
            guess = worlds[candidate] @ local
            errors.append((max(abs(a - b) for row_a, row_b in zip(guess, world) for a, b in zip(row_a, row_b)), candidate))
        if errors and min(errors)[0] < 0.1:
            parents[name] = min(errors)[1]
    return parents


def ancestors(parents, name, limit=64):
    """Ancestors of a transform, bounded so a damaged hierarchy can never hang Blender."""
    result, current = [], parents.get(name)
    while current is not None and len(result) < limit and current not in result:
        result.append(current)
        current = parents.get(current)
    return result


def curve_value(text, time):
    """Unity's AnimationCurve.Evaluate for a curve as KKBP writes it, or None if it has no keys."""
    keys = json.loads(text)["keys"] if text else []
    if not keys:
        return None
    if time <= keys[0]["time"]:
        return keys[0]["value"]
    for before, after in zip(keys, keys[1:]):
        if time <= after["time"]:
            span = after["time"] - before["time"]
            if span <= 0:
                return after["value"]
            t = (time - before["time"]) / span
            return ((2 * t ** 3 - 3 * t ** 2 + 1) * before["value"] + (t ** 3 - 2 * t ** 2 + t) * span * before["outtangent"]
                    + (3 * t ** 2 - 2 * t ** 3) * after["value"] + (t ** 3 - t ** 2) * span * after["intangent"])
    return keys[-1]["value"]


def rebuild_particles(chain, references, children):
    """KKBP exports the particles of a chain as the game has them in memory, and that list is empty
    when the chain had not started yet (typical in Studio exports: hair and skirt had no physics).
    They are built again here like DynamicBone.SetupParticles and UpdateParameters do."""
    root = chain.get("Root")
    if root not in references:
        return None
    skipped = set(chain.get("Exclusions") or ()) | set(chain.get("NotRolls") or ())
    end_length, end_offset = chain.get("EndLength", 0.0), vector(chain.get("EndOffset") or {})
    has_end = end_length > 0 or end_offset.length > 0
    names, lengths, offsets = [], [], []

    def world(name):
        return matrix(references[name]["worldTransform"])

    def append(name, above, length):
        if name is None:
            pose = world(names[above])
            if end_length > 0:
                grand = next((parent for parent, found in children.items() if names[above] in found), None)
                step = pose.translation - world(grand).translation if grand else Vector()
                offset = pose.inverted_safe() @ (pose.translation + step) * end_length
            else:
                offset = pose.inverted_safe() @ (pose.translation + end_offset)
            length += (pose @ offset - pose.translation).length
        else:
            offset = Vector()
            if above >= 0:
                length += (world(names[above]).translation - world(name).translation).length
        index = len(names)
        names.append(name or "")
        lengths.append(length)
        offsets.append(offset)
        if name is None:
            return
        for child in children.get(name, ()):
            if child not in skipped and not (child.startswith("o_") and not children.get(child)):  # o_: a mesh
                append(child, index, length)
        if not children.get(name) and has_end:
            append(None, index, length)

    append(root, -1, 0.0)
    total = max(lengths)
    result = {"ParticleBones": names, "ParticleBoneLength": lengths,
              "ParticleEndOffset": [dict(zip("xyz", offset)) for offset in offsets]}
    for key in ("Damping", "Elasticity", "Stiffness", "Inert", "Radius"):
        values = []
        for length in lengths:
            factor = curve_value(chain.get(key + "Distrib"), length / total) if total > 0 else None
            value = chain.get(key, 0.0) * (1.0 if factor is None else factor)
            values.append(max(value, 0.0) if key == "Radius" else min(max(value, 0.0), 1.0))
        result["Particle" + key] = values
    return result


def build_config(rig, chains, colliders, items, ver02=None):
    references = {item["boneName"]: item for item in items}
    parents = unity_parents(items)
    children = defaultdict(int)
    for child, parent in parents.items():
        children[parent] += 1

    # Unity transform -> the rig bone that moves exactly like it (one owner per bone).
    rigify, weighted = rigify_deform_names(), weighted_groups(rig)
    reserved = {rigify[name]: name for name in rigify if rigify[name] in rig.pose.bones}
    bones = {}
    for name in references:
        bone = capture_bone(rig, name, rigify, weighted)
        if bone is not None and reserved.get(bone.name, name) in (name, kkbp_name(name)):
            bones.setdefault(name, bone.name)
    owners = defaultdict(list)
    for name, bone in bones.items():
        owners[bone].append(name)
    bones = {name: bone for name, bone in bones.items() if len(owners[bone]) == 1}

    needed, out_chains, skipped = set(), [], []
    nested = defaultdict(list)
    for item in items:
        if parent := parents.get(item["boneName"]):
            nested[parent].append(item["boneName"])
    complete = {chain.get("Root") for chain in chains if chain.get("ParticleBones")}
    for chain in chains:
        if chain.get("Weight") and not chain.get("ParticleBones") and chain.get("Root") not in complete:
            chain = {**chain, **(rebuild_particles(chain, references, nested) or {})}
            complete.add(chain.get("Root"))
        names = ["" if name == "NULL" else name for name in chain.get("ParticleBones") or []]  # NULL: the free end
        if not chain.get("Weight") or not names:
            skipped.append(chain.get("Root", "?"))
            continue
        known = [name for name in names if name]
        if any(name not in references for name in known):
            skipped.append(chain.get("Root", "?"))
            continue
        particles = []
        for index, name in enumerate(names):
            parent = -1
            if index:
                if name:
                    ancestor = next((item for item in ancestors(parents, name) if item in names[:index]), None)
                    parent = names.index(ancestor) if ancestor is not None else index - 1
                else:
                    parent = index - 1
            value = lambda key: chain.get("Particle" + key, [])[index] if index < len(chain.get("Particle" + key, [])) else chain.get(key, 0.0)
            particles.append({
                "name": name or None, "parent": parent,
                "damping": value("Damping"), "elasticity": value("Elasticity"),
                "stiffness": value("Stiffness"), "inert": value("Inert"), "radius": value("Radius"),
                "end_offset": list(vector(chain.get("ParticleEndOffset", [{}] * len(names))[index] or {})),
                "child_count": children.get(name, 0) if name else 0,
            })
        root = names[0]
        scale = chain.get("ObjectScale", 1.0)
        holder = next((ancestor for ancestor in ancestors(parents, root)
                       if abs(matrix(references[ancestor]["worldTransform"]).col[0].xyz.length - scale) < 0.003),
                      parents.get(root)) or root
        # InitTransforms: every frame Unity puts the chain back on its rest local pose under
        # the root's parent, then simulates. Store those rest locals in Unity space.
        base = parents.get(root) or root
        unity_ref = {name: UNITY_INVERSE @ matrix(references[name]["worldTransform"]) @ UNITY
                     for name in (base, *known)}
        for index, particle in enumerate(particles):
            name = particle["name"]
            if not name:
                continue
            above = base if index == 0 else particles[particle["parent"]]["name"]
            local = unity_ref[above].inverted_safe() @ unity_ref[name]
            particle["local"] = [value for row in local for value in row]
        used_colliders = [name for name in chain.get("Colliders", []) if name in colliders and name in references]
        needed.update((base, holder))
        needed.update(used_colliders)
        out_chains.append({"root": root, "base": base, "particles": particles, "object": holder,
                           "gravity": list(vector(chain.get("Gravity", {}))),
                           "force": list(vector(chain.get("Force", {}))),
                           "colliders": used_colliders})

    # Breasts and buttocks (DynamicBone_Ver02), from the file the game writes next to KKBP's.
    ver02_colliders = (ver02 or {}).get("colliders", {})
    covered = set()
    for chain in (ver02 or {}).get("chains", []):
        names = [particle.get("name") for particle in chain.get("particles", [])]
        known = [name for name in names if name]
        root = chain.get("root")
        # "enabled" is ignored: KKBP turns the physics off while it exports.
        if (not chain.get("weight") or not known or not names[0]
                or root not in references or any(name not in references for name in known)):
            continue
        # cf_j_siri_* / cf_j_bust01_* do not deform themselves (their cf_s_* children do):
        # drive the bone of the same name so the children follow it.
        for name in known:
            if name not in bones and name in rig.pose.bones and name not in owners:
                bones[name] = name
                owners[name].append(name)
        base = parents.get(names[0]) or names[0]
        unity_ref = {name: UNITY_INVERSE @ matrix(references[name]["worldTransform"]) @ UNITY
                     for name in (base, *known)}
        particles = []
        for index, item in enumerate(chain["particles"]):
            particle = dict(item)
            name = particle.get("name")
            if name:
                above = base if index == 0 else names[particle["parent"]]
                local = unity_ref[above].inverted_safe() @ unity_ref[name]
                particle["local"] = [value for row in local for value in row]
            particles.append(particle)
        used_colliders = [name for name in chain.get("colliders", []) if name in ver02_colliders and name in references]
        needed.update((base, root))
        needed.update(used_colliders)
        covered.add(root)
        out_chains.append({"kind": "ver02", "root": names[0], "base": base, "particles": particles, "object": root,
                           "gravity": chain.get("gravity", [0, 0, 0]), "force": chain.get("force", [0, 0, 0]),
                           "colliders": used_colliders, "update_rate": chain.get("updateRate", 60.0),
                           "weight": chain.get("weight", 1.0), "reflect_speed": chain.get("reflectSpeed", 1.0),
                           "heavy_loops": chain.get("heavyLoopMaxCount", 5)})
    skipped = [name for name in skipped if name not in covered]

    # Where each needed transform is in Blender: its skinning bone; for Unity joints that
    # Rigify keeps as ORG bones (cf_j_spine01 -> ORG-Spine), that ORG bone; otherwise it
    # follows its nearest ancestor rigidly (cf_hit_* colliders hang from the joints).
    def frame_bone(name):
        if name in bones:
            return bones[name]
        for key in ("ORG-" + kkbp_name(name), "ORG-" + name):
            if key in rig.pose.bones:
                return key
        return None

    unity = {}
    pending = list(needed)
    while pending:
        name = pending.pop()
        if name in unity:
            continue
        parent = parents.get(name)
        bone = frame_bone(name)
        unity[name] = {"ref": references[name]["worldTransform"], "bone": bone,
                       "parent": parent if bone is None else None}
        if bone is None and parent is not None:
            pending.append(parent)
    outputs = {name: bones[name] for chain in out_chains for particle in chain["particles"]
               if (name := particle["name"]) and name in bones}
    for name in outputs:
        if name not in unity:
            unity[name] = {"ref": references[name]["worldTransform"], "bone": bones[name], "parent": None}
    collider_data = {}
    for chain in out_chains:
        for name in chain["colliders"]:
            if chain.get("kind") == "ver02":
                item = ver02_colliders[name]
                collider_data[name] = {"center": list(item["center"]), "radius": item["radius"],
                                       "height": item["height"], "direction": item["direction"],
                                       "inside": bool(item["bound"])}
            else:
                collider_data[name] = {"center": list(vector(colliders[name].get("Center", {}))),
                                       "radius": colliders[name].get("Radius", 0.0),
                                       "height": colliders[name].get("Height", 0.0),
                                       "direction": colliders[name].get("Direction", 1),
                                       "inside": bool(colliders[name].get("Bound", 0))}
    return {"unity": unity, "chains": out_chains, "colliders": collider_data, "outputs": outputs,
            "game_fps": (ver02 or {}).get("gameFps")}, skipped


class Runtime:
    """Parsed configuration plus the simulation state of one rig."""

    def __init__(self, rig, config):
        self.unity = {}
        for name, data in config["unity"].items():
            reference = matrix(data["ref"])
            rest_inverse = None
            if data["bone"] and data["bone"] in rig.data.bones:
                rest_inverse = rig.data.bones[data["bone"]].matrix_local.inverted_safe()
            self.unity[name] = (data["bone"], data["parent"], reference, reference.inverted_safe(), rest_inverse)
        self.colliders = {name: strand_physics.Collider(Vector(data["center"]), data["radius"], data["height"],
                                                      data["direction"], data["inside"])
                          for name, data in config["colliders"].items()}
        self.chains = []
        for data in config["chains"]:
            if data.get("kind") == "ver02":
                chain = strand_physics.SoftChain([strand_physics.SoftPoint(item) for item in data["particles"]],
                                              data["gravity"], data["force"], data["update_rate"], data["weight"],
                                              [self.colliders[name] for name in data["colliders"]],
                                              data["reflect_speed"], data["heavy_loops"])
                locals_ = [matrix(item["local"]) if item.get("local") else None for item in data["particles"]]
                self.chains.append((data, chain, locals_))
                continue
            particles = [strand_physics.Particle(item["name"], item["parent"], item["damping"], item["elasticity"],
                                               item["stiffness"], item["inert"], item["radius"],
                                               item["end_offset"], item["child_count"])
                         for item in data["particles"]]
            chain = strand_physics.Chain(particles, data["gravity"], data["force"], 60.0, 1.0,
                                       [self.colliders[name] for name in data["colliders"]])
            locals_ = [matrix(item["local"]) if item.get("local") else None for item in data["particles"]]
            self.chains.append((data, chain, locals_))
        self.outputs = {name: (bone, rig.data.bones[bone].matrix_local.copy())
                        for name, bone in config["outputs"].items() if bone in rig.data.bones}
        self.game_fps = config.get("game_fps") or 0
        self.frame = None
        self.action = None
        self.previous = None  # last frame's animated input, for the game frames in between
        self.clock = 0.0
        self.contacts = None
        if rig.get(body_collision.ENABLED):
            try:
                self.contacts = body_collision.Contacts(rig, self)
            except ValueError as error:
                print("KKBP body collision ·", rig.name, "·", error)
        if self.contacts:
            for (data, chain, _), strand in zip(self.chains, self.contacts.chains):
                if strand is not None:
                    chain.contact = body_collision.Contact(strand)
                    # The real body replaces the game's spheres, which kept a skirt up to 6 cm away.
                    # The ones on arms and hands stay: the body only covers trunk, head and legs.
                    replaced = {id(self.colliders[name]) for name in data["colliders"]
                                if not body_collision.ARM_COLLIDER.search(name) and not self.colliders[name].inside}
                    chain.colliders = [collider for collider in chain.colliders if id(collider) not in replaced]
        self.arms = None
        if rig.get(arm_collision.ENABLED):
            try:
                self.arms = arm_collision.Arms(rig)
            except ValueError as error:
                print("KKBP arm collision ·", rig.name, "·", error)

    def reset(self):
        for _, chain, _ in self.chains:
            chain.ready = False
        if self.contacts:
            self.contacts.forget()
        if self.arms:
            self.arms.reset()
        self.previous = None
        self.clock = 0.0

    def step(self, evaluated, delta_time, game_fps=0.0):
        """Simulate up to this Blender frame. With game_fps the physics runs the game frames
        that fall between the previous Blender frame and this one, on the pose interpolated
        between both: with IllusionFixes' KK_Fix_DynamicBones the motion only counts on frames
        with a 60 Hz step, so how much it bounces depends on the game's frame rate."""
        world = evaluated.matrix_world
        frames = {}

        def blender_frame(name):
            if name in frames:
                return frames[name]
            bone, parent, reference, reference_inverse, rest_inverse = self.unity[name]
            if bone and rest_inverse is not None and bone in evaluated.pose.bones:
                result = world @ evaluated.pose.bones[bone].matrix @ rest_inverse @ reference
            elif parent is not None:
                result = blender_frame(parent) @ self.unity[parent][3] @ reference
            else:
                result = world @ reference
            frames[name] = result
            return result

        def unity_frame(name):
            return UNITY_INVERSE @ blender_frame(name) @ UNITY

        colliders_now = {name: unity_frame(name) for name in self.colliders}
        inputs = []
        for data, chain, locals_ in self.chains:
            animated = []
            base = unity_frame(data["base"])
            for index, item in enumerate(data["particles"]):
                if not item["name"]:
                    animated.append(None)
                    continue
                above = base if index == 0 else animated[item["parent"]]
                animated.append(above @ locals_[index])
            holder = unity_frame(data["object"])
            inputs.append((animated, holder.translation.copy(), holder.col[0].xyz.length))
        if self.contacts:
            inputs = self.contacts.drape(evaluated, inputs, [unity_frame(data["base"]) for data, _, _ in self.chains])

        results = {}
        for (data, chain, locals_), simulated in zip(self.chains, self.advance(inputs, colliders_now,
                                                                             delta_time, game_fps)):
            for index, item in enumerate(data["particles"]):
                name = item["name"]
                if name in self.outputs and index in simulated:
                    results[name] = UNITY @ simulated[index] @ UNITY_INVERSE
        poses = {}
        for name, simulated in results.items():
            bone, rest = self.outputs[name]
            poses[bone] = simulated @ self.unity[name][3] @ rest
        return poses

    def advance(self, inputs, colliders_now, delta_time, game_fps=0.0):
        """Run the physics up to this frame. `inputs`: per chain (animated Unity matrices,
        object position, object scale); `colliders_now`: Unity matrix per collider.
        Returns the simulated Unity matrices per chain."""
        previous = self.previous
        emulate = (game_fps > 0 and delta_time > 0 and previous is not None
                   and all(chain.ready for _, chain, _ in self.chains))
        if emulate:
            step = 1.0 / game_fps
            self.clock += delta_time
            while self.clock >= step - 1e-9:
                self.clock -= step
                self._game_frame(previous, inputs, colliders_now, 1.0 - self.clock / delta_time, step)
        else:
            self.clock = 0.0
        for name, collider in self.colliders.items():
            collider.world = colliders_now[name]
        cones = self.contacts.cones if self.contacts else None
        self.place_body(cones)
        self.previous = {"colliders": colliders_now, "chains": inputs, "body": cones}
        if not emulate and cones is None:
            return [chain.update(animated, position, scale, delta_time)
                    for (_, chain, _), (animated, position, scale) in zip(self.chains, inputs)]
        if not emulate:
            for (_, chain, _), (animated, position, scale) in zip(self.chains, inputs):
                chain.frame(animated, position, scale, delta_time)
        if cones is not None:
            self.contacts.rest_on_body([chain for _, chain, _ in self.chains])
        return [chain.apply(animated, scale) for (_, chain, _), (animated, _, scale) in zip(self.chains, inputs)]

    def place_body(self, cones):
        if cones is not None:
            for _, chain, _ in self.chains:
                if getattr(chain, "contact", None) is not None:
                    chain.contact.place(cones)

    def _game_frame(self, previous, inputs, colliders_now, u, delta_time):
        """One game frame at `u` (0 = previous Blender frame, 1 = this one). The pose and the
        colliders are interpolated only if some chain takes a physics step on this frame."""
        placed = []

        def place_colliders():
            if not placed:
                for name, collider in self.colliders.items():
                    collider.world = previous["colliders"][name].lerp(colliders_now[name], u)
                if self.contacts:
                    self.place_body(previous["body"] + (self.contacts.cones - previous["body"]) * u)
                placed.append(True)

        for (data, chain, locals_), (animated, position, scale), (old, old_position, old_scale) in zip(
                self.chains, inputs, previous["chains"]):
            def world(animated=animated, old=old):
                place_colliders()
                return [None if now is None else before.lerp(now, u) for before, now in zip(old, animated)]
            chain.frame(world, old_position.lerp(position, u), old_scale + (scale - old_scale) * u, delta_time)


def live_rigs(scene):
    # A baked rig plays its keyframes: no simulation needed.
    return (rig for rig in scene.objects if rig.type == "ARMATURE" and rig.get(CONFIG) and not rig.get(BAKED))


@persistent
def reset_live(_dummy):
    _states.clear()
    _configs.clear()


def fast_mode(scene):
    settings = getattr(scene, "kkbp", None)
    return getattr(settings, "live_physics_fast", True)


# CharaStudio's frame rate on this PC when a character was exported without it (vsync, 165 Hz).
DEFAULT_GAME_FPS = 165


def game_fps(scene, runtime):
    """CharaStudio's FPS: the panel value, else the one saved with the character's export."""
    settings = getattr(scene, "kkbp", None)
    chosen = getattr(settings, "live_physics_game_fps", 0)
    return float(chosen or runtime.game_fps or DEFAULT_GAME_FPS)


@persistent
def mute_live(scene, _depsgraph=None):
    # Classic mode: evaluate the rig without last frame's physics before simulating.
    if fast_mode(scene):
        return
    for rig in live_rigs(scene):
        for bone in rig.pose.bones:
            if constraint := bone.constraints.get(CONSTRAINT):
                constraint.mute = True


@persistent
def update_live(scene, depsgraph=None):
    if depsgraph is None:
        depsgraph = bpy.context.evaluated_depsgraph_get()
    for rig in live_rigs(scene):
        key = (scene.session_uid, rig.session_uid)
        config = rig[CONFIG]
        if key not in _configs or _configs[key][0] != config:
            _configs[key] = (config, Runtime(rig, json.loads(config)))
        runtime = _configs[key][1]
        frame = scene.frame_current_final
        animation = rig.animation_data
        action = animation.action.session_uid if animation and animation.action else None
        gap = frame - runtime.frame if runtime.frame is not None else 0
        if scene.use_preview_range and frame == scene.frame_preview_start and runtime.frame == scene.frame_preview_end:
            gap = 1
        if runtime.action != action or not 0 < gap <= 3:
            runtime.reset()
            gap = 1
        runtime.frame, runtime.action = frame, action
        simulate(scene, rig, runtime, depsgraph, gap)


def simulate(scene, rig, runtime, depsgraph, gap):
    """Advances one character `gap` frames and moves the targets its bones follow."""
    fast = fast_mode(scene)
    for _, chain, _ in runtime.chains:
        chain.fast = fast
    evaluated = rig.evaluated_get(depsgraph)
    poses = runtime.step(evaluated, gap * scene.render.fps_base / scene.render.fps, game_fps(scene, runtime))
    if runtime.arms:
        runtime.arms.solve(evaluated, depsgraph, poses)
    for bone_name, pose in poses.items():
        constraint = rig.pose.bones[bone_name].constraints.get(CONSTRAINT)
        if constraint and constraint.target:
            constraint.target.matrix_world = pose
            if constraint.mute:  # writing it every frame would re-evaluate the rig again
                constraint.mute = False


# With body collision the clothes also have to follow a pose applied on a still frame, and clothes
# added later have to join in. Both are checked shortly after the last change, never while playing.
REFRESH_DELAY = 0.2


def colliding_rigs(scene):
    return (rig for rig in live_rigs(scene) if rig.get(body_collision.ENABLED) or rig.get(arm_collision.ENABLED))


def refresh_pose():
    context = bpy.context
    scene = context.scene
    if any(window.screen.is_animation_playing for window in context.window_manager.windows):
        return None
    for rig in list(colliding_rigs(scene)):
        if rig.mode not in {"OBJECT", "POSE"} or context.mode.startswith("EDIT"):
            continue
        if rig.get(body_collision.ENABLED) and body_collision.add_modifiers(rig):
            reset_live(None)
        state = _configs.get((scene.session_uid, rig.session_uid))
        depsgraph = context.evaluated_depsgraph_get()
        if state is None:
            update_live(scene, depsgraph)
            continue
        runtime = state[1]
        evaluated, contacts = rig.evaluated_get(depsgraph), runtime.contacts
        moved = (contacts is not None and contacts.cones is not None
                 and abs(contacts.body.now(evaluated) - contacts.cones).max() > 1e-4)
        if moved or runtime.arms is not None and runtime.arms.changed(evaluated, depsgraph):
            runtime.reset()
            simulate(scene, rig, runtime, depsgraph, 1)
    return None


@persistent
def watch_pose(scene, depsgraph):
    if (not bpy.app.background and depsgraph.id_type_updated("OBJECT") and next(colliding_rigs(scene), None)
            and not bpy.app.timers.is_registered(refresh_pose)):
        bpy.app.timers.register(refresh_pose, first_interval=REFRESH_DELAY)


def stop_live(rig, context=None):
    if not rig.get(CONFIG):
        return
    body_collision.set_enabled(rig, False)
    arm_collision.set_enabled(rig, False)
    for bone in rig.pose.bones:
        if constraint := bone.constraints.get(CONSTRAINT):
            bone.constraints.remove(constraint)
    collection = rig.get(COLLECTION)
    if collection:
        for target in list(collection.objects):
            action = target.animation_data.action if target.animation_data else None
            bpy.data.objects.remove(target, do_unlink=True)
            if action is not None and action.users == 0:
                bpy.data.actions.remove(action)
        bpy.data.collections.remove(collection)
    for name, constraint_name in json.loads(rig.get(PREVIOUS_MUTES, "[]")):
        bone = rig.pose.bones.get(name)
        if bone and (constraint := bone.constraints.get(constraint_name)):
            constraint.mute = False
    if context is not None:
        set_connected(context, rig, json.loads(rig.get(DISCONNECTED, "[]")), True)
    for key in (CONFIG, COLLECTION, PREVIOUS_MUTES, DISCONNECTED, BAKED, STALE):
        if key in rig:
            del rig[key]
    reset_live(None)


def set_collision(scene, rig, enabled):
    """The body collision with its arms, if that part is chosen. How many meshes joined."""
    joined = body_collision.set_enabled(rig, enabled)
    arms = enabled and getattr(scene.kkbp, "live_physics_arms", False) and arm_collision.available(rig)
    arm_collision.set_enabled(rig, arms, rig.get(COLLECTION))
    return joined


def configure(context, rig, config):
    stop_live(rig, context)
    previous_mutes = []
    helper = rig.get("kkbp_studio_motion_helper")
    if helper is not None and helper.get(motion_adapt.ADAPTED):
        helper = None  # only the motion of the joints: the physics goes over it
    for bone in rig.pose.bones:
        for constraint in bone.constraints:
            target = getattr(constraint, "target", None)
            if not constraint.mute and target and (target.get(source.OWNER) or target == helper):
                constraint.mute = True
                previous_mutes.append([bone.name, constraint.name])
    outputs = sorted(set(config["outputs"].values()))
    rig[DISCONNECTED] = json.dumps(set_connected(context, rig, outputs, False))
    collection = bpy.data.collections.new("KKBP live physics · " + rig.name)
    context.scene.collection.children.link(collection)
    rig[COLLECTION] = collection
    rig[PREVIOUS_MUTES] = json.dumps(previous_mutes)
    for name in outputs:
        target = bpy.data.objects.new("KKBP · " + name, None)
        collection.objects.link(target)
        target.empty_display_size = 0.02
        target.hide_render = True
        target.hide_set(True, view_layer=context.view_layer)
        constraint = rig.pose.bones[name].constraints.new("COPY_TRANSFORMS")
        constraint.name = CONSTRAINT
        constraint.target = target
        constraint.mute = True
    rig[CONFIG] = json.dumps(config)
    scene = context.scene
    if getattr(getattr(scene, "kkbp", None), "live_physics_collision", False):
        set_collision(scene, rig, True)
    scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)


def read_config(context, rig, path, coordinate=-1):
    """Everything the simulation needs, from the export's files and the bones of the rig."""
    entries = source.read_export(path)
    coordinate = source.outfit_index(context, rig, entries, coordinate)
    rest_path = path.with_name(source.EDIT_BONES)
    if not rest_path.is_file():
        raise ValueError(f"Missing {source.EDIT_BONES} next to the physics JSON.")
    # The sliders of the character may have moved the bones the chains hang from.
    items = character_sliders.moved_items(rig, source.read_export(rest_path))
    collider_path = path.with_name(source.COLLIDERS)
    colliders = {item["Name"]: item for item in (source.read_export(collider_path) if collider_path.is_file() else [])
                 if item.get("CoordinateType", 0) == coordinate}
    chains = [entry for entry in entries if entry.get("CoordinateType", 0) == coordinate]
    ver02_path = path.with_name(VER02)
    ver02 = json.loads(ver02_path.read_text(encoding="utf-8")) if ver02_path.is_file() else None
    ver02 = character_sliders.moved_physics(rig, physics_transfer.onto_body(rig, ver02))
    config, skipped = build_config(rig, chains, colliders, items, ver02)
    config = physics_transfer.onto_chains(rig, config)
    config["coordinate"] = coordinate
    return config, skipped, ver02


def refit(context, rig):
    """Build the live physics again on the bones as they are now, keeping its options. False without its files."""
    path = Path(rig.get(SOURCE) or "")
    if not path.is_file():
        folder = character_sliders.export_folder(rig)
        path = folder / source.DYNAMIC_BONES if folder else path
    if not path.is_file():
        return False
    collides, arms = bool(rig.get(body_collision.ENABLED)), bool(rig.get(arm_collision.ENABLED))
    config, _skipped, _ver02 = read_config(context, rig, path, json.loads(rig[CONFIG]).get("coordinate", -1))
    configure(context, rig, config)
    if collides != bool(rig.get(body_collision.ENABLED)):
        body_collision.set_enabled(rig, collides)
    if arms != bool(rig.get(arm_collision.ENABLED)):
        arm_collision.set_enabled(rig, arms, rig[COLLECTION])
        reset_live(None)
    return True


class apply_live_physics(bpy.types.Operator):
    bl_idname = "kkbp.apply_live_physics"
    bl_label = "CharaStudio live physics"
    bl_description = ("Simulate Koikatsu's physics (hair, skirt, accessories, breasts and buttocks) on any "
                      "Blender animation, with KK_DynamicBoneData.json and, if it is in the same folder, "
                      "KK_DynamicBoneVer02Data.json")
    bl_options = {"REGISTER", "UNDO"}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default=source.DYNAMIC_BONES, options={"HIDDEN"})
    coordinate: bpy.props.IntProperty(name="Outfit index", min=-1, default=-1)

    @classmethod
    def poll(cls, context):
        # Also KKBridge's VMD skeleton: it keeps Koikatsu's bone names and its rest is
        # KK_EditBoneInfo.json itself, so the simulation finds every chain by name.
        obj = context.object
        return (source.apply_studio_physics.poll(context)
                or (obj is not None and obj.type == "ARMATURE" and obj.mode in {"OBJECT", "POSE"}
                    and bool(obj.get("kkbridge_corrected_rig"))))

    def invoke(self, context, event):
        return source.apply_studio_physics.invoke(self, context, event)

    def draw(self, context):
        source.apply_studio_physics.draw(self, context)

    def execute(self, context):
        rig = context.object
        try:
            path = Path(bpy.path.abspath(self.filepath))
            if path.name != source.DYNAMIC_BONES:
                raise ValueError("Choose the KK_DynamicBoneData.json of the export of this rig.")
            config, skipped, ver02 = read_config(context, rig, path, self.coordinate)
            if not config["outputs"]:
                raise ValueError("No physics chain matches the bones of this rig.")
            configure(context, rig, config)
            rig[SOURCE] = str(path)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if skipped:
            print("KKBP live physics · chains without simulation (breasts/buttocks DynamicBone_Ver02 or no data):",
                  ", ".join(skipped))
        body = sum(1 for chain in config["chains"] if chain.get("kind") == "ver02")
        extra = (f" Breasts and buttocks: {body} chains." if body else
                 f" Breasts and buttocks: missing {VER02} (export again with KKBP)." if ver02 is None else "")
        self.report({"INFO"}, f"Live physics: {len(config['chains'])} chains, {len(config['outputs'])} bones, "
                              f"{len(config['colliders'])} colliders.{extra} Not simulated: {len(skipped)} "
                              f"(list in the console). Play from the start for exact results.")
        return {"FINISHED"}


class stop_live_physics(bpy.types.Operator):
    bl_idname = "kkbp.stop_live_physics"
    bl_label = "Remove live physics"
    bl_description = "Remove KKBP's simulation from the selected rig"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        return (context.object is not None and bool(context.object.get(CONFIG))
                and context.mode in {"OBJECT", "POSE"})

    def execute(self, context):
        stop_live(context.object, context)
        physics_transfer.restore(context.object, None)
        return {"FINISHED"}


class physics_style(bpy.types.Operator):
    bl_idname = "kkbp.physics_style"
    bl_label = "Physics"
    bl_options = {"REGISTER", "UNDO"}
    style: bpy.props.EnumProperty(items=(("CLEAN", "No clipping", ""), ("STUDIO", "As in CharaStudio", "")), options={"SKIP_SAVE"})

    @classmethod
    def description(cls, _context, properties):
        if properties.style == "CLEAN":
            return ("Clothes, hair and arms stay outside the body. It plays slower than the other one. "
                    "Also for the next characters in this file")
        return ("Exactly the physics of the game: lighter, but clothes and hair can go through the body as they do there. "
                "Also for the next characters in this file")

    def execute(self, context):
        rig, scene, clean = context.object, context.scene, self.style == "CLEAN"
        scene.kkbp.live_physics_collision = clean
        if rig is None or not stop_live_physics.poll(context):
            self.report({"INFO"}, "Chosen for the next characters")
            return {"FINISHED"}
        if bool(rig.get(body_collision.ENABLED)) != clean:
            set_collision(scene, rig, clean)
            reset_live(None)
            scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
        baked = ". Bake again to update the baked physics" if rig.get(BAKED) else ""
        self.report({"INFO"}, ("No clipping" if clean else "Physics as in CharaStudio") + baked)
        return {"FINISHED"}


class toggle_body_collision(bpy.types.Operator):
    bl_idname = "kkbp.toggle_body_collision"
    bl_label = "Body collision"
    bl_description = ("Keep clothes and hair outside the body: the skirt rests on raised thighs and loose vertices "
                      "are taken out of the skin. It is not part of the game: turn it off for exactly the same "
                      "physics as CharaStudio. The choice is kept for the next characters in this file")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return stop_live_physics.poll(context)

    def execute(self, context):
        rig, scene = context.object, context.scene
        enabled = not rig.get(body_collision.ENABLED)
        joined = set_collision(scene, rig, enabled)
        scene.kkbp.live_physics_collision = enabled
        reset_live(None)
        scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
        baked = " Bake again to update the baked physics." if rig.get(BAKED) else ""
        self.report({"INFO"}, (f"Body collision on: {joined} meshes." if enabled else "Body collision off.") + baked)
        return {"FINISHED"}


class toggle_arm_collision(bpy.types.Operator):
    bl_idname = "kkbp.toggle_arm_collision"
    bl_label = "Arms"
    bl_description = ("The arms rest on the body, and on the clothes over it, instead of going through it. The keyframes "
                      "of the animation are not touched. Turn it off to leave the arms exactly as the animation has them. "
                      "The choice is kept for the next characters in this file")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return (stop_live_physics.poll(context) and bool(context.object.get(body_collision.ENABLED))
                and arm_collision.available(context.object))

    def execute(self, context):
        rig, scene = context.object, context.scene
        enabled = not rig.get(arm_collision.ENABLED)
        arm_collision.set_enabled(rig, enabled, rig[COLLECTION])
        scene.kkbp.live_physics_arms = enabled
        reset_live(None)
        scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
        baked = " Bake again to update the baked physics." if rig.get(BAKED) else ""
        self.report({"INFO"}, ("The arms rest on the body." if enabled else "The arms are left as the animation has them.") + baked)
        return {"FINISHED"}


def clear_bake(rig):
    collection = rig.get(COLLECTION)
    for target in (collection.objects if collection else ()):
        action = target.animation_data.action if target.animation_data else None
        if action is not None:
            target.animation_data.action = None
            if action.users == 0:
                bpy.data.actions.remove(action)
    if BAKED in rig:
        del rig[BAKED]
    reset_live(None)


def bake_targets(context, rig, start, end):
    """Play the range once through the live simulation and key every target empty."""
    scene = context.scene
    collection = rig[COLLECTION]
    targets = list(collection.objects)
    samples = {target.name: [] for target in targets}
    frames = list(range(start, end + 1))
    window = context.window_manager
    window.progress_begin(0, len(frames))
    try:
        for step, frame in enumerate(frames):
            scene.frame_set(frame)
            for target in targets:
                samples[target.name].append(target.matrix_world.copy())
            window.progress_update(step)
    finally:
        window.progress_end()
    for target in targets:
        target.rotation_mode = "QUATERNION"
        action = bpy.data.actions.new(target.name)
        target.animation_data_create().action = action
        slot = action.slots.new(id_type="OBJECT", name=target.name)
        target.animation_data.action_slot = slot
        bag = action.layers.new("Physics").strips.new(type="KEYFRAME").channelbag(slot, ensure=True)
        channels = {"location": [], "rotation_quaternion": [], "scale": []}
        previous = None
        for matrix_world in samples[target.name]:
            location, rotation, scale = matrix_world.decompose()
            if previous is not None:
                rotation.make_compatible(previous)
            previous = rotation
            channels["location"].append(location)
            channels["rotation_quaternion"].append(rotation)
            channels["scale"].append(scale)
        for path, values in channels.items():
            for index, component in enumerate(zip(*values)):
                curve = bag.fcurves.new(path, index=index)
                curve.keyframe_points.add(len(frames))
                curve.keyframe_points.foreach_set("co", [value for pair in zip(frames, component) for value in pair])
                for key in curve.keyframe_points:
                    key.interpolation = "LINEAR"
                curve.update()
    rig[BAKED] = True
    reset_live(None)


def measure_again(operator, context, rig):
    """The sliders do not touch a baked physics: before simulating again, fit it to the body as it is now."""
    if not rig.get(character_sliders.REST):
        return
    stale = bool(rig.get(STALE))
    try:
        fitted = refit(context, rig)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        print(f"KKBP live physics: could not measure {rig.name} again: {error}")
        fitted = False
    if stale and not fitted:
        operator.report({"WARNING"}, "The export of this character was not found: the physics is still the one of the body "
                                     "before the change. Press Live physics to choose it.")


def has_recorded_physics(rig):
    """A capture of this same character is on: its physics is already in it."""
    helper = rig.get("kkbp_studio_motion_helper")
    return helper is not None and not helper.get(motion_adapt.ADAPTED)


class bake_live_physics(bpy.types.Operator):
    bl_idname = "kkbp.bake_live_physics"
    bl_label = "Bake live physics"
    bl_description = ("Simulate the frame range once and store it as animation: it plays "
                      "at normal speed and you can jump to any frame. It turns the physics on "
                      "if it was off. Bake again if you change the animation or the shape of the body")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        rig = context.object
        return (rig is not None and context.mode in {"OBJECT", "POSE"}
                and (bool(rig.get(CONFIG)) or apply_live_physics.poll(context) and not has_recorded_physics(rig)))

    def execute(self, context):
        rig, scene = context.object, context.scene
        fresh = not rig.get(CONFIG)
        if fresh:
            folder = character_sliders.export_folder(rig)
            problem = (start_physics(context, rig, folder / source.DYNAMIC_BONES) if folder
                       else "the export of this character was not found. Press Live physics to choose it")
            if problem:
                self.report({"ERROR"}, f"Not baked: {problem}.")
                return {"CANCELLED"}
        start, end = ((scene.frame_preview_start, scene.frame_preview_end) if scene.use_preview_range
                      else (scene.frame_start, scene.frame_end))
        clear_bake(rig)
        if not fresh:
            measure_again(self, context, rig)
        current = scene.frame_current
        bake_targets(context, rig, start, end)
        scene.frame_set(current)
        self.report({"INFO"}, f"Physics baked on frames {start}-{end}.")
        return {"FINISHED"}


class unbake_live_physics(bpy.types.Operator):
    bl_idname = "kkbp.unbake_live_physics"
    bl_label = "Simulate live again"
    bl_description = "Delete the bake and compute the physics again during playback"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and bool(context.object.get(BAKED))

    def execute(self, context):
        clear_bake(context.object)
        if context.object.get(STALE):
            measure_again(self, context, context.object)
        return {"FINISHED"}


# KKBP's outlines are Solidify modifiers, rebuilt on the CPU every frame after the armature
# deform; on a full character they cost most of a frame. Hide them in the viewport while
# playing and bring back the ones we hid when playback stops (render is never touched).
# "Outline while playing" (scene.kkbp.outline_playback) chooses which ones stay: none, all
# but the hair, which has most of the vertices, or all, as in the original KKBP. The ones
# that stay are drawn with fast_outline.py while it plays.
_hidden_outlines = []


def is_outline(modifier):
    return modifier.type == "SOLIDIFY" and "outline" in modifier.name.lower()


@persistent
def hide_outlines(scene, _depsgraph=None):
    _hidden_outlines.clear()
    keep = getattr(getattr(scene, "kkbp", None), "outline_playback", "OFF")
    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        stays = keep == "FULL" or keep == "BODY" and not obj.get("hair")
        for modifier in list(obj.modifiers):
            if not is_outline(modifier) or not modifier.show_viewport:
                continue
            if stays:
                if obj.visible_get():
                    fast_outline.put(obj, modifier)
            else:
                modifier.show_viewport = False
                _hidden_outlines.append((obj.name, modifier.name))


@persistent
def show_outlines(_scene, _depsgraph=None):
    for obj_name, modifier_name in _hidden_outlines:
        obj = bpy.data.objects.get(obj_name)
        modifier = obj.modifiers.get(modifier_name) if obj else None
        if modifier is not None:
            modifier.show_viewport = True
    _hidden_outlines.clear()
    fast_outline.take_away(is_outline)


def outline_playback_changed(_settings, context):
    """The option also works in the middle of an animation, without stopping it."""
    if any(window.screen.is_animation_playing for window in context.window_manager.windows):
        show_outlines(context.scene)
        hide_outlines(context.scene)


@persistent
def forget_outlines(_dummy):
    _hidden_outlines.clear()


def hooks():
    handlers = bpy.app.handlers
    return ((handlers.frame_change_pre, mute_live), (handlers.frame_change_post, update_live),
            (handlers.load_pre, reset_live), (handlers.undo_post, reset_live),
            (handlers.redo_post, reset_live),
            (handlers.depsgraph_update_post, watch_pose),
            (handlers.animation_playback_pre, hide_outlines),
            (handlers.animation_playback_post, show_outlines),
            (handlers.load_pre, forget_outlines),
            (handlers.load_post, show_outlines))


def register_hooks():
    for sequence, handler in hooks():
        if handler not in sequence:
            sequence.append(handler)


def unregister_hooks():
    for sequence, handler in hooks():
        if handler in sequence:
            sequence.remove(handler)
    reset_live(None)
    show_outlines(None)
