# Help

Look for what happens to you. If it is not here, [open an issue](../../../issues) with what you did, what Blender or CharaStudio said, and your versions. If it happened in the launcher, add [its log](launcher.md#if-something-goes-wrong-the-log).

## Installing

| What happens | Why | What to do |
|---|---|---|
| There is no KKBP or KKBridge tab | The sidebar is closed, or the add-on is off | Press **N** on the 3D view. If the tabs are not there, enable them in **Edit > Preferences > Add-ons** |
| KKBP gives errors when it is enabled | The original KKBP is also on | Turn the original off |
| *MMD Tools is not installed* or *is missing* when I import | It is the add-on that reads the model of the character | Install **[MMD Tools](https://extensions.blender.org/add-ons/mmd-tools/)** from **Edit > Preferences > Get Extensions**. The characters that were already in your files do not need it |
| The launcher says *It could not finish* | It is written under it | Press **Open the log**. [What to do with it](launcher.md#if-something-goes-wrong-the-log) |
| I do not see the library in Blender | The Asset Browser is looking at another library, or Blender has an older KKBP | Choose **KKBP Plus** in the list of libraries of the Asset Browser. If it is not there, close Blender and open it again |
| The buttons are not in CharaStudio | The plugins are in another folder, or CharaStudio was open while they were installed | Close CharaStudio and install again. The DLLs go in `BepInEx/plugins` |
| KKBridge does not find the game | It is not in a usual folder | Set `KKBP_GAME` to the folder where `CharaStudio.exe` is. Without it the materials get a general look |

## Exporting from CharaStudio

| What happens | Why | What to do |
|---|---|---|
| The export stops | Something of the character could not be read | Read `EXPORT_ERROR.txt` in its folder: it says what |
| The scene comes to Blender but nobody moves | The movement is taken from the Timeline | Install the Timeline plugin, and check that the scene moves when you press play there |
| The character comes out with a pose | **Freeze Current Pose** was on | Turn it off and export again |

## Bringing it to Blender

| What happens | Why | What to do |
|---|---|---|
| Blender does not answer for a while | It is making the character | Wait. A character takes from half a minute to a few minutes |
| Another Blender opens on its own | **Add another KKBP character** and **Open all** prepare each character there | It closes on its own. Do not touch it |
| *This export does not have the sliders of your game* | It was exported without the Studio plugins of this repository | Install them, export the character again and import it |
| A mouth or an eye does not open as in the game | The export was made only with KKBP Exporter | The same: export again with the plugins installed |
| The colours are paler than in the game | They are without the colour filter of the game | **KKBP Extras > As in the game > Colours** |
| I drop a card and only a picture comes | The file has no metadata: an app compressed it when it was sent | Use the original file of the card |
| *CharaStudio does not answer* when I drop a card | CharaStudio exports the card, and it is closed | Open it, on any scene, and drop the card again |

## Animation and physics

| What happens | Why | What to do |
|---|---|---|
| The skirt goes through the legs | The physics is **As in CharaStudio**, where it also happens | Choose [**No clipping**](physics.md#three-ways) |
| The arms go into the body or the skirt | The animation was made for another body | Turn on [**The arms too**](physics.md#the-arms) |
| It plays slowly | The physics is calculated on every frame | Press **Bake**. While you work, **Outline while playing: Off** and **Low poly in the viewport** also help |
| The render moves differently from what I saw | Live physics depends on the frames it passes through | Press **Bake** before a render |
| The physics is wrong after changing the animation or the body | What was baked is from before | Press **Bake** again |

## Faces and look

| What happens | Why | What to do |
|---|---|---|
| The faces do nothing | The character has no face control yet | Press **Add face control**, in **KKBP Extras** |
| I do not see the sliders beside the head | They are in a hidden layer so that they do not get in the way | Select the rig and, in Pose Mode, turn on **Face values** in **N > Item > Rig Layers** |
| I do not know how to put the Showcase look | It is a button of KKBridge | [Step by step](clothes-and-looks.md#2-choose-the-look) |
| I want to take off only the skirt, or the shoes | The outfit comes in one piece | Press **Split into parts**: [take off one part](clothes-and-looks.md#take-off-one-part) |
| Skin comes through the clothes, or there are holes | The body is very different, or the pose is extreme | Click it with **Fix by hand**: [how](clothes-and-looks.md#fix-holes-and-skin-that-comes-through) |
| An outfit of the library asks for CharaStudio | It is only its card, or Blender was open when you updated | [Save it in 3D](clothes-and-looks.md#your-coordinates-saved-once), or open Blender again |
| The new clothes do not look like the character | It had no look, or it had another one | Choose one and press **Apply style**: [which look do the clothes take?](clothes-and-looks.md#which-look-do-the-clothes-take) |
| The Showcase look lost its lights when I moved the camera | They are placed from the camera | Press **Apply style** again |
| Cycles is very slow | It is rendering with the processor | **Edit > Preferences > System > Cycles Render Devices**, and choose your graphics card |

[Back to the start](../README.md)
