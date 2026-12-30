# KKBridge

Your whole CharaStudio scene in Blender: the characters with [KKBP](../../docs/characters.md), their movement, faces and physics, the scenery, the lights and the camera.

![A CharaStudio scene opened in Blender with KKBridge](../../docs/img/kkbridge-hero.jpg)

## A whole scene

1. In CharaStudio, open your scene, wait until the map is there and press **EXPORT ALL**, in the KKBridge panel. It plays the animation once while it records. The scene goes to `BepInEx/plugins/KKBridge/out`.
2. In Blender, open **N → KKBridge**, press **Choose a scene by its picture** and choose yours.
3. Choose **Eevee** or **Cycles** and the look, and press **Open all**.

It brings the map, the items, the lights and their beams, the sky, the particles as they were at that moment, and the camera with its movement and its focus. Three scenes, in both programs:

![A concert in the snow, in CharaStudio and in Blender](../../docs/img/kkbridge-encore.jpg)

![A paper rainbow, in CharaStudio and in Blender](../../docs/img/kkbridge-rainbow.jpg)

![Inside a washing machine, in CharaStudio and in Blender](../../docs/img/kkbridge-bubbles.jpg)

There is a button for each part too, always with pictures:

| Button | What it brings |
|---|---|
| **Choose a scene by its picture** | Everything that EXPORT ALL wrote |
| **Choose the scenery by its picture** | Only the map, the items, the lights and the camera |
| **Choose the Timeline by its picture** | The movement of every character of the scene, on the ones of the file with the same name |
| **Choose the take by its picture** | The movement of one character, on the one that is selected |

**F12 view** shows in the 3D view the same picture that the render gives.

## In motion

![The same animation in CharaStudio, in Blender in Original mode and in Blender with Showcase](../../docs/img/kkbridge-animation.webp)

| | |
|---|---|
| **CharaStudio** | The animation as the game draws it |
| **Blender, Original** | The same picture in EEVEE. For a scene that has to look like the game |
| **Blender, Showcase** | The same movement in Cycles, with real light: soft shadows of the sun and the rainbow on the clouds, volume in the hair and the dress, and the background out of focus |

Both come out of **Open all** as they are, without touching anything. Showcase in large:

![The animation with the Showcase look](../../docs/img/kkbridge-showcase.webp)

What moves, in the three:

| What moves | Where it comes from |
|---|---|
| Body and face | The pose, the expression, the blink and the mouth of every frame |
| Hair, skirt and ribbons | The game's own physics, recorded while EXPORT ALL played the animation |
| The scenery | Every item that Timeline moves, turns or scales, and also the lights, the colours and the camera |

## What comes with each character

- The exact pose of the game on every frame, without passing through another skeleton.
- The face as it was: expressions, KKPE's sliders, gaze, blush, comic eyes, and the stars and hearts inside the iris.
- The hair, the skirt and the body as they moved in CharaStudio, with its real physics. You can also turn on [live physics](../../docs/physics.md) instead.
- The outfit it was wearing and the items in its hands.

## As in CharaStudio

![The same picture, the left half from CharaStudio and the right half from Blender](../../docs/img/kkbridge-same.jpg)

| Mode | What it does |
|---|---|
| **Original** | Each material as CharaStudio draws it, with its lights, its outline and its camera effects. In EEVEE |
| **Enhanced** | The same scene with Blender's own light, in EEVEE |
| **Cycles** | Ray tracing, with the six looks below |

It is not the same pixel by pixel: soft shadows, blur and overlapping lights are close, not equal. The eyebrows show over the fringe, as in the game.

## Six looks for Cycles

![The same character with the six looks](../../docs/img/kkbridge-looks-large.jpg)

| Look | What it is |
|---|---|
| **Showcase** | A finished illustration: key and rim lights in the colours of the scene, satin skin, glow and focus |
| **Reference** | Showcase with a darker background, a cold and a warm rim light and lavender shadows, so that the character stands out |
| **Anime** | Drawn skin, hair, clothes and eyes, with CharaStudio's black ink. The closest to the game |
| **Artist** | Anime with a thin highlight drawn in the hair and strong rims |
| **PBR** | Physical materials without outline, for your own light |
| **[Manual](../../docs/manual-look.md)** | Yours: the material of each part, the lamps and the finish, saved with a name |

They also work on a character imported only with KKBP. The lights are placed from the camera: after moving it, press **Apply style** again.

### Make your own look

![Four looks made with Manual](../../docs/img/manual-looks.jpg)

1. Choose **Manual**, and in **Start from another style** the look that is closest to what you want.
2. Change the parts, the lamps and the picture.
3. Press **Save** and give it a name. It stays in the menu **My looks**, in every file.

**[Every setting of Manual, and how to save and share your looks](../../docs/manual-look.md)**

## Drag and drop

Drop a picture on the 3D view:

| Picture | What comes |
|---|---|
| A character card | The character. CharaStudio has to be open: it exports the card on its own, and your scene does not change |
| A picture of the characters or scenes you already exported | That character, or a menu: everything, one character, only the scenery or only the movement |
| Any other | What Blender always does with it |

A character that comes from a card lives only in your .blend file. What was made to bring it is deleted when you close Blender, unless you press **Save on PC**.

## Characters of other games

The take also goes on a character that is not from Koikatsu, with its face.

1. Select the character. **N → KKBridge** shows **Take on** with its name.
2. Choose the take and press **Apply take**.

It finds the bones on its own: Rigify, Auto-Rig Pro, Daz, Character Creator, Mixamo, Unreal, Source, VRM, MikuMikuDance and others, and by the shape of the body when the names say nothing. For the face it knows ARKit, Daz, Character Creator, MetaHuman, VRoid, VRChat and MMD, and what it does not find can be set by hand in a table. **Remove take** leaves the character as it was.

## The game's shaders come from your game

This add-on has no shaders or tables of Koikatsu. In Original mode it opens the files of your own copy (`game_bundle.py`), follows the program of each shader (`game_program.py`) and makes the material's nodes from it (`game_shaders.py`). It finds the game on its own through Steam, Lutris or the usual folders; if it does not, set `KKBP_GAME` to its folder. Without the game those materials get a general toon look.

`tests/test_game_shaders.py` compares the nodes with the programs, point by point.

xukmi's shaders are made from [their source](https://github.com/xukmi/KKShadersPlus) (MIT). The shaders of other mods get a general look from the names of their properties, and the screen effects of mods (blur plates, fog, most of xukmi's FX) are left out: the panel says which ones. The depth of field of xukmi's items (DOF and DOFBokeh) does work, in the three looks, with the values of their sliders.

In Original mode, two of the game's materials (`main_StandardMDK_studio` and `main_emblem`) also take the lights that come after the main one, as in CharaStudio, and tell apart the shadows of up to three suns.
