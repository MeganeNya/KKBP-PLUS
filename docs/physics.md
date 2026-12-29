# Live physics

Hair, skirt, breasts and accessories move in Blender while the animation plays, with the settings that each piece has in the game. The simulation is our own code, written to behave like the game's.

## Use

1. Import the character and select it. In **N → KKBP → KKBP Extras** press **Live physics** and choose the `KK_DynamicBoneData.json` of its export.
2. Play an animation.
3. **Bake** stores the movement, so that it plays at normal speed.

## Options

- **No clipping** keeps the clothes and the hair outside the body, and with **The arms too** the arms rest on it. It plays slower.
- **As in CharaStudio** is lighter, but things can go through the body, as they do there.
- **Physics from another character** uses the settings of another one that you exported.
- **Import capture (.kkmotion)** brings the exact movement of a CharaStudio scene, recorded with [Studio Motion](studio-motion.md). On a different character, only the motion is taken and the physics is worked out for that body.

[Back to the start](../README.md)
