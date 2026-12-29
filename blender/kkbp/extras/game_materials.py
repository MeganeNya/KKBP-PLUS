"""See-through cloth, eyes, outlines and tears drawn as the game draws them.

What each part does and why was measured by the maintainers of KKBP (https://github.com/kkbp-dev/kkbp, MIT licence),
release 2026.12.21; here it is for our own import and for the characters that were already in the file:

- See-through: the game blends on the colours of the screen and Blender on light, so tights and sheer cloth let through
  two or three times more skin than in the game. The alpha is corrected inside KKBP's shader.
- Cut-outs: a material whose texture is only solid or clear is drawn with depth, so a shoe or a glove does not show its
  far side through the near one. Really sheer cloth stays blended.
- Eyes: the whites first, then the irises, then the eyelines over them.
- Outline: none on the eyes, their lines, the brows and the nose, that the game draws without one.
- Tears and gag eyes: always in front of the eyes.
- Shadows: what an outfit hides (the skin and the shirt under a jacket) is masked, but it still cast its shadow in Eevee
  and left a dark patch where it came near the cloth.
"""

import bpy
import numpy as np

from .outfit_skin import rig_meshes

PARSER, NODE = ".KK alphamask parser", "kkbp game "
GAMMA, CUTOFF = 2.2, 0.05               # alpha a covers 1 - (1 - a)^2.2; under the cutoff it draws nothing
BEFORE = "kkbp_render_before"           # on a material: how KKBP drew it
SLOTS = "kkbp_slots_before"             # on the body: the order of its materials in KKBP
GROUP = "Outline thickness"
FORWARD = {"gag": 0.0001, "tears": 0.0002}
SOFT_SHARE, NET_SHARE, EDGE = 0.02, 0.15, 3     # more soft pixels than this is sheer; pixels that the bake blurs at an edge
BODY = ("cf_m_body", "cm_m_body", "cf_m_face")
WHITE, IRIS = ("cf_m_sirome",), ("cf_m_hitomi",)
LINES = ("cf_m_eyeline_down", "cf_m_eyeline_00_up", "cf_m_eyeline_kage", "cf_m_eyeline")
NO_OUTLINE = WHITE + IRIS + ("cf_m_eyeline", "cf_m_mayuge", "cf_m_noseline")


def is_outline(material):
    return material.name.startswith("Outline ")


def original(material, names):
    """Whether this is one of KKBP's own materials of these parts (a style may have put others in its place)."""
    return (material is not None and not is_outline(material) and material.name.startswith("KK ")
            and str(material.get("id", "")).startswith(names))


def body_of(rig):
    return next((o for o in rig_meshes(rig) if o.get("body") and not o.get("tears") and not o.get("gag")
                 and any(original(s.material, BODY) for s in o.material_slots)), None)


# ---------------------------------------------------------------- see-through

def parsers():
    return [g for g in bpy.data.node_groups if g.name.startswith(PARSER) and g.nodes.get("Map Range")]


def alpha_right(tree):
    return tree.nodes.get(NODE + "alpha") is not None


def game_alpha(tree):
    ramp = tree.nodes["Map Range"]
    if alpha_right(tree) or not ramp.inputs["Value"].is_linked or not ramp.outputs[0].is_linked:
        return
    alpha, targets = ramp.inputs["Value"].links[0].from_socket, [l.to_socket for l in ramp.outputs[0].links]

    def math(name, operation, place, first=None, second=None):
        made = tree.nodes.new("ShaderNodeMath")
        made.name, made.operation, made.use_clamp, made.hide = NODE + name, operation, operation == "SUBTRACT", True
        made.location = ramp.location.x + place * 150 - 450, ramp.location.y + 160
        for socket, value in zip(made.inputs, (first, second)):
            if isinstance(value, bpy.types.NodeSocket):
                tree.links.new(value, socket)
            elif value is not None:
                socket.default_value = value
        return made.outputs[0]

    lets = math("lets", "SUBTRACT", 0, 1.0, alpha)
    covers = math("covers", "SUBTRACT", 2, 1.0, math("light", "POWER", 1, lets, GAMMA))
    result = math("alpha", "MULTIPLY", 3, covers, math("cutoff", "GREATER_THAN", 1.5, alpha, CUTOFF))
    for socket in targets:
        tree.links.new(result, socket)


def kkbp_alpha(tree):
    if alpha_right(tree):
        for socket in [l.to_socket for l in tree.nodes[NODE + "alpha"].outputs[0].links]:
            tree.links.new(tree.nodes["Map Range"].outputs[0], socket)
        for node in [n for n in tree.nodes if n.name.startswith(NODE)]:
            tree.nodes.remove(node)


# ---------------------------------------------------------------- cut-outs

def near(mask, distance):
    """The mask grown by this many pixels to each side."""
    for axis in (0, 1):
        grown = mask.copy()
        for step in range(1, distance + 1):
            ahead, behind = [slice(None)] * 2, [slice(None)] * 2
            ahead[axis], behind[axis] = slice(step, None), slice(None, -step)
            grown[tuple(ahead)] |= mask[tuple(behind)]
            grown[tuple(behind)] |= mask[tuple(ahead)]
        mask = grown
    return mask


def only_cutouts(image):
    """Whether the texture is solid or clear, but for the pixels that blurring its edges left in between."""
    width, height = image.size
    if not width or not height or image.channels < 4:
        return False
    pixels = np.empty(width * height * 4, np.float32)
    image.pixels.foreach_get(pixels)
    alpha = pixels[3::4].reshape(height, width)
    clear, solid = alpha <= 2 / 255, alpha >= 253 / 255
    soft = ~(clear | solid)
    visible = alpha.size - np.count_nonzero(clear)
    count = np.count_nonzero(soft)
    if count > NET_SHARE * visible:         # a net: nearly all of it is edge
        return False
    if count > SOFT_SHARE * visible:
        soft &= ~(near(clear, EDGE) & near(solid, EDGE))
    return bool(visible) and np.count_nonzero(soft) <= SOFT_SHARE * visible


def set_method(material, method):
    if material.surface_render_method != method:
        if BEFORE not in material:
            material[BEFORE] = material.surface_render_method
        material.surface_render_method = method


def cut_outs(rig):
    """The blended clothes and hair whose texture has no soft part, and their outlines."""
    found, checked = 0, {}
    for obj in rig_meshes(rig):
        if obj.get("body"):
            continue
        for material in {s.material for s in obj.material_slots if s.material}:
            tree = material.node_tree
            node = tree.nodes.get("_light.png") if tree else None
            image = node.image if node is not None and node.type == "TEX_IMAGE" else None
            if (material.surface_render_method != "BLENDED" or material.get("glasses") or image is None
                    or image.name.startswith("Template") or not material.name.startswith(("KK ", "Outline "))):
                continue
            if image.name not in checked:
                checked[image.name] = only_cutouts(image)
            if checked[image.name]:
                set_method(material, "DITHERED")
                found += 1
    return found


# ---------------------------------------------------------------- eyes and outline

def reorder(body, order):
    """Puts the materials of the body in this order (a list of slot numbers), without changing any face."""
    mesh, materials = body.data, [s.material for s in body.material_slots]
    index = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("material_index", index)
    goes = np.empty(len(order), np.int32)
    goes[np.asarray(order)] = np.arange(len(order))
    active = body.active_material_index
    for slot, old in enumerate(order):
        body.material_slots[slot].material = materials[old]
    mesh.polygons.foreach_set("material_index", goes[np.clip(index, 0, len(order) - 1)])
    body.active_material_index = int(goes[active])
    mesh.update()


def eyes_in_order(body):
    """False in the heads of mods that have the eyelines painted on the face: there the eyes stay as they are."""
    materials = [s.material for s in body.material_slots]
    eyes = [i for names in (WHITE, IRIS) for i, m in enumerate(materials) if original(m, names)]
    lines = [i for i, m in enumerate(materials) if original(m, LINES)]
    if not eyes or not lines:
        return False
    order = [i for i in range(len(materials)) if i not in eyes]
    place = order.index(min(lines))
    order[place:place] = eyes
    if order != list(range(len(materials))):
        reorder(body, order)
        body[SLOTS] = order
    for i in range(len(materials)):
        material = body.material_slots[i].material
        if original(material, WHITE):
            set_method(material, "BLENDED")
    return True


def no_outline_on_eyes(body):
    outline = body.modifiers.get("Outline Modifier")
    if outline is None or outline.type != "SOLIDIFY" or outline.vertex_group not in ("", GROUP):
        return
    mesh = body.data
    without = np.array([original(s.material, NO_OUTLINE) for s in body.material_slots] + [False])
    owner = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("material_index", owner)
    total = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("loop_total", total)
    vertex = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("vertex_index", vertex)
    corner = np.repeat(without[np.minimum(owner, len(without) - 1)], total)
    off = np.zeros(len(mesh.vertices), bool)
    off[vertex[corner]] = True
    off[vertex[~corner]] = False
    if not off.any():
        return
    group = body.vertex_groups.get(GROUP) or body.vertex_groups.new(name=GROUP)
    group.add(np.flatnonzero(~off).tolist(), 1.0, "REPLACE")
    group.add(np.flatnonzero(off).tolist(), 0.0, "REPLACE")
    outline.vertex_group, outline.thickness_vertex_group = GROUP, 0.0


# ---------------------------------------------------------------- shadows

def materials_of(rig):
    return {s.material for obj in rig_meshes(rig) for s in obj.material_slots if s.material}


def masked_shadows(rig):
    """What a mask hides casts no shadow either. It is a correction, not a look: remove() leaves it."""
    for material in materials_of(rig):
        if not material.use_transparent_shadow:
            material.use_transparent_shadow = True


# ---------------------------------------------------------------- all of it

def right(rig):
    """True when this character is drawn as in the game. For the panel."""
    body = body_of(rig)
    return (body is not None and SLOTS in body and all(map(alpha_right, parsers()))
            and all(m.use_transparent_shadow for m in materials_of(rig) if m.name.startswith("KK ")))


def install(rig):
    body = body_of(rig)
    if body is None:
        raise RuntimeError("it needs KKBP's own materials: press \"Apply to character\" with KKBP materials first")
    remove(rig)
    masked_shadows(rig)
    for tree in parsers():
        game_alpha(tree)
    own_lines = eyes_in_order(body)
    if SLOTS not in body:
        body[SLOTS] = list(range(len(body.material_slots)))
    if own_lines:
        no_outline_on_eyes(body)
    for obj in rig_meshes(rig):
        for role, distance in FORWARD.items():
            if obj.get(role):
                obj.delta_location.y = -distance
    return cut_outs(rig)


def remove(rig):
    """Back to KKBP's. The correction of the see-through belongs to the file: it goes with the last character."""
    body = body_of(rig)
    if body is None:
        raise RuntimeError("it needs KKBP's own materials: press \"Apply to character\" with KKBP materials first")
    if SLOTS in body:
        order = list(body[SLOTS])
        if len(order) == len(body.material_slots):
            reorder(body, np.argsort(order).tolist())
        del body[SLOTS]
    outline, group = body.modifiers.get("Outline Modifier"), body.vertex_groups.get(GROUP)
    if group is not None:
        if outline is not None and outline.type == "SOLIDIFY" and outline.vertex_group == GROUP:
            outline.vertex_group = ""
        body.vertex_groups.remove(group)
    for obj in rig_meshes(rig):
        if any(obj.get(role) for role in FORWARD):
            obj.delta_location.y = 0.0
        for material in {s.material for s in obj.material_slots if s.material}:
            if BEFORE in material:
                material.surface_render_method = material[BEFORE]
                del material[BEFORE]
    if not any(SLOTS in obj for obj in bpy.data.objects):
        for tree in parsers():
            kkbp_alpha(tree)
