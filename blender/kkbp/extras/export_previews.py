"""Pictures of the characters exported with KKBP, to see who is who before importing.

They are kept in Export_PMX/Previews, one per export, and "Import .pmx" opens there: choosing a picture imports that
character. A Blender without a window draws the ones that are missing (export_previews_worker.py).
"""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import bpy

WORKER = Path(__file__).with_name("export_previews_worker.py")
FOLDER, INDEX = "Previews", "index.json"
EXPORT = re.compile(r"(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)(\d\d)\d*_(?:Studio_)?(.*)")
DISPLAY = [("DEFAULT", "Default", "", 0), ("LIST_VERTICAL", "Vertical list", "", 1),
           ("LIST_HORIZONTAL", "Horizontal list", "", 2), ("THUMBNAIL", "Thumbnails", "", 3)]
SORT = [("DEFAULT", "Default", "", 0), ("FILE_SORT_ALPHA", "Name", "", 1), ("FILE_SORT_EXTENSION", "Extension", "", 2),
        ("FILE_SORT_TIME", "Date", "", 3), ("FILE_SORT_SIZE", "Size", "", 4)]


class Work:
    process, folder, seen = None, None, 0
    tried = set()        # in this session: one that cannot be drawn is not tried on every import


def picture_name(export):
    match = EXPORT.fullmatch(export)
    if not match:
        return export + ".png"
    year, month, day, hour, minute, second, name = match.groups()
    return f"{name.strip() or 'No name'} {year}-{month}-{day} {hour}.{minute}.{second}.png"


def read_index(gallery):
    try:
        return json.loads((gallery / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def prepare(exports):
    """Folder with the pictures, after starting to draw the ones of new exports. None if there is nothing to show."""
    exports = Path(exports)
    gallery = exports / FOLDER
    index = read_index(gallery)
    known = set(index.values())
    with os.scandir(exports) as entries:                # looking into every folder is slow on a hard disk
        folders = [entry.name for entry in entries if entry.is_dir() and entry.name != FOLDER]
    found = {name: exports / name for name in folders if name in known or (exports / name / "model.pmx").is_file()}
    if not found:
        return None
    gallery.mkdir(exist_ok=True)
    for picture, export in list(index.items()):
        if export not in found:                         # that export was deleted
            (gallery / picture).unlink(missing_ok=True)
            del index[picture]
    for export in sorted(found):
        if export not in known:
            name = picture_name(export)
            index[f"{name[:-4]} ({export}).png" if name in index else name] = export
    (gallery / INDEX).write_text(json.dumps(index, ensure_ascii=False, indent=0), encoding="utf-8")
    drawn = set(os.listdir(gallery))
    missing = [(str(found[export]), str(gallery / picture)) for picture, export in index.items()
               if picture not in drawn and picture not in Work.tried]
    if missing and (Work.process is None or Work.process.poll() is not None):
        Work.tried.update(Path(target).name for _export, target in missing)
        start(gallery, sorted(missing, reverse=True))
    return gallery


def start(gallery, jobs):
    with tempfile.NamedTemporaryFile("w", suffix=".json", prefix="kkbp_previews_", delete=False, encoding="utf-8") as file:
        json.dump(jobs, file)
    # With its own empty settings folder: this Blender must not touch the user's extensions.
    alone = {**os.environ, "BLENDER_USER_RESOURCES": tempfile.mkdtemp(prefix="kkbp_previews_")}
    command = [bpy.app.binary_path, "-b", "--factory-startup", "-t", "2", "-P", str(WORKER), "--", file.name]
    try:
        Work.process = subprocess.Popen(command, env=alone, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as error:
        print(f"KKBP previews: could not open another Blender: {error}")
        return
    Work.folder, Work.seen = gallery, 0
    if not bpy.app.background and not bpy.app.timers.is_registered(refresh):
        bpy.app.timers.register(refresh, first_interval=1.5)


def refresh():
    """Show the new pictures in the open file browser."""
    running = Work.process is not None and Work.process.poll() is None
    count = sum(1 for _ in Work.folder.glob("[!.]*.png"))
    if count != Work.seen:
        Work.seen = count
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                params = getattr(area.spaces.active, "params", None) if area.type == "FILE_BROWSER" else None
                if params and Path(bpy.path.abspath(params.directory.decode("utf-8", "replace"))) == Work.folder:
                    with bpy.context.temp_override(window=window, area=area):
                        bpy.ops.file.refresh()
    return 1.5 if running else None


def export_of(path):
    """Export folder of a picture of the gallery; None for any other file."""
    path = Path(bpy.path.abspath(str(path)))
    if path.suffix.lower() != ".png" or path.parent.name != FOLDER:
        return None
    export = read_index(path.parent).get(path.name)
    folder = path.parent.parent / export if export else None
    return folder if folder and (folder / "model.pmx").is_file() else None


def open_browser(operator, context, exports):
    """Start the file browser of an import operator in the gallery."""
    gallery = None
    if exports is not None:
        try:
            gallery = prepare(exports)
        except OSError as error:
            print(f"KKBP previews: {error}")
        operator.filepath = str(gallery or exports) + "/"
        if hasattr(operator, "directory"):
            operator.directory = operator.filepath
    operator.display_type = "THUMBNAIL" if gallery else "DEFAULT"
    operator.sort_method = "FILE_SORT_TIME" if gallery else "DEFAULT"
    context.window_manager.fileselect_add(operator)
    return {"RUNNING_MODAL"}


def draw_help(layout):
    column = layout.column(align=True)
    column.label(text="Choose the picture of the character", icon="IMAGE_DATA")
    if Work.process is not None and Work.process.poll() is None:
        column.label(text="Drawing the new ones…", icon="TIME")
    column.label(text="No picture? Go up one folder", icon="FILE_PARENT")
    column.label(text="and pick its model.pmx")
