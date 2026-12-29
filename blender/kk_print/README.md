# KK Print: Koikatsu character to STL

![A character as an STL file, from the front, the back and close](../../docs/img/kk-print-large.jpg)

A Blender 5.2 add-on that turns a Koikatsu character into closed, printable STL files with one click.

## Use
1. Select the character (any mesh or its rig). KKBP imports are the ones tested.
2. 3D View > Sidebar (N) > **KK Print** > **Make STL**. It takes about 40-60 s and Blender does not respond meanwhile.
3. The files are in `KK Print/<character>/` next to the .blend, or in the folder you choose:
   - `<character>_full.stl`: the whole figure as one solid.
   - `pieces/`: skin, eyes, hair, each garment and the base, one STL each. They keep their position, so they fit together
     when loaded in one go (Bambu Studio: "load as a single object with multiple parts").

The scene is only read, never changed.

## What it takes care of
- Glasses: the lenses are left out, so the eyes can be seen, and the frame gets a thinner wall of its own (0.7 mm).
- Hair, skirt and loose cloth get a minimum wall (1.2 mm by default) that grows inwards, so the outline does not swell.
- The skirt, the sleeves and the space behind the hair are filled; the hem keeps a 3 mm recess.
- Eyes, lashes, brows and mouth are only a picture in the game; here they become relief.
- Skin and underwear are kept inside the clothes that cover them, so nothing pokes through (1.1).
- Any pose (1.2): the height is that of the standing character, so a seated figure keeps the same scale; the base reaches
  under the centre of gravity; bare skin that touches a garment because of the pose (a thigh on a sock) stays as it is.
- Any expression (1.2): open mouths, closed eyes, and KKBP's comic eyes (`> <`, hearts, spirals, tears, flames).
- Small planes with a fully transparent picture are left out (1.2).
- The body is sunk under the clothes, T pose arms are lowered, floating accessories are tied, and a round base is added.

## Limits
- Thin locks of hair that fly sideways are printable but fragile, and need supports.
- The pieces are exact cuts without assembly clearance.
- A character's pose is used as it is; only a T pose is changed. Library poses do not move the skirt, so a seated
  character's thighs go through it in the figure exactly as they do in the scene.

## Files
`character.py` reads the character, `surface.py` prepares walls, `figure.py` builds the solid, `face.py` makes the relief,
`parts.py` cuts the pieces, `volume.py` wraps Blender's SDF grid nodes, `check.py` has the closed-mesh test and a small slicer.
