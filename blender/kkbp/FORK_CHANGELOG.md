# Changes of the fork

## 9.8.3

### Changed
- An import opens and saves each texture of the clothes once. It was three times, and with the same result.
- An outfit for the KKBridge library leaves out the expressions of the face, which nobody sees there: about half the time.

## 9.8.2

### Added
- The library that the KKBP Plus launcher makes is added to the Blender that is open, without closing it.

## 9.8.1

### Added
- «Split into parts»: the skirt, the shoes or an accessory of an outfit can be taken off and put back.
- The looks for Cycles have clearer names: «Realistic» (it was PBR) and «Drawn, as in the game».

### Fixed
- Without clothes, or without the top, the body is whole again: the skin that was hidden under them comes back.
- Clothes of mods with very long material names came out black.
- Wigs whose picture is half see-through from end to end come solid, as the game draws them.

## 9.8.0

The best of the official KKBP 2026.12.21, added to what the fork already had.

### Added
- Face board: controls on the face, a board beside the head and eleven emotions with a click. It works together with the face library.
- «As in the game» → «Tights, eyes and outlines»: see-through cloth as dark as in the game, hard cut-outs without sorting errors, the layers of the eye in the game's order, no outline on eyes, brows and nose, tears in front of the face. What the outfit hides casts no shadow: it left dark patches on jackets.
- 150 faces ready to use, without CharaStudio: 30 emotions with five each. They work on any character, and «Pictures with this character» takes their pictures with yours, in the background.
- «Eyeshadow» slider, for characters exported with Studio Export 0.1.11.
- «Own sun»: it lights only its character.
- «Low poly in the viewport»: clothes and hair with fewer faces while you work; the render uses the full ones.
- Two buttons for the live physics, in place of «Body collision». «No clipping» keeps clothes and hair outside the body, and plays slower. «As in CharaStudio» is exactly the physics of the game: lighter, but things can go through the body as they do there. What you choose is also for the next characters of the file, and can be chosen before there is one.
- «The arms too», with «No clipping» (before, «Arms»): the arms rest on the body and its clothes. Off leaves them as the animation has them.

### Fixed
- Open mouths that stayed shut in about half of the exports.
- Edit Material repeated the blush and other face layers outside their place.
- The fast outline follows the thickness of KKBP's.

## 9.7.0 (over KKBP 9.6.0)

### Added
- Joint corrections of the game on 35-36 bones of the Rigify rig (rules from KKBP 2026.12.21).
- Eyes with the opening of the game, with a control to open them wide.
- Body mask per outfit that follows the outfit showing.
- Repair of exports whose baked textures caught the scene behind.
- Picture gallery, several characters per file, character sliders, live physics, «No clipping», face library, playback FPS.
- «Outline while playing»: off, all but the hair, or full.
- Import options stay free after an import: they are for the next character, and do not touch the ones in the scene.
- The outline while playing is worked out several times faster.
- A CharaStudio capture is chosen by its picture.
- «Bake» works with the live physics off: one click turns it on and bakes.
- A CharaStudio capture of another character no longer stretches the body: only its motion is taken, with the physics of the character that gets it.
- «Physics from another character»: its settings on another body, worked out for its size as the game does.

### Fixed
- «No clipping» while an animation plays: a raised leg went through the skirt, although the still frame was right. The cloth between the bones of the skirt is now kept out too, also with the knees up or lying down.
- «The arms too»: the forearm, the hand and the elbow rest on the body and its clothes instead of going through them, live, on a still pose and baked. The keyframes are not touched.
- Face library: emotions in English, an "All" entry in pages of 12, and smaller buttons once the face control is ready. The look of a new character is "KKBP materials" by default.
- Washed-out colours: the exports made in CharaStudio with Studio Export 0.1.9 or later come without the colour filter of the game's camera. It is put on at import, or with «As in the game» → «Colours».
- Baking the physics again after changing the body used the measures of the old body.
- `KeyError "_light.png"` in the outlines of objects made only of invisible parts.
- `KeyError ""` when the card has no name.
- Names cut in the middle of a multibyte character.
- Bones turned by the scale of the game's bone (same fix as KKBP of November 2026).
- Exports without body, without face or without `model.pmx` are refused with a clear message.
