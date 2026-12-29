# KKBP Plus

Takes Koikatsu characters, poses and animations to Blender, with a launcher that installs everything for you.

## What is inside

| Folder | What it is |
|---|---|
| `launcher/` | The window where you tick what you want. It installs the parts in your Blender and your game, and makes an asset library with the poses and animations of your own CharaStudio. |
| `blender/kkbp/` | The importer, a fork of [KKBP](https://gitgoon.dev/kkbp-dev/KKBP_Importer): characters chosen by picture, joints and eyes like in the game, live physics for hair, skirt and body, and controls for the face with 150 faces ready to use. |
| `blender/kkbridge_blender/` | [KKBridge](blender/kkbridge_blender/README.md): whole CharaStudio scenes, with their characters, movement, physics, scenery, lights and camera. |
| `blender/kk_sliders/` | KK Sliders: the face and body sliders of Koikatsu on characters of other games, with a way to fix by hand a part that breaks. |
| `blender/kk_print/` | KK Print: a character as closed STL files for a 3D printer. |
| `blender/charastudio_click_play.py` | Click to Play: one click on an animation of the library plays it on the character. |
| `app/` | How the AppImage is made. |
| `studio/` | [Six plugins](studio/README.md) for CharaStudio. |

## What you need

- Blender 5.2 or newer and the MMD Tools add-on. The launcher installs MMD Tools if it is missing.
- Koikatsu with CharaStudio, BepInEx and KKBP Exporter 5.06.

## Install

Everything is in the [latest release](../../releases/latest). Close CharaStudio and Blender first. The original KKBP and this one cannot be on at the same time.

**Linux**

1. Download `KKBP-Plus-x86_64.AppImage` and allow it to run (`chmod +x`, or in the properties of the file).
2. Open it, choose the folder of your Koikatsu and your Blender, and tick what you want.
3. Press **Install**. What it replaces is copied to a backup first.

**By hand** (the only way on Windows for now, where it has not been tried)

1. In Blender, install **MMD Tools** from **Edit > Preferences > Get Extensions**.
2. In **Edit > Preferences > Add-ons > Install from Disk**, choose `kkbp-….zip`, and any of `charastudio_click_play-….zip`, `kkbridge_blender-….zip`, `kk_sliders-….zip` and `kk_print-….zip`. Enable them.
3. Unzip the `KKBP.….zip` files, and `KKBridge-….zip` for whole scenes, on the folder of the game, where `CharaStudio.exe` is.

## Make it from the source

It needs Python 3.12 or newer. With `pip install pywebview` the launcher has its own window; without it, it opens in the browser.

```sh
python3 tools/make_release.py "/path/to/Koikatsu"      # makes the parts in dist/
python3 launcher/launcher.py --source dist              # without --source, it downloads the parts of the latest release
```

`app/make_appimage.sh` packs the launcher and its parts in one file, `KKBP-Plus-x86_64.AppImage`, that opens on any Linux with glibc 2.35 or newer (Ubuntu 22.04, Fedora 36) without installing anything. It needs podman or docker.

When there is a newer release, the launcher says so when it opens, with what is new, and updates what you have if you want. Nothing is updated on its own.

## State

Made and used on Linux, with the game running on Wine. It has not been tried on Windows yet.

The physics is our own code, written to behave like the game's. The tables of the sliders are not here because they belong to the game: the plugins of this repository read them from your own copy, KKBP gets them with each character you export and KK Sliders the first time you open CharaStudio. In the same way, KKBridge reads the shaders from the files of your game each time it makes a material. The expressions are read from your own character when you export it with the plugins of this repository; with only KKBP Exporter some mouths do not open as they should.

MIT License. [Credits](CREDITS.md).
