# The launcher

![The boxes of the launcher](img/launcher-large.jpg)

One window that puts everything in its place, in your Blender and in your game.

1. Choose the folder of your Koikatsu and your Blender. It looks for them on its own first.
2. Tick what you want, or **Select all**. Nothing is ticked at first. It says what you already have, what is old and what is missing.
3. Press **Install**. What it replaces is copied to a backup first.

[Characters](#characters) · [Outfits](#outfits) · [Poses and animations](poses-and-animations.md) · [Maps](maps.md) · [Drop your cards on the window](#drop-your-cards-on-the-window) · [Put them in your scene](#put-them-in-your-scene) · [CharaStudio and Blender open](#charastudio-and-blender-open) · [The log](#if-something-goes-wrong-the-log)

When there is a newer release it says so, with what is new, and updates what you have only if you want.

The AppImage brings the parts inside, so it also installs without internet. [MMD Tools](https://extensions.blender.org/add-ons/mmd-tools/), if you do not have it, does need it.

| Box | What it installs |
|---|---|
| KKBP Plus | [The importer](characters.md), Click to Play, [Studio Export](studio-export.md), [Studio Motion](studio-motion.md) and Studio Poses |
| KKBridge | [Whole scenes](../blender/kkbridge_blender/README.md), in Blender and in CharaStudio |
| Characters | Several of your characters, chosen by their card, in Blender's asset library: [which outfits they bring](#characters) |
| Outfits | Your coordinates, the clothes saved in your Koikatsu, [in the asset library](#outfits) with their picture. [Drag one onto a character](../blender/kkbridge_blender/README.md#clothes-on-any-character) |
| Poses, Animations, Loops | [The library](poses-and-animations.md) with what your game has |
| Maps | [The maps](maps.md) of your game, as a library |
| KK Sliders | [Sliders for characters of other games](../blender/kk_sliders/README.md) |
| KK Print | [STL files for a 3D printer](kk-print.md) |
| CharaStudio Tools | For CharaStudio, not for Blender. For now it is one tool: [Partial Replace](partial-replace.md), which changes only the hair, the face, the body, the clothes or the accessories of a character |

Before you start, the bottom of the window tells you around how long it will take and how much disk: for characters, outfits, animations and maps.

## Characters

![The launcher: your chara cards with their pictures and their folders, and what goes in the library](img/launcher-people.jpg)

With **Characters** ticked, the next screen shows your cards, in the folders you have them in. Click a folder to go in. Choose one card or many, and what goes in the library:

| What goes in the library | How long | When you drag one to your scene |
|---|---|---|
| **The characters** | CharaStudio makes them now, around two minutes each | It is there in seconds, with CharaStudio closed |
| **Only their cards** | Less than a minute for 600 cards, without CharaStudio | It is the same as [dropping the card](../blender/kkbridge_blender/README.md#drag-and-drop): CharaStudio has to be open, it takes around two minutes, and Blender asks for the look |

**Only their cards** is a good way to have your whole chara folder in Blender. It takes very little disk.

With **The characters**, choose also which outfits they bring:

| Outfits | What comes |
|---|---|
| **The one they wear** | The outfit of the picture on the card |
| **All** | Every outfit of the card. If two are the same, it comes once |
| **Choose** | The ones you tick, one or several: only school and swimsuit, for example |

All of them come in one character, and in Blender you [change from one to another](../blender/kkbridge_blender/README.md#several-characters-at-once). CharaStudio has to be open while they are made: [the launcher uses the one that you have open, or opens it](#charastudio-and-blender-open). If the game itself is open, close it first: some mods do not let the two work at the same time.

## Outfits

![The launcher: your outfits with their pictures and their folders, in 3D or only their cards, and the hair of the outfit](img/launcher-outfits.jpg)

**Outfits** shows your coordinates, the clothes saved in `UserData/coordinate`, also with their pictures and folders. Nothing is ticked at first: tick the ones you want, or **All**. Then choose what goes in the library:

| What goes in the library | How long | When you drag one onto a character |
|---|---|---|
| **The clothes, in 3D** | CharaStudio makes them now, around two minutes each and 25 MB of disk | They wear it in seconds, with CharaStudio closed |
| **Only their cards** | A few seconds, without CharaStudio | CharaStudio has to be open, and it takes around a minute |

Each outfit is saved once, and it takes the body of whoever wears it. Some bring hair: choose **Like the character**, and it takes the colours of their hair, or **Original**. You can [change it later in Blender](clothes-and-looks.md#the-hair-of-an-outfit).

## Drop your cards on the window

![The launcher while a folder is dragged over it, and after dropping it: 3 chara cards, 2 of Koikatsu Sunshine and 3 outfits, and what was left out](img/launcher-drop.jpg)

You do not have to look for them one by one. Drag chara cards, outfits or a whole folder from your file manager to the launcher, all mixed if you want. It looks inside each file and says what it is:

| It finds | What happens |
|---|---|
| Chara cards and outfits | They are ticked, and you go to the screen where you choose how to make them |
| Scenes of CharaStudio | Left out. They go to Blender with [EXPORT ALL](studio-motion.md) |
| Chara cards of Koikatsu Sunshine | The launcher makes [a copy for the first Koikatsu](#cards-of-koikatsu-sunshine) and ticks it |
| Cards of other games | Left out: this game cannot read them |
| Pictures without a card | Left out. Some websites take the card out of the picture: download the original file |

The ones that your Koikatsu does not have are copied to it, in a folder called `KKBP Plus` inside `UserData/chara` or `UserData/coordinate`. Your own files stay where they are, and a card that you already have is not copied twice.

### Cards of Koikatsu Sunshine

Koikatsu cannot read the chara cards of Koikatsu Sunshine, even if the file has a name like the others. Drop one on the launcher and it makes a converted copy, with its face, its body, its hair and its outfits. The original file does not change.

The copy comes without the items that only Sunshine has, and without the mods that you have not installed. If Koikatsu does not have the personality of the character, the copy gets another one, which makes no difference in Blender.

## Put them in your scene

In Blender, open an **Asset Browser** and choose the library **KKBP Plus**. Then drag, or double-click:

| Double click on | Where it goes |
|---|---|
| A character | To the 3D cursor. It is in the centre until you move it |
| A map | To its place in the game, also when you drag it |
| An outfit | On the character that is selected |

## CharaStudio and Blender open

You do not have to close anything to make characters, outfits, poses, animations or maps.

![The launcher at the end: everything is ready, the library is in the Blender that was open, with Close and Make more](img/launcher-end.jpg)

| What is open | What the launcher does |
|---|---|
| **CharaStudio** | It says **It is already open** and uses it. For characters it can have any scene, and it stays as it was. For poses, animations and maps the scene has to be empty |
| **Blender** | The library **KKBP Plus** appears in its Asset Browser on its own, in a second or two |
| **Blender, asking CharaStudio for something too** | They take turns: the second one waits, says so, and goes on by itself |
| Nothing | It opens CharaStudio for you, if it knows how, or waits until you open it |

At the end CharaStudio stays open. Press **Make more** to go back to the boxes and take out more things, or **Close**.

Only new **plugins** need CharaStudio closed, because it reads them when it starts. The launcher tells you, waits, and goes on by itself when you close it.

## If something goes wrong: the log

![The launcher with an error, and its button Open the log](img/launcher-log.jpg)

Everything that the launcher does is written in a text file, with the error and the last lines of Blender and CharaStudio. Press **Open the log** under the error, or **Log** on the first screen, and the folder opens:

| | Folder |
|---|---|
| Linux | `~/.config/kkbp-plus/logs` |
| Windows | `%APPDATA%\KKBP Plus\logs` |

There is one file each time that you open the launcher, and the last ten stay. Your user name is taken out of the paths. Send the newest one when you [open an issue](../../../issues).

[Back to the start](../README.md)
