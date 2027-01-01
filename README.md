# KKBP Plus

> **A fork of [KKBP](https://github.com/kkbp-dev/kkbp), by the KKBP developers**, with [KKBridge](https://github.com/rintrint/KKBridge), by rintrint, and a launcher. It is not made or supported by them. [Credits](CREDITS.md)

Takes Koikatsu to Blender: whole CharaStudio scenes, characters, poses and animations, with a launcher that installs everything for you.

**Start here: [First steps](docs/first-steps.md)** · [Install](#install) · [Only one part](docs/downloads.md) · [Help](docs/help.md)

| Guides | |
|---|---|
| Whole scenes | [KKBridge](blender/kkbridge_blender/README.md) · [One export, many uses](blender/kkbridge_blender/README.md#one-export-many-uses) · [Looks for Cycles](blender/kkbridge_blender/README.md#six-looks-for-cycles) · [The Realistic look](docs/realistic-look.md) · [Make your own look](docs/manual-look.md) |
| Characters | [Import](docs/characters.md) · [Faces](docs/faces.md) · [Live physics](docs/physics.md) · [Sliders](docs/sliders.md) · [KK Print](docs/kk-print.md) |
| Clothes | [Step by step](docs/clothes-and-looks.md) · [Choose your coordinates in the launcher](docs/clothes-and-looks.md#your-coordinates-saved-once) · [Change the look](docs/clothes-and-looks.md#2-choose-the-look) · [Take off one part](docs/clothes-and-looks.md#take-off-one-part) · [Save it dressed](docs/clothes-and-looks.md#save-it-dressed) · [The hair of an outfit](docs/clothes-and-looks.md#the-hair-of-an-outfit) |
| Library | [Your characters](docs/characters.md#choose-them-in-the-launcher) · [Your outfits (coordinates)](docs/launcher.md#outfits) · [Poses](docs/poses-and-animations.md#poses-the-character-stays-still) · [Animations](docs/poses-and-animations.md#animations-the-character-moves) · [Maps](docs/maps.md) |
| Launcher | [The boxes](docs/launcher.md) · [Drop your cards on it](docs/launcher.md#drop-your-cards-on-the-window) · [Cards of Koikatsu Sunshine](docs/launcher.md#cards-of-koikatsu-sunshine) · [With CharaStudio and Blender open](docs/launcher.md#charastudio-and-blender-open) · [If something goes wrong](docs/launcher.md#if-something-goes-wrong-the-log) |
| In CharaStudio | [Studio Export](docs/studio-export.md) · [Studio Motion](docs/studio-motion.md) · [Partial Replace](docs/partial-replace.md) |

## KKBridge

**Your whole CharaStudio scene in Blender, with one button in each program.** The characters with their face, movement and physics, the scenery, the lights, the sky and the camera.

<a href="../../releases/latest/download/Blender-KKBridge.zip"><img src="docs/img/get-blender-kkbridge.png" height="31" alt="Download KKBridge for Blender"></a> <a href="../../releases/latest/download/CharaStudio-Studio-Motion.zip"><img src="docs/img/get-studio-motion.png" height="31" alt="Download Studio Motion for CharaStudio"></a> <a href="../../releases/latest/download/CharaStudio-KKBridge.zip"><img src="docs/img/get-studio-kkbridge.png" height="31" alt="Download KKBridge for CharaStudio"></a>

<a href="blender/kkbridge_blender/README.md"><img src="docs/img/kkbridge-hero.jpg" width="100%" alt="A CharaStudio scene opened in Blender with KKBridge"></a>

*A CharaStudio scene opened with KKBridge, with the Showcase look.*

### In motion

<a href="blender/kkbridge_blender/README.md#in-motion"><img src="docs/img/kkbridge-animation.webp" width="100%" alt="The same animation in CharaStudio, in Blender as in CharaStudio, and in Blender with the Showcase look"></a>

*The same animation three times: CharaStudio, Blender in Original mode, which copies it, and Blender with **Showcase**, which gives it real light. The face, the hair, the skirt with its ribbons and the scenery move the same. Nothing was animated or lit by hand in Blender.*

### On any character

<a href="blender/kkbridge_blender/README.md#characters-of-other-games"><img src="docs/img/kkbridge-other-characters.webp" width="100%" alt="Nagi and a mannequin of another origin doing the same dance"></a>

*The same dance on another Koikatsu character, and on one that is not from Koikatsu, face included.*

<a href="docs/clothes-and-looks.md"><img src="docs/img/kkbridge-clothes.jpg" width="100%" alt="A mannequin as it is, with a sweater and with a stage dress, in the same moment of a dance"></a>

*And the clothes too: drop an outfit of Koikatsu on a character and it wears it, while it dances. **[Step by step](docs/clothes-and-looks.md)***

<table>
<tr>
<td width="50%" valign="top"><a href="blender/kkbridge_blender/README.md#as-in-charastudio"><img src="docs/img/kkbridge-same.jpg" alt="As in CharaStudio"></a><br><b><a href="blender/kkbridge_blender/README.md#as-in-charastudio">As in CharaStudio</a></b><br>The same picture, half from each program. The materials, the lights and the camera effects are rebuilt in Blender from your own copy of the game.</td>
<td width="50%" valign="top"><a href="blender/kkbridge_blender/README.md#six-looks-for-cycles"><img src="docs/img/kkbridge-looks.jpg" alt="Six looks for Cycles"></a><br><b><a href="blender/kkbridge_blender/README.md#six-looks-for-cycles">Six looks for Cycles</a></b><br>Showcase, Reference, Anime, Artist, <a href="docs/realistic-look.md">Realistic</a> and <a href="docs/manual-look.md">Manual</a>: make your own look, part by part, and save it with a name.</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="blender/kkbridge_blender/README.md#a-whole-scene"><img src="docs/img/kkbridge-scene.jpg" alt="The whole scene"></a><br><b><a href="blender/kkbridge_blender/README.md#a-whole-scene">The whole scene</a></b><br>Map, items, lights, sky, glow, particles and the camera, with its movement and its focus.</td>
<td width="50%" valign="top"><a href="blender/kkbridge_blender/README.md#what-comes-with-each-character"><img src="docs/img/kkbridge-motion.jpg" alt="The characters, alive"></a><br><b><a href="blender/kkbridge_blender/README.md#what-comes-with-each-character">The characters, alive</a></b><br>The exact pose and face on every frame, the gaze, and the hair and the skirt as they moved in CharaStudio.</td>
</tr>
</table>

- **Choose by picture**: every scene, scenery and take that you exported, with its picture.
- **[Drag and drop](blender/kkbridge_blender/README.md#drag-and-drop)**: characters, outfits and scenes. Blender reads what is inside the picture, and asks which look and which outfits you want.
- **[Clothes on any character](docs/clothes-and-looks.md)**: drag an outfit of Koikatsu onto a character, of another game too, and it wears it, with the look you choose. Step by step.
- **[Characters of other games](blender/kkbridge_blender/README.md#characters-of-other-games)**: they follow the take too, face included, with the bones found on their own.

**[Everything about KKBridge](blender/kkbridge_blender/README.md)**

It is built on the original [KKBridge, by **rintrint**](https://github.com/rintrint/KKBridge), who made the export of the Timeline to VMD.

## Everything else

Each button downloads only that part, without the launcher: blue for Blender, pink for CharaStudio. **[What each one needs and where it goes](docs/downloads.md)**.

### In Blender

<table>
<tr>
<td width="25%" valign="top"><a href="docs/characters.md"><img src="docs/img/characters.jpg" alt="Characters"></a><br><b><a href="docs/characters.md">Characters</a></b><br>Your Koikatsu characters, chosen by picture, with joints, eyes and cloth like in the game and six looks for Cycles.<br><br><a href="../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="docs/img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a> <a href="../../releases/latest/download/CharaStudio-Studio-Export.zip"><img src="docs/img/get-studio-export.png" height="31" alt="Download Studio Export for CharaStudio"></a></td>
<td width="25%" valign="top"><a href="docs/faces.md"><img src="docs/img/faces.jpg" alt="150 faces"></a><br><b><a href="docs/faces.md">150 faces</a></b><br>Five faces for each of thirty emotions, with one click, and controls on the face to make your own.<br><br><a href="../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="docs/img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a></td>
<td width="25%" valign="top"><a href="docs/poses-and-animations.md"><img src="docs/img/poses.jpg" alt="Poses and animations"></a><br><b><a href="docs/poses-and-animations.md">Poses and animations</a></b><br>The ones of your own CharaStudio in the Asset Browser. Click to Play: one click, and the character moves.<br><br><a href="../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="docs/img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a> <a href="../../releases/latest/download/Blender-Click-to-Play.zip"><img src="docs/img/get-blender-click-to-play.png" height="31" alt="Download Click to Play for Blender"></a> <a href="../../releases/latest/download/CharaStudio-Studio-Poses.zip"><img src="docs/img/get-studio-poses.png" height="31" alt="Download Studio Poses for CharaStudio"></a></td>
<td width="25%" valign="top"><a href="docs/maps.md"><img src="docs/img/maps.jpg" alt="Maps"></a><br><b><a href="docs/maps.md">Maps</a></b><br>The maps of your own game in the Asset Browser. Drag one, and your character has a place to be.<br><br><a href="../../releases/latest/download/KKBP-Plus-x86_64.AppImage"><img src="docs/img/get-launcher.png" height="31" alt="Download the launcher for Linux"></a></td>
</tr>
<tr>
<td width="50%" colspan="2" valign="top"><a href="docs/clothes-and-looks.md"><img src="docs/img/clothes-wide.jpg" alt="Clothes"></a><br><b><a href="docs/clothes-and-looks.md">Clothes</a></b><br>Drop an outfit of your game on a character and it wears it: <b>from Koikatsu</b> or <b>from another game</b>. Take off only the skirt, the shoes or a tail, and go back when you want.<br><br><a href="../../releases/latest/download/Blender-KKBridge.zip"><img src="docs/img/get-blender-kkbridge.png" height="31" alt="Download KKBridge for Blender"></a> <a href="../../releases/latest/download/Blender-KK-Sliders.zip"><img src="docs/img/get-blender-kk-sliders.png" height="31" alt="Download KK Sliders for Blender"></a></td>
<td width="50%" colspan="2" valign="top"><a href="docs/sliders.md"><img src="docs/img/sliders.jpg" alt="Sliders"></a><br><b><a href="docs/sliders.md">Sliders</a></b><br>The face and body sliders of Koikatsu's character maker inside Blender, with Vibrancy to move the whole body in one go. They work on <b>your Koikatsu characters</b>, clothes and hair included, and on <b>characters of other games</b>. If a part breaks, you fix it with a click.<br><br><a href="../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="docs/img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a> <a href="../../releases/latest/download/Blender-KK-Sliders.zip"><img src="docs/img/get-blender-kk-sliders.png" height="31" alt="Download KK Sliders for Blender"></a></td>
</tr>
<tr>
<td width="50%" colspan="2" valign="top"><a href="docs/physics.md"><img src="docs/img/physics-wide.jpg" alt="Live physics"></a><br><b><a href="docs/physics.md">Live physics</a></b><br>Hair, skirt and body move while you play the animation, and the legs do not go through the skirt.<br><br><a href="../../releases/latest/download/Blender-KKBP-Plus.zip"><img src="docs/img/get-blender-kkbp-plus.png" height="31" alt="Download KKBP Plus for Blender"></a></td>
<td width="25%" valign="top"><a href="docs/realistic-look.md"><img src="docs/img/realistic.jpg" alt="The Realistic look"></a><br><b><a href="docs/realistic-look.md">The Realistic look</a></b><br>Skin, hair and cloth that take your light. What it is, which button, and how it is made.<br><br><a href="../../releases/latest/download/Blender-KKBridge.zip"><img src="docs/img/get-blender-kkbridge.png" height="31" alt="Download KKBridge for Blender"></a></td>
<td width="25%" valign="top"><a href="docs/kk-print.md"><img src="docs/img/kk-print.jpg" alt="KK Print"></a><br><b><a href="docs/kk-print.md">KK Print</a></b><br>A character as closed STL files for a 3D printer, whole or in pieces, in any pose.<br><br><a href="../../releases/latest/download/Blender-KK-Print.zip"><img src="docs/img/get-blender-kk-print.png" height="31" alt="Download KK Print for Blender"></a></td>
</tr>
</table>

### In CharaStudio

<table>
<tr>
<td width="33%" valign="top"><a href="docs/studio-export.md"><img src="docs/img/studio-export.jpg" alt="Studio Export"></a><br><b><a href="docs/studio-export.md">Studio Export</a></b><br>A PMX button: the selected character, as it is in Studio, ready for Blender.<br><br><a href="../../releases/latest/download/CharaStudio-Studio-Export.zip"><img src="docs/img/get-studio-export.png" height="31" alt="Download Studio Export for CharaStudio"></a></td>
<td width="33%" valign="top"><a href="docs/studio-motion.md"><img src="docs/img/studio-motion.jpg" alt="Studio Motion"></a><br><b><a href="docs/studio-motion.md">Studio Motion</a></b><br>EXPORT ALL takes the whole scene to Blender with one button. Also a single frame, or only the scenery.<br><br><a href="../../releases/latest/download/CharaStudio-Studio-Motion.zip"><img src="docs/img/get-studio-motion.png" height="31" alt="Download Studio Motion for CharaStudio"></a> <a href="../../releases/latest/download/CharaStudio-KKBridge.zip"><img src="docs/img/get-studio-kkbridge.png" height="31" alt="Download KKBridge for CharaStudio"></a></td>
<td width="33%" valign="top"><a href="docs/partial-replace.md"><img src="docs/img/partial-replace.jpg" alt="Partial Replace"></a><br><b><a href="docs/partial-replace.md">Partial Replace</a></b><br>Changes only the hair, the face, the body, the clothes or the accessories, taken from another card.<br><br><a href="../../releases/latest/download/CharaStudio-Partial-Replace.zip"><img src="docs/img/get-studio-partial-replace.png" height="31" alt="Download Partial Replace for CharaStudio"></a></td>
</tr>
</table>

## What you need

- Blender 5.2 or newer and the free **[MMD Tools](https://extensions.blender.org/add-ons/mmd-tools/)** add-on, which reads the model of each character. The launcher installs it if it is missing.
- Koikatsu with CharaStudio, BepInEx and KKBP Exporter 5.06. CharaStudio has to be open to export and to drop cards, and not for the rest: [when do I need it](docs/first-steps.md#when-do-i-need-charastudio).

## Install

<a href="docs/launcher.md"><img src="docs/img/launcher.jpg" width="720" alt="The boxes of the launcher"></a>

With the **[launcher](docs/launcher.md)** you tick what you want and it goes to its place, in Blender and in the game, with a backup of what was there.

- **A library from your own game**: [characters](docs/characters.md#choose-them-in-the-launcher), [outfits](docs/launcher.md#outfits), [poses and animations](docs/poses-and-animations.md) and [maps](docs/maps.md), chosen in the launcher and ready in Blender's Asset Browser.
- **[Drop your cards on it](docs/launcher.md#drop-your-cards-on-the-window)**: chara cards, outfits or whole folders. It looks inside each file, and converts the chara cards of Koikatsu Sunshine.
- **[Add more while you work](docs/launcher.md#charastudio-and-blender-open)**: once installed, the launcher uses the CharaStudio that you have open to make the library, and it appears in the Blender that you have open.

Everything is in the [latest release](../../releases/latest). The first time, close CharaStudio and Blender before you install. The original KKBP and this one cannot be on at the same time.

**Linux**

1. Download `KKBP-Plus-x86_64.AppImage` and allow it to run (`chmod +x`, or in the properties of the file).
2. Open it, choose the folder of your Koikatsu and your Blender, and tick what you want.
3. Press **Install**. What it replaces is copied to a backup first.

**By hand, or only one part** (the only way on Windows for now, where it has not been tried)

Each part has its own download: the add-ons go in Blender with **Install from Disk**, and the plugins are unzipped on the folder of the game. **[All the downloads, with what each one needs](docs/downloads.md)**.

## What is in each folder

| Folder | What it is |
|---|---|
| `launcher/` | The window where you tick what you want. It installs the parts in your Blender and your game, and makes an asset library with the poses, animations and maps of your own CharaStudio. |
| `blender/kkbp/` | The importer, a fork of [KKBP](https://gitgoon.dev/kkbp-dev/KKBP_Importer): characters chosen by picture, joints and eyes like in the game, live physics for hair, skirt and body, and controls for the face with 150 faces ready to use. |
| `blender/kkbridge_blender/` | [KKBridge](blender/kkbridge_blender/README.md): whole CharaStudio scenes, with their characters, movement, physics, scenery, lights and camera. |
| `blender/kk_sliders/` | KK Sliders: the face and body sliders of Koikatsu on characters of other games, with a way to fix by hand a part that breaks. |
| `blender/kk_print/` | KK Print: a character as closed STL files for a 3D printer. |
| `blender/charastudio_click_play.py` | Click to Play: one click on an animation of the library plays it on the character. |
| `app/` | How the AppImage is made. |
| `studio/` | [Five plugins](studio/README.md) for CharaStudio. |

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
