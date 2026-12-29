"""What the game's and the mods' Unity shaders do, read from their files into
catalogo_shaders.json.

For each shader name: whether it has a grab pass (it reworks the picture behind it: refraction, blur, CRT
lines), how its colour pass blends, culls and writes depth, and whether lights reach it. The importer draws
the shaders it knows by name on purpose; this catalogue gives every other shader its real blending and
culling instead of a guess from its name and render queue. Values a pass reads from a material property
("[_SrcBlend]") come from the exported material.
"""
import json
from pathlib import Path

PATH = Path(__file__).with_name('catalogo_shaders.json')
UNITY_BLEND = ('Zero', 'One', 'DstColor', 'SrcColor', 'OneMinusDstColor', 'SrcAlpha', 'OneMinusSrcColor',
               'DstAlpha', 'OneMinusDstAlpha', 'SrcAlphaSaturate', 'OneMinusSrcAlpha')
UNITY_CULL = ('Off', 'Front', 'Back')
_shaders = None


def shaders():
    global _shaders
    if _shaders is None:
        try:
            with PATH.open(encoding='utf-8') as f:
                _shaders = json.load(f).get('shaders', {})
        except (OSError, ValueError):
            _shaders = {}
    return _shaders


def facts(shader):
    return shaders().get(shader)


def _state(value, info, names=None):
    """A pass state value; "[_Prop]" is the material's property, None when the export lacks it."""
    if isinstance(value, str) and value.startswith('['):
        number = info.get('valores', {}).get(value[1:-1])
        if number is None:
            return None
        if names is None:
            return number
        index = int(round(number))
        return names[index] if 0 <= index < len(names) else None
    return value


def blend(info):
    """'opaque', 'cut', 'add', 'blend', 'multiply' or 'subtract', from the colour pass's Blend; None when
    the shader is not in the catalogue or the material lacks the property its pass reads."""
    f = facts(info['shader'])
    if not f or not f.get('mezcla'):
        return None
    src, dst = (_state(v, info, UNITY_BLEND) for v in f['mezcla'])
    if src is None or dst is None:
        return None
    kind = f.get('tipo', '')
    # Koikatsu's Shader Forge shaders clip in their code and then blend premultiplied (One OneMinusSrcAlpha)
    # what is left: a cut-out is closer to what shows than a soft blend
    if (src, dst) == ('One', 'Zero') or kind == 'TransparentCutout' and (src, dst) == ('One', 'OneMinusSrcAlpha'):
        # an alpha test lives in the shader's code, not its state: RenderType=TransparentCutout says it,
        # and for a shader without a RenderType, the AlphaTest queue with a _Cutoff
        cut = kind == 'TransparentCutout' or not kind and info['cola'] >= 2450 and '_Cutoff' in info.get('valores', {})
        return 'cut' if cut else 'opaque'
    if dst == 'One':                     # One One, SrcAlpha One, OneMinusDstColor One (screen): light added
        return 'add'
    if dst == 'OneMinusSrcAlpha':        # alpha blended, premultiplied or not
        return 'blend'
    if (src, dst) in (('DstColor', 'Zero'), ('Zero', 'SrcColor'), ('DstColor', 'SrcColor')):
        return 'multiply'
    if (src, dst) == ('Zero', 'OneMinusSrcColor'):
        return 'subtract'
    return None


def culls_back(info):
    """True when the colour pass culls back faces; False for Cull Off (and Front, which Blender can't do);
    None when unknown."""
    f = facts(info['shader'])
    if not f or f.get('cull') in (None, '-'):
        return None
    cull = _state(f['cull'], info, UNITY_CULL)
    return None if cull is None else cull == 'Back'


def lit(shader):
    """True when lights reach the shader (a ForwardBase/ForwardAdd/Vertex pass), False when it ignores
    them, None when the catalogue doesn't know it."""
    f = facts(shader)
    return None if not f else bool(f.get('luz'))


def grab(shader):
    """A grab pass: the shader copies the frame behind it and redraws it changed. In Blender it has
    nothing of its own to draw."""
    f = facts(shader)
    return bool(f and f.get('grab'))
