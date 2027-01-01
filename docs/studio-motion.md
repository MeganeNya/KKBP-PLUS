# Studio Motion

A CharaStudio plugin that records what Studio plays and takes it to Blender. Its buttons are in the panel of KKBridge.

![The KKBridge panel in CharaStudio, with its buttons numbered](img/studio-motion-panel.jpg)

> **Export Timeline to VMD** is the work of **[rintrint](https://github.com/rintrint/KKBridge)**, the author of the original **KKBridge**. The movement of all the other buttons is built on it, with our capture of the bones and the face added. Thank you.

**Without the launcher**: <a href="../../../releases/latest/download/CharaStudio-Studio-Motion.zip"><img src="img/get-studio-motion.png" height="31" alt="Download Studio Motion for CharaStudio"></a> <a href="../../../releases/latest/download/CharaStudio-KKBridge.zip"><img src="img/get-studio-kkbridge.png" height="31" alt="Download KKBridge for CharaStudio"></a> [What it needs and where it goes](downloads.md).

## Use

1. Open your scene in CharaStudio and wait until the map is there.
2. Press **KKBr** and then **EXPORT ALL**. It plays the animation once while it records.
3. In Blender, **N > KKBridge**, choose the scene by its picture and press **Open all**. The rest is in the page of [KKBridge](../blender/kkbridge_blender/README.md).

For many scenes at once, or without opening them yourself, use [**Scenes**](launcher.md#scenes) of the launcher.

## Which button

| I want | Button | In Blender |
|---|---|---|
| Everything | **EXPORT ALL** | **Open all** |
| Only the scenery and its lights | **EXPORT SCENE** | **Choose the scenery by its picture** |
| Only the picture on the screen: pose, face and camera | **EXPORT FRAME** | **Choose the take by its picture** |
| The hair and the clothes exactly as they moved | **EXPORT PHYSICS** | **KKBP Extras > Import capture (.kkmotion)** |
| The dance for MikuMikuDance or another program | **Export Timeline to VMD** | |

With what **EXPORT ALL** wrote you can also bring only a part. You do not need to export again.

It needs the Timeline plugin.

Files: `KKBP.StudioMotion.dll` and `KKBridge/KKBridge.dll`. Source: [motion](../studio/motion) and [bridge](../studio/bridge).

[Back to the start](../README.md)
