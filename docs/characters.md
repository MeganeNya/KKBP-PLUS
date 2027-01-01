# Characters in Blender

![The same character with KKBP's materials and with the Showcase look](img/characters-large.jpg)

*With KKBP's own materials, and with the Showcase look in a scene of [KKBridge](../blender/kkbridge_blender/README.md).*

The add-on is `blender/kkbp`, a fork of [KKBP](https://gitgoon.dev/kkbp-dev/KKBP_Importer). It installs in place of the original: the two cannot be on at the same time. It opens the exports of KKBP Exporter 5.06, also the ones you already had.

There are two ways to bring a character: [choose them in the launcher](#choose-them-in-the-launcher), one or many at once, or [import one in Blender](#import-one-in-blender).

**Without the launcher**: <a href="../../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a> <a href="../../../releases/latest/download/CharaStudio-Studio-Export.zip"><img src="img/get-studio-export.png" height="31" alt="Download Studio Export for CharaStudio"></a> <a href="../../../releases/latest/download/CharaStudio-Studio-Poses.zip"><img src="img/get-studio-poses.png" height="31" alt="Download Studio Poses for CharaStudio"></a> [What it needs and where it goes](downloads.md).

## Choose them in the launcher

Tick **Characters** in the [launcher](launcher.md), and **Outfits** if you want more clothes for them:

![The boxes Characters and Outfits of the launcher, ticked](img/launcher-boxes-people.jpg)

The next screen shows your chara cards with their picture, in the folders you have them in:

![The launcher: the chara cards with their folders, two of them ticked, and what goes in the library](img/launcher-people.jpg)

1. Click a card to tick it, and a folder to go in. **Search** finds one by its name. You can also [drop cards or a whole folder](launcher.md#drop-your-cards-on-the-window) on the window.
2. In **What goes in the library**, leave **The characters**: CharaStudio makes them now, and later each one is in your scene in seconds. **Only their cards** is for having your whole chara folder in Blender, and making each character when you drag it. [The two, compared](launcher.md#characters).
3. In **Their outfits**, choose which clothes they bring: **The one they wear**, **All**, or **Choose** to tick them one by one:

![The same screen with Choose: the seven outfits of a card, three of them ticked](img/launcher-people-outfits.jpg)

4. Press **Install**. The bottom of the window says how long it will take and how much disk.

In Blender, open an **Asset Browser**, choose the library **KKBP Plus**, and double-click a character: it comes to the 3D cursor. You can also drag it where you want.

## Import one in Blender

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
