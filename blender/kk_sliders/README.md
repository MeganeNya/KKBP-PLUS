# KK Sliders

The face and body sliders of Koikatsu's character maker, on any character. Blender 5.2 or newer. Panel: 3D View > Sidebar (N)
> **KK Sliders**. It needs your Koikatsu once: install the Studio plugins with KKBP Plus
and open CharaStudio; after that it works on its own in every file.

Characters imported with KKBP already have their sliders, with the values of their card, in **KKBP > Edit character**.

## Use

1. Select the character (its rig or its body) and press **Enable sliders**. Once per character: it is saved in the .blend.
2. Move the sliders. Every one starts where the character is as it was, and the arrows bring it back there.

- **Easy**: Vibrancy with its parts (-300 to 300), and the general sliders of the face and the body (-100 to 300).
- **Advanced**: all the sliders of the maker for the face and the body, and the ones that the KKABMX mod adds, by sections.

## Fix by hand (1.1.0)

Some characters have bones that hang from the wrong place, and a part stretches or breaks when the sliders move. The usual
cases are found alone: tails, and arms and legs whose name says what they are. For the rest there is **Fix by hand**, at the
end of the panel:

1. Leave the slider where the fault is seen and press **Click on the wrong part**.
2. Click on that part of the character. It goes to the list with all its bones and those of the other side, and the
   character is corrected at once. The sliders stay where they were. Esc leaves without changing anything.
3. If the add-on did not guess what it is, choose it in the list: **Leave alone** (a tail, a wing, a weapon: it goes with the
   body and keeps its shape) or the part of the body that it is (forearm, shin, trunk...). The **X** takes it off the list.

The entries that say **(auto)** are what the add-on left alone by itself, and can be changed too. In Pose Mode, **Add the
selected bones** adds exactly the bones that are selected. The list is saved in the .blend.

## What it needs

- A humanoid skeleton with trunk, arms and legs, with any names. There is nothing to set up.
- For the face sliders, eyes that can be found: bones, meshes or materials with "eye" in the name are enough. Without them there
  are only body sliders, and the panel says so.
- A character linked from another file has to be made local first.

The clothes follow the body, and thick ones (coats, boots, armour) keep their thickness. The hidden ones and the bones of the rig are fitted a moment after releasing the slider. Blink, jaw
and the other expressions keep working. Nipples, genitals, skirt, iris and physics are only for characters of the game.

## How it works

The formulas of the game move its own bones, which no other character has. So the average skeleton of the game is fitted inside
the character, joint by joint, and with landmarks of the face and the trunk that are measured on the mesh. Each vertex takes the
weights of its place on the average skin. Nothing accumulates: the shape is always worked out from the original one.

| File | What it does |
|---|---|
| `kk_sliders/__init__.py` | Panel, sliders and buttons |
| `kk_sliders/sliders.py` | What is kept in the character, and how its meshes and its rig are changed |
| `kk_sliders/fitting.py`, `model.json` | The average character, and how it is fitted inside another one |
| `kk_sliders/fixes.py` | "Fix by hand": the list, the click on the character and what each part can be |
| `kk_sliders/skeleton.py` | Finds the bones of any humanoid skeleton |
| `kk_sliders/formulas.py`, `rules.py`, `formulas.json` | What each slider does to the bones of the game |
| `kk_sliders/table.py` | Names and sections |
| `tests/test_sliders.py` | Checks a character: every slider has an effect in its place, and everything comes back |
| `tests/test_fixes.py` | Breaks the detection of a character on purpose and corrects it only with "Fix by hand" |
| `tools/build_model.py` | Makes `model.json` from a character imported with KKBP |

`rules.py`, `skeleton.py` and part of the formulas are also in [KKBP Extras](../05-KKBP-Extras/README.md): a fix there has to be
made here too. License: GPL-3.0-or-later.

## Install

On this computer, `bash enlazar.sh` from the main folder. On another one, compress the `kk_sliders` folder in a ZIP and use
**Edit > Preferences > Add-ons > Install from Disk**.
