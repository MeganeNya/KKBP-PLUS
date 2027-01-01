"""What the game does and KKBP did not: its joints, how open its eyes are, the skin under each outfit, its colours and how
it draws see-through cloth, eyes and outlines.

New characters get all of them on import. These are the buttons for the characters that were already in the file, and to
go back to what KKBP does.
"""

import bpy

from . import eyeshadow, game_colours, game_materials, joint_corrections, outfit_skin, studio_faces, studio_faces_keys, sun

TAKE = "kkbridge_toma"      # KKBridge has a take on this character


def rig_of(context):
    """The KKBP rig of what is selected: the rig itself or anything it moves."""
    obj = context.object
    if obj is not None and obj.type != "ARMATURE":
        obj = obj.find_armature() or obj.parent
    return obj if can(obj) else None


def can(rig):
    return rig is not None and rig.type == "ARMATURE" and rig.get("rig") and "ORG-Left arm" in rig.data.bones


# ---------------------------------------------------------------- the eyes

def eyes_on(rig):
    body = studio_faces.find_body(rig) if rig else None
    return body is not None and bool(body.data.shape_keys.get(studio_faces_keys.REST))


def set_eyes(context, rig, on):
    """Returns what could not be done, or ''."""
    body = studio_faces.find_body(rig)
    if body is None or studio_faces_keys.DEFAULT not in body.data.shape_keys.key_blocks:
        raise RuntimeError("this character has no \"Eye Default\" shape key")
    note, control = "", studio_faces.has_control(rig)
    keys = body.data.shape_keys
    if on and keys.get(studio_faces_keys.CLEAN) != studio_faces_keys.VERSION:
        folder = studio_faces.export_folder(rig)
        if folder is None:
            raise RuntimeError("its KKBP export was not found")
        names = {n for n in keys.key_blocks.keys() if n.startswith(studio_faces.EXTRA)}
        extras = {n: row for n, row in studio_faces.library_extras(studio_faces.all_faces()).items() if n in names}
        studio_faces_keys.clean_keys(rig, body, folder, extras)
    studio_faces_keys.rest_eyes(rig, on)
    if control:
        note = studio_faces.add_face_control(context, rig)[2]
    return note


# ---------------------------------------------------------------- on import

def install_after_import(context, rig):
    if rig is not None:
        game_materials.masked_shadows(rig)
        try:
            eyeshadow.install(rig)          # before the colours: its textures need the filter too
        except Exception as error:
            print(f"KKBP: eyeshadow slider, not on {rig.name}: {error}")
        try:
            game_colours.install(rig)
        except Exception as error:
            print(f"KKBP: colours as in the game, not on {rig.name}: {error}")
    if not can(rig):
        return
    joint_corrections.install_after_import(rig)
    for what, work in (("eyes", lambda: None if eyes_on(rig) or context.scene.get(game_colours.ONLY_CLOTHES) else set_eyes(context, rig, True)),
                       ("skin under the clothes", lambda: skin(rig)),
                       ("materials", lambda: game_materials.install(rig))):
        try:
            work()
        except Exception as error:
            print(f"KKBP: {what} as in the game, not on {rig.name}: {error}")


def skin(rig):
    folder = studio_faces.export_folder(rig)
    if folder is None:
        raise RuntimeError("its KKBP export was not found")
    return outfit_skin.install(rig, folder)


# ---------------------------------------------------------------- panel

PARTS = (("JOINTS", "Joints", "Elbows, knees, shoulders, hips and wrists keep their shape when they bend, with the "
          "game's own rules"),
         ("EYES", "Eyes", "The eyes are as open as the game shows them, instead of all the way"),
         ("SKIN", "Skin under each outfit", "The skin that the outfit on show covers is not drawn, so it does not poke "
          "through the clothes"),
         ("COLOURS", "Colours", "The textures have the colour filter of the game's camera. The exports made in CharaStudio "
          "since December 19 came without it and looked washed out"),
         ("MATERIALS", "Tights, eyes and outlines", "Tights and sheer cloth cover as much skin as in the game, cut-out "
          "clothes do not show their far side, the eyelines go over the eyes, the eyes, brows and nose have no black "
          "outline, the tears are always in front, and what the outfit hides casts no shadow"))


def state(rig):
    return {"JOINTS": joint_corrections.installed(rig), "EYES": eyes_on(rig), "SKIN": outfit_skin.installed(rig),
            "COLOURS": game_colours.right(rig), "MATERIALS": game_materials.right(rig)}


class game_look(bpy.types.Operator):
    bl_idname = "kkbp.game_look"
    bl_label = "As in the game"
    bl_options = {"REGISTER", "UNDO"}

    part: bpy.props.EnumProperty(items=PARTS)

    @classmethod
    def description(cls, context, properties):
        return next(text for part, _name, text in PARTS if part == properties.part) + ". Press again to go back to KKBP's"

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "POSE"} and rig_of(context) is not None

    def execute(self, context):
        rig = rig_of(context)
        on = not state(rig)[self.part]
        message = "As in the game" if on else "Back to KKBP's own"
        try:
            if self.part == "JOINTS":
                if on:
                    message = f"The game's joints on {joint_corrections.install(rig)} bones"
                else:
                    joint_corrections.remove(rig)
                if rig.get(TAKE):
                    message += ". Apply the KKBridge take again: it moves the arms and thighs differently now"
            elif self.part == "EYES":
                if rig.get(TAKE):
                    raise RuntimeError("remove the KKBridge take first; it is moving the eyes")
                message = set_eyes(context, rig, on) or message
            elif self.part == "COLOURS":
                count = game_colours.install(rig) if on else game_colours.remove(rig)
                if not count:
                    raise RuntimeError("the textures of this export already have the game's filter")
                message = f"{message}: {count} textures"
            elif self.part == "MATERIALS":
                (game_materials.install if on else game_materials.remove)(rig)
            elif on:
                count = skin(rig)
                if not count:
                    raise RuntimeError("its export has no skin masks (cf_m_body_AM_00.png)")
                message = f"The skin follows the outfit: {count} mask" + "s" * (count > 1)
            else:
                outfit_skin.remove(rig)
        except Exception as error:
            if self.part == "JOINTS":
                joint_corrections.remove(rig)
            self.report({"ERROR"}, f"Could not do it: {error}")
            return {"CANCELLED"}
        self.report({"INFO"}, message)
        return {"FINISHED"}


def draw(layout, context):
    rig = rig_of(context)
    box = layout.box()
    box.label(text="As in the game", icon="CHECKMARK")
    on = state(rig) if rig else {}
    column = box.column(align=True)
    for part, name, _text in PARTS:
        column.operator("kkbp.game_look", text=name, depress=on.get(part, False),
                        icon="CHECKBOX_HLT" if on.get(part) else "CHECKBOX_DEHLT").part = part
    eyeshadow.draw(box, rig)
    sun.draw(box, rig)
