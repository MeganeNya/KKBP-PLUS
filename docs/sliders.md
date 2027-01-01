# Sliders

![Vibrancy at 0 and 100 on a Koikatsu character, and on a mannequin of another origin](img/sliders.jpg)

The face and body sliders of Koikatsu's character maker, inside Blender. There are two panels, and each character uses its own:

| Your character | Where the sliders are | What to install |
|---|---|---|
| **From Koikatsu**, imported with KKBP | **N → KKBP → Edit character** | KKBP |
| **From another game**, or your own | **N → KK Sliders** | [KK Sliders](../blender/kk_sliders/README.md) |

Both have the same sliders, in the same order:

- **Easy**: Vibrancy, which moves bust, butt, waist, hips, thighs and height in one go, and the general sliders of the face and the body.
- **Advanced**: all the sliders of the maker, by its same sections, and the ones that the KKABMX mod adds.

**Without the launcher**: <a href="../../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a> <a href="../../../releases/latest/download/Blender-KK-Sliders.zip"><img src="img/get-blender-kk-sliders.png" height="31" alt="Download KK Sliders for Blender"></a> [What it needs and where it goes](downloads.md).

## On a Koikatsu character

![Vibrancy from 0 to 100 on a Koikatsu character, and then five sliders of the face](img/sliders-koikatsu.webp)

*Vibrancy first, and then the face, one slider at a time. At the end everything goes back to the numbers of the card.*

New characters bring the sliders, with the numbers of their card. On one that was already in the file, press **Enable character sliders**.

Clothes, hair and accessories follow the body, the expressions keep working, and the rig and the physics are fitted when you let go of a slider. The arrows put a section, or everything, back as in the card.

![Vibrancy at 0 and 100, and the face as in the card and with five sliders changed](img/sliders-koikatsu-large.jpg)

It needs an export made in CharaStudio with the plugins of this repository: [Studio Poses](poses-and-animations.md) writes next to it the table of the sliders, read from your own game. If the physics was baked, bake it again after changing the body.

## On characters of other games

![Vibrancy from 0 to 100 on a mannequin, from the front and from behind](img/kk-sliders-vibrancy.webp)

*The free [female mannequin of Quaternius](https://quaternius.com/packs/universalanimationlibrary2.html), so you can try it on the same one.*

1. Select the character and press **Enable sliders**. It finds the bones on its own, whatever their names are.
2. Move the sliders. They start at the shape that the character has, and the arrows bring it back.

The face sliders appear when the character has a face. We put one on the same mannequin, with eyes, brows and mouth:

![The face of the mannequin while five of its sliders move](img/kk-sliders-face.webp)

*Eye size, eye rotation, eyebrow angle, jaw width and mouth width.*

KK Sliders needs your Koikatsu once, to read the tables of the sliders: install [Studio Poses](poses-and-animations.md) and open CharaStudio. After that it works on its own.

![The mannequin with Vibrancy at 0, 50 and 100](img/kk-sliders-large.jpg)

*0, 50 and 100 from the front, and 0 and 100 from behind.*

### If a part breaks

![A tail and two forearms that break, and how they are corrected with two clicks](img/kk-sliders-fix.webp)

*This tail and these forearms break because nothing in the skeleton says what they are. Two clicks correct them.*

Press **Click on the wrong part**, in **Fix by hand**, and click on that part of the character. It is corrected at once, with the sliders where they were. The [page of KK Sliders](../blender/kk_sliders/README.md#fix-by-hand-110) explains the rest.

## All the sliders

[![All the sliders of the panel, by sections](img/kk-sliders-all.png)](img/kk-sliders-all.png)

*The 501 of KK Sliders, open. Click on the picture to read them. Koikatsu characters also have the iris and the softness of the body.*

[Back to the start](../README.md)
