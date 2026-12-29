# KKBP, community fork

Imports Koikatsu characters into Blender. This is KKBP 9.6.0 with the parts below added. It reads the exports of the KKBP Exporter 5.06, so characters you already exported keep working.

It installs as `kkbp`, **in place of** the original KKBP. The two cannot be on at the same time.

## What it adds

**Like in the game** (three buttons, on by default for new characters)
- **Joints**: elbows, knees, shoulders, hips and wrists keep their volume when they bend, with the game's own rules.
- **Eyes**: they open as much as in the game, not more.
- **Skin under each outfit**: the body hides under the clothes that are showing, and changes with the outfit.

**Imports that used to fail**
- Cards without a name, and clothes made only of invisible parts.
- Exports without a body or left half done say so at once, instead of failing after minutes.
- Exports with a photo of the scene inside the textures (broken faces): the face, the eyes and whatever has its original texture are made again.

**Tools**
- Characters chosen by picture, and several characters in one file.
- **Edit character**: the sliders of the game's maker, inside Blender.
- Live physics for hair, skirt and body, with collision against the body.
- Face control with a library of expressions.
- Styles for Cycles (needs the KKBridge add-on).

## Install

1. Blender 4.5 or newer (made and tested on 5.2). Install and enable **MMD Tools**.
2. Remove the original KKBP if you have it.
3. Drag `kkbp-9.8.0.zip` into Blender.

## Credits

Made by the KKBP developers; this fork only adds to their work. See [NOTICE.md](NOTICE.md). MIT License, the same as KKBP.
