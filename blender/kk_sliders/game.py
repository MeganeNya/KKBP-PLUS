"""What the add-on needs from Koikatsu, taken from the user's own game.

The Studio plugins of KKBP Plus write UserData/KKBP/KK_AverageBody.json the first time CharaStudio opens with them: the
base body of the installed game and how the sliders move its bones. Here it is measured once and kept with the user's data
of Blender, so nothing of the game comes with this add-on and it works in every file afterwards."""

import json
from pathlib import Path

import bpy

from .game_folder import game_folder

FOLDER = Path(bpy.utils.user_resource("DATAFILES", path="kk_sliders"))
FORMULAS, MODEL, CHOSEN = FOLDER / "formulas.json", FOLDER / "model.json", FOLDER / "game.txt"
INSIDE = Path("UserData") / "KKBP" / "KK_AverageBody.json"
MISSING = ("KK Sliders needs your Koikatsu once: install the Studio plugins with KKBP Plus, open CharaStudio, and then "
           "choose the folder of the game in this panel")
GAME = game_folder()


def body_file():
    """What the plugin wrote, or None."""
    folders = [GAME]
    if CHOSEN.is_file():
        folders.insert(0, Path(CHOSEN.read_text(encoding="utf-8").strip()))
    return next((folder / INSIDE for folder in folders if (folder / INSIDE).is_file()), None)


def ready():
    return FORMULAS.is_file() and MODEL.is_file()


def keep(path, data):
    fresh = path.with_suffix(".new")
    fresh.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    fresh.replace(path)


def learn(file):
    """Reads the body of the game and keeps what the sliders need."""
    from . import fitting, formulas, measure
    raw = json.loads(file.read_text(encoding="utf-8"))
    if raw.get("format") != 1:
        raise ValueError("The file of your game is from a newer version. Update KKBP Plus")
    FOLDER.mkdir(parents=True, exist_ok=True)
    keep(FORMULAS, {"body": raw["body"], "face": raw["face"]["00"], "sources": raw["sources"], "corrections": len(raw["correct"]),
                    "rules": raw["rules"]})
    formulas._data.clear()
    fitting._model.clear()
    keep(MODEL, measure.average_character(raw, formulas.data()["average"]))


def read(path):
    if not path.is_file():
        file = body_file()
        if file is None:
            raise ValueError(MISSING)
        learn(file)
    return json.loads(path.read_text(encoding="utf-8"))


class KKSLIDERS_OT_game(bpy.types.Operator):
    bl_idname = "kk_sliders.game"
    bl_label = "Choose the folder of Koikatsu"
    bl_description = "The folder where CharaStudio.exe is. Only once"

    directory: bpy.props.StringProperty(subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, _event):
        self.directory = str(GAME)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, _context):
        folder = Path(self.directory)
        if not (folder / INSIDE).is_file():
            self.report({"ERROR"}, "Open CharaStudio once with the plugins of KKBP Plus and try again" if (folder / "UserData").is_dir()
                        else "That is not the folder of Koikatsu")
            return {"CANCELLED"}
        FOLDER.mkdir(parents=True, exist_ok=True)
        CHOSEN.write_text(str(folder), encoding="utf-8")
        learn(folder / INSIDE)
        self.report({"INFO"}, "Ready: KK Sliders works now in every file")
        return {"FINISHED"}


def draw(layout):
    """What is still to be done, if anything. True if the sliders cannot be used yet."""
    if ready() or body_file():
        return False
    column = layout.column(align=True)
    column.label(text="Your Koikatsu is needed once", icon="INFO")
    column.label(text="1. Install the plugins with KKBP Plus")
    column.label(text="2. Open CharaStudio and close it")
    row = layout.row()
    row.scale_y = 1.5
    row.operator("kk_sliders.game", icon="FILE_FOLDER")
    return True
