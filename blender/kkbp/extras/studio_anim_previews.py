"""Put CharaStudio thumbnails (toolbar button "Mini" in the game) on the animation asset library.

The library files are rewritten by a separate background Blender, so the open file and
the interface are never touched; progress shows in the status bar and a popup says when it ends.
"""

from pathlib import Path
import subprocess
import time

import bpy

from .studio_motion import DEFAULT_GAME
from .studio_poses import DEFAULT_LIBRARY


INDEX = DEFAULT_GAME / "UserData" / "Studio" / "KKBP_Animations" / "animations.kkanimpreviews.json"
WORKER = Path(__file__).with_name("studio_anim_previews_worker.py")
LOG = Path(bpy.app.tempdir or "/tmp") / "kkbp_anim_previews.log"


class apply_animation_previews(bpy.types.Operator):
    bl_idname = "kkbp.apply_animation_previews"
    bl_label = "CharaStudio animation thumbnails"
    bl_description = ("Only needed when animations are missing their picture: puts the ones rendered in CharaStudio "
                      "(Mini button) on the library, in the background. To choose an animation, click its picture in "
                      "the Asset Browser")

    filepath: bpy.props.StringProperty(name="animations.kkanimpreviews.json", subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.kkanimpreviews.json", options={"HIDDEN"})
    library: bpy.props.StringProperty(name="Animations folder", subtype="DIR_PATH",
                                      default=str(DEFAULT_LIBRARY / "Animations"))

    _process = None
    _timer = None
    _log = None

    def invoke(self, context, event):
        if not self.filepath and INDEX.exists():
            self.filepath = str(INDEX)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        index = Path(bpy.path.abspath(self.filepath))
        library = Path(bpy.path.abspath(self.library))
        if not index.exists() or not library.is_dir():
            self.report({"ERROR"}, "The thumbnails file or the animations folder is missing.")
            return {"CANCELLED"}
        self._log = open(LOG, "w", encoding="utf-8")
        self._process = subprocess.Popen(
            [bpy.app.binary_path, "-b", "--factory-startup", "--python", str(WORKER), "--", str(index), str(library)],
            stdout=self._log, stderr=subprocess.STDOUT)
        self._started = time.monotonic()
        wm = context.window_manager
        self._timer = wm.event_timer_add(1.0, window=context.window)
        wm.modal_handler_add(self)
        context.workspace.status_text_set("KKBP: preparing animation thumbnails…")
        return {"RUNNING_MODAL"}

    def last_line(self, prefix):
        try:
            lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return None
        return next((line.split()[1:] for line in reversed(lines) if line.startswith(prefix)), None)

    def modal(self, context, event):
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        progress = self.last_line("KKBP_PROGRESS")
        if progress:
            number, total, applied = progress
            context.workspace.status_text_set(
                f"KKBP: animation thumbnails · file {number} of {total} · {applied} thumbnails applied")
        if self._process.poll() is None:
            return {"PASS_THROUGH"}

        context.window_manager.event_timer_remove(self._timer)
        self._log.close()
        context.workspace.status_text_set(None)
        done = self.last_line("KKBP_DONE")
        seconds = round(time.monotonic() - self._started)
        if done:
            applied, changed, total = done
            ok = True
            lines = [f"{applied} thumbnails in {changed} of {total} files · {seconds // 60} min {seconds % 60} s",
                     "Reload the Asset Browser to see them."]
        else:
            ok = False
            lines = ["The background process stopped before finishing.", f"Log: {LOG}"]

        def draw(menu, _context):
            for line in lines:
                menu.layout.label(text=line)
        context.window_manager.popup_menu(draw, title="Done" if ok else "It could not be finished",
                                          icon="CHECKMARK" if ok else "ERROR")
        self.report({"INFO"} if ok else {"ERROR"}, lines[0])
        return {"FINISHED"}
