"""KKBP's outline, worked out faster while an animation plays.

KKBP draws the outline with a Solidify modifier, that Blender rebuilds on a single core in every frame: on long hair it
takes most of the frame. The same shell (every point moved along its normal, the faces turned over, the material of the
outline) made with Geometry Nodes uses all the cores. It goes as an instance: joining it to the mesh would copy its
hundreds of vertex groups every frame. It is only there during playback, in the viewport; the render uses KKBP's.
"""

import bpy

NAME = "KKBP outline while playing"


def tree():
    found = bpy.data.node_groups.get(NAME)
    if found is not None:
        if any(item.name == "Weights" for item in found.interface.items_tree):
            return found
        found.name += " (old)"          # made before the outline could have weights
    group = bpy.data.node_groups.new(NAME, "GeometryNodeTree")
    group.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    group.interface.new_socket("Thickness", in_out="INPUT", socket_type="NodeSocketFloat")
    group.interface.new_socket("Material offset", in_out="INPUT", socket_type="NodeSocketInt")
    group.interface.new_socket("Last material", in_out="INPUT", socket_type="NodeSocketInt")
    group.interface.new_socket("Weights", in_out="INPUT", socket_type="NodeSocketString")
    group.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    link = group.links.new

    def node(kind, **settings):
        made = group.nodes.new(kind)
        for key, value in settings.items():
            setattr(made, key, value)
        return made

    start, end, join = node("NodeGroupInput"), node("NodeGroupOutput"), node("GeometryNodeJoinGeometry")
    # The normals that KKBP paints on the mesh are slow to turn over, and a flat colour does not need them.
    plain = node("GeometryNodeRemoveAttribute")
    plain.inputs["Name"].default_value = "custom_normal"
    outwards = node("ShaderNodeVectorMath", operation="SCALE")
    move, flip = node("GeometryNodeSetPosition"), node("GeometryNodeFlipFaces")
    add, last = node("FunctionNodeIntegerMath", operation="ADD"), node("FunctionNodeIntegerMath", operation="MINIMUM")
    paint, instance = node("GeometryNodeSetMaterialIndex"), node("GeometryNodeGeometryToInstance")
    link(start.outputs[0], plain.inputs[0])
    link(node("GeometryNodeInputNormal").outputs[0], outwards.inputs[0])
    # The vertex group that thins KKBP's outline (none on the eyes); without one it is the same everywhere.
    weights, thin = node("GeometryNodeInputNamedAttribute", data_type="FLOAT"), node("ShaderNodeMath", operation="MULTIPLY")
    choose = node("GeometryNodeSwitch", input_type="FLOAT")
    link(start.outputs[4], weights.inputs["Name"])
    link(weights.outputs["Exists"], choose.inputs["Switch"])
    choose.inputs["False"].default_value = 1.0
    link(weights.outputs["Attribute"], choose.inputs["True"])
    link(start.outputs[1], thin.inputs[0])
    link(choose.outputs[0], thin.inputs[1])
    link(thin.outputs[0], outwards.inputs["Scale"])
    link(plain.outputs[0], move.inputs["Geometry"])
    link(outwards.outputs[0], move.inputs["Offset"])
    link(move.outputs[0], flip.inputs[0])
    link(node("GeometryNodeInputMaterialIndex").outputs[0], add.inputs[0])
    link(start.outputs[2], add.inputs[1])
    link(add.outputs[0], last.inputs[0])
    link(start.outputs[3], last.inputs[1])
    link(flip.outputs[0], paint.inputs["Geometry"])
    link(last.outputs[0], paint.inputs["Material Index"])
    link(paint.outputs[0], instance.inputs[0])
    link(instance.outputs[0], join.inputs[0])
    link(start.outputs[0], join.inputs[0])
    link(join.outputs[0], end.inputs[0])
    return group


def can_replace(obj, outline):
    """Only the outline as KKBP makes it, and when nothing changes the shape after it (Flat 2D does)."""
    after = list(obj.modifiers)[obj.modifiers.find(outline.name) + 1:]
    return (outline.solidify_mode == "EXTRUDE" and outline.thickness > 0 and outline.offset >= 0 and outline.use_flip_normals
            and not (outline.use_rim or outline.use_even_offset or outline.vertex_group and (outline.invert_vertex_group
                     or outline.thickness_vertex_group)) and len(obj.material_slots) > 0
            and not any(modifier.show_viewport for modifier in after))


def put(obj, outline):
    """The fast outline in the place of KKBP's. False if this one has to stay."""
    if obj.modifiers.get(NAME) or not can_replace(obj, outline):
        return False
    try:
        fast = obj.modifiers.new(NAME, "NODES")
        if fast is None:
            return False
        fast.show_render = False
        fast.node_group = group = tree()
        values = (outline.thickness, outline.material_offset, len(obj.material_slots) - 1, outline.vertex_group)
        inputs = [item.identifier for item in group.interface.items_tree if item.in_out == "INPUT"][1:]
        for name, value in zip(inputs, values):
            getattr(fast.properties.inputs, name).value = value
        obj.modifiers.move(len(obj.modifiers) - 1, obj.modifiers.find(outline.name) + 1)
    except (AttributeError, RuntimeError, TypeError) as error:      # a linked character, or another Blender
        print(f"KKBP fast outline: {obj.name}: {error}")
        if (left := obj.modifiers.get(NAME)) is not None:
            obj.modifiers.remove(left)
        return False
    outline.show_viewport = False
    return True


def take_away(is_outline):
    """Gives every mesh KKBP's outline back, also in a file that was saved while it played."""
    for obj in bpy.data.objects:
        fast = obj.modifiers.get(NAME) if obj.type == "MESH" else None
        if fast is not None:
            obj.modifiers.remove(fast)
            for modifier in obj.modifiers:
                if is_outline(modifier):
                    modifier.show_viewport = True
    group = bpy.data.node_groups.get(NAME)
    if group is not None and group.users == 0:
        bpy.data.node_groups.remove(group)
