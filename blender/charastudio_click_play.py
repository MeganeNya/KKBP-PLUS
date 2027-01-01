bl_info = {
    "name": "CharaStudio Click to Play",
    "author": "MeganeNya",
    "version": (1, 1, 1),
    "blender": (5, 0, 0),
    "category": "Animation",
}

import math
from pathlib import Path

import bpy


bindings = []
animated_tags = {"Animation", "Loop"}
LIBRARIES = {"CharaStudio", "KKBP Plus"}     # the second one is made by the KKBP Plus launcher
native_binding = None


def is_chara_action(asset, library_paths):
    if not asset or asset.id_type != "ACTION" or not asset.full_library_path:
        return False
    path = Path(asset.full_library_path).resolve()
    if any(path.is_relative_to(folder.resolve()) for folder in library_paths):
        return True
    # All Libraries can show the extracted pack through a registered parent folder.
    return any(folder.name in LIBRARIES and (folder / "blender_assets.cats.txt").is_file()
               for folder in path.parents)


def is_animated_asset(context, asset):
    if not asset or asset.id_type != "ACTION":
        return False
    if not (asset.name.startswith(("[Loop]", "[Animation]", "[Animación]"))
            or any(tag.name in animated_tags for tag in asset.metadata.tags)):
        return False
    paths = [Path(item.path) for item in context.preferences.filepaths.asset_libraries
             if item.name in LIBRARIES and item.path]
    return is_chara_action(asset, paths)


def play_asset(context, asset):
    rig = context.object
    if not rig or rig.type != "ARMATURE":
        raise ValueError("Select the rig of the character.")

    name = asset.name
    path = asset.full_library_path
    source_key = str(Path(path)) + "::" + name
    revision = str(Path(path).stat().st_mtime_ns)
    action = next((a for a in bpy.data.actions
                   if a.get("charastudio_click_source") == source_key
                   and a.get("charastudio_file_revision") == revision), None)
    if action is None:
        with bpy.data.libraries.load(path, assets_only=True) as (source, target):
            if name not in source.actions:
                raise ValueError("Refresh the Asset Browser and choose the card again.")
            target.actions = [name]
        action = target.actions[0]
        action["charastudio_click_source"] = source_key
        action["charastudio_file_revision"] = revision
    start, end = action.frame_range
    if end <= start or not action.slots:
        raise ValueError("This card has a still pose.")
    slot = action.slots[0]
    bag = action.layers[0].strips[0].channelbag(slot)
    if not bag:
        raise ValueError("The Action has no animation channels.")
    channels = {curve.data_path[:-len(".rotation_quaternion")] for curve in bag.fcurves
                if curve.data_path.endswith(".rotation_quaternion")}
    bones = []
    for path in channels:
        try:
            bones.append(rig.path_resolve(path))
        except ValueError:
            continue
    # A rig without some secondary bones (breasts, skirt...) plays the rest of the clip.
    if len(bones) * 3 < len(channels) * 2:
        raise ValueError("Select a rig compatible with KKBP Rigify.")

    animation = rig.animation_data_create()
    previous = animation.action
    if previous and previous != action and previous.users == 1:
        previous.use_fake_user = True
    for bone in bones:
        bone.rotation_mode = "QUATERNION"
    animation.action = action
    animation.action_slot = slot
    scene = context.scene
    scene.use_preview_range = True
    scene.frame_preview_start = math.ceil(start - 1e-4)
    scene.frame_preview_end = max(scene.frame_preview_start + 1,
                                  math.ceil(end - 1e-4) - int(action.use_cyclic))
    scene.frame_set(scene.frame_preview_start)
    if not context.screen.is_animation_playing:
        bpy.ops.screen.animation_play()


class CHARASTUDIO_OT_click_play(bpy.types.Operator):
    bl_idname = "charastudio.click_play"
    bl_label = "Play CharaStudio animation"
    bl_description = "Load the CharaStudio clip on the active rig and play it in a loop"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.ui_type == "ASSETS"

    def invoke(self, context, event):
        if context.region is None or context.region.type != "WINDOW":
            return {"PASS_THROUGH"}
        if event.value == "PRESS":
            self.press_x = event.mouse_x
            self.press_y = event.mouse_y
            context.window_manager.modal_handler_add(self)
            return {"RUNNING_MODAL", "PASS_THROUGH"}
        if not self.select_asset(context, event):
            return {"PASS_THROUGH"}
        return self.execute(context)

    def modal(self, context, event):
        if event.type in {"ESC", "WINDOW_DEACTIVATE"}:
            return {"CANCELLED", "PASS_THROUGH"}
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE", "LEFTMOUSE"}:
            threshold = context.preferences.inputs.drag_threshold_mouse
            distance = max(abs(event.mouse_x - self.press_x), abs(event.mouse_y - self.press_y))
            if distance > threshold:
                return {"CANCELLED", "PASS_THROUGH"}
        if event.type != "LEFTMOUSE" or event.value != "RELEASE":
            return {"RUNNING_MODAL", "PASS_THROUGH"}

        region = context.region
        if (not self.poll(context) or region is None or region.type != "WINDOW"
                or not (0 <= event.mouse_region_x < region.width
                        and 0 <= event.mouse_region_y < region.height)):
            return {"CANCELLED", "PASS_THROUGH"}
        if not self.select_asset(context, event) or not is_animated_asset(context, context.asset):
            return {"CANCELLED", "PASS_THROUGH"}
        return self.execute(context)

    @staticmethod
    def select_asset(context, event):
        # Resolve the thumbnail under the pointer, including a click on empty space.
        selected = bpy.ops.file.select(mouse_x=event.mouse_region_x, mouse_y=event.mouse_region_y,
                                       open=False, deselect_all=True)
        # Blender can keep the previously active asset after clearing selection.
        return "FINISHED" in selected and bool(context.selected_assets) and context.asset is not None

    def execute(self, context):
        asset = context.asset
        if not asset or asset.id_type != "ACTION":
            return {"PASS_THROUGH"}
        if not is_animated_asset(context, asset):
            rig = context.object
            data = rig.animation_data if rig and rig.type == "ARMATURE" else None
            if not bpy.ops.poselib.apply_pose_asset.poll():
                return {"PASS_THROUGH"}
            if data and data.action and data.action.get("charastudio_click_source"):
                if context.screen.is_animation_playing:
                    bpy.ops.screen.animation_cancel(restore_frame=False)
                data.action.use_fake_user = True
                data.action = None
                context.scene.use_preview_range = False
            return bpy.ops.poselib.apply_pose_asset("INVOKE_DEFAULT")
        try:
            play_asset(context, asset)
        except (ValueError, RuntimeError, OSError) as error:
            self.report({"WARNING"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


def draw_play_menu(self, context):
    if is_animated_asset(context, getattr(context, "asset", None)):
        row = self.layout.row()
        row.operator_context = "EXEC_REGION_WIN"
        row.operator(CHARASTUDIO_OT_click_play.bl_idname,
                     text="Play clip in a loop", icon="PLAY")


def draw_play_header(self, context):
    if context.area.ui_type == "ASSETS":
        row = self.layout.row()
        row.enabled = is_animated_asset(context, getattr(context, "asset", None))
        row.operator_context = "EXEC_REGION_WIN"
        row.operator(CHARASTUDIO_OT_click_play.bl_idname, text="Loop", icon="PLAY")


def use_click_binding():
    global native_binding
    configs = bpy.context.window_manager.keyconfigs
    configs.update()
    keymap = configs.user.keymaps.get("Asset Browser Main")
    if keymap is None:
        return None
    for item in keymap.keymap_items:
        if item.idname == "poselib.apply_pose_asset" and item.type == "LEFTMOUSE" and item.value == "DOUBLE_CLICK":
            native_binding = item.id
            item.active = False
    configs.update()
    return None


def register():
    bpy.utils.register_class(CHARASTUDIO_OT_click_play)
    bpy.types.ASSETBROWSER_MT_context_menu.prepend(draw_play_menu)
    bpy.types.FILEBROWSER_HT_header.prepend(draw_play_header)
    keyconfig = bpy.context.window_manager.keyconfigs.addon
    if keyconfig:
        keymap = keyconfig.keymaps.new(name="Asset Browser Main", space_type="FILE_BROWSER")
        for value in ("PRESS", "DOUBLE_CLICK"):
            item = keymap.keymap_items.new(CHARASTUDIO_OT_click_play.bl_idname, "LEFTMOUSE", value,
                                          head=True)
            bindings.append((keymap, item))
        bpy.app.timers.register(use_click_binding, first_interval=0.2)


def unregister():
    global native_binding
    bpy.types.FILEBROWSER_HT_header.remove(draw_play_header)
    bpy.types.ASSETBROWSER_MT_context_menu.remove(draw_play_menu)
    if bpy.app.timers.is_registered(use_click_binding):
        bpy.app.timers.unregister(use_click_binding)
    config = bpy.context.window_manager.keyconfigs.user
    keymap = config.keymaps.get("Asset Browser Main") if config else None
    if keymap and native_binding is not None:
        for item in keymap.keymap_items:
            if item.id == native_binding and item.idname == "poselib.apply_pose_asset":
                item.active = True
    native_binding = None
    for keymap, item in bindings:
        keymap.keymap_items.remove(item)
    bindings.clear()
    bpy.utils.unregister_class(CHARASTUDIO_OT_click_play)
