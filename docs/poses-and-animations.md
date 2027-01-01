# Poses and animations

![Five animations of the game on a character in Blender](img/poses-large.jpg)

The poses and animations of **your own** CharaStudio as a library in Blender's Asset Browser, with a picture of each one. None of them come in this repository: they are read from your game, with the mods you have.

## Make the library

1. In the [launcher](launcher.md), tick **Poses**, **Animations** or both. **Loops** marks the animations that repeat, so that they go on without a jump.
2. Choose the character for the pictures and the folders of poses you want.
3. The launcher opens CharaStudio, or uses the one that you have open, and asks you which groups of animations you want. It records them and makes the library. CharaStudio stays open.

If you already have CharaStudio open, its scene has to be empty: the launcher waits until you save yours.

![The launcher: the character of the pictures with the folders of poses, and the groups of animations](img/launcher-poses.jpg)

If you already have some of them in Blender, it only makes what is missing. The animations of the adult scenes of the game are left out.

## Use

- **Click to Play**: select the character and click an animation in the Asset Browser. It starts to play on it, in a loop. Space stops it.
- For a pose, select the bones in Pose Mode and double click it.

## What is behind

| Part | What it does |
|---|---|
| Studio Poses, `KKBP.StudioPoses.dll` | Records the poses, faces and animations in CharaStudio. It also writes, next to each export, what the [sliders](sliders.md), the [faces](faces.md) and the [physics](physics.md) need to know of the game, and the average body that [KK Sliders](../blender/kk_sliders/README.md) uses |
| `blender/kkbp` | Makes the library |
| `blender/charastudio_click_play.py` | Click to Play |

By hand, in CharaStudio and with a character selected, **Ctrl + Shift + F9** exports the poses; in Blender, press **F3** and look for *Create CharaStudio pose library*.

[Back to the start](../README.md)
