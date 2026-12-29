# KKBP Plus

Takes Koikatsu characters, poses and animations to Blender, with a launcher that installs everything for you.

## What is inside

| Folder | What it is |
|---|---|
| `launcher/` | The window where you tick what you want. It installs the parts in your Blender and your game, and makes an asset library with the poses and animations of your own CharaStudio. |
| `blender/kkbp/` | The importer, a fork of [KKBP](https://gitgoon.dev/kkbp-dev/KKBP_Importer): characters chosen by picture, joints and eyes like in the game, live physics for hair, skirt and body, and controls for the face. |
| `blender/kkbridge_blender/` | [KKBridge](blender/kkbridge_blender/README.md): whole CharaStudio scenes, with their characters, movement, physics, scenery, lights and camera. |
| `blender/kk_sliders/` | KK Sliders: the face and body sliders of Koikatsu on characters of other games, with a way to fix by hand a part that breaks. |
| `blender/kk_print/` | KK Print: a character as closed STL files for a 3D printer. |
| `blender/charastudio_click_play.py` | Click to Play: one click on an animation of the library plays it on the character. |
| `app/` | How the AppImage is made. |
| `studio/` | [Six plugins](studio/README.md) for CharaStudio. |

## What you need

- Blender 4.5 or newer (made on 5.2) and the MMD Tools add-on. The launcher installs MMD Tools if it is missing.
- Koikatsu with CharaStudio, BepInEx and KKBP Exporter 5.06.
- Python 3.12 or newer to run the launcher from here. With `pip install pywebview` it has its own window; without it, it opens in the browser.

## Use

```sh
python3 tools/make_release.py "/path/to/Koikatsu"      # makes the parts in dist/
python3 launcher/launcher.py
```

`app/make_appimage.sh` packs the launcher and its parts in one file, `KKBP-Plus-x86_64.AppImage`, that opens on any Linux with glibc 2.35 or newer (Ubuntu 22.04, Fedora 36) without installing anything. It needs podman or docker.

When there is a newer release, the launcher says so when it opens, with what is new, and updates what you have if you want. Nothing is updated on its own.

To install by hand, drag `kkbp-….zip` from `dist/` into Blender, and unzip the `KKBP.….zip` files on the game's folder. The original KKBP and this one cannot be on at the same time.

## State

Made and used on Linux, with the game running on Wine. It has not been tried on Windows yet.

The physics is our own code, written to behave like the game's. The tables of the sliders are not here because they belong to the game: the plugins of this repository read them from your own copy, KKBP gets them with each character you export and KK Sliders the first time you open CharaStudio. In the same way, KKBridge reads the shaders from the files of your game each time it makes a material. The expressions are read from your own character when you export it with the plugins of this repository; with only KKBP Exporter some mouths do not open as they should.

MIT License. [Credits](CREDITS.md).
