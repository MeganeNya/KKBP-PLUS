# Credits

- **KKBP** (Koikatsu Blender Porter) 9.6.0, copyright © 2024 KKBP developers, MIT License: the base of `blender/kkbp`. https://gitgoon.dev/kkbp-dev/KKBP_Importer
- **KKBP 2026.12.21**, copyright © 2026 KKBP developers, MIT License: the rules of the joints and several ideas. https://github.com/kkbp-dev/kkbp
- **Cats Blender Plugin**, copyright © 2017 GiveMeAllYourCats, MIT License, and **Material Combiner**: both inside KKBP. Their licences are next to their files.
- **KKBridge** 0.0.6, copyright © 2025 rintrint, MIT License: the base of `studio/bridge`, with our changes. https://github.com/rintrint/KKBridge
- **SimpleJSON**, copyright © 2012-2022 Markus Göbel (Bunny83), MIT License: inside KKBridge.
- **KKShadersPlus**, copyright © 2021 xukmi, MIT License: `escenario_xukmi.py` and the outline of `blender/kkbridge_blender` follow its source. https://github.com/xukmi/KKShadersPlus
- **Mono**'s `I18N` libraries, MIT License: they go in the release next to KKBridge, which needs them for Japanese text.
- **Nunito**, the font of the launcher, SIL Open Font License: `launcher/Nunito-OFL.txt`.
- **Quaternius**, Universal Animation Library 2, CC0: the female mannequin in the pictures of KK Sliders, with other colours.
  https://quaternius.com/packs/universalanimationlibrary2.html

The idea of a library of [maps](docs/maps.md) comes from the original KKBP, which had one until version 9.0. The code here is ours and it reads them in another way.

What each file of `blender/kkbp` takes from whom is in [its notice](blender/kkbp/FORK_NOTICE.md).

This is a fan project. It is not made or supported by the KKBP developers or by the makers of Koikatsu. It has no characters, models or program files of the game: you need your own copy.

The AppImage also has inside:

- **Qt** and **PySide6** 6.11, copyright © The Qt Company, LGPL 3.0. They are separate files, in `usr/lib/kkbp-plus/_internal/PySide6`: `./KKBP-Plus-x86_64.AppImage --appimage-extract` takes everything out, to change them for others. Source: https://download.qt.io/official_releases/ and https://code.qt.io/cgit/pyside/pyside-setup.git. The browser part is Chromium, with its own licenses.
- **Python** 3.13, PSF License. **pywebview** 6.2, copyright © Roman Sirokov, BSD 3-Clause. **QtPy** 2.4, MIT License. **PyInstaller** 6.22, GPL 2.0 with an exception for what it packs.
- The **AppImage runtime**, MIT License.
