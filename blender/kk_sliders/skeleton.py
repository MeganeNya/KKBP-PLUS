"""Finds the bones of any humanoid skeleton: hips, back, neck, head, arms, legs and fingers, whatever their names.

detect(armature) returns {role: [bones]} and notes. The same code that KKBP Extras uses to pass animations.
"""

import re

import bpy

SIDES = {"L": "Left", "R": "Right"}
FINGERS = (("thumb", "Thumb"), ("index", "IndexFinger"), ("middle", "MiddleFinger"), ("ring", "RingFinger"), ("little", "LittleFinger"))
LABELS = {"hips": "Hips", "spine": "Spine", "chest": "Chest", "upper_chest": "Upper chest", "neck": "Neck",
          "head": "Head", "shoulder": "Clavicle", "upper_arm": "Upper arm", "lower_arm": "Forearm", "hand": "Hand",
          "thigh": "Thigh", "shin": "Shin", "foot": "Foot", "toe": "Toes", "thumb": "Thumb",
          "index": "Index", "middle": "Middle", "ring": "Ring", "little": "Little"}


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
ROLE_PARENT = {r: p for r, _, p in ROLES}
ROLE_ORDER = {r: i for i, (r, _, _) in enumerate(ROLES)}


def role_kind(role):
    return re.sub(r"\d?(\.[LR])?$", "", role)


def role_depth(role):
    depth = 0
    while ROLE_PARENT.get(role):
        role, depth = ROLE_PARENT[role], depth + 1
    return depth


# ---------------------------------------------------------------- scene helpers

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
        if ob == arm or ob in widgets or ob.type in {"CAMERA", "SPEAKER"}:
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
