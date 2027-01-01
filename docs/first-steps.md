# First steps

From nothing to a character that moves in Blender, and then a whole scene.

## 1. Install

You need Blender 5.2 or newer, and Koikatsu with CharaStudio, BepInEx and KKBP Exporter 5.06. Blender also needs **[MMD Tools](https://extensions.blender.org/add-ons/mmd-tools/)**, which is free: the launcher installs it.

1. Close Blender and CharaStudio.
2. Open the [launcher](launcher.md), choose the folder of your Koikatsu and your Blender, tick **KKBP Plus** and **KKBridge**, and press **Install**.
3. Open Blender and press **N** with the mouse on the 3D view. At the right there are two new tabs: **KKBP** and **KKBridge**.

**Without the launcher**: download [only the parts that you want](downloads.md) and put them in their place by hand.

If you had the original KKBP, turn it off in **Edit > Preferences > Add-ons**. The two cannot be on at the same time.

### When do I need CharaStudio?

It is the one that makes the 3D model, with your game and your mods. A card only has the data of the character.

| I want to | CharaStudio |
|---|---|
| Drop a character card on Blender | **Open**, on any scene |
| Put clothes on a character | Closed, if the launcher [saved the outfit in 3D](clothes-and-looks.md#your-coordinates-saved-once). From its card, **open**, on any scene |
| Export a character or a scene | **Open** |
| Make the library of poses, animations or maps | The launcher opens it, or uses the one that is **open** with an empty scene |
| Import what I already exported | Closed is fine |
| Animate, use physics, render or print a character that is already in my .blend | Closed is fine |
| Use [KK Sliders](sliders.md) on a character of another origin | Open it once, with Studio Poses installed. Then closed is fine |

Keep the game installed, even if it is closed: KKBridge reads the materials from its files.

## 2. Take a character out of CharaStudio

![The export panel in CharaStudio, with its parts numbered](img/studio-export-panel.jpg)

1. Load a character and click its name in **Workspace**.
2. Press **PMX**, in the column of buttons at the left, and then **Export Model for KKBP**.
3. Wait for *Export finished*.

## 3. Bring it to Blender

![The import panel in Blender, with its parts numbered](img/panel-import.jpg)

1. Open the **KKBP** tab and press **Import model**.
2. Choose your character by its picture. The newest one is the first.
3. Wait until it appears. Blender does not answer while it works: that is normal.

## 4. Make it move

1. Open **KKBP Extras**, lower in the same tab, and press **Live physics**. Choose the `KK_DynamicBoneData.json` of the character's export.
2. Give it an animation: one of [your library](poses-and-animations.md), or one with **Import single animation file**.
3. Press **Space**. The hair, the skirt and the chest follow the movement.
4. If it plays slowly, press **Bake**. More in [Live physics](physics.md).

## 5. Bring a whole scene

![The KKBridge panel in CharaStudio, with its buttons numbered](img/studio-motion-panel.jpg)

1. In CharaStudio, open a scene, wait until the map is there and press **KKBr > EXPORT ALL**. Or let [the launcher](launcher.md#scenes) do it: tick **Scenes** and choose it by its picture.
2. In Blender, start a new file, open the **KKBridge** tab, press **Choose a scene by its picture** and choose yours.
3. Press **Open all**. The characters, the dance, the faces, the scenery, the lights and the camera come in one go.

![A whole scene opened with one button](img/kkbridge-hero.jpg)

## And now

| I want to | Page |
|---|---|
| Change its clothes, or give it the look of our renders | [Clothes and looks](clothes-and-looks.md) |
| Understand the realistic materials | [The Realistic look](realistic-look.md) |
| Change the face | [150 faces](faces.md) |
| Stop the skirt from going through the legs | [Live physics](physics.md) |
| Put that dance on another character, or in another place | [KKBridge](../blender/kkbridge_blender/README.md#one-export-many-uses) |
| Make a render like the ones here | [Six looks for Cycles](../blender/kkbridge_blender/README.md#six-looks-for-cycles) |
| Change the body or the face with sliders | [Sliders](sliders.md) |
| Print it | [KK Print](kk-print.md) |
| Fix something that went wrong | [Help](help.md) |

[Back to the start](../README.md)
