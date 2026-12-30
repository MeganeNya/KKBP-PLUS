# Plugins for CharaStudio

Six BepInEx plugins for Koikatsu's CharaStudio. Each folder has the source of one.

| Folder | DLL | What it does |
|---|---|---|
| [`export`](../docs/studio-export.md) | `KKBP.StudioExport.dll` | A **PMX** button (Ctrl + Shift + P): exports the selected character, as it is in Studio, for KKBP. Needs KKBP Exporter 5.06 and KKAPI. |
| [`motion`](../docs/studio-motion.md) | `KKBP.StudioMotion.dll` | Records what Studio plays: physics, scenery, a single frame, or everything at once. KKBridge, the add-on, reads the scenery, the single frame and everything at once. |
| [`bridge`](../docs/studio-motion.md) | `KKBridge/KKBridge.dll` | Exports the Timeline: the movement of every character and of the camera as VMD, and the exact pose and face in a `.kkface.json`. It is [rintrint's KKBridge](https://github.com/rintrint/KKBridge) 0.0.6 (its source is in `bridge/KKBridge`, with our changes marked `KKBP Plus`) with our capture of the bones and the face. It needs Timeline. |
| [`poses`](../docs/poses-and-animations.md) | `KKBP.StudioPoses.dll` | Saves the poses, faces, animations and [maps](../docs/maps.md) of your Studio so that Blender can make a library with them. Also writes, next to every KKBP export, the physics settings of the soft parts of the body, the tables of the sliders and the shapes of each expression; writes once the average body of your game, for KK Sliders; and corrects export folders whose name ends in a space. |
| [`partial-replace`](../docs/partial-replace.md) | `KKBP.ReemplazoParcial.dll` | Below **Add › Female/Male › Change**: takes only the hair, face, body, clothes or accessories of another card. |
| [`full-faces`](../docs/full-faces.md) | `KKBP.CarasCompletas.dll` | The faces saved in ExpressionControl also keep KKPE's face sliders, the eyebrow opening and the point the eyes look at. |

## Build

```sh
./build.sh "/path/to/Koikatsu" out
```

It needs Mono's `mcs`, or Wine with its Mono, and your own copy of the game with BepInEx: the plugins are compiled against its files, which are not in this repository. Close CharaStudio and copy the DLLs to `BepInEx/plugins`.
