"""Makes the asset library without a window, for the KKBP Plus launcher.

blender -b character.blend -P studio_library_worker.py -- settings.json

settings.json: source (UserData/KKBP_Plus), poses (poses.kkposes.json or ""), export (the folder of the exported
character), library (where to put it), loops (true or false), state (the file where the progress goes).
"""

import importlib
import json
import os
from pathlib import Path
import sys
import time
import traceback

import bpy


def main():
    settings = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    state, last = Path(settings["state"]), [0.0]

    def progress(done, total, text, phase="library"):
        if time.monotonic() - last[0] > 0.4 or done in (0, total) or phase != "library":
            last[0] = time.monotonic()
            temp = state.with_suffix(".tmp")
            temp.write_text(json.dumps({"phase": phase, "done": done, "total": total, "text": text}), encoding="utf-8")
            try:
                os.replace(temp, state)
            except OSError:
                pass        # the launcher was reading it

    try:
        package = next(name for name in bpy.context.preferences.addons.keys() if name.split(".")[-1] == "kkbp")
        tools = importlib.import_module(package + ".extras.studio_library")
        rig = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE" and "torso" in o.pose.bones)
        library = Path(settings["library"])
        library.mkdir(parents=True, exist_ok=True)
        root = importlib.import_module(package + ".extras.studio_poses").library_root(library)
        if root != library.resolve():       # its catalogs would be mixed with the ones of that library
            raise RuntimeError(f"Choose a folder outside your other asset library ({root})")
        reference = Path(settings["export"]) / "KK_EditBoneInfo.json"
        layer, result = tools.alone(rig), {}
        if settings.get("poses"):
            result["poses"] = tools.build(rig, layer, tools.poses(settings["poses"]), reference, library, False, progress)
        source = Path(settings["source"]) / "animations"
        if (source / "animations.json").is_file():
            result["animations"] = tools.build(rig, layer, tools.animations(source), reference, library, settings.get("loops", True), progress)
        progress(1, 1, json.dumps(result), "library done")
    except Exception as error:
        traceback.print_exc()
        progress(0, 0, str(error), "error")
        sys.exit(1)


main()
