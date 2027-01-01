# Change the clothes and choose a look

From a character in Blender to the same character with clothes of Koikatsu and the look you want. The character can be from Koikatsu or from another game.

![The four steps: take the outfit, let it go on the character, wait, and choose a look](img/clothes-process.jpg)

*The same sweater from the first picture to the last. The character here is the free [mannequin of Quaternius](https://quaternius.com/packs/universalanimationlibrary2.html), which is not from Koikatsu.*

[Before you start](#before-you-start) · [Your coordinates, saved once](#your-coordinates-saved-once) · [1. Put the clothes on](#1-put-the-clothes-on) · [2. Choose the look](#2-choose-the-look) · [3. See it](#3-see-it) · [Save it dressed](#save-it-dressed) · [Take off one part](#take-off-one-part) · [Fix holes and skin that comes through](#fix-holes-and-skin-that-comes-through) · [Change your mind](#change-your-mind) · [Which look do the clothes take?](#which-look-do-the-clothes-take)

**Without the launcher**: <a href="../../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a> <a href="../../../releases/latest/download/Blender-KKBridge.zip"><img src="img/get-blender-kkbridge.png" height="31" alt="Download KKBridge for Blender"></a> <a href="../../../releases/latest/download/Blender-KK-Sliders.zip"><img src="img/get-blender-kk-sliders.png" height="31" alt="Download KK Sliders for Blender"></a> [What it needs and where it goes](downloads.md).

## Before you start

1. Install **KKBP Plus**, **KKBridge** and **KK Sliders** with the [launcher](launcher.md). KK Sliders is only for characters of other games: it measures their body.
2. In Blender, have your character in the file:
   - **From Koikatsu**: [drop its card on Blender](../blender/kkbridge_blender/README.md#drag-and-drop), or [import it](characters.md).
   - **From another game**: open the .blend file where you have it.

## Your coordinates, saved once

The outfits that you save in Koikatsu are its **coordinates**: the cards of `UserData/coordinate`. The [launcher](launcher.md#outfits) makes them in 3D and leaves them in Blender's asset library. It is done once for each one, and after that **CharaStudio can be closed**.

1. In the launcher, tick **Outfits**:

![The boxes Characters and Outfits of the launcher, ticked](img/launcher-boxes-people.jpg)

2. Tick your coordinates by their picture, and leave **The clothes, in 3D**. Press **Install**.

![The launcher: the coordinates with their pictures and their folders, three of them ticked](img/launcher-outfits.jpg)

3. In Blender, open an **Asset Browser** and choose the library **KKBP Plus** and its catalog **Outfits**.

You can also put on an outfit without the launcher, from its card. Then CharaStudio has to be open each time, because it makes the clothes at that moment:

| Where the outfit is | How long | CharaStudio |
|---|---|---|
| In the library, as **The clothes, in 3D** | Around 10 seconds | Closed |
| In the library, as **Only their cards** | Around a minute | Open, on any scene |
| The card, from its folder | Around a minute | Open, on any scene |

## 1. Put the clothes on

### From the library

1. Be in **Object Mode**.
2. Drag the outfit from the **Asset Browser** and let it go on the character. Or select the character, and double-click the outfit.

### From its card

Open CharaStudio, on any scene, and leave it open. Your scene there does not change.

1. In **Object Mode**, click the character, so that it is selected.
2. Press **N** with the mouse on the 3D view, and open the tab **KKBridge** and the panel **Clothes**.
3. Press **Put on clothes** and choose an outfit card. They are in the folder of your game, in `UserData/coordinate`.
4. Wait about a minute. The panel says what it is doing. The window of CharaStudio can be behind the others.

![The Clothes panel, with its parts numbered](img/clothes-panel.jpg)

You can also drag the card from its folder. It goes on the character that is selected:

![In Blender: an outfit card is dragged from its folder to the 3D view, and the mannequin wears it](img/clothes-drop.webp)

What happens in that minute, in pictures: **[How the clothes get to another body](../blender/kkbridge_blender/README.md#how-the-clothes-get-to-another-body)**

### The other outfits

The outfits that the character had are not lost. Each one is a collection in the list of objects, at the top right, with its name: `Outfit 00 · School uniform`, `Outfit 01 · Idol`. **Change outfit** goes from one to another.

### The hair of an outfit

Some outfits bring hair. On a character from Koikatsu, the panel **Clothes** has two buttons for it, when the outfit came in 3D from the library:

| Button | What it does |
|---|---|
| **My colours** | The hair of the outfit takes the colours of the hair of the character |
| **Original** | It has the colours that the outfit has in the game |

It is for the hair that its author marked to match the character, with the mod Hair Accessory Customizer. The rest keeps its own colour.

## 2. Choose the look

You can skip this step: the clothes already have [a look](#which-look-do-the-clothes-take).

1. In **Object Mode**, click the character. Then go down in the same tab, to **KKBridge animation > Look of the selected character**.
2. Open the list and choose one. **Showcase** is the one of our renders.
3. Press **Apply style**. It takes the scene to Cycles on its own, and puts the lights of that look.

![The look of the character, with its buttons numbered, and the button that shows it](img/look-panel.jpg)

The clothes that you put on after that come with the same look. You do not have to press it again.

## 3. See it

- In the 3D view, press the last of the four round buttons at the top right, **Rendered**.
- For the picture, press **F12**. It needs a camera.

The lights are placed from the camera. If you move it, press **Apply style** again.

![The same clothes: realistic, Showcase, Anime and as KKBP draws them](img/clothes-looks.jpg)

## Save it dressed

A character that already wears its clothes can be saved as it is:

1. Select the character and press **Save it dressed**, in **N > KKBridge > Clothes**.
2. Write a name, or leave the one that is there, and press **Save**. It takes a few seconds.

It is now in the Asset Browser, in **KKBP Plus > Characters**. Drag it to any file, without CharaStudio. It brings its clothes, the hair that came with them, and its other outfits, in **Change outfit**. The character that you had in the library stays too.

## Take off one part

An outfit comes in one piece. To take off only the skirt, the shoes or a tail:

1. Select the character and press **Split into parts**, in **N > KKBridge > Clothes**. It is done once for each outfit.
2. In **Object Mode**, click the part on the character. An orange line shows which one it is.
3. Press **Take off**, in the same panel.

![In Blender: Split into parts is pressed, the boots are clicked on the character and taken off, and then the glasses](img/clothes-pick-part.webp)

The panel also has a list with every part and its name, as in CharaStudio: top, bottom, socks, shoes and each accessory. Untick one and it is off. Tick it, and it is back. It is the way for what you cannot click, because something else covers it.

![The parts of an outfit, each one with its box](img/clothes-parts.jpg)

Before **Split into parts**, a click chooses the whole outfit: it is one piece.

Blender does not delete anything: the part is only off, in the view and in the render. The skin that was hidden under it comes back, like the feet in the picture.

You can also delete the clothes yourself, with the **Delete** key. The body is whole again, ready for other clothes, and a character of another game has its own clothes back.

## Fix holes and skin that comes through

On a character of another game, KKBridge leaves the clothes over the skin on its own. In some poses a little skin can still come through, or a piece of it can be missing. You correct it with clicks, where you see it:

![In Blender: Fix by hand is pressed, a click puts the shoulder under the sweater, and another brings back the skin of the wrist](img/clothes-fix.webp)

1. Put the character in the pose where it looks wrong.
2. Press **Fix by hand**, in **N > KKBridge > Clothes**.
3. Move the circle over the place, and click:

| The circle says | One click |
|---|---|
| Red: **It comes through** | The skin goes under, and the cloth that was sunk there comes out |
| Yellow: **A hole** | The skin that was missing comes back |
| **Nothing wrong here** | Nothing. To decide yourself: **Shift + click** hides the skin in the circle, **Ctrl + click** brings it back |

4. Press **Finish**, or the **Esc** key.

![The same dance before and after the two clicks](img/clothes-fix-dance.webp)

*Before and after the two clicks. The rest of the dance follows.*

- **A mistake?** **Ctrl + Z**, or the **X** of that correction in the list. **Take back all** leaves the outfit as it was.
- The corrections belong to that outfit on that character, and they are saved in your .blend.
- **Circle** is the size, for bigger or smaller places.
- It corrects skin and clothes. It does not correct one garment that comes through another.

**[Watch the whole video](video/fix-clothes.mp4)** (1 minute, no sound)

## Change your mind

| I want | Press |
|---|---|
| Another look | Choose it in the list, and **Apply style** |
| No look: realistic, and without its lights | **Back to Realistic** |
| The drawn look of KKBP, and the scene as it was | **Back to KKBP** |
| Realistic again after that | **Realistic materials** |
| The clothes it had | **Clothes > Its own clothes** |
| Another outfit that it has already worn | Its name, in **Clothes** |

Nothing is deleted, so you can go back and forth. What Realistic is, and how it is made: **[The Realistic look](realistic-look.md)**.

## Which look do the clothes take?

The one of the character.

| The character | The new clothes come |
|---|---|
| From Koikatsu, with a look (Showcase, Anime...) | With that look |
| From Koikatsu, without a look | As KKBP draws them |
| From another game, without a look | Realistic. If the character is drawn like a cartoon, as KKBP draws them |
| From another game, with a look | With that look |

![Chika with her stage dress, and the same Chika after dropping the sweater on her](img/clothes-koikatsu.jpg)

*She was in Showcase, so the sweater came in Showcase.*

How Realistic clothes are made, in pictures: **[How the clothes become realistic](../blender/kkbridge_blender/README.md#how-the-clothes-become-realistic)**

On a character of another game, the look changes **only the clothes**: its skin, its hair and its eyes keep the materials they came with. On one from Koikatsu it changes the whole character.

## If something fails

| What happens | What to do |
|---|---|
| *CharaStudio does not answer* | Open it, on any scene, and try again |
| It asks for CharaStudio with an outfit that is in the library | In the launcher, that outfit says **Only its card**: make it with **The clothes, in 3D**. If it is already in 3D and you have just updated KKBridge, save and open Blender again: it was still using the former version |
| It asks to enable KK Sliders | Enable it in **Edit > Preferences > Add-ons**. It needs CharaStudio opened once with Studio Poses installed |
| I cannot drag an outfit onto the character | Go to **Object Mode** |
| **Apply style** is grey | Go to **Object Mode**. If you imported a scenery in Eevee, import it again in Cycles |
| I pressed **Apply style** and I see no change | Turn on **Rendered**, or press **F12** |
| The hair of the character shows through a wig | The wig came with the outfit. Hide the hair of the character in the list of objects, at the top right |
| Skin comes through the clothes, or a piece of it is missing | Click it with **Fix by hand**: [how](#fix-holes-and-skin-that-comes-through) |
| The skirt or the trousers are sunk in the body | It was put on with a KKBridge older than 0.29. Put the same outfit on again |

More in [Help](help.md). [Back to the start](../README.md)
