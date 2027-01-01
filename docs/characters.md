# Characters in Blender

![The same character with KKBP's materials and with the Showcase look](img/characters-large.jpg)

*With KKBP's own materials, and with the Showcase look in a scene of [KKBridge](../blender/kkbridge_blender/README.md).*

The add-on is `blender/kkbp`, a fork of [KKBP](https://gitgoon.dev/kkbp-dev/KKBP_Importer). It installs in place of the original: the two cannot be on at the same time. It opens the exports of KKBP Exporter 5.06, also the ones you already had.

## Use

1. Export the character: from CharaStudio with the [PMX button](studio-export.md), or from the character maker with KKBP Exporter.
2. In Blender, press **N** in the 3D view, open the **KKBP** tab and press **Import model**. The window shows a picture of each character you exported, the newest first.
3. Choose one. **Add another KKBP character** brings more to the same file.

With the [KKBridge](../blender/kkbridge_blender/README.md#drag-and-drop) add-on you can also drop a character card on the 3D view: it reads the character from the metadata of the card.

## The panel to import

![The import panel in Blender, with each option numbered and explained](img/panel-import.jpg)

## KKBP Extras

The [physics](physics.md#the-panel) and the [faces](faces.md) have their own page. The rest of the panel:

![The rest of KKBP Extras, with each option numbered and explained](img/panel-extras.jpg)

## What it adds to KKBP

- **As in the game.** Elbows, knees and shoulders keep their volume when they bend, the eyes open as much as they should, the skin hides under the outfit that is showing, and tights, eyes and outlines look like the ones of the game. Each thing has its button, and new characters bring them on.
- **Looks for Cycles.** Showcase, Reference, Anime, Artist, [Realistic](realistic-look.md) and Manual, next to KKBP's own materials. They need the [KKBridge](../blender/kkbridge_blender/README.md) add-on.
- **[Sliders](sliders.md)** for the face and the body, **[150 faces](faces.md)** and **[live physics](physics.md)**.
- **Imports that used to fail**: cards without a name, clothes made only of invisible parts, and exports with the scene photographed inside the textures.
- **For slow scenes**: the outline while playing can be off, without the hair or full, and the clothes and hair can have fewer faces while you work.

Everything that changed is in the [list of changes of the fork](../blender/kkbp/FORK_CHANGELOG.md).

[Back to the start](../README.md)
