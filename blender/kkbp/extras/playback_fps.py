"""Change the frames per second of the scene without changing how fast its animations go.

Blender only changes the rate: an animation made of 24 frames per second plays two and a half times faster at 60.
Here the keys, the range, the markers and the sound move with it, so everything lasts the same and just has more
frames in between.
"""
import bpy


def rate(scene):
    return scene.render.fps / scene.render.fps_base


def animations(scene):
    """animation_data of everything the scene shows."""
    owners = {scene, scene.world}
    for obj in scene.objects:
        owners.update((obj, obj.data, getattr(obj.data, "shape_keys", None)))
        owners.update(slot.material for slot in obj.material_slots)
        for modifier in obj.modifiers:
            if modifier.type == "NODES":
                owners.add(modifier.node_group)
    owners.update([getattr(owner, "node_tree", None) for owner in owners if owner])
    for owner in owners:
        data = getattr(owner, "animation_data", None)
        if data:
            yield data


def curves(action):
    for layer in action.layers:
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", ()):
                yield from bag.fcurves


def change(scene, fps):
    """Returns how many actions were moved."""
    factor, origin = fps / rate(scene), scene.frame_start

    def move(frame):
        return origin + (frame - origin) * factor

    actions = set()
    for data in animations(scene):
        actions.add(data.action)
        for track in data.nla_tracks:
            for strip in track.strips:
                actions.add(strip.action)
                start, end = move(strip.frame_start), move(strip.frame_end)
                first, last = strip.action_frame_start, strip.action_frame_end
                if factor > 1:                          # the end goes first, or they would touch
                    strip.frame_end, strip.frame_start = end, start
                else:
                    strip.frame_start, strip.frame_end = start, end
                if strip.action:
                    strip.action_frame_start, strip.action_frame_end = move(first), move(last)
    actions = [action for action in actions if action and action.is_editable]
    for action in actions:
        for curve in curves(action):
            keys = curve.keyframe_points
            for name in ("co", "handle_left", "handle_right"):
                values = [0.0] * (2 * len(keys))
                keys.foreach_get(name, values)
                values[::2] = map(move, values[::2])
                keys.foreach_set(name, values)
            curve.update()
        if action.use_frame_range:
            action.frame_start, action.frame_end = move(action.frame_start), move(action.frame_end)
    for marker in scene.timeline_markers:
        marker.frame = round(move(marker.frame))
    now = scene.frame_current_final
    preview = [round(move(frame)) for frame in (scene.frame_preview_start, scene.frame_preview_end)]
    scene.frame_end = max(round(move(scene.frame_end)), origin)
    if scene.use_preview_range:
        scene.frame_preview_end = max(preview[1], preview[0])
        scene.frame_preview_start = preview[0]
        scene.frame_preview_end = max(preview[1], preview[0])
    strips = list(scene.sequence_editor.strips) if scene.sequence_editor else []
    places = [(strip, move(strip.frame_final_start), strip.frame_final_duration * factor)
              for strip in strips if strip.type == "SOUND"]
    scene.render.fps, scene.render.fps_base = fps, 1.0
    for strip, start, length in places:
        strip.frame_final_duration = max(round(length), 1)
        strip.frame_start += round(start) - strip.frame_final_start
    scene.frame_set(round(move(now)))
    return len(actions)


class set_playback_fps(bpy.types.Operator):
    bl_idname = "kkbp.set_playback_fps"
    bl_label = "Playback FPS"
    bl_description = ("Frames per second of the scene and of the video. The animations keep their speed. "
                      "With live physics on, bake it first: live it does not reach 60")
    bl_options = {"REGISTER", "UNDO"}

    fps: bpy.props.IntProperty(name="FPS", default=60, min=1, max=240)

    def execute(self, context):
        count = change(context.scene, self.fps)
        self.report({"INFO"}, f"{self.fps} fps; {count} animations keep their speed")
        return {"FINISHED"}


def draw(layout, scene):
    now = round(rate(scene), 2)
    split = layout.split(factor=0.45)
    split.label(text="Playback FPS" if now in (24, 30, 60) else f"Playback: {now:g}")
    row = split.row(align=True)
    for fps in (24, 30, 60):
        row.operator("kkbp.set_playback_fps", text=str(fps), depress=now == fps).fps = fps
