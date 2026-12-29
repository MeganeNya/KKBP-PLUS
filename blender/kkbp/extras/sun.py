"""A sun of the character's own: it lights this character and nothing else, and turns with it.

With several characters, or in a scene with its own lights, each one keeps the light and shadow that suits it. The idea
and its direction come from the official KKBP (https://github.com/kkbp-dev/kkbp, release 2026.12.21, MIT licence).
"""

import math

import bpy

from .outfit_skin import rig_meshes

MARK, LIT = "kkbp_sun", "Lit by the sun of"
STRENGTH, ROTATION = 2.0, tuple(map(math.radians, (72.9, -7.7, 16.7)))


def sun_of(rig):
    return next((o for o in bpy.data.objects if o.type == "LIGHT" and o.get(MARK) and o.parent == rig), None) if rig else None


def install(context, rig):
    remove(rig)
    lit = bpy.data.collections.new(f"{LIT} {rig.name}")     # only for the light: it is not in the scene
    for obj in rig_meshes(rig):
        lit.objects.link(obj)
    light = bpy.data.lights.new(f"Sun {rig.name}", "SUN")
    light.energy = STRENGTH
    sun = bpy.data.objects.new(light.name, light)
    next(iter(rig.users_collection), context.scene.collection).objects.link(sun)
    sun.parent, sun.rotation_euler, sun[MARK] = rig, ROTATION, True
    sun.location = (0.0, 0.0, 2.0)
    sun.light_linking.receiver_collection = lit
    return sun


def remove(rig):
    sun = sun_of(rig)
    if sun is None:
        return False
    lit, light = sun.light_linking.receiver_collection, sun.data
    bpy.data.objects.remove(sun)
    if light.users == 0:
        bpy.data.lights.remove(light)
    if lit is not None and lit.name.startswith(LIT):
        bpy.data.collections.remove(lit)
    return True


class own_sun(bpy.types.Operator):
    bl_idname = "kkbp.own_sun"
    bl_label = "Own sun"
    bl_description = "A sun that lights only this character and turns with it. Press again to take it away"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "POSE"} and rig_of(context) is not None

    def execute(self, context):
        rig = rig_of(context)
        if not remove(rig):
            install(context, rig)
            self.report({"INFO"}, f"{rig.name} has its own sun: turn it with the direction in the panel")
        return {"FINISHED"}


def rig_of(context):
    from .game_look import rig_of as find
    return find(context)


def draw(layout, rig):
    sun = sun_of(rig)
    column = layout.column(align=True)
    column.operator("kkbp.own_sun", text="Own sun", icon="LIGHT_SUN", depress=sun is not None)
    if sun is not None:
        column.prop(sun.data, "energy", text="Strength")
        column.prop(sun, "rotation_euler", index=2, text="From the side")
        column.prop(sun, "rotation_euler", index=0, text="From above")
