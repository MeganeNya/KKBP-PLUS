# Studio Export

A CharaStudio plugin that exports the selected character for Blender, as it is in Studio: with the outfit it is wearing, its accessories and its textures.

## Use

1. Select the character in CharaStudio's **Workspace** and open the panel with the **PMX** button or **Ctrl + Shift + P**.
2. Press **Export Model for KKBP**. Leave **Freeze Current Pose** off, so that it comes out in T-pose, as Blender needs it.
3. The result is in the `Export_PMX` folder of the game. In Blender, it is already among the pictures of [Import model](characters.md).

## What it takes care of

- The textures are drawn without the scene behind them, without the lights or effects of the scene, and with the same shadows as the character maker.
- If the face wears eyeshadow, it also saves it without it, for the **Eyeshadow** slider in Blender.
- A garment or an item with something missing no longer stops the export: it is left out and named in the log.

If something fails, the reason is in `EXPORT_ERROR.txt`. It needs KKBP Exporter 5.06 and KKAPI.

File: `KKBP.StudioExport.dll`. [Source](../studio/export).

[Back to the start](../README.md)
