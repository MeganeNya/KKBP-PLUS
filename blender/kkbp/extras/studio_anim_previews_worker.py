"""Background worker: put CharaStudio thumbnails on the actions of the animation library.

Run by studio_anim_previews.py as
    blender -b --factory-startup --python studio_anim_previews_worker.py -- <index.json> <Animations folder>
Every library file with a matching action is opened, gets its previews and is saved
through a temporary file that then replaces it, so an interruption never leaves a broken file.
"""

import json
import os
import re
import sys

import bpy


def strip(name):
    return re.sub(r"^\[[^\]]*\]\s*", "", name)


def main():
    index, root = sys.argv[sys.argv.index("--") + 1:][:2]
    data = json.load(open(index, encoding="utf-8"))
    base = os.path.dirname(index)
    previews = {item["key"]: os.path.join(base, item["preview"]) for item in data.get("animations", []) if item.get("preview")}
    files = sorted(os.path.join(r, f) for r, _, fs in os.walk(root) for f in fs if f.endswith(".blend"))
    applied = changed = 0
    for number, path in enumerate(files, 1):
        folder = os.path.relpath(os.path.dirname(path), root).replace(os.sep, "/")
        with bpy.data.libraries.load(path, assets_only=True) as (src, _dst):
            names = list(src.actions)
        if any(folder + "\t" + strip(n) in previews for n in names):
            bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
            count = 0
            for action in bpy.data.actions:
                image_path = previews.get(folder + "\t" + strip(action.name))
                if not image_path or not os.path.exists(image_path):
                    continue
                image = bpy.data.images.load(image_path, check_existing=False)
                try:
                    preview = action.preview_ensure()
                    preview.image_size = image.size
                    preview.image_pixels_float = image.pixels[:]
                    count += 1
                finally:
                    bpy.data.images.remove(image)
            if count:
                temp = path + ".kkbp-tmp.blend"
                bpy.ops.wm.save_as_mainfile(filepath=temp, compress=True, copy=True)
                os.replace(temp, path)
                applied += count
                changed += 1
            bpy.ops.wm.read_homefile(use_empty=True)
        print(f"KKBP_PROGRESS {number} {len(files)} {applied}", flush=True)
    print(f"KKBP_DONE {applied} {changed} {len(files)}", flush=True)


main()
