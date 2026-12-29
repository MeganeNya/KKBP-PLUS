"""Cycles style "Reference": Showcase pushed towards the pictures of 3D anime artists.

What those pictures share, and what this changes over Showcase:
- a darker background with the character bright in front, and strong rim lights that glow, a cold and a warm one;
- satin skin whose shadow edge turns red;
- hair with a crisp, hard-edged highlight and a different colour on each side;
- cloth with lavender shadows and a soft sheen at the edges.
Everything else (eyes, ink, focus) is Showcase's: see character_showcase.
"""
from . import character_showcase as showcase, personaje_anime as anime


def two_rims(g, normal, accents, amount, low, high):
    """Cold light on one silhouette and warm on the other."""
    edge, side = g.step(g.facing(), low, high), g.dot(normal, g.aim('Derecha'))
    cold = g.mix('MULTIPLY', 1., (*accents[0], 1.),
                 g.f('MULTIPLY', g.f('MULTIPLY', edge, g.step(side, .05, .60)), amount))
    warm = g.mix('MULTIPLY', 1., (*accents[1], 1.),
                 g.f('MULTIPLY', g.f('MULTIPLY', edge, g.step(side, -.05, -.60)), amount))
    return g.mix('ADD', 1., cold, warm)


def skin(g, bsdf, base, face, accents):
    normal = g.node('NewGeometry').outputs['Normal']
    if face:   # the blurred normals of the face, as in the other styles
        world = g.node('VectorTransform', vector_type='NORMAL', convert_from='OBJECT', convert_to='WORLD')
        g.put(world.inputs[0], g.node('Attribute', attribute_name=anime.SOFT).outputs['Vector'])
        weight = g.f('MULTIPLY', g.node('Attribute', attribute_name=anime.FACE).outputs['Fac'], .9)
        normal = g.v('NORMALIZE', g.v('ADD', g.v('SCALE', normal, g.f('SUBTRACT', 1., weight)),
                                      g.v('SCALE', world.outputs[0], weight)))
    base = g.mix('MULTIPLY', 1., g.hsv(base, 1.20, .96), (1., .87, .87))
    if face:
        blush = g.node('Attribute', attribute_name=anime.BLUSH).outputs['Fac']
        base = g.mix('MULTIPLY', g.f('MULTIPLY', blush, .72), base, (1.06, .42, .40))
    lit = g.step(g.dot(normal, g.aim('Principal')), -.35, .90)
    tones = g.ramp(lit, ((0, (.40, .13, .17)), (.40, (.84, .36, .33)), (.62, (1., .76, .68)), (1, (1.06, .98, .93))),
                   'B_SPLINE')
    glow = g.mix('ADD', 1., g.mix('MULTIPLY', 1., base, tones), two_rims(g, normal, accents, .55, .52, .96))
    showcase.surface(g, bsdf, base, .40 if face else .28, glow, Roughness=.36, Specular_IOR_Level=.45, Coat_Weight=.22,
                     Coat_Roughness=.22, Subsurface_Weight=.28, Subsurface_Radius=(1., .28, .18), Subsurface_Scale=.014,
                     Normal=normal)


def hair(g, bsdf, base, shine, accents):
    normal, uv = g.node('NewGeometry').outputs['Normal'], g.node('UVMap', uv_map='uv_main').outputs[0]

    def strands(across, along, seed, detail=2):
        place = g.node('Mapping')
        g.put(place.inputs[0], uv)
        place.inputs['Scale'].default_value = (across, along, 1)
        place.inputs['Location'].default_value = (seed, seed, 0)
        noise = g.node('TexNoise')
        noise.inputs['Scale'].default_value, noise.inputs['Detail'].default_value = 1, detail
        g.put(noise.inputs['Vector'], place.outputs[0])
        return noise.outputs[0]
    fine, lock, edge = strands(520, 1.2, 3.), strands(90, .8, 14.), strands(230, .5, 21., 0)
    base = g.hsv(base, 1.10, .72)
    base = g.mix('MULTIPLY', g.step(lock, .36, .60, .34, 0.), base, (.55, .40, .55))
    lit = g.step(g.dot(normal, g.aim('Principal')), -.40, .85)
    glow = g.mix('MULTIPLY', 1., base, g.ramp(lit, ((0, (.30, .20, .42)), (.5, (.74, .60, .70)), (1, (1.08, 1., .96))),
                                              'EASE'))
    # the highlight: a wide patch with hard edges, its ends cut lock by lock
    height = g.f('ADD', g.dot(normal, g.aim('Arriba')), g.f('MULTIPLY', g.f('SUBTRACT', lock, .5), .30))
    reach = g.f('MULTIPLY_ADD', g.step(edge, .28, .66), .17, .03)
    away = g.f('ABSOLUTE', g.f('SUBTRACT', height, .54))
    patch = g.f('SUBTRACT', 1., g.step(away, reach, g.f('ADD', reach, .012)))
    patch = g.f('MULTIPLY', g.f('MULTIPLY', patch, g.step(lock, .40, .46)),
                g.step(g.dot(normal, g.aim('Cámara')), .20, .60))
    bright = g.mix('SCREEN', .62, g.mix('MULTIPLY', 1., base, (1.7, 1.45, 1.35)), (1., .88, .86))
    glow = g.mix('MIX', g.f('MULTIPLY', patch, min(shine / .6, 1.) * .9), glow, bright)
    glow = g.mix('ADD', 1., glow, two_rims(g, normal, accents, 1.5, .40, .92))
    showcase.surface(g, bsdf, base, .42, glow, Roughness=.46, Specular_IOR_Level=.22, Sheen_Weight=.04,
                     Sheen_Roughness=.5, Normal=showcase.bump(g, fine, .08, .002))


def cloth(g, bsdf, base, accents):
    kept = bsdf.inputs['Normal'].links[0].from_socket if bsdf.inputs['Normal'].is_linked else None
    normal = g.node('NewGeometry').outputs['Normal']
    base = showcase.deepen(g, g.hsv(base, 1.22, 1.06), 1.7)
    shade = g.mix('MIX', anime.cast(g, normal, .30, .006, True, .06, clear=.025), (.52, .42, .92), (1., 1., 1.))
    base = g.mix('MULTIPLY', .85, base, shade)
    lit = g.step(g.dot(normal, g.aim('Principal')), -.45, .80)
    glow = g.mix('MULTIPLY', 1., base, g.ramp(lit, ((0, (.36, .26, .74)), (.45, (.80, .66, 1.02)), (1, (1.06, 1., .98))),
                                              'EASE'))
    glow = g.mix('ADD', 1., g.mix('MULTIPLY', 1., glow, shade), two_rims(g, normal, accents, 1.3, .56, .96))
    showcase.surface(g, bsdf, base, .40, glow, Roughness=.48, Specular_IOR_Level=.40, Sheen_Weight=.18,
                     Sheen_Roughness=.30, Normal=showcase.bump(g, showcase.weave(g), .10, .0008, kept))


def plan(right, up, back, accents, tint):
    """A warm key, almost no fill and two strong rims behind the shoulders."""
    return (('key', 'Key', back * 1.05 - right * .80 + up * .85, .42, 15., (1., .92, .91)),
            ('fill', 'Fill', back * 1.20 + right * .95 - up * .15, 1.4, 2.2, (.50, .36, 1.)),
            ('rim', 'Rim cold', right * 1.05 - back * .85 + up * .45, .55, 62., accents[0]),
            ('rim', 'Rim warm', right * -1.05 - back * .85 + up * .45, .55, 46., accents[1]))


LOOK = showcase.Look('REFERENCE', skin=skin, hair=hair, cloth=cloth, plan=plan, bloom=.40 / showcase.BLOOM[0],
                     eased=False, dark=1.)
