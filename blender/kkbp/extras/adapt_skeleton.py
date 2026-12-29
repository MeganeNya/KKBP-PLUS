"""Make any humanoid armature follow a KKBP Rigify rig, so it can use the KKBP animation library.

How it works (nothing of the character is destroyed; "Remove" undoes it):
  * "Rig <name> (KKBP)": a copy of a KKBP rig from the scene, scaled to the character. The user animates it.
  * "<name> · puente KKBP" (hidden armature, the bridge), with two bones per mapped bone:
      KKH-<bone>  Child Of the KKBP ORG bone, rest = the character's bone turned from its own rest pose
                  (A-pose, legs apart...) to the KKBP rest pose (T-pose).
      KKD-<bone>  a copy of the character's bone in its own proportions, in a plain FK chain,
                  that copies the rotation of its KKH bone (the hips also copy its location).
  * every mapped bone of the character gets a "KKBP sigue" Copy Transforms from its KKD bone, whose
    influence follows the "Seguir rig KKBP" property; IK constraints in the way are driven to 1 - that.
(These names are stored in saved files, so they stay as they were first written.)
"""

import json
import re
from math import pi

import bpy
from mathutils import Matrix, Vector

PROP = "Seguir rig KKBP"
CON = "KKBP sigue"
K_BRIDGE, K_PROXY, K_TARGET, K_IK = "kkbp_adapt_bridge", "kkbp_adapt_proxy", "kkbp_adapt_target", "kkbp_adapt_ik"
K_REST = "kkbp_adapt_reposo"     # the file came in Rest Position, where no pose shows
K_LOOSE = "kkbp_adapt_sueltos"   # bones disconnected from their parent while following

SIDES = {"L": "Left", "R": "Right"}
FINGERS = (("thumb", "Thumb"), ("index", "IndexFinger"), ("middle", "MiddleFinger"), ("ring", "RingFinger"), ("little", "LittleFinger"))
LABELS = {"hips": "Hips", "spine": "Spine", "chest": "Chest", "upper_chest": "Upper chest", "neck": "Neck",
          "head": "Head", "shoulder": "Clavicle", "upper_arm": "Upper arm", "lower_arm": "Forearm", "hand": "Hand",
          "thigh": "Thigh", "shin": "Shin", "foot": "Foot", "toe": "Toes", "thumb": "Thumb",
          "index": "Index", "middle": "Middle", "ring": "Ring", "little": "Little"}
ALIGNED = {"shoulder", "upper_arm", "lower_arm", "hand", "thigh", "shin", "thumb", "index", "middle", "ring", "little"}


# ---------------------------------------------------------------- roles

def role_list():
    """(role, KKBP source bone, canonical parent role) in hierarchy order."""
    roles = [("hips", "ORG-Hips", None), ("spine", "ORG-Spine", "hips"), ("chest", "ORG-Chest", "spine"),
             ("upper_chest", "ORG-Upper Chest", "chest"), ("neck", "ORG-Neck", "upper_chest"), ("head", "ORG-Head", "neck")]
    for s, side in SIDES.items():
        roles += [(f"shoulder.{s}", f"{side} shoulder", "upper_chest"), (f"upper_arm.{s}", f"ORG-{side} arm", f"shoulder.{s}"),
                  (f"lower_arm.{s}", f"ORG-{side} elbow", f"upper_arm.{s}"), (f"hand.{s}", f"ORG-{side} wrist", f"lower_arm.{s}")]
        for key, kk in FINGERS:
            if key == "thumb":
                roles += [(f"thumb{i}.{s}", f"ORG-Thumb{i}_{s}", f"thumb{i - 1}.{s}" if i else f"hand.{s}") for i in range(3)]
            else:
                roles += [(f"{key}0.{s}", f"ORG-{kk}Palm_{s}", f"hand.{s}")]
                roles += [(f"{key}{i}.{s}", f"ORG-{kk}{i}_{s}", f"{key}{i - 1}.{s}") for i in (1, 2, 3)]
        roles += [(f"thigh.{s}", f"ORG-{side} leg", "hips"), (f"shin.{s}", f"ORG-{side} knee", f"thigh.{s}"),
                  (f"foot.{s}", f"ORG-{side} ankle", f"shin.{s}"), (f"toe.{s}", f"ORG-{side} toe", f"foot.{s}")]
    return roles


ROLES = role_list()
ROLE_SRC = {r: k for r, k, _ in ROLES}
ROLE_PARENT = {r: p for r, _, p in ROLES}
ROLE_ORDER = {r: i for i, (r, _, _) in enumerate(ROLES)}


def role_kind(role):
    return re.sub(r"\d?(\.[LR])?$", "", role)


def role_depth(role):
    depth = 0
    while ROLE_PARENT.get(role):
        role, depth = ROLE_PARENT[role], depth + 1
    return depth


def role_label(role):
    kind = role_kind(role)
    label = LABELS.get(kind, kind)
    digit = re.search(r"(\d)\.", role)
    if digit and kind in ("thumb", "index", "middle", "ring", "little"):
        label += " " + ("base" if digit.group(1) == "0" and kind != "thumb" else str(int(digit.group(1)) + (kind == "thumb")))
    if role.endswith(".L"):
        label += " L"
    elif role.endswith(".R"):
        label += " R"
    return label


# ---------------------------------------------------------------- scene helpers

def is_kkbp_rig(ob):
    return (ob is not None and ob.type == "ARMATURE" and "ORG-Left arm" in ob.data.bones
            and "Left shoulder" in ob.data.bones and ob.get(K_TARGET) is None)


def kkbp_rigs(scene):
    return [ob for ob in scene.objects if is_kkbp_rig(ob)]


def adapted_target(ob):
    """The adapted character armature for the active object (character, its mesh, or its KKBP rig)."""
    if ob is None:
        return None
    if ob.type == "MESH":
        ob = ob.find_armature() or ob.parent
    if ob is None or ob.type != "ARMATURE":
        return None
    if isinstance(ob.get(K_TARGET), bpy.types.Object):
        return ob[K_TARGET]
    return ob if isinstance(ob.get(K_BRIDGE), bpy.types.Object) else None


def character_armature(ob):
    if ob is not None and ob.type == "MESH":
        ob = ob.find_armature() or ob.parent
    if ob is None or ob.type != "ARMATURE" or is_kkbp_rig(ob) or ob.get(K_TARGET) is not None:
        return None
    if any(ob is o.get(K_BRIDGE) for o in bpy.data.objects if o.type == "ARMATURE"):
        return None
    return ob


def weighted_bones(arm):
    names = set(arm.data.bones.keys())
    used = set()
    for ob in bpy.data.objects:
        if ob.type != "MESH" or not any(m.type == "ARMATURE" and m.object == arm for m in ob.modifiers):
            continue
        index = {g.index: g.name for g in ob.vertex_groups if g.name in names}
        seen = set()
        for v in ob.data.vertices:
            for g in v.groups:
                if g.weight > 1e-4 and g.group in index:
                    seen.add(g.group)
            if len(seen) == len(index):
                break
        used |= {index[i] for i in seen}
    return used


def holders(arm):
    """Bones that carry whole objects instead of weights: a hat, the light of an eye, a sword, the rig of a wig."""
    names, used = set(arm.data.bones.keys()), set()
    widgets = {pb.custom_shape for pb in arm.pose.bones if pb.custom_shape}
    for ob in bpy.data.objects:
        if ob == arm or ob in widgets or ob.type in {"CAMERA", "SPEAKER"} or ob.get(K_TARGET):
            continue
        if ob.parent == arm and ob.parent_type == "BONE":
            used.add(ob.parent_bone)
        owners = [ob] + (list(ob.pose.bones) if ob.type == "ARMATURE" and ob.pose else [])
        for c in (c for owner in owners for c in owner.constraints if not c.mute and c.influence > .5):
            if c.type == "ARMATURE":
                used |= {t.subtarget for t in c.targets if t.target == arm}
            elif c.type in {"CHILD_OF", "COPY_TRANSFORMS", "COPY_LOCATION"} and c.target == arm:
                used.add(c.subtarget)
        used |= {m.subtarget for m in ob.modifiers if m.type == "HOOK" and m.object == arm}
    return used & names


# ---------------------------------------------------------------- detection

def tokens(name):
    name = re.sub(r"^(DEF|ORG|MCH)[-_.]", "", name)
    name = name.split(":")[-1]
    name = re.sub(r"^(ValveBiped\.)?Bip0?1[ _]?", "", name)
    name = re.sub(r"^(J_Bip_[LRC]_|CC_Base_)", "", name)
    return [t.lower() for t in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+|[^\x00-\x7f]+", name)], name


CONTROL = {"ik", "ｉｋ", "ctrl", "control", "ctl", "target", "tgt", "pole", "mch", "helper", "socket"}


def is_control(name):
    toks, raw = tokens(name)
    return bool(set(toks) & CONTROL) or any(j in raw for j in ("ＩＫ", "IK先"))


def matches(name, words, japanese=(), exclude=()):
    toks, raw = tokens(name)
    ts = set(toks)
    if is_control(name) or ts & set(exclude):
        return False
    return bool(ts & set(words)) or any(j in raw for j in japanese)


# What a skin bone is, by its name. The first list that matches wins; the order goes from the most specific.
PARTS = (
    ("toe", ({"toe"}, {"toes"}, {"toebase"}, {"ball"}), ("つま先",)),
    ("foot", ({"foot"}, {"ankle"}), ("足首",)),
    ("shin", ({"shin"}, {"calf"}, {"knee"}, {"lowerleg"}, {"lower", "leg"}, {"low", "leg"}), ("ひざ", "膝")),
    ("thigh", ({"thigh"}, {"upleg"}, {"upperleg"}, {"upper", "leg"}, {"up", "leg"}), ("太もも",)),
    ("shin", ({"leg"},), ()),
    ("hand", ({"hand"}, {"wrist"}), ("手首",)),
    ("lower_arm", ({"forearm"}, {"fore", "arm"}, {"lowerarm"}, {"lower", "arm"}, {"elbow"}), ("ひじ", "肘")),
    ("upper_arm", ({"upperarm"}, {"upper", "arm"}, {"uparm"}, {"up", "arm"}, {"shldr"}, {"bicep"}), ()),
    ("clavicle", ({"clavicle"}, {"collar"}), ()),
    ("shoulder", ({"shoulder"},), ("肩",)),
    ("upper_arm", ({"arm"},), ("腕",)),
    ("neck", ({"neck"},), ("首",)),
    ("head", ({"head"},), ("頭",)),
    ("hips", ({"pelvis"}, {"hips"}, {"hip"}), ("下半身",)),
    ("spine", ({"spine"}, {"chest"}, {"abdomen"}, {"torso"}, {"waist"}, {"ribcage"}, {"ribs"}), ("上半身",)),
    ("hips", ({"root"},), ()),
)
FINGER_WORDS = {"thumb": ("thumb", {"thumb"}, ("親指",)), "index": ("index", {"index"}, ("人指", "人差")),
                "middle": ("middle", {"middle", "mid"}, ("中指",)), "ring": ("ring", {"ring"}, ("薬指",)),
                "little": ("little", {"pinky", "little"}, ("小指",))}
# words that say how a bone is built, not which part of the body it is
NEUTRAL = {"l", "r", "left", "right", "x", "c", "m", "def", "deform", "org", "bone", "bn", "jnt", "joint", "skin", "main",
           "twk", "tweak", "stretch", "bend", "twist", "base", "fk", "f", "bip", "sk", "j", "b", "a", "mstr", "master", "legs",
           "arms", "feet", "shoulders"}


def sided(name):
    """The name says left or right (hips and spine never do)."""
    toks, raw = tokens(name)
    return bool({"l", "r", "left", "right"} & set(toks)) or raw.startswith(("左", "右"))


def bone_part(name):
    """(part, words left over): the fewer, the surer. Parts as in PARTS, or a finger."""
    toks, raw = tokens(name)
    words = {t for t in toks if not t.isdigit()}
    if not words & {"toe", "toes"}:
        for key, (_, wanted, japanese) in FINGER_WORDS.items():
            if words & wanted or any(j in raw for j in japanese):
                return key, len(words - wanted - NEUTRAL - {"finger", "hand"})
    for part, options, japanese in PARTS:
        for wanted in options:
            if wanted <= words:
                return part, len(words - wanted - NEUTRAL)
        if any(j in raw for j in japanese):
            return part, 0
    return None, 99


def detect_skin(arm):
    """Detection for rigs whose skin bones do not hang from each other (Rigify, Auto-Rig Pro, Daz conversions):
    only the bones that move the mesh, by name and place, whatever their parents. The one closest to the
    body leads each part; twist and bend halves follow it."""
    bones, mw = arm.data.bones, arm.matrix_world
    skin = [n for n in weighted_bones(arm)]
    if not skin:
        raise RuntimeError("no mesh uses this skeleton")
    pos = {n: mw @ bones[n].head_local for n in skin}
    tail = {n: mw @ bones[n].tail_local for n in skin}
    heights = [p.z for p in pos.values()]
    size = max(heights) - min(heights) or 1.0
    parts = {}
    for n in skin:
        part, extra = bone_part(n)
        if part:
            parts.setdefault(part, []).append((extra + 2 * is_control(n), n))
    paired = [pos[n].x for part in ("thigh", "foot", "hand", "shin") for extra, n in parts.get(part, []) if extra == 0]
    center = (min(paired) + max(paired)) / 2 if len(paired) > 1 else 0.0
    out = lambda n: abs(pos[n].x - center)
    depth = lambda n: len(bones[n].parent_recursive)

    def of(part, side=None, slack=0):
        """Bones of a part on one side (or in the middle), only the surest names."""
        some = [(e, n) for e, n in parts.get(part, []) if (
            (pos[n].x > center) == (side == "L") and out(n) > .004 * size if side
            else out(n) < .02 * size and not sided(n))]
        best = min((e for e, _ in some), default=0)
        return [n for e, n in some if e <= best + slack]

    found, notes, missing = {}, [], []
    for s in SIDES:
        thigh, shin, foot = of("thigh", s), of("shin", s), of("foot", s)
        hand, lower, upper = of("hand", s), of("lower_arm", s), of("upper_arm", s)
        clavicle, shoulder = of("clavicle", s), of("shoulder", s)
        if not upper and clavicle and shoulder:
            upper, shoulder = shoulder, []      # Clavicle + Shoulder: the second is the upper arm
        if not upper and len(shoulder) > 1:
            shoulder.sort(key=out)
            upper, shoulder = shoulder[1:], shoulder[:1]
        clavicle = clavicle or shoulder

        def joint(part, some, following, place):
            """The bone that starts at the joint. Auto-Rig Pro splits a limb in two and calls the first half
            «twist»; a short hip bone called thigh is not one. What counts is where it points and starts."""
            if not some or not following:
                return some
            end = pos[min(following, key=lambda n: (round(place(n), 4), depth(n), n))]
            good, extra = [], {n: e for e, n in parts[part]}
            longest = max((end - pos[n]).length for n in of(part, s, 1))
            for n in of(part, s, 1):
                way, own = end - pos[n], tail[n] - pos[n]
                if way.length > 1e-6 and own.length > .2 * way.length and own.angle(way) < .45:
                    # a name with words left over (UPPER_ARM/SHOULDER) has to start much earlier to win
                    good.append((round(.25 * longest * extra[n] - way.length, 4), depth(n), n))
            return [min(good)[2]] if good else some

        thigh, upper = joint("thigh", thigh, shin, lambda n: -pos[n].z), joint("upper_arm", upper, lower, out)
        for role, some, place in (("thigh", thigh, lambda n: -pos[n].z), ("shin", shin, lambda n: -pos[n].z),
                                  ("foot", foot, lambda n: -pos[n].z), ("hand", hand, out), ("lower_arm", lower, out),
                                  ("upper_arm", upper, out)):
            if some:
                found[f"{role}.{s}"] = [min(some, key=lambda n: (round(place(n), 4), depth(n), n))]
            else:
                missing.append(f"{LABELS[role].lower()} {'L' if s == 'L' else 'R'}")
        if clavicle and f"upper_arm.{s}" in found:
            first = min(clavicle, key=lambda n: (round(out(n), 4), depth(n), n))
            if out(first) < out(found[f"upper_arm.{s}"][0]):
                found[f"shoulder.{s}"] = [first]
        if f"foot.{s}" in found:
            foot = found[f"foot.{s}"][0]
            toes = [n for n in of("toe", s) if pos[n].z < pos[foot].z + .01 * size]
            if toes:
                middle = sum((pos[n] for n in toes), pos[toes[0]] * 0) / len(toes)
                found[f"toe.{s}"] = [min(toes, key=lambda n: (round((pos[n] - pos[foot]).length, 3),
                                                              round((pos[n] - middle).length, 4), depth(n), n))]
        if f"hand.{s}" in found:
            wrist = pos[found[f"hand.{s}"][0]]
            for key in FINGER_WORDS:
                chain = []
                for n in sorted(of(key, s), key=lambda n: ((pos[n] - wrist).length, depth(n))):
                    if (pos[n] - wrist).length < .2 * size and all((pos[n] - pos[m]).length > .004 * size for m in chain):
                        chain.append(n)
                start = 1 if key != "thumb" and len(chain) < 4 else 0
                for i, n in enumerate(chain[:(3 if key == "thumb" else 4 - start)]):
                    found[f"{key}{start + i}.{s}"] = [n]
    if missing:
        raise RuntimeError("Not found: " + ", ".join(missing))

    hip_z = (pos[found["thigh.L"][0]].z + pos[found["thigh.R"][0]].z) / 2
    arm_z = (pos[found["upper_arm.L"][0]].z + pos[found["upper_arm.R"][0]].z) / 2
    collar = [pos[found[f"shoulder.{s}"][0]].z for s in SIDES if f"shoulder.{s}" in found]
    arm_z = min([arm_z] + collar)
    column = sorted(of("spine"), key=lambda n: (round(pos[n].z, 4), depth(n), n))
    necks = sorted(of("neck"), key=lambda n: (round(pos[n].z, 4), depth(n), n))
    heads = [n for n in of("head") if pos[n].z > arm_z]
    above = [n for n in column if pos[n].z > arm_z + .01 * size]
    if not heads and above:                      # Rigify: the head is the last bone of the spine
        heads, above = above[-1:], above[:-1]
    if not heads:
        raise RuntimeError("Not found: head")
    head = min(heads, key=lambda n: (depth(n), round(pos[n].z, 4), n))
    twins = [n for n in above + heads if n != head and (pos[n] - pos[head]).length < .004 * size]
    necks = [n for n in sorted(set(necks + above), key=lambda n: pos[n].z) if n != head and n not in twins
             and pos[n].z < pos[head].z]
    column = [n for n in column if pos[n].z <= arm_z + .01 * size]
    hips = [n for n in of("hips") if abs(pos[n].z - hip_z) < .12 * size]
    if hips:                                     # the highest in the hierarchy carries the others
        hips = [min(hips, key=lambda n: (depth(n), abs(pos[n].z - hip_z), n))]
    elif len(column) > 1:
        hips = [column.pop(0)]
    else:
        raise RuntimeError("Not found: hips")
    above_hips = {p.name for p in bones[hips[0]].parent_recursive}
    hips = sorted((n for n in skin if n in above_hips), key=depth) + hips   # skin on the root: it goes too
    joints = []
    for n in column:
        if n not in hips and all((pos[n] - pos[m]).length > .012 * size for m in joints):
            joints.append(n)
    if not joints:
        raise RuntimeError("Not found: spine")
    found["hips"], found["head"] = hips, [head] + twins
    for i, n in enumerate(joints):
        role = "upper_chest" if i == len(joints) - 1 else ("spine", "chest", "upper_chest")[min(2, i * 3 // len(joints))]
        found.setdefault(role, []).append(n)
    if necks:
        found["neck"] = necks
    return found, notes


def detect_shape(arm):
    """Detection without names (bone_0055...): the hands are what ends in fingers, the feet what reaches the
    floor and the head what tops the trunk. Then the hierarchy does the rest."""
    bones, mw = arm.data.bones, arm.matrix_world
    skin = weighted_bones(arm)
    relevant = set()
    for n in skin:
        relevant |= {n} | {p.name for p in bones[n].parent_recursive}
    pos = {n: mw @ bones[n].head_local for n in relevant}
    if len(skin) < 12:
        raise RuntimeError("very few bones move the mesh")
    zs = [pos[n].z for n in skin]
    floor, size = min(zs), max(zs) - min(zs) or 1.0
    kids = {n: [c.name for c in bones[n].children if c.name in relevant] for n in relevant}

    def reach(n):
        """The longest line of bones that starts at n: [n, ..., tip]."""
        best = max((reach(c) for c in kids[n]), key=len, default=[])
        return [n] + best

    def mirrored(n):
        """The bone at the same place on the other side."""
        p = pos[n]
        other = min(relevant, key=lambda m: (pos[m].x + p.x - 2 * center) ** 2 + (pos[m].y - p.y) ** 2 + (pos[m].z - p.z) ** 2)
        q = pos[other]
        return other if abs(q.x + p.x - 2 * center) + abs(q.y - p.y) + abs(q.z - p.z) < .03 * size else None

    # the middle: most bones of a body come in pairs around it
    xs = sorted(pos[n].x for n in skin)
    center = (xs[0] + xs[-1]) / 2
    middle = [x for x in xs if abs(x - center) < .15 * size]
    center = middle[len(middle) // 2] if middle else center
    hands, best = {}, None
    for n in relevant:
        if pos[n].x - center < .1 * size or not .2 < (pos[n].z - floor) / size < .95:
            continue
        fingers = [reach(c) for c in kids[n]]
        fingers = [f for f in fingers if 2 <= len(f) <= 5 and (pos[f[-1]] - pos[f[0]]).length < .12 * size
                   and (pos[f[0]] - pos[n]).length < .12 * size]
        pair = mirrored(n)
        if len(fingers) >= 3 and pair and pair != n:
            score = len(fingers), len(bones[n].parent_recursive)
            if best is None or score > best:
                best, hands = score, {"L": n, "R": pair}
    if not hands:
        raise RuntimeError("Not found: hands")
    line = lambda n: [n] + [p.name for p in bones[n].parent_recursive]
    fork = next(n for n in line(hands["L"]) if n in line(hands["R"]))
    legs, best = {}, None
    for n in relevant:
        pair = mirrored(n)
        if pos[n].x - center < .01 * size or pos[n].z - floor > .12 * size or not pair or pair == n:
            continue
        up, other = line(n), line(pair)
        root = next((m for m in up if m in other), None)
        if root is None or n in line(hands["L"]):
            continue
        path = up[:up.index(root)][::-1]
        tall = pos[path[0]].z - pos[n].z
        # a real leg starts at the hips and goes down through at least a knee and an ankle
        if len(path) >= 3 and tall > .3 * size:
            score = round(tall / size, 2), -len(path)
            if best is None or score > best[0]:
                best = score, path, other[:other.index(root)][::-1]
    if best is None:
        raise RuntimeError("Not found: legs")
    for s, path in zip(SIDES, best[1:]):
        low = [n for n in path if pos[n].z - floor < .12 * size]
        legs[s] = path[0], low[0]
    # the head: up from where the arms start, the last bone before the hair and the face
    head, now = None, fork
    while True:
        ups = [c for c in kids[now] if abs(pos[c].x - center) < .02 * size and pos[c].z > pos[now].z
               and c not in line(hands["L"]) and c not in line(hands["R"])]
        ups = [c for c in ups if pos[c].z < pos[hands["L"]].z + size]
        if not ups:
            break
        if head and len(kids[now]) > 2:
            break
        now = max(ups, key=lambda c: len(bones[c].children_recursive))
        head = now
    if head is None:
        raise RuntimeError("Not found: head")
    return detect_chain(arm, dict(head=head, hands=hands, feet={s: legs[s][1] for s in SIDES},
                                  thighs={s: legs[s][0] for s in SIDES}))


def complete(arm, found):
    """Fingers and toes that the names did not tell (Finger0, Toe0, ball, bone_0112), by their place."""
    bones, mw = arm.data.bones, arm.matrix_world
    skin = weighted_bones(arm)
    at = lambda n: mw @ bones[n].head_local
    used = {n for names in found.values() for n in names}
    for s in SIDES:
        foot = (found.get(f"foot.{s}") or [None])[0]
        shin = (found.get(f"shin.{s}") or [None])[0]
        if foot and shin and f"toe.{s}" not in found:
            leg = (at(foot) - at(shin)).length
            some = [b.name for b in bones[foot].children if b.name in skin and b.name not in used
                    and .1 * leg < (at(b.name) - at(foot)).length < .7 * leg and at(b.name).z < at(foot).z + .02 * leg]
            named = [n for n in some if bone_part(n)[0] == "toe"]
            if len(named or some) == 1:
                found[f"toe.{s}"] = [(named or some)[0]]
        hand = (found.get(f"hand.{s}") or [None])[0]
        if not hand or any(f"{key}1.{s}" in found for key in FINGER_WORDS):
            continue
        elbow = (found.get(f"lower_arm.{s}") or [hand])[0]
        reach = max((at(hand) - at(elbow)).length, 1e-6)
        chains = []
        for b in bones[hand].children:
            line = [b]
            while len(line) < 5 and any(c.name in skin for c in line[-1].children):
                line.append(max((c for c in line[-1].children if c.name in skin), key=lambda c: len(c.children_recursive)))
            line = [c.name for c in line if c.name in skin and c.name not in used]
            if 2 <= len(line) and (at(line[-1]) - at(line[0])).length < .8 * reach:
                chains.append(line)
        if not 3 <= len(chains) <= 5:
            continue
        # the thumb is the one that points another way and ends closest to the wrist; the others go in order from it
        way = {c[0]: (at(c[-1]) - at(c[0])).normalized() for c in chains}
        apart = lambda c: sorted(way[c[0]].angle(way[o[0]], 0) for o in chains if o is not c)[(len(chains) - 1) // 2]
        thumb = max(chains, key=lambda c: apart(c) - (at(c[-1]) - at(hand)).length / reach)
        knuckle = lambda c: at(c[1] if len(c) >= 4 else c[0])
        rest = sorted((c for c in chains if c is not thumb), key=lambda c: (knuckle(c) - at(thumb[1])).length)
        for key, line in zip(("thumb", "index", "middle", "ring", "little"), [thumb] + rest):
            start = 0 if key == "thumb" or len(line) >= 4 else 1
            for i, n in enumerate(line[:3 if key == "thumb" else 4 - start]):
                found[f"{key}{start + i}.{s}"] = [n]
    return found


def doubts(arm, found):
    """What does not look like a body in a detection (0: nothing). Compares lengths, never names."""
    mw, bones = arm.matrix_world, arm.data.bones
    at = lambda role: mw @ bones[found[role][0]].head_local
    has = lambda *roles: all(r in found for r in roles)
    out = sum(2 for r in ("hips", "head", "upper_chest") if r not in found)
    limbs = {}
    for s in SIDES:
        for chain in (("upper_arm", "lower_arm", "hand"), ("thigh", "shin", "foot")):
            roles = [f"{r}.{s}" for r in chain]
            if not has(*roles):
                out += 3
                continue
            a, b, c = (at(r) for r in roles)
            one, two = b - a, c - b
            limbs[chain[0], s] = (one.length, two.length)
            if min(one.length, two.length) < 1e-6 or not .45 < one.length / max(two.length, 1e-9) < 2.2:
                out += 2
            elif one.angle(two) > 1.05:
                out += 2
        out += not has(f"shoulder.{s}")
        if has(f"upper_arm.{s}", "head", "hips"):
            # the arm starts at the shoulder, high in the trunk and near it
            low, high, joint = at("hips"), at("head"), at(f"upper_arm.{s}")
            out += 2 * (not .5 < (joint.z - low.z) / max(high.z - low.z, 1e-6) < 1.1)
    for key in ("upper_arm", "thigh"):
        if (key, "L") in limbs and (key, "R") in limbs:
            out += any(abs(a - b) > .15 * max(a, b) for a, b in zip(limbs[key, "L"], limbs[key, "R"]))
    return out


def detect(arm):
    """Bones of the character for each role, and notes. Three readings: the hierarchy down from the common
    ancestors (hand-made and custom rigs), the skin bones by name and place (Rigify, Auto-Rig Pro, Daz) and, if
    neither looks like a body, only the shape. The most human one wins, the first in a tie."""
    tries, errors = [], []
    for read in (detect_chain, detect_skin, detect_shape):
        if read is detect_shape and any(t[0] < 5 for t in tries):
            break
        try:
            found, notes = read(arm)
            tries.append((doubts(arm, found), len(tries), found, notes))
        except (RuntimeError, AttributeError, KeyError, IndexError, TypeError, ValueError) as exc:
            errors.append(str(exc))
    if not tries:
        raise RuntimeError(errors[0] if errors else "I do not recognise this skeleton")
    _, _, found, notes = min(tries, key=lambda t: t[:2])
    return complete(arm, found), notes


def detect_chain(arm, seeds=None):
    """Detection down the hierarchy. `seeds`: head, hands, feet and thighs already known (detect_shape)."""
    bones = arm.data.bones
    mw = arm.matrix_world
    weighted = weighted_bones(arm)
    relevant = set()
    for name in weighted:
        b = bones[name]
        while b and b.name not in relevant:
            relevant.add(b.name)
            b = b.parent
    if not relevant:  # no skinned meshes found: judge every bone
        relevant = set(bones.keys())
    pos = {b.name: mw @ b.head_local for b in bones}
    tail = {b.name: mw @ b.tail_local for b in bones}

    def depth(name):
        b, d = bones[name], 0
        while b.parent:
            b, d = b.parent, d + 1
        return d

    def ancestors(name):
        out, b = [], bones[name].parent
        while b:
            out.append(b.name)
            b = b.parent
        return out

    def lca(a, b):
        chain = [a] + ancestors(a)
        for n in [b] + ancestors(b):
            if n in chain:
                return n
        return None

    def path(top, bottom):
        """Bones from just below `top` down to `bottom` (inclusive)."""
        out = [bottom]
        for n in ancestors(bottom):
            if n == top:
                return list(reversed(out))
            out.append(n)
        return None

    def pick(cands, side=None):
        cands = [n for n in cands if n in relevant]
        if side:
            cands = [n for n in cands if (pos[n].x > center_x) == (side == "L") and abs(pos[n].x - center_x) > 1e-3]
        return min(cands, key=lambda n: (depth(n), n)) if cands else None

    names = list(bones.keys())
    xs = [pos[n].x for n in relevant] or [0.0]
    center_x = (min(xs) + max(xs)) / 2
    found, notes = {}, []

    heads = [n for n in names if matches(n, {"head"}, ("頭",), {"eye", "hair", "teeth", "jaw", "look", "top", "end", "nub"})]
    head = pick([n for n in heads if abs(pos[n].x - center_x) < 0.02 * max(1e-6, max(xs) - min(xs)) + 1e-3] or heads)
    hands = {s: pick([n for n in names if matches(n, {"hand", "wrist"}, ("手首",), {
        "thumb", "index", "middle", "mid", "ring", "pinky", "little", "finger", "carpal", "palm", "meta",
        "twist", "open", "close", "roll", "end", "nub"})], s) for s in SIDES}
    feet = {s: pick([n for n in names if matches(n, {"foot", "ankle"}, ("足首",), {
        "heel", "toe", "toes", "ball", "roll", "twist", "end", "nub"})], s) for s in SIDES}
    thighs = {}
    for s in SIDES:
        cands = [n for n in names if matches(n, {"thigh", "upleg", "upperleg"}, ("太もも",), {"twist"})
                 or (not is_control(n) and {"up", "upper"} & set(tokens(n)[0]) and "leg" in tokens(n)[0]
                     and "twist" not in tokens(n)[0])
                 or (not is_control(n) and re.search(r"足D?$", tokens(n)[1]))]
        thighs[s] = pick(cands, s)
        if thighs[s] is None:  # foot chain: the bone right below the common ancestor of both feet
            other = feet["R" if s == "L" else "L"]
            if feet[s] and other:
                p = path(lca(feet[s], other), feet[s])
                thighs[s] = p[0] if p and len(p) >= 3 else None
            if thighs[s] is None:
                thighs[s] = pick([n for n in names if matches(n, {"leg"}, (), {"lower", "low", "knee", "twist"})], s)

    if seeds:
        head, hands, feet, thighs = seeds["head"], seeds["hands"], seeds["feet"], seeds["thighs"]
    if not head or not all(hands.values()) or not all(thighs.values()):
        missing = [k for k, v in (("head", head), ("left hand", hands["L"]), ("right hand", hands["R"]),
                                  ("left thigh", thighs["L"]), ("right thigh", thighs["R"])) if not v]
        raise RuntimeError("Not found: " + ", ".join(missing))

    hips = lca(thighs["L"], thighs["R"]) or bones[thighs["L"]].parent.name
    found["hips"] = [hips]
    attach = lca(hands["L"], hands["R"])
    base = lca(head, hips)
    head_path = path(base, head) if base else None
    if not head_path:
        raise RuntimeError("No spine found between the hips and the head")
    if attach in head_path:
        cut = head_path.index(attach) + 1
    else:
        necks = [i for i, n in enumerate(head_path[:-1]) if "neck" in tokens(n)[0] or "首" in n]
        cut = max(1, necks[0] if necks else len(head_path) - 2)
        notes.append("the arms do not hang from the spine; an approximation was used")
    spine, neck = head_path[:cut], head_path[cut:-1]
    # a deform copy of the hips that does not hang from them moves with the hips, not the spine
    if (len(spine) >= 3 and hips not in ancestors(spine[0])
            and (pos[spine[0]] - pos[hips]).length < 0.1 * (tail[spine[0]] - pos[spine[0]]).length):
        found["hips"].append(spine.pop(0))
    for i, n in enumerate(spine):
        role = "upper_chest" if i == len(spine) - 1 else ("spine", "chest", "upper_chest")[min(2, i * 3 // len(spine))]
        found.setdefault(role, []).append(n)
    if neck:
        found["neck"] = neck
    found["head"] = [head]

    def joint(chain, start, end):
        mid = (pos[start] + pos[end]) / 2
        return min(chain, key=lambda n: (pos[n] - mid).length)

    for s in SIDES:
        arm_path = path(attach, hands[s]) if attach in ancestors(hands[s]) else None
        if not arm_path:
            arm_path = [n for n in reversed(ancestors(hands[s])) if n not in head_path and n not in [base] + ancestors(base or hips)] + [hands[s]]
        if len(arm_path) >= 3 and abs(pos[arm_path[0]].x - center_x) < 0.6 * abs(pos[arm_path[1]].x - center_x):
            found[f"shoulder.{s}"] = [arm_path[0]]
            arm_path = arm_path[1:]
        found[f"upper_arm.{s}"] = [arm_path[0]]
        if len(arm_path) >= 3:
            found[f"lower_arm.{s}"] = [joint(arm_path[1:-1], arm_path[0], hands[s])]
        found[f"hand.{s}"] = [hands[s]]

        thigh, foot = thighs[s], feet[s]
        if foot and thigh in ancestors(foot):
            leg = path(thigh, foot)[:-1]
        else:
            target_point = pos[foot] if foot else None
            leg = []
            if target_point is not None:
                desc = [b.name for b in bones[thigh].children_recursive if b.name in relevant]
                if desc:
                    end = min(desc, key=lambda n: ((tail[n] - target_point).length, depth(n)))
                    leg = path(thigh, end)
        found[f"thigh.{s}"] = [thigh]
        if leg:
            found[f"shin.{s}"] = [joint(leg, thigh, foot) if foot else leg[len(leg) // 2]]
        if foot:
            found[f"foot.{s}"] = [foot]
            toes = [n for n in names if matches(n, {"toe", "toes"}, ("つま先",), {
                "big", "small", "index", "mid", "middle", "ring", "pinky", "little", "thumb", "end", "tip", "nub"})
                and not re.search(r"\d", tokens(n)[1].replace("_", ""))]
            toes = [n for n in toes if n in relevant and (pos[n].x > center_x) == (s == "L")]
            if toes:
                # controls and their deform copies share the same place: the one higher up leads
                found[f"toe.{s}"] = [min(toes, key=lambda n: (round((pos[n] - tail[foot]).length, 4), depth(n), n))]

        hand_desc = [b.name for b in bones[hands[s]].children_recursive if b.name in relevant]
        for key, words, jp in (("thumb", {"thumb"}, ("親指",)), ("index", {"index"}, ("人指", "人差")),
                               ("middle", {"middle", "mid"}, ("中指",)), ("ring", {"ring"}, ("薬指",)),
                               ("little", {"pinky", "little"}, ("小指",))):
            chain = []
            for n in sorted((n for n in hand_desc if matches(n, words, jp)), key=depth):
                # a skin bone on top of its deform bone is the same joint, not the next one
                if all((pos[n] - pos[m]).length > 0.35 * (tail[m] - pos[m]).length for m in chain):
                    chain.append(n)
            if key == "thumb":
                for i, n in enumerate(chain[:3]):
                    found[f"thumb{i}.{s}"] = [n]
            else:
                start = 0 if len(chain) >= 4 else 1
                for i, n in enumerate(chain[:4 - start]):
                    found[f"{key}{start + i}.{s}"] = [n]
    return found, notes


# ---------------------------------------------------------------- build

def items_to_map(target):
    out = {}
    for it in target.kkbp_adapt_items:
        if it.bone and it.bone in target.data.bones:
            out.setdefault(it.role, []).append(it.bone)
    return out


def map_to_items(target, found):
    target.kkbp_adapt_items.clear()
    for role, _, _ in ROLES:
        for bone in found.get(role, [""]):
            it = target.kkbp_adapt_items.add()
            it.role, it.bone, it.label = role, bone, role_label(role)


def driver_follow(owner, data_path, target, expression, var="kkf"):
    fc = owner.driver_add(data_path)
    dr = fc.driver
    dr.type = "SCRIPTED"
    v = dr.variables.get(var) or dr.variables.new()
    v.name, v.type = var, "SINGLE_PROP"
    v.targets[0].id = target
    v.targets[0].data_path = f'["{PROP}"]'
    dr.expression = expression
    return fc


def connect(context, target, names, value):
    """Blender puts a connected bone at its parent's tail whatever its constraints say. Returns those changed."""
    names = [n for n in names if n in target.data.bones and target.data.bones[n].use_connect != value]
    if not names:
        return []
    if target.library or target.data.library or target.data.override_library:
        return None
    view = context.view_layer
    active, selected, hidden = view.objects.active, list(context.selected_objects), target.hide_get()
    disabled, target.hide_viewport = target.hide_viewport, False
    target.hide_set(False)
    for ob in selected:
        ob.select_set(False)
    view.objects.active = target
    target.select_set(True)
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        mirror, target.data.use_mirror_x = target.data.use_mirror_x, False
        for n in names:
            target.data.edit_bones[n].use_connect = value
        target.data.use_mirror_x = mirror
        bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        target.select_set(False)
        target.hide_set(hidden)
        target.hide_viewport = disabled
        for ob in selected:
            ob.select_set(True)
        view.objects.active = active
    return names


def remove_adaptation(target, keep_items=True):
    connect(bpy.context, target, json.loads(target.get(K_LOOSE, "[]")), True)
    bridge, proxy = target.get(K_BRIDGE), target.get(K_PROXY)
    for pb in target.pose.bones:
        for c in [c for c in pb.constraints if c.name == CON]:
            pb.constraints.remove(c)
    if target.animation_data:
        for fc in [fc for fc in target.animation_data.drivers if f'constraints["{CON}"]' in fc.data_path]:
            target.animation_data.drivers.remove(fc)
    for bone, con_name, expr, influence, *kind in json.loads(target.get(K_IK, "[]")):
        pb = target.pose.bones.get(bone)
        con = pb and pb.constraints.get(con_name)
        if not con:
            continue
        path = f'pose.bones["{bone}"].constraints["{con_name}"].influence'
        fc = target.animation_data and target.animation_data.drivers.find(path)
        if expr is None:
            if fc:
                target.driver_remove(path)
            con.influence = influence
        elif fc:
            fc.driver.expression = expr
            if fc.driver.variables.get("kkf"):
                fc.driver.variables.remove(fc.driver.variables["kkf"])
            if kind and kind[0]:
                fc.driver.type = kind[0]
    for ob in (bridge, proxy):
        if isinstance(ob, bpy.types.Object):
            data = ob.data
            bpy.data.objects.remove(ob)
            if data.users == 0:
                bpy.data.armatures.remove(data)
    if target.get(K_REST) and target.data.library is None:
        target.data.pose_position = "REST"
    for key in (K_BRIDGE, K_PROXY, K_IK, K_LOOSE, K_REST, PROP):
        if key in target:
            del target[key]
    if not keep_items:
        target.kkbp_adapt_items.clear()


def make_proxy(context, source, target, mapping):
    view = context.view_layer
    for ob in context.selected_objects:
        ob.select_set(False)
    hidden = source.hide_get()
    source.hide_set(False)
    source.select_set(True)
    view.objects.active = source
    bpy.ops.object.duplicate(linked=False)
    source.hide_set(hidden)
    proxy = context.object
    proxy.name = proxy.data.name = f"Rig {target.name} (KKBP)"
    for c in list(proxy.users_collection):
        c.objects.unlink(proxy)
    (target.users_collection[0] if target.users_collection else context.scene.collection).objects.link(proxy)
    proxy.parent = None
    if proxy.animation_data:
        proxy.animation_data.action = None
    for key in [k for k in proxy.keys() if k.startswith(("kkbp_live", "kkbp_studio", "kkbp_body_collision"))]:
        del proxy[key]
    for pb in proxy.pose.bones:
        for c in list(pb.constraints):
            t = getattr(c, "target", None)
            if t is not None and t != proxy and t.type == "EMPTY":
                pb.constraints.remove(c)
        pb.location = (0, 0, 0)
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.rotation_euler = (0, 0, 0)
        pb.scale = (1, 1, 1)
        if "IK_FK" in pb.keys():
            pb["IK_FK"] = 1.0

    kb, tw = proxy.data.bones, target.matrix_world
    th = lambda role: tw @ target.data.bones[mapping[role][0]].head_local
    kh = lambda name: kb[name].head_local
    s = 1.0
    if all(r in mapping for r in ("thigh.L", "shin.L", "foot.L")):
        tl = (th("thigh.L") - th("shin.L")).length + (th("shin.L") - th("foot.L")).length
        kl = (kh("ORG-Left leg") - kh("ORG-Left knee")).length + (kh("ORG-Left knee") - kh("ORG-Left ankle")).length
        s = tl / kl
    hips = th("hips")
    z = th("foot.L").z - s * kh("ORG-Left ankle").z if "foot.L" in mapping else tw.translation.z
    proxy.matrix_world = Matrix.Translation((hips.x - s * kh("ORG-Hips").x, hips.y - s * kh("ORG-Hips").y, z)) @ Matrix.Scale(s, 4)
    return proxy, s


def filter_mapping(target, mapping, role_src, source):
    """Keep the roles whose character bones and source bones both exist."""
    mapping = {r: [b for b in bones if b in target.data.bones] for r, bones in mapping.items()}
    mapping = {r: b for r, b in mapping.items() if b and r in role_src and role_src[r] in source.data.bones}
    if "hips" not in mapping:
        raise RuntimeError("The hips are missing")
    return mapping


def build(context, target, source, mapping):
    """mapping: role -> [character bones]. Returns (proxy, number of driven bones, notes, scale)."""
    remove_adaptation(target)
    mapping = filter_mapping(target, mapping, ROLE_SRC, source)
    proxy, scale = make_proxy(context, source, target, mapping)
    count, notes = build_from(context, target, proxy, mapping, ROLE_SRC)
    return proxy, count, notes, scale


TRACKS = {"DAMPED_TRACK", "TRACK_TO", "LOCKED_TRACK"}
PINS = {"COPY_LOCATION", "COPY_ROTATION", "COPY_TRANSFORMS", "STRETCH_TO", "CHILD_OF"} | TRACKS


def follow_pinned(target, driven, role_of, relevant, hips_up):
    """Bones that hang from the followed body but copy or aim at a control left behind (toes
    and hands held by the rig's IK controls, eyes aimed at a gaze target under the root).
    Adds them to `driven` and returns [(bone, followed bone that carries it)]."""
    TB, pose = target.data.bones, target.pose.bones
    carried = {o.parent_bone for o in bpy.data.objects if o.parent == target and o.parent_type == "BONE"}
    useful = set(relevant)
    for name in carried & set(TB.keys()):
        useful |= {name} | {p.name for p in TB[name].parent_recursive}

    def links(name):
        for c in pose[name].constraints:
            sub = getattr(c, "subtarget", "")
            if c.name != CON and not c.mute and c.influence > 0 and sub in TB and getattr(c, "target", None) == target:
                yield c, sub

    def following(start=None):
        """Every bone that moves with the body (or with `start`), through its parents or its constraints."""
        out, todo = set(), list(driven if start is None else start)
        users = {}
        for pb in pose:
            for _, sub in links(pb.name):
                users.setdefault(sub, []).append(pb.name)
        while todo:
            name = todo.pop()
            if name in out:
                continue
            out.add(name)
            todo += [b.name for b in TB[name].children] + users.get(name, [])
        return out

    def carrier(name):
        return next((p.name for p in TB[name].parent_recursive if p.name in driven), None)

    added, moving = [], following()
    for name in sorted(useful - driven, key=lambda n: (len(TB[n].parent_recursive), n)):
        anchor = carrier(name)
        if anchor is None:
            continue
        for c, sub in links(name):
            if c.type not in PINS or sub in driven:
                continue
            # Second segments of a limb (Rigify's DEF-thigh.L.001) copy a tweak that hangs from the
            # hips or shoulder: it moves, but not with the limb that carries the segment.
            if sub in moving and (c.type not in {"COPY_TRANSFORMS", "COPY_LOCATION"}
                                  or sub in following([anchor])):
                continue
            if c.type.startswith("COPY") and c.target_space not in {"WORLD", "POSE", "CUSTOM"}:
                continue  # a local copy of a control at rest does not hold the bone
            if c.type in TRACKS and role_of.get(anchor) == "head":
                # gaze: the whole target goes with the head, so the eyes keep their own aim
                top = TB[sub]
                while (top.parent and top.parent.name not in hips_up
                       and not any(d.name in driven for d in top.parent.children_recursive)):
                    top = top.parent
                if top.name in hips_up or any(d.name in driven for d in top.children_recursive):
                    continue
                name_to_add = top.name
            else:
                name_to_add = name
            driven.add(name_to_add)
            added.append((name_to_add, anchor))
            moving = following()
            if name_to_add == name:
                break
    # objects hung on a control that a followed bone used to copy (goggles on the head control)
    for name in sorted((carried & set(TB.keys())) - driven):
        leader = next((n for n in sorted(role_of) if any(
            sub == name and c.type == "COPY_TRANSFORMS" for c, sub in links(n))), None)
        if leader and not any(d.name in driven for d in TB[name].children_recursive):
            driven.add(name)
            added.append((name, leader))
    return added


def loose_bones(target, driven, role_of, relevant, hips_up, next_joint):
    """Skin bones that do not hang from a followed bone: [(bone to move, followed bone that carries it)].
    Rigs keep a control twin of each skin bone (ORG-spine.006 under DEF-spine.006, c_head.x over head.x) and
    hang from it the face, the hair, the ears... Moving the twin takes them all and keeps their own motion.
    Without a twin, the closest limb of its own side carries it. Adds them to `driven`."""
    TB, weighted = target.data.bones, weighted_bones(target) | holders(target)
    size = max((TB[n].tail_local - TB[m].head_local).length for n in driven for m in list(driven)[:1]) or 1.0
    places = {name: (TB[name].head_local, next_joint(name, role_of[name])) for name in driven}
    middle = sum(places[n][0].x for n in driven) / len(driven)
    hips = next(n for n in role_of if role_of[n] == "hips")
    out = []

    def twin(bone):
        if bone.name in hips_up:
            return None
        near = [n for n in places if (places[n][0] - bone.head_local).length < .006 * size]
        same = [n for n in near if tokens(n)[1] == tokens(bone.name)[1]]
        if same or not near:
            return same[0] if same else None
        way = (bone.tail_local - bone.head_local).normalized()
        best = max(near, key=lambda n: (places[n][1] - places[n][0]).normalized().dot(way))
        return best if (places[best][1] - places[best][0]).normalized().dot(way) > .8 else None

    def closest(bone):
        point, best = bone.head_local, None
        for name, (start, end) in places.items():
            if abs(point.x - middle) > .02 * size and (start.x - middle) * (point.x - middle) < 0 and (
                    abs(start.x - middle) > .02 * size):
                continue    # the other leg is never the one
            way = end - start
            along = max(0.0, min(1.0, (point - start).dot(way) / max(way.length_squared, 1e-12)))
            distance = (point - start - way * along).length
            if best is None or distance < best[0]:
                best = distance, name
        return best[1]

    for name in sorted((n for n in relevant if n in weighted), key=lambda n: (len(TB[n].parent_recursive), n)):
        if name in driven or name in hips_up:
            continue
        line, pick = [TB[name]] + list(TB[name].parent_recursive), None
        carrier = next((b.name for b in line if b.name in driven), None)
        for bone in line:
            if bone.name == carrier:
                break
            pair = twin(bone)
            # a skin bone lying on the bone it hangs from (a twist half) already follows it, in its own way
            if pair and pair != carrier and not (carrier and bone.name == name):
                pick = bone, pair
                break
        if pick is None:
            if carrier:
                continue
            top = TB[name]
            while top.parent and top.parent.name not in hips_up and not any(
                    d.name in driven for d in top.parent.children_recursive):
                top = top.parent
            # what hangs from a control of the hips (a skirt, a belt) goes with the hips, near a leg or not
            own = top.parent and top.parent.name in hips_up and (top.parent.head_local - TB[hips].head_local).length < .05 * size
            pick = top, hips if own else closest(TB[name])
        out.append((pick[0].name, pick[1]))
        driven.add(pick[0].name)
    return out


def left_behind(context, target, bridge, entries, carried, driven, relevant, hips_up, next_joint):
    """Bends every joint of the bridge a known angle and measures which skin bones do not go with their limb,
    whatever holds them (a control at rest, a twist aimed at the IK, a driver). It asks the rig instead of
    guessing from its constraints. Returns [(bone to hold, followed bone that carries it)]."""
    TB, weighted = target.data.bones, weighted_bones(target) | holders(target)
    view, parent, kids, segment = context.view_layer, {}, {}, {}
    size = max((TB[a[0]].head_local - TB[entries[0][0]].head_local).length for a in entries) or 1.0
    for bone, role, up in entries:
        parent[bone] = up
        kids.setdefault(up, []).append(bone)
        segment[bone] = (TB[bone].head_local, next_joint(bone, role))
    middle = sum(s[0].x for s in segment.values()) / len(segment)
    bend = {}
    for i, (bone, role, up) in enumerate(entries):
        way = (segment[bone][1] - segment[bone][0]).normalized()
        side = way.orthogonal().normalized()
        axis = Matrix.Rotation(i * 2.4, 3, way) @ side if way.length else Vector((1, 0, 0))
        limb = role_kind(role) in {"upper_arm", "lower_arm", "hand", "thigh", "shin", "foot"}
        bend[bone] = axis, .6 if limb else .3

    def along(bone):
        """The limb a bone lies on, seen by its place (twist halves): None for the others."""
        length = (bone.tail_local - bone.head_local).length
        for name, role, _ in entries:
            if role_kind(role) not in {"upper_arm", "lower_arm", "thigh", "shin"}:
                continue
            start, end = segment[name]
            way = end - start
            if way.length < 1e-6 or length < .2 * way.length:
                continue
            spots = [(p - start).dot(way) / way.length_squared for p in (bone.head_local, bone.tail_local)]
            aside = [(p - start - way * s).length for p, s in zip((bone.head_local, bone.tail_local), spots)]
            if max(aside) < .12 * way.length and -.1 < spots[0] < .95 and .2 < spots[1] < 1.15 and spots[1] > spots[0]:
                return name
        return None

    def closest(bone):
        def far(name):
            start, end = segment[name]
            way = end - start
            s = max(0.0, min(1.0, (bone.head_local - start).dot(way) / max(way.length_squared, 1e-12)))
            other = (start.x - middle) * (bone.head_local.x - middle) < 0 and min(
                abs(start.x - middle), abs(bone.head_local.x - middle)) > .02 * size
            return other, (bone.head_local - start - way * s).length
        return min(segment, key=far)

    def read():
        for _ in range(4):      # rigs with cycles need more than one pass to arrive
            view.update()
            guide = {n: bridge.pose.bones["KKD-" + n].matrix.copy() for n in segment}
            if all((target.pose.bones[n].matrix.translation - m.translation).length < .002 * size
                   for n, m in guide.items()):
                break
            target.update_tag()
        return {n: target.pose.bones[n].matrix.copy() for n in relevant if n not in hips_up}, guide

    follows = [c for pb in bridge.pose.bones for c in pb.constraints if pb.name.startswith("KKD-") and not c.mute]
    for c in follows:
        c.mute = True
    try:
        still, base = read()
        for bone, (axis, angle) in bend.items():
            pb, rest = bridge.pose.bones["KKD-" + bone], TB[bone].matrix_local.to_3x3().normalized()
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = (rest.inverted() @ Matrix.Rotation(angle, 3, axis) @ rest).to_quaternion()
        root = bridge.pose.bones["KKD-" + entries[0][0]]
        root.location = TB[entries[0][0]].matrix_local.to_3x3().inverted() @ Vector((.3 * size, .2 * size, .15 * size))
        bent, moved = read()
    finally:
        for bone in bend:
            pb = bridge.pose.bones["KKD-" + bone]
            pb.rotation_quaternion, pb.location = (1, 0, 0, 0), (0, 0, 0)
        for c in follows:
            c.mute = False
    change = {n: moved[n] @ base[n].inverted() for n in segment}
    change[None] = Matrix.Identity(4)       # what does not move at all

    def error(name, carrier):
        """(distance over the size of the body, angle) between where the bone is and where its limb takes it."""
        want, have = change[carrier] @ still[name], bent[name]
        turn = want.to_quaternion().rotation_difference(have.to_quaternion()).angle
        return (want.translation - have.translation).length / size, min(turn, 2 * pi - turn)

    def lost(name, carrier, limb):
        if limb and (error(name, limb)[0] > .03 or error(name, limb)[1] > .7 * bend[limb][1]):
            return True
        near = [carrier] + kids.get(carrier, []) + ([parent[carrier]] if parent[carrier] else [])
        off = min(error(name, n)[0] for n in near)
        if off < .02:
            return False
        # correctives (a muscle that slides, a braid) move in their own way: only what stays with the floor or
        # with a part of the body that is not its own is left behind
        if off > .6 * (change[carrier] @ still[name].translation - still[name].translation).length / size:
            return True
        return any(e[0] < .008 and e[1] < .08 for e in (error(name, n) for n in change if n not in near))

    out, taken = [], set()
    for name in sorted((n for n in relevant if n in weighted), key=lambda n: (len(TB[n].parent_recursive), n)):
        if name in driven or name in hips_up:
            continue
        line = [TB[name]] + list(TB[name].parent_recursive)
        if any(b.name in taken for b in line):
            continue
        limb = along(TB[name])
        up = next((b.name for b in line if b.name in segment or b.name in carried), None)
        while up and up not in segment:
            up = carried.get(up)
        carrier = limb or up or closest(TB[name])
        if not lost(name, carrier, limb):
            continue
        pick = name
        for b in line[1:]:        # the highest one left behind takes everything hung from it
            if (b.name in driven or b.name in hips_up or b.name not in still or not lost(b.name, carrier, None)
                    or any(d.name in driven for d in b.children_recursive)):
                break
            pick = b.name
        out.append((pick, carrier))
        taken.add(pick)
    return out


def build_from(context, target, proxy, mapping, role_src):
    """Make `target` follow `proxy`, an armature in the KK T-pose whose bone role_src[role]
    plays each role (a scaled KKBP rig copy, or the source skeleton of a KKBridge take).
    Child Of uses the rest pose as reference, so only each source bone's change from its
    rest matters, never its axes. Returns (number of driven bones, notes)."""
    notes = []
    if target.data.pose_position == "REST" and target.data.library is None:
        target.data.pose_position = "POSE"
        target[K_REST] = True
        notes.append("The skeleton was in Rest Position: it was switched to Pose Position.")
    TB, KB = target.data.bones, proxy.data.bones
    tw, pw = target.matrix_world, proxy.matrix_world
    trot = tw.to_quaternion().to_matrix()

    # ordered entries: (bone, role, parent bone or None)
    entries, last = [], {}

    def parent_of(role):
        r = ROLE_PARENT[role]
        while r and r not in last:
            r = ROLE_PARENT[r]
        return last.get(r) if r else None

    for role, _, _ in ROLES:
        for bone in mapping.get(role, []):
            entries.append((bone, role, last.get(role) or parent_of(role)))
            last[role] = bone
    driven = {e[0] for e in entries}
    role_of = {e[0]: e[1] for e in entries}

    def first(role):
        return mapping[role][0] if role in mapping else None

    def next_joint(bone, role):
        chain = mapping[role]
        i = chain.index(bone)
        if i + 1 < len(chain):
            return TB[chain[i + 1]].head_local
        kind = role_kind(role)
        side = role[-1]
        follow = {"shoulder": "upper_arm", "upper_arm": "lower_arm", "lower_arm": "hand", "thigh": "shin", "shin": "foot"}
        if kind in follow and first(f"{follow[kind]}.{side}"):
            return TB[first(f"{follow[kind]}.{side}")].head_local
        if kind == "hand":
            for f in ("middle1", "index1", "middle0"):
                if first(f"{f}.{side}"):
                    return TB[first(f"{f}.{side}")].head_local
        m = re.match(r"(thumb|index|middle|ring|little)(\d)\.", role)
        if m and first(f"{m.group(1)}{int(m.group(2)) + 1}.{side}"):
            return TB[first(f"{m.group(1)}{int(m.group(2)) + 1}.{side}")].head_local
        return TB[bone].tail_local

    def kk_next(role):
        src = KB[role_src[role]]
        kind, side = role_kind(role), role[-1]
        follow = {"shoulder": "upper_arm", "upper_arm": "lower_arm", "lower_arm": "hand", "thigh": "shin", "shin": "foot"}
        if kind in follow and (role_src.get(f"{follow[kind]}.{side}") or "") in KB:
            return KB[role_src[f"{follow[kind]}.{side}"]].head_local
        if kind == "hand" and (role_src.get(f"middle1.{side}") or "") in KB:
            return KB[role_src[f"middle1.{side}"]].head_local
        m = re.match(r"(thumb|index|middle|ring|little)(\d)\.", role)
        if m:
            nxt = f"{m.group(1)}{int(m.group(2)) + 1}.{side}"
            if nxt in role_src and role_src[nxt] in KB:
                return KB[role_src[nxt]].head_local
        return src.tail_local

    align = {}
    for bone, role, parent in entries:
        ap = align[parent] if parent else Matrix.Identity(3)
        if role_kind(role) in ALIGNED:
            vd = ap @ (tw.to_3x3() @ (next_joint(bone, role) - TB[bone].head_local))
            vk = pw.to_3x3() @ (kk_next(role) - KB[role_src[role]].head_local)
            align[bone] = vd.rotation_difference(vk).to_matrix() @ ap if vd.length > 1e-6 and vk.length > 1e-6 else ap
        else:
            align[bone] = ap

    # other bones that move the mesh but hang outside the mapped chains (e.g. feet under a root IK control)
    weighted = weighted_bones(target) | holders(target)
    hips_up = set()
    b = TB[mapping["hips"][0]]
    while b:
        hips_up.add(b.name)
        b = b.parent
    relevant = set()
    for name in weighted:
        b = TB[name]
        while b and b.name not in relevant:
            relevant.add(b.name)
            b = b.parent
    rigid = loose_bones(target, driven, role_of, relevant, hips_up, next_joint)
    rigid += follow_pinned(target, driven, role_of, relevant, hips_up)

    arm = bpy.data.armatures.new(f"{target.name} · puente KKBP")
    arm.display_type = "STICK"
    bridge = bpy.data.objects.new(arm.name, arm)
    proxy.users_collection[0].objects.link(bridge)
    bridge.matrix_world = tw.copy()
    view = context.view_layer
    for ob in context.selected_objects:
        ob.select_set(False)
    view.objects.active = bridge
    bridge.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.edit_bones

    def add_copy(name, parent):
        b = eb.new("KKD-" + name)
        b.head, b.tail = (0, 0, 0), (0, max(TB[name].length, 1e-3), 0)
        b.matrix = TB[name].matrix_local.copy()
        if parent:
            b.parent = eb["KKD-" + parent]

    for bone, role, parent in entries:
        add_copy(bone, parent)
        h = eb.new("KKH-" + bone)
        h.head, h.tail = (0, 0, 0), (0, max(TB[bone].length, 1e-3) * 0.6, 0)
        rot = trot.inverted() @ align[bone] @ trot @ TB[bone].matrix_local.to_3x3()
        m = rot.to_4x4()
        m.translation = TB[bone].head_local
        h.matrix = m
    for name, anchor in rigid:
        add_copy(name, anchor)
    bpy.ops.object.mode_set(mode="POSE")
    for bone, role, parent in entries:
        h = bridge.pose.bones["KKH-" + bone]
        c = h.constraints.new("CHILD_OF")
        c.name, c.target, c.subtarget = "KKBP", proxy, role_src[role]
        c.inverse_matrix = (pw @ KB[role_src[role]].matrix_local).inverted() @ bridge.matrix_world
        t = bridge.pose.bones["KKD-" + bone]
        c = t.constraints.new("COPY_TRANSFORMS" if parent is None else "COPY_ROTATION")
        c.name, c.target, c.subtarget = "KKBP", bridge, "KKH-" + bone
        c.owner_space = c.target_space = "WORLD"
    bpy.ops.object.mode_set(mode="OBJECT")

    def follow(names, carrier_of):
        nonlocal TB
        loose = [n for n in names if TB[n].use_connect and TB[n].parent and carrier_of.get(n) != TB[n].parent.name]
        if loose:
            changed = connect(context, target, loose, False)
            if changed is None:
                notes.append(f"{len(loose)} connected bones cannot be released: the skeleton is linked from another file")
            else:
                target[K_LOOSE] = json.dumps(json.loads(target.get(K_LOOSE, "[]")) + changed)
            TB = target.data.bones
        for name in names:
            c = target.pose.bones[name].constraints.new("COPY_TRANSFORMS")
            c.name, c.target, c.subtarget = CON, bridge, "KKD-" + name
            c.owner_space = c.target_space = "WORLD"
            driver_follow(c, "influence", target, "kkf")

    target[PROP] = 1.0
    target.id_properties_ui(PROP).update(min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
                                         description=f'1: follows "{proxy.name}" (KKBP animations). 0: uses its own controls')
    follow(driven, {e[0]: e[2] for e in entries} | dict(rigid))

    # IK that would bend undriven bones between driven ones: off while following
    ik_info = []
    for pb in target.pose.bones:
        for c in pb.constraints:
            if c.type not in {"IK", "SPLINE_IK"} or c.mute:
                continue
            chain = [pb.bone] + list(pb.bone.parent_recursive)
            chain = chain[:c.chain_count] if c.chain_count else chain
            touches = any(b.name in driven or (c.type == "IK" and any(p.name in driven for p in b.parent_recursive))
                          for b in chain)
            moves_mesh = any(d.name in relevant for d in [pb.bone] + list(pb.bone.children_recursive))
            if not (touches and moves_mesh):
                continue
            path = f'pose.bones["{pb.name}"].constraints["{c.name}"].influence'
            fc = target.animation_data and target.animation_data.drivers.find(path)
            kind = fc.driver.type if fc else None
            names = [v.name for v in fc.driver.variables] if fc else []
            if fc and kind != "SCRIPTED" and not names:
                notes.append(f"could not turn off the IK of {pb.name} (it has a driver)")
                continue
            # the same sum, average, minimum or maximum written as an expression, to multiply it
            old = (None if not fc else fc.driver.expression if kind == "SCRIPTED" else
                   "(" + "+".join(names) + ")" + (f"/{len(names)}" if kind == "AVERAGE" else "")
                   if kind in {"SUM", "AVERAGE"} else f"{kind.lower()}({','.join(names)})" if len(names) > 1 else names[0])
            ik_info.append([pb.name, c.name, old, c.influence, kind])
            driver_follow(c, "influence", target, f"({old})*(1-kkf)" if old else f"{c.influence:.4g}*(1-kkf)")
    target[K_IK] = json.dumps(ik_info)
    target[K_BRIDGE], target[K_PROXY], proxy[K_TARGET] = bridge, proxy, target
    for _ in range(4):      # holding one bone can free or fix others: measure again until nothing stays behind
        more = left_behind(context, target, bridge, entries, dict(rigid), driven, relevant, hips_up, next_joint)
        if not more:
            break
        for ob in context.selected_objects:
            ob.select_set(False)
        view.objects.active = bridge
        bridge.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        eb = arm.edit_bones
        for name, anchor in more:
            add_copy(name, anchor)
        bpy.ops.object.mode_set(mode="OBJECT")
        driven |= {name for name, _ in more}
        rigid += more
        follow([name for name, _ in more], dict(more))
    bridge.hide_set(True)
    bridge.hide_render = True
    bridge.hide_select = True
    for ob in context.selected_objects:
        ob.select_set(False)
    proxy.select_set(True)
    view.objects.active = proxy
    view.update()
    return len(driven), notes


# ---------------------------------------------------------------- operators

def source_items(self, context):
    return [(ob.name, ob.name, "") for ob in kkbp_rigs(context.scene)] or [("", "(there are no KKBP rigs in the scene)", "")]


def popup(context, title, lines, ok=True):
    def draw(menu, _context):
        for line in lines:
            menu.layout.label(text=line)
    context.window_manager.popup_menu(draw, title=title, icon="CHECKMARK" if ok else "ERROR")


class AdaptItem(bpy.types.PropertyGroup):
    role: bpy.props.StringProperty()
    label: bpy.props.StringProperty()
    bone: bpy.props.StringProperty(name="Bone")


class adapt_skeleton(bpy.types.Operator):
    bl_idname = "kkbp.adapt_skeleton"
    bl_label = "Adapt skeleton to KKBP"
    bl_description = ("Makes this character (not from Koikatsu) follow a KKBP rig of its own, to use the "
                      "animations of the library. Finds its bones by itself; deletes nothing of its rig")
    bl_options = {"REGISTER", "UNDO"}

    source: bpy.props.EnumProperty(name="Copy the KKBP rig from", items=source_items)
    rebuild: bpy.props.BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return (adapted_target(context.object) or character_armature(context.object)) is not None and kkbp_rigs(context.scene)

    def invoke(self, context, event):
        if len(kkbp_rigs(context.scene)) > 1:
            return context.window_manager.invoke_props_dialog(self)
        return self.execute(context)

    def execute(self, context):
        target = adapted_target(context.object) or character_armature(context.object)
        source = bpy.data.objects.get(self.source) if self.source else None
        if not is_kkbp_rig(source):
            rigs = kkbp_rigs(context.scene)
            source = rigs[0] if rigs else None
        if target is None or source is None:
            self.report({"ERROR"}, "Select the character and have a KKBP character in the scene.")
            return {"CANCELLED"}
        if context.object and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            if self.rebuild and len(target.kkbp_adapt_items):
                mapping, notes = items_to_map(target), []
            else:
                mapping, notes = detect(target)
                map_to_items(target, mapping)
            proxy, count, more, scale = build(context, target, source, mapping)
        except RuntimeError as error:
            popup(context, "It could not be adapted", [str(error), "Check the bones in the panel and press Rebuild."], ok=False)
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        missing = [role_label(r) for r in ("hips", "spine", "neck", "head", "shoulder.L", "shoulder.R", "lower_arm.L", "lower_arm.R",
                                           "shin.L", "shin.R", "foot.L", "foot.R") if r not in mapping]
        fingers = sum(1 for r in mapping if re.match(r"(thumb|index|middle|ring|little)", r))
        lines = [f"Anima \"{proxy.name}\" with the library: {target.name} follows it.",
                 f"{count} connected bones ({fingers} of them fingers) · rig copied from {source.name} · scale {scale:.3f}",
                 "Back to its own controls: \"Seguir rig KKBP\" = 0 in the panel."]
        if missing:
            lines.append("Not found (they follow their parent): " + ", ".join(missing))
        for note in notes + more:
            lines.append("Note: " + note)
        lines.append("If a bone is wrong: KKBP panel → Assigned bones → Rebuild.")
        popup(context, "Done", lines)
        self.report({"INFO"}, lines[0])
        return {"FINISHED"}


class remove_skeleton_adaptation(bpy.types.Operator):
    bl_idname = "kkbp.remove_skeleton_adaptation"
    bl_label = "Remove KKBP adaptation"
    bl_description = "Deletes the copied KKBP rig and the bridge, and leaves the skeleton of the character as it was"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return adapted_target(context.object) is not None

    def execute(self, context):
        target = adapted_target(context.object)
        if context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        remove_adaptation(target)
        context.view_layer.objects.active = target
        target.select_set(True)
        popup(context, "Done", [f"{target.name} is back to using only its own rig."])
        return {"FINISHED"}


CLASSES = (AdaptItem, adapt_skeleton, remove_skeleton_adaptation)


def register_props():
    bpy.types.Object.kkbp_adapt_items = bpy.props.CollectionProperty(type=AdaptItem)
    bpy.types.WindowManager.kkbp_adapt_show = bpy.props.BoolProperty(name="Assigned bones", default=False)


def unregister_props():
    del bpy.types.Object.kkbp_adapt_items
    del bpy.types.WindowManager.kkbp_adapt_show


def draw_panel(layout, context):
    box = layout.box()
    box.label(text="Another character with KKBP animations", icon="OUTLINER_OB_ARMATURE")
    target = adapted_target(context.object)
    if target is None:
        row = box.row()
        row.operator("kkbp.adapt_skeleton", text="Adapt skeleton to KKBP", icon="MOD_ARMATURE")
        if character_armature(context.object) is None:
            box.label(text="Select the character (its armature or its body)", icon="INFO")
        elif not kkbp_rigs(context.scene):
            box.label(text="A KKBP character is needed in the scene to copy its rig", icon="INFO")
        return
    if PROP in target:
        box.prop(target, f'["{PROP}"]', text=f"{target.name} follows the KKBP rig", slider=True)
    proxy = target.get(K_PROXY)
    if isinstance(proxy, bpy.types.Object):
        box.label(text=f"Animate: {proxy.name}", icon="ACTION")
    wm = context.window_manager
    row = box.row(align=True)
    row.prop(wm, "kkbp_adapt_show", icon="TRIA_DOWN" if wm.kkbp_adapt_show else "TRIA_RIGHT", emboss=False)
    row.operator("kkbp.remove_skeleton_adaptation", text="", icon="X")
    if wm.kkbp_adapt_show:
        col = box.column(align=True)
        for it in target.kkbp_adapt_items:
            col.prop_search(it, "bone", target.data, "bones", text=it.label)
        op = box.operator("kkbp.adapt_skeleton", text="Rebuild with these bones", icon="FILE_REFRESH")
        op.rebuild = True
        op = box.operator("kkbp.adapt_skeleton", text="Detect again", icon="VIEWZOOM")
        op.rebuild = False
