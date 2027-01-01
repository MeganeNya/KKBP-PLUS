# Studio Export

A CharaStudio plugin that exports the selected character for Blender, as it is in Studio: with the outfit it is wearing, its accessories and its textures.

![The panel of Studio Export in CharaStudio, with its parts numbered](img/studio-export-panel.jpg)

**Without the launcher**: <a href="../../../releases/latest/download/CharaStudio-Studio-Export.zip"><img src="img/get-studio-export.png" height="31" alt="Download Studio Export for CharaStudio"></a> [What it needs and where it goes](downloads.md).

## Use

1. Click the character in **Workspace** and open the panel with the **PMX** button or **Ctrl + Shift + P**.
2. Press **Export Model for KKBP**. Leave **Freeze Current Pose** off, so that it comes out in T-pose, as Blender needs it.
3. In Blender, the character is already among the pictures of [Import model](characters.md).

What it writes is in the `Export_PMX` folder of the game: **Open last export** opens it.

## What it takes care of

- The textures are drawn without the scene behind them, without its lights or effects, and with the same shadows as the character maker.
- If the face wears eyeshadow, it also saves it without it, for the **Eyeshadow** slider in Blender.
- A garment or an item with something missing no longer stops the export: it is left out and named in the log.

## If something fails

The reason is in `EXPORT_ERROR.txt`, in the folder of that character. It needs KKBP Exporter 5.06 and KKAPI. More in [Help](help.md#exporting-from-charastudio).

File: `KKBP.StudioExport.dll`. [Source](../studio/export).

[Back to the start](../README.md)
