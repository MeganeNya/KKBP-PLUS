# Live physics

![Nagi dancing with live physics: the braid, the sweater and the chest move on their own](img/physics-dance.webp)

*Nothing was animated by hand: the braid and the clothes move on their own, and nothing goes through the body.*

Hair, skirt, chest and accessories move while the animation plays, on any animation, with the settings that each piece has in the game. The simulation is our own code, written to behave like the game's.

**Without the launcher**: <a href="../../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a> <a href="../../../releases/latest/download/CharaStudio-Studio-Poses.zip"><img src="img/get-studio-poses.png" height="31" alt="Download Studio Poses for CharaStudio"></a> [What it needs and where it goes](downloads.md).

## Use

1. Select the character. In Blender, open **N > KKBP > KKBP Extras**.
2. Press **Live physics** and choose the `KK_DynamicBoneData.json` in the folder of its export.
3. Press **Space** to play the animation.
4. When you like it, press **Bake**. Always before a render.

Did it come with a scene of CharaStudio? Then it already moves with [the author's physics](#live-physics-or-the-authors-physics), and you can change it for this one.

## Live physics, or the author's physics?

There are two, and you choose one for each character. The author is whoever made the scene in CharaStudio: you, or somebody else.

| | Live physics | The author's physics |
|---|---|---|
| **What it is** | Blender works it out while the animation plays | The movement that the hair and the clothes had in CharaStudio, recorded frame by frame |
| **With another animation** | Yes, with any | No, it belongs to that animation |
| **When something goes through the body** | [**No clipping**](#three-ways) corrects it | It stays as the author left it |
| **If you change the clothes or the body** | It follows the change | It was recorded with the old ones |
| **How it comes** | With every character that you import | With [**Scenes**](launcher.md#scenes) of the launcher, **EXPORT ALL**, or **EXPORT PHYSICS** alone |
| **How to use it** | **Live physics**, in **KKBP Extras** | It is on when the scene arrives. Alone: **Import capture (.kkmotion)** |
| **Choose it** | To animate, to dance, to use the character anywhere | To have that scene exactly as it was |

To go from the author's to the live one, press **Live physics** on that character. The recorded one stays underneath: to go back, press the **X** next to that button.

On a different character, **Import capture** takes only the motion, and the physics is worked out for that body.

### I changed the physics in CharaStudio. Does it come?

Yes, and it reaches both:

- **The author's physics** has it always: it is what you saw, whatever you used to change it.
- **Live physics** reads the settings of each piece (damping, elasticity, stiffness, inertia, radius, gravity, force and colliders) as they were **when you exported the character**. Did you change them later? Export it again.

**A card does not have everything.** When you [drop a card](../blender/kkbridge_blender/README.md#drag-and-drop), only the physics saved in the card comes. What you changed in the scene is in the scene: bring the scene, or select that character there and export it with [Studio Export](studio-export.md). The physics of an **item** of the scene comes as movement, with the scenery.

## The leg that goes through the skirt

![The same dance twice, close: with the physics as in CharaStudio the thigh comes out through the skirt, and with No clipping the skirt stays outside](img/physics-close.webp)

*The same dance and the same moment, and the picture stops there. On the left, as it happens in the game. On the right, with **No clipping**, which is on by default. Nothing was corrected by hand.*

## Three ways

![The same capoeira without physics, with the physics as in CharaStudio, and without clipping: only in the last one the skirt stays over the thighs](img/physics-three-ways.webp)

*The same moment of the same animation, [Loop] Capoeira 1. The film stops where it shows the most: in the first two the thighs come out through the skirt.*

| | What it does | When |
|---|---|---|
| **Without physics** | The clothes and the hair are stiff | It is how any imported animation starts |
| **As in CharaStudio** | The physics of the game, with its same failures: the thighs go through the skirt | To see it as in the game, or in a slow computer |
| **No clipping** | The same physics, but the clothes and the hair measure the body and stay outside | For almost everything. It is on by default |

It also corrects the animations of [your library](poses-and-animations.md), which were made for the average body of the game and not for your character.

## The arms

![An arm that goes into the body, and the same one resting on it](img/physics-arms.webp)

**The arms too** keeps the arms and the hands out of the body and the skirt: they rest on them. The keyframes are not touched, so turning it off brings back the original movement.

![The same poses with and without the arms option](img/physics-arms-poses.jpg)

## How much it costs

No clipping measures the whole body on each frame, so it is heavier. That is why it is your choice, and why **Bake** exists: it calculates everything once and stores it.

![The same dance played live, in slow motion, and after Bake, at its real speed](img/physics-bake.webp)

*The same dance with No clipping: Blender shows every frame, so when the physics cannot keep up it plays in slow motion. After Bake it plays at its real speed.*

| | While it is calculated | After Bake |
|---|---|---|
| Without physics | 62 | |
| As in CharaStudio | 31 | 69 |
| No clipping | 16 | 47 |
| No clipping and the arms | 14 | 48 |

*Frames per second that Blender can prepare with one character, without counting the drawing of the picture. They are of one computer: use them to compare, not as a promise.*

## The panel

![The physics panel, with each option numbered and explained](img/panel-physics.jpg)

## If something fails

- **It plays slowly**: press **Bake**, and turn the outline off while playing.
- **The render is not like the view**: press **Bake** before the render.
- **You changed the animation, the body or the clothes**: press **Bake** again.

More in [Help](help.md#animation-and-physics).

[Back to the start](../README.md)
