"""Reads a Koikatsu character from the scene as plain arrays, one layer per material.

Works with KKBP, KKBridge and plain PMX imports: they all keep the game's material names (cf_m_face, cf_m_hitomi...).
The scene is only read. Outline modifiers are switched off while reading and restored afterwards.
"""
import re
from dataclasses import dataclass, field

import bpy
import numpy as np

# first match wins
KINDS = (
    ("gag", r"gag\d|gageye"),
    ("skip", r"namida|tears|shadowcast|bonelyfans|outline|^hitbox|mosaic"),
    ("lid_shadow", r"eyeline_kage"),
    ("lash_low", r"eyeline_down|eyeline.*down"),
    ("lash", r"eyeline"),
    ("brow", r"mayuge"),
    ("nose", r"noseline"),
    ("white", r"sirome"),
    ("iris", r"hitomi"),
    ("tooth", r"tooth|teeth"),
    ("tongue", r"_tang|tongue"),
    ("face", r"c[fm]_m_face|^face"),
    ("body", r"c[fm]_m_body|^body"),
    ("underwear", r"_bra_|_shorts?_|underhair"),
    ("skirt", r"skirt|onepiece|dress"),
    ("socks", r"socks|panst|stocking|tights"),
    ("shoes", r"shoes|boots|sandal|heel"),
    ("gloves", r"glove"),
)
DECALS = ("lid_shadow", "lash_low", "lash", "brow", "nose")      # flat drawings laid over the face
EYES = ("white", "iris")
GAG = ((0, 2, 5, 4, 6), (1, 3), (8, 7, 9))                       # comic eyes: which picture each KKBP plane can show
SKIN = ("face", "body")
COLOUR_NODES = ("Light Texture", "MainTex", "maintexture", "Base Color", "mmd_base_tex")


@dataclass
class Layer:
    name: str
    kind: str
    source: str                         # object name
    verts: np.ndarray                   # (n, 3)
    tris: np.ndarray                    # (m, 3)
    uv: np.ndarray                      # (m, 3, 2)
    corner_normals: np.ndarray          # (m, 3, 3)
    arm: np.ndarray                     # (n, 2) weight on the left and right arm
    image: object = None
    mask: object = None                 # the game's own "hidden under clothes" picture
    normals: np.ndarray = field(default=None)
    rest: tuple = None                  # lowest and highest point while standing in the rest pose
    bind: np.ndarray = None             # (n, 3) where the points are in the rest pose

    def refresh(self):
        self.normals = weld_normals(self.verts, self.tris)


def weld_normals(verts, tris, tol=1e-4):
    """Smooth normals that ignore UV seams: vertices in the same place share one normal."""
    _, idx = np.unique(np.round(verts / tol).astype(np.int64), axis=0, return_inverse=True)
    idx = idx.ravel()
    a, b, c = (verts[tris[:, i]] for i in range(3))
    fn = np.cross(b - a, c - a)
    # weight by corner angle: independent of how the surface was triangulated
    acc = np.zeros((idx.max() + 1, 3))
    fl = np.linalg.norm(fn, axis=1, keepdims=True)
    unit = fn / np.maximum(fl, 1e-20)
    p = (a, b, c)
    for i in range(3):
        u, w = p[(i + 1) % 3] - p[i], p[(i + 2) % 3] - p[i]
        cos = (u * w).sum(1) / np.maximum(np.linalg.norm(u, axis=1) * np.linalg.norm(w, axis=1), 1e-20)
        np.add.at(acc, idx[tris[:, i]], unit * np.arccos(np.clip(cos, -1, 1))[:, None])
    acc /= np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-20)
    return acc[idx]


def classify(material, obj):
    name = re.sub(r"^KK ", "", material.name) if material else obj.name
    low = name.lower()
    for kind, pattern in KINDS:
        if re.search(pattern, low):
            if kind in ("face", "body") and material and (material.get("hair") or material.get("outfit")):
                continue
            return name, kind
    if (material and material.get("hair")) or obj.name.startswith("Hair") or re.search(r"_hair|hair_", low):
        return name, "hair"
    return name, "cloth"


def colour_image(material):
    """The picture that holds the final colour and transparency of a material."""
    if not material or not material.node_tree:
        return None
    nodes = [n for n in material.node_tree.nodes if n.type == "TEX_IMAGE" and n.image and n.image.size[0] > 0]
    for label in COLOUR_NODES:
        for n in nodes:
            if label in (n.label, n.name):
                return n.image
    for n in nodes:
        if re.search(r"_light\.|_MT_CT|_MT\.|_CT\.|diffuse|albedo|basecolor", n.image.name, re.I):
            return n.image
    bsdf = next((n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf and bsdf.inputs["Base Color"].links and bsdf.inputs["Base Color"].links[0].from_node in nodes:
        return bsdf.inputs["Base Color"].links[0].from_node.image
    return None


def hidden_mask(material):
    """The game's AlphaMask: the part of the skin (or of a shirt) that is not drawn because other clothes cover it."""
    if not material or not material.node_tree:
        return None
    for n in material.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image and "alphamask" in (n.label + n.name).lower().replace(" ", ""):
            if n.image.size[0] > 32 and "template" not in n.image.name.lower():
                return n.image
    return None


def comic_eyes(material, uv, dg):
    """Comic eyes (> <, hearts, spirals...): KKBP keeps three planes per face and shows one through its nodes.

    Returns the picture in use and where it lies on the plane, or None while the plane is hidden."""
    tree = material.evaluated_get(dg).node_tree if material else None
    hider, choice = (tree.nodes.get("hider"), tree.nodes.get("Parser")) if tree else (None, None)
    plane = re.search(r"gag0([0-2])", material.name.lower()) if material else None
    if not hider or not choice or not plane or hider.inputs[0].default_value < 0.5:
        return None
    options = GAG[int(plane[1])]
    number = options[min(max(int(round(choice.inputs[0].default_value)), 0), len(options) - 1)]
    inside = [n for g in material.node_tree.nodes if g.type == "GROUP" and g.node_tree for n in g.node_tree.nodes]
    image = next((n.image for n in inside if n.type == "TEX_IMAGE" and n.image and f"_t_gageye_{number:02d}" in n.image.name), None)
    if image is None:
        return None
    if number == 3:                                               # the heart beats around this size
        uv = (uv - 0.5) * 1.3 + 0.5
    elif number in (8, 9):                                        # films of six frames, the first one on top
        uv = uv * (1, 1 / 6) + (0, 5 / 6)
    return image, uv


def character_objects(context):
    """Visible meshes of the character that owns the active object."""
    ob = context.object or next((o for o in context.visible_objects if o.type == "ARMATURE"), None)
    if ob is None:
        return None, []
    rig = ob
    while rig is not None and rig.type != "ARMATURE":
        rig = rig.parent or next((m.object for m in rig.modifiers if m.type == "ARMATURE" and m.object), None)
    if rig is None:
        return None, [o for o in context.selected_objects if o.type == "MESH"]

    def owned(o):
        if any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers):
            return True
        p = o.parent
        while p is not None:
            if p == rig:
                return True
            p = p.parent
        return False
    skip = re.compile(r"^(WGT|Widget|Tears|Tongue \(rigged|Face card|Facecard|Hitbox)", re.I)
    return rig, [o for o in context.view_layer.objects
                 if o.type == "MESH" and o.visible_get() and not skip.search(o.name) and owned(o)]


def is_outline(mod):
    return mod.type == "SOLIDIFY" and ("outline" in mod.name.lower() or mod.use_flip_normals)


def arm_bones(rig):
    """Bones that move with each arm, told by where they rest: beyond the shoulder joint, at arm height, not hair."""
    names = {s: [f"DEF-{w} arm", f"{w} arm", f"{w} arm_fk", f"cf_j_arm00_{s}", f"cf_J_ArmUp00_{s}", f"{j}腕", f"upper_arm.{s}", f"DEF-upper_arm.{s}"]
             for s, w, j in (("L", "Left", "左"), ("R", "Right", "右"))}
    wrists = {s: [f"DEF-{w} wrist", f"{w} wrist", f"{w} wrist_fk", f"cf_j_hand_{s}", f"{j}手首", f"hand.{s}", f"DEF-hand.{s}"]
              for s, w, j in (("L", "Left", "左"), ("R", "Right", "右"))}
    out = {}
    bones = rig.data.bones
    for s in "LR":
        up = next((n for n in names[s] if n in bones), None)
        wr = next((n for n in wrists[s] if n in bones), None)
        if not up or not wr:
            return None
        j, w = bones[up].head_local, bones[wr].head_local
        length = (w - j).length
        axis = (w - j).normalized()
        group = set()
        for b in bones:
            d = b.head_local - j
            along = d.dot(axis)
            if along < -0.02 * length or along > 2.2 * length:
                continue
            if (d - axis * along).length > 0.45 * length:
                continue
            p, hair = b, False
            while p is not None:
                if re.search(r"head|neck", p.name, re.I):
                    hair = True
                    break
                p = p.parent
            if not hair:
                group.add(b.name)
        out[s] = (up, wr, group)
    return out


def rest_points(ob, rig):
    """Every vertex with the skeleton at rest: how tall the character is and what lies under what, whatever the pose."""
    if rig is None or not any(m.type == "ARMATURE" and m.object == rig for m in ob.modifiers):
        return None
    v = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", v)
    m = np.array(rig.matrix_world.inverted() @ ob.matrix_world)
    return (v.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]) * np.array(rig.matrix_world.to_scale())


def read_layers(context, rig, objects):
    """One Layer per material, in world units and as currently posed."""
    changed = []
    for ob in objects:
        for m in ob.modifiers:
            if is_outline(m) and m.show_viewport:
                m.show_viewport = False
                changed.append(m)
    layers = []
    try:
        context.view_layer.update()
        dg = context.evaluated_depsgraph_get()
        arms = arm_bones(rig) if rig else None
        for ob in objects:
            ev = ob.evaluated_get(dg)
            me = ev.data
            if not len(me.polygons):
                continue
            me.calc_loop_triangles()
            mw = np.array(ev.matrix_world)
            v = np.empty(len(me.vertices) * 3)
            me.vertices.foreach_get("co", v)
            v = v.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
            nt = len(me.loop_triangles)
            t, tl, mi = np.empty(nt * 3, np.int32), np.empty(nt * 3, np.int32), np.empty(nt, np.int32)
            me.loop_triangles.foreach_get("vertices", t)
            me.loop_triangles.foreach_get("loops", tl)
            me.loop_triangles.foreach_get("material_index", mi)
            cn = np.empty(len(me.loops) * 3, np.float32)
            me.corner_normals.foreach_get("vector", cn)
            cn = cn.reshape(-1, 3) @ np.linalg.inv(mw[:3, :3])
            cn /= np.maximum(np.linalg.norm(cn, axis=1, keepdims=True), 1e-20)
            uvl = me.uv_layers.get("uv_main") or me.uv_layers.active or (me.uv_layers[0] if me.uv_layers else None)
            uv = np.zeros(len(me.loops) * 2, np.float32)
            if uvl:
                uvl.uv.foreach_get("vector", uv)
            uv = uv.reshape(-1, 2)
            t, tl = t.reshape(-1, 3), tl.reshape(-1, 3)
            weight = np.zeros((len(v), 2), np.float32)
            if arms and ob.vertex_groups:
                side = {}
                for g in ob.vertex_groups:
                    for k, s in enumerate("LR"):
                        if g.name in arms[s][2]:
                            side[g.index] = k
                deform = {g.index for g in ob.vertex_groups if g.name in rig.data.bones and rig.data.bones[g.name].use_deform}
                if side:
                    for i, vert in enumerate(me.vertices):
                        total = 0.0
                        for g in vert.groups:
                            if g.group in deform:
                                total += g.weight
                                k = side.get(g.group)
                                if k is not None:
                                    weight[i, k] += g.weight
                        if total > 0:
                            weight[i] /= total
            mats = ob.data.materials
            calm = rest_points(ob, rig)
            own = np.empty(len(ob.data.polygons), np.int32)
            ob.data.polygons.foreach_get("material_index", own)
            for m in np.unique(mi):
                mat = mats[m] if m < len(mats) else None
                name, kind = classify(mat, ob)
                if kind == "skip":
                    continue
                sel = mi == m
                image, coords = colour_image(mat), uv[tl[sel]].astype(float)
                if kind == "gag":
                    shown = comic_eyes(mat, coords, dg)
                    if shown is None:
                        continue
                    image, coords = shown
                rest = None
                if calm is not None and (own == m).any():
                    z = calm[:, 2][np.unique([i for p in np.flatnonzero(own == m).tolist() for i in ob.data.polygons[p].vertices])]
                    rest = (float(z.min()), float(z.max()))
                used, tri = np.unique(t[sel], return_inverse=True)
                layers.append(Layer(name, kind, ob.name, v[used], tri.reshape(-1, 3).astype(np.int32), coords,
                                    cn[tl[sel]].astype(float), weight[used], image, hidden_mask(mat), rest=rest,
                                    bind=calm[used].astype(float) if calm is not None and len(calm) == len(v) else None))
    finally:
        for m in changed:
            m.show_viewport = True
        context.view_layer.update()
    joints = None
    if rig and arms:
        mw = rig.matrix_world
        joints = {s: (np.array(mw @ rig.pose.bones[arms[s][0]].head), np.array(mw @ rig.pose.bones[arms[s][1]].head)) for s in "LR"}
    return layers, joints


def is_t_pose(joints):
    """Both arms stretched sideways."""
    if not joints:
        return False
    for a, b in joints.values():
        d = b - a
        if abs(d[2]) > 0.35 * np.linalg.norm(d) or abs(d[0]) < 0.8 * np.linalg.norm(d):
            return False
    return True


def rotation(axis, angle):
    """Rotation matrices for one axis and many angles: (n, 3, 3)."""
    axis = np.asarray(axis, float) / np.linalg.norm(axis)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    angle = np.atleast_1d(angle)[:, None, None]
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * (k @ k)


def lower_arms(layers, joints, down=64.0, forward=6.0, elbow=14.0):
    """Relaxed standing arms for characters still in T pose. Bends by weight, so the shoulder does not collapse."""
    for k, s in enumerate("LR"):
        shoulder, wrist = joints[s]
        side = 1.0 if wrist[0] > shoulder[0] else -1.0
        reach = abs(wrist[0] - shoulder[0])
        mid = shoulder + (wrist - shoulder) * 0.52
        for la in layers:
            w = la.arm[:, k].astype(float)
            if not w.any():
                continue
            hit = w > 1e-4
            p, n = la.verts[hit], None
            w = w[hit]
            # elbow first (still in T pose): a small bend forwards, eased along the forearm
            e = np.clip((side * (p[:, 0] - mid[0]) / reach + 0.10) / 0.20, 0, 1)
            e = e * e * (3 - 2 * e) * w
            r1 = rotation((0, 0, 1), -side * np.radians(elbow) * e)
            q = np.einsum("nij,nj->ni", r1, p - mid) + mid
            r2 = rotation((0, 0, 1), -side * np.radians(forward) * w)
            r3 = rotation((0, 1, 0), side * np.radians(down) * w)
            q = np.einsum("nij,nj->ni", r3, np.einsum("nij,nj->ni", r2, q - shoulder)) + shoulder
            la.verts[hit] = q
            full = np.zeros((len(la.verts), 3, 3)) + np.eye(3)
            full[hit] = r3 @ r2 @ r1
            la.corner_normals = np.einsum("mcij,mcj->mci", full[la.tris], la.corner_normals)


def pixels(image, limit=1024):
    """RGBA float array, row 0 at the bottom. Big pictures are reduced."""
    w, h = image.size
    buf = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(buf)
    buf = buf.reshape(h, w, 4)
    step = max(1, max(w, h) // limit)
    if step > 1:
        h2, w2 = h // step * step, w // step * step
        b = buf[:h2, :w2].reshape(h2 // step, step, w2 // step, step, 4)
        a = b[..., 3:4]
        rgb = (b[..., :3] * a).sum((1, 3)) / np.maximum(a.sum((1, 3)), 1e-6)
        buf = np.concatenate([rgb, a.mean((1, 3))], -1)
    return buf


def sample(buf, uv):
    """Nearest texel with wrapping. uv (..., 2) -> (..., 4)."""
    h, w = buf.shape[:2]
    x = np.floor((uv[..., 0] % 1.0) * w).astype(int) % w
    y = np.floor((uv[..., 1] % 1.0) * h).astype(int) % h
    return buf[y, x]
