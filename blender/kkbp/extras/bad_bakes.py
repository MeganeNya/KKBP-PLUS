"""Exports whose baked textures came out as a photo of the scene.

KKBP bakes the light and dark texture of every material inside the game. From CharaStudio, with a map or camera effects
on, the bake used to catch the scene behind the texture: the face showed a picture of the room, and lashes and brows lost
their transparency and covered the eyes. The export also holds the texture the game painted with (_MT_CT), and a good
bake is that texture times the colour of the material (mean difference 0.00-0.02 on the skin and the parts of the face).
When an import finds such an export, the spoilt textures are made again from it. The files of the export are not touched.
"""
import json
import os
from pathlib import Path

import bpy
import numpy as np

SIGNS = ('cf_m_eyeline_00_up', 'cf_m_eyeline_down', 'cf_m_eyeline_kage', 'cf_m_mayuge_00', 'cf_m_noseline_00')
FILLED = .25            # opacity of the bake where its source is clear: good ones stay under 0.05
OFF = .12               # difference of colour with the source: good ones stay under it
#shade of the dark texture over the light one, measured on good exports
DARK = (('cf_m_face', (.98, .92, .90)), ('cf_m_body', (.98, .92, .90)), ('hitomi', (.95, .96, .99)), ('sirome', (.95, .97, 1)),
        ('eyeline', (.72, .74, .86)), ('mayuge', (.74, .76, .88)), ('', (.94, .93, .97)))
MARK = 'kkbp_made_again'
TINT = 'kkbp_made_again_tint'


def _pixels(image):
    data = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(data)
    return data.reshape(image.size[1], image.size[0], -1)


def _small(path, size=96):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        if not image.size[0]:
            return None
        image.scale(size, size)
        return _pixels(image).copy()
    finally:
        bpy.data.images.remove(image)


def _colours(folder):
    """Colour of each material that multiplies its texture. The body and the clothes have it inside the texture already."""
    colours = {}
    try:
        with open(os.path.join(folder, 'KK_MaterialData.json'), encoding='utf-8-sig') as file:
            materials = json.load(file)
    except (OSError, ValueError):
        return colours
    for material in materials:
        names = [name.split(' ')[0] for name in material.get('ShaderPropNames', []) if ' Color ' in name]
        values = dict(zip(names, material.get('ShaderPropColorValues', [])))
        if '_Color' in values and 'glasses' not in material.get('ShaderName', ''):
            colours.setdefault(material['MaterialName'], [min(max(float(values['_Color'][k]), 0), 1) for k in 'rgb'])
    return colours


def _filled(bake, source):
    clear = source[..., 3] < .05
    return clear.mean() > .02 and bake[clear, 3].mean() > FILLED


def spoilt(folder):
    """True when the parts of the face lost their transparency, the mark of a bake with the scene behind."""
    folder = Path(folder)
    for name in SIGNS:
        bake, source = folder / 'pre_light' / f'{name}_light.png', folder / f'{name}_MT_CT.png'
        if bake.is_file() and source.is_file():
            a, b = _small(bake), _small(source)
            if a is not None and b is not None and _filled(a, b):
                return True
    return False


def _replace(name, source, tint):
    old = bpy.data.images.get(name)
    if old is None:
        return False
    new = bpy.data.images.load(str(source), check_existing=False)
    data = _pixels(new)
    data[..., :3] *= np.asarray(tint, np.float32)
    new.pixels.foreach_set(data.ravel())
    new.update()
    new.pack()
    old.name = name[:50] + ' spoilt'
    new.name = name
    old.user_remap(new)
    bpy.data.images.remove(old)
    new[MARK], new[TINT] = True, [float(t) for t in tint]
    return True


def repair(folder):
    """Called once the textures of an import are loaded. Returns (names made again, names that could not be)."""
    if not spoilt(folder):
        return [], []
    colours, done, lost = _colours(folder), [], []
    for bake in sorted(Path(folder).rglob('pre_light/*_light.png')):
        name = bake.name[:-len('_light.png')]
        source = bake.parent.parent / f'{name}_MT_CT.png'
        if not source.is_file():
            lost.append(name)
            continue
        a, b = _small(bake), _small(source)
        if a is None or b is None:
            continue
        tint = colours.get(name, (1, 1, 1))
        solid = b[..., 3] > .5
        off = np.abs(a[solid, :3] - b[solid, :3] * np.asarray(tint)).mean() if solid.any() else 0
        if not _filled(a, b) and off < OFF:
            continue
        dark = next(shade for key, shade in DARK if key in name)
        if _replace(f'{name}_light.png', source, tint):
            _replace(f'{name}_dark.png', source, np.asarray(tint) * dark)
            done.append(name)
    return done, lost


def hair_names(folder):
    """The materials of an export that the game draws as hair."""
    names = set()
    for file in ('KK_MaterialDataComplete.json', 'KK_MaterialData.json'):
        try:
            listed = json.loads((Path(folder) / file).read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
        for entry in listed:
            for material in entry.get('MaterialInformation') or [entry]:
                if 'hair' in str(material.get('ShaderName', '')).lower():
                    names.add(material.get('MaterialName', ''))
    return names


def make_solid(data):
    """True when this is hair with the same half transparency all over, and its pixels are solid now."""
    if data.shape[-1] != 4:
        return False
    low, high = float(data[..., 3].min()), float(data[..., 3].max())
    if high - low > .03 or not .03 < high < .95:
        return False
    data[..., 3] = 1
    return True


def solid_hair(folder, seen=()):
    """The hair of some accessories (wigs) comes with the same half transparency in the whole texture, and the character is
    seen through it. In the game that number means something else: its hair is always solid. One that is all clear is a piece
    that was hidden on purpose, and one with parts more and less clear is cut out: they stay. Returns the names it changed.
    seen: the names of the images that were looked at already."""
    done = []
    for name in sorted(hair_names(folder)):
        for kind in ('light', 'dark'):
            image = bpy.data.images.get(f'{name}_{kind}.png')
            if image is None or image.name in seen or not image.size[0] or image.channels != 4:
                continue
            data = _pixels(image)
            if not make_solid(data):
                continue
            image.pixels.foreach_set(data.ravel())
            image.update()
            image.pack()
            done.append(image.name)
    return done


def message(done, lost):
    text = f'This export has the scene inside its textures. {len(done)} of them were made again from the originals'
    return text + (f'; {len(lost)} have no original: export the character again to have them right.' if lost else '.')
