# KKBridge

Whole CharaStudio scenes in Blender: the characters with KKBP, their movement and physics, the scenery, the lights and the camera.

## Use

1. In CharaStudio press **EXPORT ALL**, in the KKBridge panel. The scene goes to `BepInEx/plugins/KKBridge/out`.
2. In Blender, **N → KKBridge → Choose a scene by its picture**, and then **Open all**.

There is a button for each part too: only the scenery, only the take (also on a character that is not from Koikatsu), or a single take.

You can also drag a picture to the 3D view: a character card, with CharaStudio open, or a picture of the galleries.

## Looks

| Mode | What it does |
|---|---|
| **Original** | Each material as CharaStudio draws it, with its lights, its outline and its camera effects |
| **Enhanced** | The same scene with Blender's own light, in EEVEE |
| **Cycles** | Ray tracing, with six styles for the characters: Showcase, Reference, Anime, Artist, PBR and Manual |

## The game's shaders come from your game

This add-on has no shaders or tables of Koikatsu. In Original mode it opens the files of your own copy (`game_bundle.py`), follows the program of each shader (`game_program.py`) and makes the material's nodes from it (`game_shaders.py`). It finds the game on its own through Steam, Lutris or the usual folders; if it does not, set `KKBP_GAME` to its folder. Without the game those materials get a general toon look.

`tests/test_game_shaders.py` compares the nodes with the programs, point by point.

xukmi's shaders are made from [their source](https://github.com/xukmi/KKShadersPlus) (MIT). The shaders of other mods get a general look from the names of their properties, and the screen effects of mods (blur plates, fog, most of xukmi's FX) are left out: the panel says which ones. The depth of field of xukmi's items (DOF and DOFBokeh) does work, in the three looks, with the values of their sliders.

In Original mode, two of the game's materials (`main_StandardMDK_studio` and `main_emblem`) also take the lights that come after the main one, as in CharaStudio, and tell apart the shadows of up to three suns.
