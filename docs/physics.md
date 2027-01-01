# Live physics

![Nagi dancing with live physics: the braid, the sweater and the chest move on their own](img/physics-dance.webp)

*Nothing was animated by hand: the braid and the clothes move on their own, and nothing goes through the body.*

Hair, skirt, chest and accessories move while the animation plays, on any animation, with the settings that each piece has in the game. The simulation is our own code, written to behave like the game's.

## Use

1. Select the character. In Blender, open **N > KKBP > KKBP Extras**.
2. Press **Live physics** and choose the `KK_DynamicBoneData.json` in the folder of its export.
3. Press **Space** to play the animation.
4. When you like it, press **Bake**. Always before a render.

Characters that come with [KKBridge](../blender/kkbridge_blender/README.md) already bring the physics of CharaStudio, and you can turn this on instead.

## The leg that goes through the skirt

![The same dance twice, close: with the physics as in CharaStudio the thigh comes out through the skirt, and with No clipping the skirt stays outside](img/physics-close.webp)

*The same dance and the same moment, and the picture stops there. On the left, as it happens in the game. On the right, with **No clipping**, which is on by default. Nothing was corrected by hand.*

## Three ways

![The same dance without physics, with the physics as in CharaStudio, and without clipping](img/physics-three-ways.webp)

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

## I changed the physics in CharaStudio. Does it come?

Yes, in two ways. It depends on what you want to do with it.

| | What comes | When |
|---|---|---|
| **The movement** | The hair and the clothes as you saw them, frame by frame, whatever you used to change them | You want that scene as it is. It comes with **EXPORT ALL**, or with [**EXPORT PHYSICS**](#the-exact-movement-of-a-scene) alone |
| **The settings** | Damping, elasticity, stiffness, inertia, radius, gravity, force and colliders of every piece, as they are **at the moment you export the character** | You want other animations to move with your physics. It is what **Live physics** reads |

- Did you change them after exporting? Export the character again.
- **A card does not have everything.** When you [drop a card](../blender/kkbridge_blender/README.md#drag-and-drop), only the physics saved in the card comes. What you changed in the scene is in the scene: select that character there and export it with [Studio Export](studio-export.md).
- The physics of an **item** of the scene comes as movement, with the scenery.

## The exact movement of a scene

**Import capture (.kkmotion)** brings the hair and the clothes exactly as they moved in CharaStudio, recorded with **EXPORT PHYSICS** of [Studio Motion](studio-motion.md). On a different character, only the motion is taken and the physics is worked out for that body.

## If something fails

- **It plays slowly**: press **Bake**, and turn the outline off while playing.
- **The render is not like the view**: press **Bake** before the render.
- **You changed the animation, the body or the clothes**: press **Bake** again.

More in [Help](help.md#animation-and-physics).

[Back to the start](../README.md)
