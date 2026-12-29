"""python3 tests/test_inventory.py: what counts as «already in Blender»."""
from pathlib import Path
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "launcher"))
from launcher import Had

had = Had({"Battle/Female_ Cut-In": ["[Loop] Slash", "[Animación] Slash.001", "[Animation] Guard"], "Battle/Male_ Polearm _ Spear": ["[Loop] Attack 1"],
           "Mix/Jump": ["[Loop] Backflip 1", "[Loop] Backflip 1.001"], "Look": ["Look 10.08", "Look 10.001", "Look 9"], "Old/Names": ["[Loop] あくび", "[Loop] せき"], "One": ["A"]})
for group, items, missing in (
        ("Battle/Female: Cut-In", [(1, "Slash"), (2, "Slash"), (3, "Guard"), (4, "Kick")], [4]),    # the same name twice, and a new one
        ("Battle/Male: Polearm / Spear", [(1, "Attack 1"), (2, "Attack 2")], [2]),                  # a slash inside the name
        ("Mix/Jump", [(1, "Backflip 1"), (2, "Backflip 2"), (3, "Backflip 3")], [2, 3]),            # repeated in Blender: not another one
        ("~ Look", [(1, "Look 10.08"), (2, "Look 10.08"), (3, "Look 9"), (4, "Look 8")], [4]),      # Blender takes .08 for its own number
        ("Old/Names", [(1, "Yawn", "あくび"), (2, "Cough", "せき"), (3, "Hot", "熱い")], [3]),       # translated since then
        ("Old/Names", [(1, "Yawn"), (2, "Cough")], []),                                             # renamed: as many as there are
        ("New/Group", [(1, "A")], [1]), ("One", [(1, "B")], [1])):
    assert had.missing(group, items) == missing, (group, had.missing(group, items), missing)
print("OK")
