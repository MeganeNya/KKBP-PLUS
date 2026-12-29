# Studio Motion

A CharaStudio plugin that records what Studio plays and takes it to Blender. Its buttons are in the panel of KKBridge.

| Button | What it exports |
|---|---|
| **EXPORT ALL** | The whole scene: scenery, lights, camera, the movement, face and physics of each character, and their models |
| **EXPORT SCENE** | Only the scenery and its lights |
| **EXPORT FRAME** | Only what is on the screen at that moment: the pose and the face of each character, and the camera |
| **EXPORT PHYSICS** | The exact movement of the selected character, with its hair and clothes |

## Use

1. Open your scene in CharaStudio and wait until the map is there.
2. Press **EXPORT ALL**. It plays the animation once while it records.
3. In Blender, **N → KKBridge**, choose the scene by its picture and press **Open all**. The rest is in the page of [KKBridge](../blender/kkbridge_blender/README.md).

The movement comes from [rintrint's KKBridge](https://github.com/rintrint/KKBridge), which is in this repository with our capture of the bones and the face added. It needs the Timeline plugin.

Files: `KKBP.StudioMotion.dll` and `KKBridge/KKBridge.dll`. Source: [motion](../studio/motion) and [bridge](../studio/bridge).

[Back to the start](../README.md)
