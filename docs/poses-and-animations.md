# Poses and animations

![Five animations of the game on a character in Blender](img/poses-large.jpg)

The poses and animations of **your own** CharaStudio as a library in Blender's Asset Browser, with a picture of each one. None of them come in this repository: they are read from your game, with the mods you have.

**Without the launcher**: <a href="../../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a> <a href="../../../releases/latest/download/Blender-Click-to-Play.zip"><img src="img/get-blender-click-to-play.png" height="31" alt="Download Click to Play for Blender"></a> <a href="../../../releases/latest/download/CharaStudio-Studio-Poses.zip"><img src="img/get-studio-poses.png" height="31" alt="Download Studio Poses for CharaStudio"></a> [What it needs and where it goes](downloads.md). By hand you can bring the poses; the library of animations is made by the launcher.

## Make the library

In the [launcher](launcher.md), tick what you want:

![The boxes Poses, Animations and Loops of the launcher, ticked](img/launcher-boxes-poses.jpg)

| Box | What comes to Blender |
|---|---|
| **Poses** | Still: the poses saved in your CharaStudio |
| **Animations** | In motion: the animations of your game, with the ones of your mods |
| **Loops** | Marks the animations that repeat, so that they go on without a jump |

### Poses: the character stays still

![The launcher: on the left the character for the pictures, on the right the folders of poses, all ticked](img/launcher-poses.jpg)

1. On the left, choose the character that will be in the picture of each pose. Click a folder to go in.
2. On the right, in **Pose folders**, tick the ones you want. They are the folders that you have in CharaStudio, with how many poses are in each one.
3. Press **Install**.

### Animations: the character moves

![The launcher: the groups of animations of the game, with how many there are in each one](img/launcher-animations.jpg)

1. Choose the character for the pictures, in the same screen as the poses, and press **Install**.
2. CharaStudio reads your animations, and the launcher shows them by group, with how many there are in each one. Tick the groups you want. The bottom of the window says how long they will take.
3. Press **Continue**. It records them and makes the library.

The launcher opens CharaStudio, or uses the one that you have open, and leaves it open at the end. If it is already open, its scene has to be empty: the launcher waits until you save yours.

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
