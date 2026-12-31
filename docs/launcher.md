# The launcher

![The boxes of the launcher](img/launcher-large.jpg)

One window that puts everything in its place, in your Blender and in your game.

1. Choose the folder of your Koikatsu and your Blender. It looks for them on its own first.
2. Tick what you want. It says what you already have, what is old and what is missing.
3. Press **Install**. What it replaces is copied to a backup first.

When there is a newer release it says so, with what is new, and updates what you have only if you want.

The AppImage brings the parts inside, so it also installs without internet. [MMD Tools](https://extensions.blender.org/add-ons/mmd-tools/), if you do not have it, does need it.

| Box | What it installs |
|---|---|
| KKBP Plus | [The importer](characters.md), Click to Play, [Studio Export](studio-export.md), [Studio Motion](studio-motion.md) and Studio Poses |
| KKBridge | [Whole scenes](../blender/kkbridge_blender/README.md), in Blender and in CharaStudio |
| Characters | Several of your characters, chosen by their card, in Blender's asset library: [which outfits they bring](#characters-and-outfits) |
| Outfits | The clothes saved in your Koikatsu, in the asset library with their picture. [Drag one onto a character](../blender/kkbridge_blender/README.md#clothes-on-any-character) |
| Poses, Animations, Loops | [The library](poses-and-animations.md) with what your game has |
| Maps | [The maps](maps.md) of your game, as a library |
| KK Sliders | [Sliders for characters of other games](../blender/kk_sliders/README.md) |
| KK Print | [STL files for a 3D printer](kk-print.md) |
| Studio Tools | [Partial Replace](partial-replace.md) |

## Characters and Outfits

With **Characters** ticked, the next screen shows your cards. Choose one or many, and which outfits they bring:

| Outfits | What comes |
|---|---|
| **The one they wear** | The outfit of the picture on the card |
| **All** | Every outfit of the card. If two are the same, it comes once |
| **Choose** | The ones you tick, one or several: only school and swimsuit, for example |

All of them come in one character, and in Blender you [change from one to another](../blender/kkbridge_blender/README.md#several-characters-at-once). It takes around two minutes for each character. CharaStudio has to be open, and the launcher waits until it is. If the game itself is open, close it first: some mods do not let the two work at the same time.

**Outfits** takes a few seconds and does not need CharaStudio. It is needed later, when you drag one onto a character.

[Back to the start](../README.md)
