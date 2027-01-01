# Change the clothes and choose a look

From a character in Blender to the same character with clothes of Koikatsu and the look you want. The character can be from Koikatsu or from another game.

![The four steps: take the outfit, let it go on the character, wait, and choose a look](img/clothes-process.jpg)

*The same sweater from the first picture to the last. The character here is the free [mannequin of Quaternius](https://quaternius.com/packs/universalanimationlibrary2.html), which is not from Koikatsu.*

[Before you start](#before-you-start) · [1. Put the clothes on](#1-put-the-clothes-on) · [2. Choose the look](#2-choose-the-look) · [3. See it](#3-see-it) · [Take off one part](#take-off-one-part) · [Change your mind](#change-your-mind) · [Which look do the clothes take?](#which-look-do-the-clothes-take)

## Before you start

1. Install **KKBP Plus**, **KKBridge** and **KK Sliders** with the [launcher](launcher.md). KK Sliders is only for characters of other games: it measures their body.
2. Open **CharaStudio**, on any scene, and leave it open. It makes the clothes. Your scene there does not change.
3. In Blender, have your character in the file:
   - **From Koikatsu**: [drop its card on Blender](../blender/kkbridge_blender/README.md#drag-and-drop), or [import it](characters.md).
   - **From another game**: open the .blend file where you have it.

## 1. Put the clothes on

1. Be in **Object Mode** and click the character, so that it is selected.
2. Press **N** with the mouse on the 3D view, and open the tab **KKBridge** and the panel **Clothes**.
3. Press **Put on clothes** and choose an outfit card. They are in the folder of your game, in `UserData/coordinate`.
4. Wait about a minute. The panel says what it is doing. The window of CharaStudio can be behind the others.

![The Clothes panel, with its parts numbered](img/clothes-panel.jpg)

You can also drag the outfit:

![In Blender: an outfit card is dragged from its folder to the 3D view, and the mannequin wears it](img/clothes-drop.webp)

- **The card, from its folder**: it goes on the character that is selected.
- **From the asset library** that the [launcher](launcher.md#characters-and-outfits) makes: let it go on the character that has to wear it.

What happens in that minute, in pictures: **[How the clothes get to another body](../blender/kkbridge_blender/README.md#how-the-clothes-get-to-another-body)**

## 2. Choose the look

You can skip this step: the clothes already have [a look](#which-look-do-the-clothes-take).

1. With the character selected, go down in the same tab, to **KKBridge animation > Look of the selected character**.
2. Open the list and choose one. **Showcase** is the one of our renders.
3. Press **Apply style**. It takes the scene to Cycles on its own, and puts the lights of that look.

![The look of the character, with its buttons numbered, and the button that shows it](img/look-panel.jpg)

The clothes that you put on after that come with the same look. You do not have to press it again.

## 3. See it

- In the 3D view, press the last of the four round buttons at the top right, **Rendered**.
- For the picture, press **F12**. It needs a camera.

The lights are placed from the camera. If you move it, press **Apply style** again.

![The same clothes: realistic, Showcase, Anime and as KKBP draws them](img/clothes-looks.jpg)

## Take off one part

An outfit comes in one piece. To take off only the skirt, the shoes or a tail:

1. Select the character and press **Split into parts**, in **N > KKBridge > Clothes**. It is done once for each outfit.
2. In **Object Mode**, click the part on the character. An orange line shows which one it is.
3. Press **Take off**, in the same panel.

![In Blender: Split into parts is pressed, the boots are clicked on the character and taken off, and then the glasses](img/clothes-pick-part.webp)

The panel also has a list with every part and its name, as in CharaStudio: top, bottom, socks, shoes and each accessory. Untick one and it is off. Tick it, and it is back. It is the way for what you cannot click, because something else covers it.

![The parts of an outfit, each one with its box](img/clothes-parts.jpg)

Before **Split into parts**, a click chooses the whole outfit: it is one piece.

Blender does not delete anything: the part is only off, in the view and in the render. The skin that was hidden under it comes back, like the feet in the picture. On a character of another game, the hips and the chest are the exception: under a part that is off they stay hidden. Put something else on there, or go back to **Its own clothes**.

If you delete the clothes yourself, the body is whole again.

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
| It asks to enable KK Sliders | Enable it in **Edit > Preferences > Add-ons**. It needs CharaStudio opened once with Studio Poses installed |
| I cannot drag an outfit onto the character | Go to **Object Mode** |
| **Apply style** is grey | Go to **Object Mode**. If you imported a scenery in Eevee, import it again in Cycles |
| I pressed **Apply style** and I see no change | Turn on **Rendered**, or press **F12** |
| The hair of the character shows through a wig | The wig came with the outfit. Hide the hair of the character in the list of objects, at the top right |
| Skin comes through the clothes here and there | It happens with bodies that are very different, or with stiff parts. Another outfit may fit better |

More in [Help](help.md). [Back to the start](../README.md)
