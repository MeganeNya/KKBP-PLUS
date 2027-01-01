# KK Print

A character as closed STL files for a 3D printer, whole or in pieces, in any pose and with any face.

![Two characters in Blender and the STL of each one](img/print-compare.jpg)

*What there is in Blender, and the STL that comes out. The eyes, the brows and the mouth are only a picture in the game: here they become relief, also the > < eyes.*

**Without the launcher**: <a href="../../../releases/latest/download/Blender-KK-Print.zip"><img src="img/get-blender-kk-print.png" height="31" alt="Download KK Print for Blender"></a> [What it needs and where it goes](downloads.md).

## Use

![The panel of KK Print, with each option numbered and explained](img/panel-print.jpg)

1. Put the character in the pose and with the [face](faces.md) you want. With a skirt, turn on [live physics](physics.md) with **No clipping** first, so that the legs do not go through it.
2. Select it, open **N > KK Print** and press **Make STL**. It takes about a minute.
3. The files are in a `KK Print` folder next to your .blend file.

## Other poses

![Four poses as figures](img/print-poses.jpg)

The figure keeps its scale whatever the pose is, and the base goes under its centre of gravity so that it stands.

## In pieces

![A figure in pieces: hair, skin, eyes, each garment and the base](img/print-pieces.jpg)

One STL for each part: skin, eyes, hair, each garment and the base. They keep their place. In Bambu Studio or OrcaSlicer, open them all at once and say yes to loading them as one object with several parts, and give a colour to each one.

## Good to know

- The STL has no colour. The colours are given in the slicer, piece by piece.
- Thin locks of hair that fly to the sides can be printed, but they are fragile and need supports.
- The meshes were checked closed with software. We have not printed one yet: if you do, tell us how it went.

What it does inside is in [its own page](../blender/kk_print/README.md).

[Back to the start](../README.md)
