# Manual: your own look

![Four looks made with Manual, on the same frame](img/manual-looks.jpg)

Manual is the sixth look of [KKBridge](../blender/kkbridge_blender/README.md#six-looks-for-cycles) for Cycles. You choose how each part of the character is drawn, which lamps light it and how the picture is finished. Then you **save it with a name** and use it on any character, in any file.

## Make one

1. **N → KKBridge**, choose **Cycles** and the look **Manual**. Its settings are under **Studio scenery**, and also behind the button **Settings of my look**, above **Open all**, to choose the look before you import. With a character that came only with KKBP, that button is in KKBP's panel.
2. In **Start from another style**, choose the one that is closest to what you want. It fills in everything, so you only change what you do not like.
3. Press **Apply style**.
4. Change what you want in the three tabs. The sliders move the picture at once. After a menu, a rim colour or **Hair shine**, press **Apply style** again.

![The three tabs of Manual: Character, Light and Picture](img/manual-panel.jpg)

## Save it

| To | Do this |
|---|---|
| **Save a look** | Press **Save**, write a name and accept |
| **Use it** | Choose it in the menu **My looks**. If the character already has Manual, it changes at once; if not, choose Manual and press **Apply style** |
| **Change it** | Choose it, move what you want and press **Save** with the same name |
| **Delete it** | Choose it and press **−** |

Your looks are in every file and stay when you close Blender. Each one also keeps the import options of the panel: scenery, physics, animations and Studio's filter. So a look is also your way of importing.

**Share it.** Each look is one small file with its name, in Blender's folder:

| System | Folder |
|---|---|
| Windows | `%APPDATA%\Blender Foundation\Blender\5.2\scripts\presets\kkbridge\looks` |
| Linux | `~/.config/blender/5.2/scripts/presets/kkbridge/looks` |

Copy the file to the same folder of the other computer, and it appears in **My looks**. It is a Python file, as all of Blender's presets: use only the ones of people you trust.

## Every setting

On the sliders of light and picture, 1 is what Showcase has.

### Character

| Setting | What it does |
|---|---|
| **Skin**, **Hair**, **Clothes**, **Eyes** | The style that draws each part: Showcase, Reference, Anime or [Realistic](realistic-look.md). The hair also has Artist, with a thin highlight in zigzag. The eyes do not have Reference |
| **Hair shine** | 0 is matte, 0.6 is as designed |
| **Blush** | The red of the cheeks and the nose. 0 takes it away |
| **Colour** | How strong the colours of the character are. 0 is black and white |
| **Brightness** | Of the character, not of its background |
| **Outline** | Width of the black line. 0 takes it away |

### Light

| Setting | What it does |
|---|---|
| **Lamps** | **Showcase**: key, fill and two rim lights. **Reference**: almost no fill and strong rims. **Night**: lowers the lights of the scene. **Scene only**: the lights of the scene and a soft one on the face |
| **From left**, **From right** | The side the main light comes from |
| **Key**, **Fill**, **Rim** | Power of the main light, of the one that opens the shadows, and of the ones at the edges |
| **Own rim colours** | Off, they come from the lights of your scene. On, you choose the two |

### Picture

| Setting | What it does |
|---|---|
| **Contrast** | Soft, Vivid or Strong |
| **Background blur** | The camera focuses on the eyes and blurs what is far. 0 is all sharp |
| **Bloom** | The halo around what is bright |
| **Vignette** | Darker corners |
| **Darker background** | 0 is as it is, 1 as in Reference |
| **Glowing items** | Light sticks, signs and screens. 1 is as in CharaStudio |

## The four looks of the picture

| Look | Start from | What was changed |
|---|---|---|
| **Paper sky** | Showcase | Hair: Artist. From right. Key 1.7, Fill 2, Bloom 1.2 |
| **Sticker** | Anime | Skin and Eyes: Showcase. From right. Contrast: Vivid. Outline 2.5, Brightness 1.1, Bloom 0 |
| **Stage at night** | Showcase | Lamps: Night. Key 1.2, Rim 2, Bloom 1.6. Own rim colours: blue and pink |
| **Cinema** | Reference | From right. Contrast: Strong. Key 1.3, Rim 2, Background blur 2, Vignette 2, Darker background 1.3. Own rim colours: cyan and orange |

[Back to the start](../README.md)
