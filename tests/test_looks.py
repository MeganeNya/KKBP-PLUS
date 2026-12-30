"""The looks of Manual are saved, are there in another Blender and in another file, and can be deleted.

BLENDER_USER_RESOURCES=EMPTY_FOLDER blender -b --factory-startup --python tests/test_looks.py -- save|use|gone
Run it three times, in that order. It only writes in that folder.
"""
import os
from pathlib import Path
import sys

import bpy

step = sys.argv[sys.argv.index("--") + 1]
own = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender"))
import kkbridge_blender

kkbridge_blender.register()
scenario = bpy.context.scene.kkbridge_escenario
manual = scenario.manual
file = own / "scripts/presets/kkbridge/looks/Stage_at_night.py"
VALUES = dict(hair="ARTIST", lights="NIGHT", side="RIGHT", outline=2.5, rim=2.0, bloom=1.6, own_rims=True, contrast="punchy")
RIM = (0.2, 0.5, 1.0)


def same():
    return all(abs(getattr(manual, k) - v) < 1e-5 if isinstance(v, float) else getattr(manual, k) == v for k, v in VALUES.items()) and all(
        abs(a - b) < 1e-5 for a, b in zip(manual.rim_a, RIM)) and abs(scenario.scenery_filter - 0.25) < 1e-5


if step == "save":
    for name, value in VALUES.items():
        setattr(manual, name, value)
    manual.rim_a, scenario.scenery_filter = RIM, 0.25
    assert bpy.ops.kkbridge.manual_save(name="Stage at night") == {"FINISHED"}
    assert file.is_file(), f"not saved in {file}"
elif step == "use":
    assert not same(), "the look was there before it was chosen"
    menu = bpy.types.KKBRIDGE_MT_manual_looks
    found = [path for folder in bpy.utils.preset_paths(menu.preset_subdir) for path in Path(folder).glob("*.py")]
    assert found == [file], found
    assert bpy.ops.script.execute_preset(filepath=str(file), menu_idname=menu.__name__) == {"FINISHED"}
    assert same(), "the look came back with other values"
    assert menu.bl_label == "Stage at night", menu.bl_label
    assert bpy.ops.kkbridge.manual_save(name="Stage at night", remove_active=True) == {"FINISHED"}
elif step == "gone":
    assert not file.exists(), "the look was not deleted"
print("LOOKS", step, "OK")
