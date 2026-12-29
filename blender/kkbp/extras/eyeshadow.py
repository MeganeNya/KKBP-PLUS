"""A slider for the eyeshadow: 1 is the game's, 0 is the face without it.

The game paints the eyeshadow into the textures of the face. Since Studio Export 0.1.11 the export also brings the face
without it, and here the two are mixed. Characters exported before do not have those textures: export them again. Idea of
the official KKBP (https://github.com/kkbp-dev/kkbp, release 2026.12.21, MIT licence).
"""

from pathlib import Path

import bpy

from .outfit_skin import rig_meshes

ENDING, CONTROL = "_no_eyeshadow.png", "Eyeshadow"
NODES = ("_light.png", "_dark.png")


def without(name):
    """The name of the node, and the ending of the file, of the texture without eyeshadow."""
    return name.removesuffix(".png") + ENDING


def faces(rig):
    """(material, its light image) of the faces of this character, a body or a head of a mod."""
    for obj in rig_meshes(rig):
        for material in {s.material for s in obj.material_slots if s.material} if obj.get("body") else ():
            node = material.node_tree.nodes.get(NODES[0]) if material.node_tree else None
            if node and node.type == "TEX_IMAGE" and node.image and not material.name.startswith("Outline "):
                yield material, node.image


def control(rig):
    """The slider's socket, or None."""
    for material, _image in faces(rig):
        if (node := material.node_tree.nodes.get(CONTROL)) is not None:
            return node.inputs[0]


def install(rig):
    """True if the export of this character has the textures."""
    if control(rig) is not None:
        return True
    for material, light in faces(rig):
        folder = Path(bpy.path.abspath(light.filepath)).parent.parent
        name = Path(light.filepath).name.removesuffix(NODES[0])
        files = [folder / f"pre{kind.removesuffix('.png')}" / (name + without(kind)) for kind in NODES]
        if not name or not all(f.is_file() for f in files):
            continue
        nodes, links = material.node_tree.nodes, material.node_tree.links
        slider = nodes.new("ShaderNodeMix")
        slider.name = slider.label = CONTROL
        slider.inputs[0].default_value, slider.inputs[2].default_value, slider.inputs[3].default_value = 1.0, 0.0, 1.0
        for kind, file in zip(NODES, files):
            painted = nodes[kind]
            clean = nodes.new("ShaderNodeTexImage")
            clean.name = clean.label = without(kind)
            clean.image = bpy.data.images.load(str(file), check_existing=True)
            clean.image.colorspace_settings.name = painted.image.colorspace_settings.name
            clean.image.pack()
            clean.interpolation, clean.extension = painted.interpolation, painted.extension
            clean.location = painted.location.x, painted.location.y - 300
            if painted.inputs[0].is_linked:
                links.new(painted.inputs[0].links[0].from_socket, clean.inputs[0])
            mix = nodes.new("ShaderNodeMix")
            mix.name, mix.data_type = CONTROL + kind, "RGBA"
            mix.location = painted.location.x + 320, painted.location.y - 150
            targets = [link.to_socket for link in painted.outputs[0].links]
            factor, first, second = (next(s for s in mix.inputs if s.enabled and s.name == n) for n in ("Factor", "A", "B"))
            links.new(slider.outputs[0], factor)
            links.new(clean.outputs[0], first)
            links.new(painted.outputs[0], second)
            for socket in targets:
                links.new(next(s for s in mix.outputs if s.enabled), socket)
        slider.location = nodes[NODES[0]].location.x, nodes[NODES[0]].location.y + 200
        return True
    return False


def draw(layout, rig):
    socket = control(rig) if rig else None
    if socket is not None:
        layout.prop(socket, "default_value", text=CONTROL, slider=True)
