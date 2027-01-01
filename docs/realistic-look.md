# The Realistic look

![The same character five times: as KKBP draws it, with Blender's material, with the shine of each part, with the relief of the game and with the soft light](img/realistic-steps.jpg)

*Nothing was painted or modelled by hand. Each step is done by the add-on, when you press one button.*

KKBP draws the characters flat, as the game does. That is nice, and it also means that your lamps hardly change them. **Realistic** gives the same character materials that behave like real things: the skin lets some light in, the hair shines along the strand, the eyes look wet and the cloth is matte. It is for **your own light**.

[Which button is it](#which-button-is-it) · [How it is made](#how-it-is-made) · [The numbers](#the-numbers) · [Realistic or Showcase?](#realistic-or-showcase) · [Change it to your taste](#change-it-to-your-taste)

**Without the launcher**: <a href="../../../releases/latest/download/Blender-KKBridge.zip"><img src="img/get-blender-kkbridge.png" height="31" alt="Download KKBridge for Blender"></a> [What it needs and where it goes](downloads.md).

## Which button is it

It used to have three names: *PBR* in the list, *PBR materials* in one button and *Remove style* in another. Now it is **Realistic** everywhere. They are in **N > KKBridge > KKBridge animation > Look of the selected character**.

![The buttons of the look, numbered](img/look-panel.jpg)

| Button | What it does | When |
|---|---|---|
| **Realistic** in the list, and **Apply style** | The materials and the soft light, and it takes the scene to Cycles | You want a picture |
| **Realistic materials** | Only the materials. No lights, and it stays in Eevee if you were in Eevee | You have your own lights |
| **Back to Realistic** | Takes off Showcase, Anime or any other look, with its lights | You tried a look and want to go back |
| **Back to KKBP** | The drawn materials, as it was at the start | You want the look of the game |

Nothing is lost. The add-on works on **copies** of the materials, and the ones of KKBP stay in the file.

The clothes that you put on a character of another game also come like this, because that is how those characters are usually made. [Which look do the clothes take?](clothes-and-looks.md#which-look-do-the-clothes-take)

## How it is made

1. **The colours stay.** It takes the colour picture that KKBP already made for each part, and connects it to **Principled BSDF**, Blender's own material. In the hair it mixes 70 % of that picture, which has the painted strands, with 30 % of the colour you chose in CharaStudio, if the export has it. The transparent parts and the skin hidden under the clothes stay as they were.
2. **Each part gets its shine.** The name of the material says what it is: skin, hair, iris, white of the eye, mouth, brows and lashes, or cloth. Each one has its own settings, [below](#the-numbers).
3. **The relief of the game.** Koikatsu has pictures with the seams, the folds and the small bumps. They are connected as a normal map, softer on the skin.
4. **A soft light for the face.** Only with **Apply style**. It is a round, warm lamp near the head. It follows the head while it dances, and it lights **only that character**, so it does not change your scenery. You will find it in the scene with the name *Soft fill*, and you can move it, dim it or delete it.

It also turns off the black outline, because a real thing does not have one. Tears and the comic eyes keep the material of KKBP.

**Apply style** prepares the picture too: Cycles, 128 samples at most, without noise, and the soft contrast of AgX.

## The numbers

They are the values of **Principled BSDF**. Cycles and Eevee do not draw light in the same way, so some parts have their own in each one.

| Part | Roughness | Specular | What else |
|---|---|---|---|
| Skin | 0.56 (Eevee 0.48) | 0.31 (0.45) | Light goes in and comes out redder: subsurface 0.18 (0.12) |
| Hair | 0.36 (0.40) | 0.46 (0.45) | The shine is stretched along the strand: anisotropic 0.68 (0.45) |
| Iris | 0.32 (0.25) | 0.21 (0.50) | A clear layer on top, like water: coat 0.12 (0.65) |
| White of the eye | 0.42 (0.30) | 0.22 (0.50) | Coat 0.09 (0.40) |
| Mouth | 0.30 | 0.50 | |
| Brows and lashes | 0.85 | 0 | No shine: they are paint |
| Cloth | 0.68 | 0.40 | A little light at the edges, like fabric: sheen 0.15 |

The strength of the relief is 0.6, and 0.35 on the skin in Cycles.

## Realistic or Showcase?

**Showcase starts from Realistic** and adds the work of an illustrator. That is why, when you take Showcase off, what is left is Realistic.

| | Realistic | Showcase |
|---|---|---|
| Materials | The ones of this page | The same, with satin skin, cloth weave and worked hair and eyes |
| Lights | One soft lamp for the face. **The rest is yours** | Key, fill and rim lights, in the colours of the scene |
| Background and finish | Yours | Background, focus, glow and contrast |
| Good for | Your own scene and your own lights | A finished picture with one button |

If Realistic looks dull, it is because it has no lights of its own: add a lamp or a sky, or choose **Showcase**.

## Change it to your taste

- **By hand**: select the character, open the **Shading** tab and change **Principled BSDF** in any material that ends in *· PBR* (that is the technical name of this kind of material). Your changes stay if you go to KKBP and come back. Eevee and Cycles have a copy each, so change the one you are going to render with.
- **With sliders**: choose **[Manual](manual-look.md)**. There, each part can be Realistic, Showcase, Reference or Anime, and you save the mix with a name.

For people who read code: it is all in [`character_pbr.py`](../blender/kkbridge_blender/character_pbr.py). The numbers are at the top, in `SETTINGS`.

[Back to the start](../README.md)
