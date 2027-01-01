# Maps

![Four maps of the game in Blender: the library, the park, the pool and the rear garden](img/maps-large.jpg)

The maps of **your own** CharaStudio as a library in Blender's Asset Browser, with a picture of each one, to put behind any character. None of them come in this repository: they are read from your game, with the mods you have.

The library is made by the launcher: <a href="../../../releases/latest/download/KKBP-Plus-x86_64.AppImage"><img src="img/get-launcher.png" height="31" alt="Download the launcher for Linux"></a>

## Maps or KKBridge?

There are two ways to bring scenery to Blender, and you can have both:

| | Maps | [KKBridge](../blender/kkbridge_blender/README.md) |
|---|---|---|
| What comes | Maps, one by one, as they are in the game | Your whole scene: the map with the items you placed, the characters, the movement and the camera |
| What you do in CharaStudio | Nothing. The launcher opens it, and you tick the maps | You make the scene and press EXPORT ALL |
| In Blender | You drag a map from the Asset Browser | You choose the scene by its picture |
| Light and colour | The light of the map | Also Studio's lights and the effects of its camera |
| Render | Eevee | Eevee or Cycles, with six looks |
| Good for | A place for a character, a pose or an animation | The same picture as in CharaStudio |

## Make the library

**1.** In the [launcher](launcher.md), tick **Maps** and choose the folder of the library.

![The box Maps of the launcher, ticked](img/launcher-boxes-maps.jpg)

**2.** The launcher opens CharaStudio, or uses the one that you have open with an empty scene, and shows you your maps in folders. The maps of the game are in one, and the ones of your mods in another for each author.

![The launcher: the folders of the maps, one for the game and one for each author of mods](img/launcher-maps.jpg)

**3.** Click a folder to go in, and tick the maps you want by their picture. You can also write a name in **Search**. The bottom of the window says how long they will take and how much disk: about 60 MB each one.

![The launcher: the maps of the game with their pictures, three of them ticked](img/launcher-maps-folder.jpg)

**4.** Press **Continue**. It takes them out one by one and makes the library. CharaStudio stays open. The ones that you already have are not made again.

The pictures are the ones that the game or its mod has of each map. A few mods bring none: those have a drawing of a house.

## Use

1. Open an **Asset Browser**, choose the library **KKBP Plus** and its catalog **Maps**.
2. Double-click a map, or drag it to the scene. It goes to the place it has in the game, with its centre at the centre of the scene.

Each map is a `.blend` file with its textures inside. To use it you do not need any add-on, but without [KKBridge](../blender/kkbridge_blender/README.md) the double click does not work: drag it, and press **Alt + G** to take it to its place.

Some maps of the game have no floor at their centre. In those, move your character to where there is one.

[Back to the start](../README.md)
