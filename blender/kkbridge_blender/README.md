# KKBridge

Your whole CharaStudio scene in Blender: the characters with [KKBP](../../docs/characters.md), their movement, faces and physics, the scenery, the lights and the camera.

![A CharaStudio scene opened in Blender with KKBridge](../../docs/img/kkbridge-hero.jpg)

**Without the launcher**: <a href="../../../../releases/latest/download/Blender-KKBridge.zip"><img src="../../docs/img/get-blender-kkbridge.png" height="31" alt="Download KKBridge for Blender"></a> <a href="../../../../releases/latest/download/CharaStudio-Studio-Motion.zip"><img src="../../docs/img/get-studio-motion.png" height="31" alt="Download Studio Motion for CharaStudio"></a> <a href="../../../../releases/latest/download/CharaStudio-KKBridge.zip"><img src="../../docs/img/get-studio-kkbridge.png" height="31" alt="Download KKBridge for CharaStudio"></a> [What it needs and where it goes](../../docs/downloads.md).

## A whole scene

1. In CharaStudio, open your scene, wait until the map is there and press **EXPORT ALL**, in the KKBridge panel. It plays the animation once while it records. The scene goes to `BepInEx/plugins/KKBridge/out`.
2. In Blender, open **N → KKBridge**, press **Choose a scene by its picture** and choose yours.
3. Choose **Eevee** or **Cycles** and the look, and press **Open all**.

**Without opening them yourself**: [the launcher](../../docs/launcher.md#scenes) shows your scenes with their pictures, exports the ones that you tick, and leaves them in the asset library. You can also drop a scene file on it. Then you drag the scene to Blender.

It brings the map, the items, the lights and their beams, the sky, the particles as they were at that moment, and the camera with its movement and its focus. Three scenes, in both programs:

![A concert in the snow, in CharaStudio and in Blender](../../docs/img/kkbridge-encore.jpg)

![A paper rainbow, in CharaStudio and in Blender](../../docs/img/kkbridge-rainbow.jpg)

![Inside a washing machine, in CharaStudio and in Blender](../../docs/img/kkbridge-bubbles.jpg)

## One export, many uses

What **EXPORT ALL** wrote can come whole or in parts, and be mixed with what you already have.

![The same export opened whole, only the dance, only the scenery, the dance in another scenery, and the dance on Nagi and on a character of another game](../../docs/img/kkbridge-parts.jpg)

| Button | What it brings |
|---|---|
| **Choose a scene by its picture** | Everything that EXPORT ALL wrote |
| **Choose the scenery by its picture** | Only the map, the items, the lights and the camera |
| **Choose the Timeline by its picture** | The movement of every character of the scene, on the ones of the file with the same name |
| **Choose the take by its picture** | The movement of one character, on the one that is selected |

- **The dance in another scenery**: open a scene with **Scenery** off, and then bring the scenery of another one.
- **Another character with the dance**: select it, and choose the take of the scene.

**F12 view** shows in the 3D view the same picture that the render gives.

### The panel

![The KKBridge panel in Blender, with each option numbered and explained](../../docs/img/panel-kkbridge.jpg)

## In motion

![The same animation in CharaStudio, in Blender in Original mode and in Blender with Showcase](../../docs/img/kkbridge-animation.webp)

| | |
|---|---|
| **CharaStudio** | The animation as the game draws it |
| **Blender, Original** | The same picture in EEVEE. For a scene that has to look like the game |
| **Blender, Showcase** | The same movement in Cycles, with real light: soft shadows of the sun and the rainbow on the clouds, volume in the hair and the dress, and the background out of focus |

Both come out of **Open all** as they are, without touching anything. Showcase in large:

![The animation with the Showcase look](../../docs/img/kkbridge-showcase.webp)

What moves, in the three:

| What moves | Where it comes from |
|---|---|
| Body and face | The pose, the expression, the blink and the mouth of every frame |
| Hair, skirt and ribbons | The game's own physics, recorded while EXPORT ALL played the animation |
| The scenery | Every item that Timeline moves, turns or scales, and also the lights, the colours and the camera |

## What comes with each character

- The exact pose of the game on every frame, without passing through another skeleton.
- The face as it was: expressions, KKPE's sliders, gaze, blush, comic eyes, and the stars and hearts inside the iris.
- The hair, the skirt and the body as they moved in CharaStudio, with its real physics. You can also turn on [live physics](../../docs/physics.md) instead.
- The outfit it was wearing and the items in its hands.

## As in CharaStudio

![The same picture, the left half from CharaStudio and the right half from Blender](../../docs/img/kkbridge-same.jpg)

| Mode | What it does |
|---|---|
| **Original** | Each material as CharaStudio draws it, with its lights, its outline and its camera effects. In EEVEE |
| **Enhanced** | The same scene with Blender's own light, in EEVEE |
| **Cycles** | Ray tracing, with the six looks below |

It is not the same pixel by pixel: soft shadows, blur and overlapping lights are close, not equal. The eyebrows show over the fringe, as in the game.

## Six looks for Cycles

This is what we are most proud of. The characters of the game were made to be drawn flat. With these looks they get real light in Cycles: shadows of the sun, volume in the hair, soft skin and focus, and they still look like themselves. It is one button.

![The same character with the six looks](../../docs/img/kkbridge-looks-large.jpg)

| Look | What it is |
|---|---|
| **Showcase** | A finished illustration: key and rim lights in the colours of the scene, satin skin, glow and focus |
| **Reference** | Showcase with a darker background, a cold and a warm rim light and lavender shadows, so that the character stands out |
| **Anime** | Drawn skin, hair, clothes and eyes, with CharaStudio's black ink. The closest to the game |
| **Artist** | Anime with a thin highlight drawn in the hair and strong rims |
| **[Realistic](../../docs/realistic-look.md)** | Skin, hair and cloth like real things, without outline, for your own light. [How it is made](../../docs/realistic-look.md#how-it-is-made) |
| **[Manual](../../docs/manual-look.md)** | Yours: the material of each part, the lamps and the finish, saved with a name |

To use one, select the character and, in **N > KKBridge > Look of the selected character**, choose it and press **Apply style**. It takes the scene to Cycles on its own. **[Step by step](../../docs/clothes-and-looks.md#2-choose-the-look)**

They also work on a character imported only with KKBP. The lights are placed from the camera: after moving it, press **Apply style** again.

### Make your own look

![Four looks made with Manual](../../docs/img/manual-looks.jpg)

1. Choose **Manual**, and in **Start from another style** the look that is closest to what you want.
2. Change the parts, the lamps and the picture.
3. Press **Save** and give it a name. It stays in the menu **My looks**, in every file.

**[Every setting of Manual, and how to save and share your looks](../../docs/manual-look.md)**

## Drag and drop

Take a picture of Koikatsu and let it go on Blender. What you would drop on CharaStudio, you can drop here.

![Four steps: take the card from its folder, let it go on Blender, choose how it looks, and the character is there](../../docs/img/kkbridge-drop.jpg)

It works because the pictures of Koikatsu are more than a picture: the data of the character, the clothes or the scene is saved **inside** the same PNG file. Blender reads it and knows what it is.

### What can I drop?

| You drop | Where it is | What comes | CharaStudio |
|---|---|---|---|
| A **character** | `UserData/chara` | The character. Blender asks which look you want, and [which outfits](#which-outfits) if its card has several | Open |
| An **outfit** | `UserData/coordinate` | The clothes, on the character that is **selected**. [More](#clothes-on-any-character) | Open |
| A **scene** | `UserData/Studio/scene` | A menu: everything, one character, only the scenery or only the motion | It has to be exported once. Then closed |
| A picture **without** that data: a photo, a render, a screenshot | Anywhere | Nothing of Koikatsu. Blender adds it as an image, as it always does. [It was a card, and only a picture came](#if-only-a-picture-comes) | |

You do not have to look for the folders: **N > KKBridge > Open the pictures to drag** opens the one you choose.

### Which outfits?

A chara card can have up to seven outfits. When it has different ones, a window asks for the look and the outfits together:

![The window that opens after dropping the card of Haruno Chika: a list of looks, and below it a tick for each outfit: School uniform, Going home, Gym clothes, Swimsuit, Casual and Pajamas](../../docs/img/kkbridge-drop-outfits.png)

1. Choose the look.
2. Tick the outfits that you want, or press **All**. The one that the character wears on the card is already ticked.
3. Press **Bring**. CharaStudio starts then.

The character comes with one outfit on. To change it: **N > KKBP > Outfit**. More outfits take longer to come.

If all the outfits of the card are the same there is nothing to choose, and it only asks for the look.

### With a character

1. **Open CharaStudio**, on any scene. Your scene there does not change. CharaStudio is the one that makes the model, with your game and your mods, so it has to be open. Its window can be behind the others. [When do I need it?](../../docs/first-steps.md#when-do-i-need-charastudio)
2. Drag the card to the 3D view and let it go. While you hold it, Blender says *Bring from Koikatsu*.
3. Choose the look, or close the window: then it comes with the one that the panel has.
4. Wait around two minutes. The panel says what it is doing.

The character lives only in your .blend file. Press **Save on PC** if you want to use it in other files without CharaStudio.

### With a scene

The picture of a scene only has the list of what is in it. So, the first time, Blender shows you what to do:

1. Open that scene in CharaStudio.
2. Press **KKBr** and then **EXPORT ALL**.
3. Drop the same picture on Blender again. Now it comes, and it does not need CharaStudio any more.

**I only want one character of the scene.** Drop the scene and choose **Only** and its name: it comes without the others. If what you want is its dance on a character that you already have, select yours and choose **Only the motion**. In **Open the pictures to drag**, that is **Only the motion, one character**: a scene with four characters has four pictures there, one for each.

### If only a picture comes

Some apps and web pages compress the pictures that you send, and the data inside is lost: only the drawing is left. Use the original file of the card.

## Several characters at once

**N > KKBridge > Export several cards** makes a row of characters without looking after it. CharaStudio has to be open. The [launcher](../../docs/launcher.md) does the same before you open Blender.

1. **Choose chara cards**: one or many, by their picture.
2. Say which outfits they bring:

| Outfits | What comes |
|---|---|
| **Only the one on the card** | The outfit of the picture. It is the fastest |
| **All their outfits** | Every one of the seven of the card. If two are the same, it comes once |
| **Choose outfits** | The ones you tick: only school and swimsuit, or five of them. **Add clothes from a file** puts outfit cards on them too |

3. **Add to the asset library** leaves them in Blender's Asset Browser, ready to drag to any file.
4. Press **Export**.

All the outfits come in **one** character, with one body and one skeleton. Only one is seen at a time, and **N > KKBridge > Clothes > Change outfit** changes it, also in the middle of a scene. Each outfit makes the file bigger, so bring only what you are going to use.

## Clothes on any character

Drag an outfit of Koikatsu onto a character and it wears it. The character can be from another game. **[The whole process, step by step](../../docs/clothes-and-looks.md)**

![The free mannequin of Quaternius as it is, with the clothes of Nagi and with the stage dress of Chika, in the same moment of a dance](../../docs/img/kkbridge-clothes.jpg)

*The free [mannequin of Quaternius](https://quaternius.com/packs/universalanimationlibrary2.html), with a face of ours, in the clothes of Nagi and of Chika. They follow the dance that it already had.*

### Put them on

![In Blender: an outfit card is dragged from its folder to the 3D view, the Clothes panel says that CharaStudio is making it, and the mannequin wears it](../../docs/img/clothes-drop.webp)

*Blender's own window. The minute of waiting is cut.*

With your [coordinates saved in 3D](../../docs/clothes-and-looks.md#your-coordinates-saved-once) by the launcher, drag one from the **Asset Browser** onto the character: it takes around 10 seconds, and CharaStudio can be closed. From an outfit card:

1. Open **CharaStudio**, on any scene. Your scene there does not change.
2. In Blender, in **Object Mode**, click the character.
3. Drag an outfit card from `UserData/coordinate` to the 3D view. You can also press **N > KKBridge > Clothes > Put on clothes**.
4. Wait about a minute. The panel **Clothes** says what it is doing.

| The character is | What happens |
|---|---|
| From Koikatsu | It is one more of its outfits, made with its own body. If Blender does not know its card, it asks for it once |
| From another game | The clothes take the shape of its body and follow its bones: [how](#how-the-clothes-get-to-another-body). What it was wearing under them is put away, and its skin is seen again where the new clothes leave it in view. If they leave the hips or the chest bare, it keeps a piece of its own there |

The clothes take the look of the character: if it is in Showcase, they come in Showcase. [Which look do they take?](../../docs/clothes-and-looks.md#which-look-do-the-clothes-take)

Nothing is deleted. **N > KKBridge > Clothes** has every outfit that it has worn, and **Its own clothes** leaves it as it was.

### Take off one part

![In Blender: Split into parts is pressed, the boots are clicked on the character and taken off, and then the glasses](../../docs/img/clothes-pick-part.webp)

Press **Split into parts**. Then click the part on the character, in Object Mode, and press **Take off**. [More](../../docs/clothes-and-looks.md#take-off-one-part)

### Fix by hand

![In Blender: Fix by hand is pressed, a click puts the shoulder under the sweater, and another brings back the skin of the wrist](../../docs/img/clothes-fix.webp)

Does the skin come through the clothes, or is a piece of it missing? Press **Fix by hand** and click the place. Each correction is in a list, and you can take it back. [More](../../docs/clothes-and-looks.md#fix-holes-and-skin-that-comes-through)

### How the clothes get to another body

This is what happens in that minute, when the character is not from Koikatsu. These pictures are the real steps, stopped one by one.

![Six steps: the outfit on an average body, the joints of the other character, the clothes in the same place with skin coming through, the clothes out of the skin, the clothes in two poses, and the material before and after](../../docs/img/clothes-how.jpg)

1. **An average body.** CharaStudio puts the outfit on a Koikatsu body with every slider at 50, and KKBP brings it to Blender.
2. **Your character.** [KK Sliders](../kk_sliders/README.md) finds its joints and measures how thick each part is.
3. **To the same place.** Each point of the cloth goes to the same part of the other body. Shoes keep their shape, and so does what hangs from one bone, like glasses. The other body has other proportions, so its skin comes through: it is what you see in red.
4. **Out of the skin.** The cloth is pushed out of the body, and what is around it goes along, so the folds stay. The skin under it is hidden, not deleted.
5. **It follows the bones.** Each point of the cloth takes the movement of the skin that it has under it, part by part: a sleeve never follows the trunk. That is why it follows a dance that the character already had.
6. **A real material.** The next picture.

### How the clothes become realistic

![A sweater and boots in three steps: flat as the game draws them, with real light, and with the relief of the fabric](../../docs/img/clothes-realistic.jpg)

On a character of another game the clothes come **Realistic**, to match a body that is not a drawing. It is made with what the outfit already has:

1. **The colour** that KKBP takes from the game. On its own it is flat.
2. **A material that takes light**, Blender's Principled BSDF, with the values of cloth: almost no shine, and a soft light on the edges.
3. **The relief.** Koikatsu has a second picture for it, the *normal map*, which says where the knit, the folds and the seams are. Here it is at 60 %, so that it looks like fabric and not like stone.

| Value | |
|---|---|
| Roughness | 0.68 |
| Specular | 0.40 |
| Sheen | 0.15 |
| Strength of the normal map | 0.6 |

You can change them in the **Shading** tab, as in any material of Blender. If the character is drawn like a cartoon, the clothes stay as KKBP draws them. To change it, [choose a look](../../docs/clothes-and-looks.md#2-choose-the-look).

### What it cannot do

It needs a body with arms, legs and a skeleton that [KK Sliders](../kk_sliders/README.md) understands. A very different body, or stiff parts like armour, can come through the clothes here and there.

## Characters of other games

The take also goes on a character that is not from Koikatsu, with its face.

![Nagi and a mannequin of another origin doing the same dance, with the same wink](../../docs/img/kkbridge-other-characters.webp)

*The same take on Nagi, and on the free [mannequin of Quaternius](https://quaternius.com/packs/universalanimationlibrary2.html) with a face of ours. It winks when she does.*

1. Select the character. **N → KKBridge** shows **Take on** with its name.
2. Choose the take and press **Apply take**.

It finds the bones on its own: Rigify, Auto-Rig Pro, Daz, Character Creator, Mixamo, Unreal, Source, VRM, MikuMikuDance and others, and by the shape of the body when the names say nothing. For the face it knows ARKit, Daz, Character Creator, MetaHuman, VRoid, VRChat and MMD, and what it does not find can be set by hand in a table. **Remove take** leaves the character as it was.

## If something fails

- **Open all does not find a character**: export the scene again with **EXPORT ALL**, which also writes the models.
- **The materials look plain**: Blender did not find your game. Set `KKBP_GAME` to its folder.
- **The lights look wrong after moving the camera**: press **Apply style** again.

More in [Help](../../docs/help.md).

## Whose work it is

The movement comes from **[KKBridge, by rintrint](https://github.com/rintrint/KKBridge)**: the button **Export Timeline to VMD** and the way to read the Timeline are theirs. We added the exact capture of the bones and the face, the scenery, the looks and this add-on for Blender. Everybody else is in the [credits](../../CREDITS.md).

## The game's shaders come from your game

This add-on has no shaders or tables of Koikatsu. In Original mode it opens the files of your own copy (`game_bundle.py`), follows the program of each shader (`game_program.py`) and makes the material's nodes from it (`game_shaders.py`). It finds the game on its own through Steam, Lutris or the usual folders; if it does not, set `KKBP_GAME` to its folder. Without the game those materials get a general toon look.

`tests/test_game_shaders.py` compares the nodes with the programs, point by point.

xukmi's shaders are made from [their source](https://github.com/xukmi/KKShadersPlus) (MIT). The shaders of other mods get a general look from the names of their properties, and the screen effects of mods (blur plates, fog, most of xukmi's FX) are left out: the panel says which ones. The depth of field of xukmi's items (DOF and DOFBokeh) does work, in the three looks, with the values of their sliders.

In Original mode, two of the game's materials (`main_StandardMDK_studio` and `main_emblem`) also take the lights that come after the main one, as in CharaStudio, and tell apart the shadows of up to three suns.
