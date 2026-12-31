"""ForwardBase materials from Studio mods. The exact shader name selects the
branch. In particular ConQShader7 and Standard PBS use different specular terms.
"""
from . import shader_catalog
from .studio_scenery import ambient_group, linear_color
from .scenery_xukmi import Graph, MaterialInputs
from .scenery_falloff import corrected

PBS = ('Toony Colors Pro 2/Standard PBS', 'Toony Colors Pro 2/Standard PBS Cull Off',
       'Toony Colors Pro 2/Standard PBS(Culling Off)', 'Toony Colors Pro 2 / Standard PBS Cull Off')
CONQ = 'Toony Colors Pro 2/User/ConQShader7'
CONQ5 = 'Toony Colors Pro 2/User/ConQShader5'
CONQ10 = 'Toony Colors Pro 2/User/ConQShader10'
CONQ11 = 'Toony Colors Pro 2/User/ConQShader11'
CONQ6 = 'Toony Colors Pro 2/User/ConQShader6'
CONQ9 = 'Toony Colors Pro 2/User/ConQShader9'
CONQ_FAMILY = (CONQ, CONQ5, CONQ6, CONQ9, CONQ10, CONQ11)
TCP = PBS + CONQ_FAMILY
MATCAP = 'BetterMatcap'
BASE_PAINT = 'Beffio/Upgrade Clear Coat/Layer - Base Paint'
CAR_PAINT = 'Beffio/Upgrade Clear Coat/Car Paint - Opaque'


def paint_tint(builder, tree, info, base):
    "Apply the exported viewing-angle tint before the Standard lighting pass."
    if 'FRESNEL' not in info['palabras'] or '_FresnelColor' not in info['colores']:
        return base
    g = Graph(tree)
    power = builder.value_node(tree, info, '_FresnelPower', info['valores'].get('_FresnelPower', 4.))
    tint = builder.color_node(tree, info, '_FresnelColor', linear_color(info['colores']['_FresnelColor']), True)
    geo = g.n.new('ShaderNodeNewGeometry')
    nv = g.v('DOT_PRODUCT', geo.outputs['Normal'], geo.outputs['Incoming'])
    edge = g.f('POWER', g.f('SUBTRACT', 1., nv, clamp=True), power)
    return g.lerp(base, tint, edge)


def clear_coat(builder, tree, info, surface):
    "Second dielectric lobe for EEVEE and Cycles. Preserve independent coat gloss."
    g = Graph(tree)
    bsdf = surface.node
    gloss = builder.value_node(tree, info, '_ReflectionGlossiness', info['valores'].get('_ReflectionGlossiness', .5))
    tint = linear_color(info['colores'].get('_ReflectionSpecular', [1.]*4))
    weight = builder.color_node(tree, info, '_ReflectionSpecular', tint, True)
    mask = builder.texture(tree, info, '_ReflectionSpecularMap')
    if mask:
        weight = g.mul(weight, mask.outputs['Color'])
    g._set(bsdf.inputs['Coat Weight'], g.v('DOT_PRODUCT', weight, (.2126, .7152, .0722)))
    g._set(bsdf.inputs['Coat Roughness'], g.f('SUBTRACT', 1., gloss, clamp=True))


CM3D = {'CM3D2/Lighted_Lightmap_Trans': 'blend', 'CM3D2/Lighted': 'opaque', 'CM3D2/Lighted_Lightmap': 'opaque',
        'CM3D2/Lighted_Cutout_AtC': 'cut', 'CM3D2/Lighted_Trans': 'blend'}


def alpha_mask(builder, tree, g, info):
    mask = builder.texture(tree, info, '_AlphaMask')
    def value(name, default):
        return builder.value_node(tree, info, name, info['valores'].get(name, default))
    alpha = 1.
    if mask:
        r, green, _ = g.sep(mask.outputs[0])
        a = g.f('MULTIPLY', g.f('SUBTRACT', 1, r), value('_alpha_a', 1))
        b = g.f('MULTIPLY', g.f('SUBTRACT', 1, green), value('_alpha_b', 1))
        alpha = g.f('SUBTRACT', 1., g.f('ADD', a, b), clamp=True)
    return alpha


UTS = {base + suffix for base in ('KKUTS', 'KKUTSitem', 'KKUTSalpha', 'KKUTShair')
       for suffix in ('', '_Tess')}
USS = {'KKUSS', 'KKUSSitem', 'KKUSSalpha', 'KKUSShair'}


def parallax_offset(g, geo, height, strength):
    # ConQShader11, FORWARDBASE. The height is stored in alpha, centred at .5.
    from .scenery_koikatsu import uv_axes
    tangent, bitangent = uv_axes(g, geo.outputs['Backfacing'])
    eye = geo.outputs['Incoming']
    z = g.v('DOT_PRODUCT', geo.outputs['Normal'], eye)
    scale = g.f('MULTIPLY', strength, g.f('SUBTRACT', height, .5))
    scale = g.f('DIVIDE', scale, g.f('ADD', z, .42))
    shift = g.n.new('ShaderNodeCombineXYZ')
    for i, axis in enumerate((tangent, bitangent)):
        g._set(shift.inputs[i], g.f('MULTIPLY', scale, g.v('DOT_PRODUCT', axis, eye)))
    return shift.outputs[0]


SCROLL = ('Custom/ScrollingUV', 'DA/Chara/TextureScroll')


def studio_clock(builder, material, info, g, da=False):
    from .studio_scenery import drive
    seconds = float(builder.data.get('tiempo', 0.))
    if 'tiempo' not in builder.data:
        material['kk_aviso_shader'] = 'The shader\'s time is missing, scrolling starts at zero'
    if da:
        seconds += (info.get('vectores', {}).get('_TimeEditor') or [0., 0.])[1]
    clock = g.n.new('ShaderNodeValue')
    clock.label = 'Studio time (s)'
    clock.outputs[0].default_value = seconds
    if builder.clock_scene is not None:
        scene = builder.clock_scene
        drive(clock.outputs[0], 'default_value', -1, f'{seconds!r} + frame * base / fps',
              [('base', 'SCENE', scene, 'render.fps_base'), ('fps', 'SCENE', scene, 'render.fps')])
    return clock


def scroll(builder, material, info):
    """ScrollingUV uses _Time.x after ST. DA uses _Time.y before ST."""
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    da = info['shader'] == SCROLL[1]
    values, colors = info['valores'], info['colores']
    clock = studio_clock(builder, material, info, g, da)
    speeds = ('_HorizontalScroll', '_VerticalScroll') if da else ('_ScrollXSpeed', '_ScrollYSpeed')
    offset = g.n.new('ShaderNodeCombineXYZ')
    for axis, key in enumerate(speeds):
        speed = builder.value_node(tree, info, key, values.get(key, .075 if da and not axis else 0.))
        g._set(offset.inputs[axis], speed)
    delta = g.v('SCALE', offset.outputs[0], scale=g.f('MULTIPLY', clock.outputs[0], 1. if da else .05))
    uv = g.n.new('ShaderNodeUVMap')
    uv.uv_map = 'UV2' if da and values.get('_UVCoords', 0.) >= .5 else 'UVMap'
    main = builder.texture(tree, info, '_MainTex', vector=g.add(uv.outputs[0], delta) if da else uv.outputs[0])
    if not da:
        source = main.inputs['Vector'].links[0].from_socket
        g._set(main.inputs['Vector'], g.add(source, delta))
    alpha, base = main.outputs['Alpha'], main.outputs[0]
    glow = None
    if da:
        ambient = linear_color(builder.data.get('ambiente', {}).get('color', [0., 0., 0., 1.]))
        tint = builder.color_node(tree, info, '_LightColor',
                                  linear_color(colors.get('_LightColor', [.902, .902, .902, 1.])), always=True)
        glow = builder.color_node(tree, info, '_EmissionColor',
                                  linear_color(colors.get('_EmissionColor', [0., 0., 0., 1.])), always=True)
        if builder.mode == 'original':
            extra = g.add(g.mul(base, g.add(tint, ambient[:3])), glow)
        else:
            base = g.mul(base, tint)
    else:
        tint = linear_color(colors.get('_TextureColor', [1.] * 4))
        base = g.mul(base, builder.color_node(tree, info, '_TextureColor', tint, always=True))
        alpha = g.f('MULTIPLY', alpha, builder.value_node(tree, info, '_TextureColor.a', tint[3]))
    if builder.mode == 'original':
        normal = g.n.new('ShaderNodeNewGeometry').outputs['Normal']
        lambert = g.n.new('ShaderNodeBsdfDiffuse')
        g._set(lambert.inputs['Color'], base)
        lit = g.n.new('ShaderNodeShaderToRGB')
        g._set(lit.inputs[0], lambert.outputs[0])
        if not da:
            extra = diffuse_ambient(builder, g, base, normal)
        surface = builder.unity_finish(tree, g, corrected(builder, g, lit.outputs[0], normal), extra)
    else:
        surface = builder.physical_surface(tree, g, base, 0., False, .04, .65, None, 0., glow)
    material.use_backface_culling = True
    material['kk_shader_compatible'] = 'UV · ' + info['shader']
    material['kk_modo'] = builder.mode
    builder.blended(material, tree, g, info, surface, alpha, 'blend')


def diffuse_ambient(builder, g, base, normal):
    ambient = g.n.new('ShaderNodeGroup')
    ambient.node_tree = ambient_group(builder.data, True, builder.tag, folder=builder.folder)
    for key, val in [('Diffuse', base), ('Specular', 0.), ('Reflectivity', 0.),
                     ('Normal', normal), ('Smoothness', 0.), ('Occlusion', 1.)]:
        g._set(ambient.inputs[key], val)
    return ambient.outputs[0]


def diffuse_prop(builder, material, info):
    """Legacy diffuse, vertex tint and double-sided bump materials."""
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    shader = info['shader']
    values = info['valores']
    base, alpha = builder.koikatsu_color(tree, g, info)
    if shader == 'Custom/SurfaceShader_VC':
        vertex = g.n.new('ShaderNodeVertexColor')
        vertex.layer_name = 'Color'
        base = g.mul(base, vertex.outputs['Color'])
    double = shader.startswith('Ciconia Studio/')
    if double and '_Transparency' in values:
        opacity = builder.value_node(tree, info, '_Transparency', values['_Transparency'])
        alpha = g.f('MULTIPLY', alpha, opacity)
    normal = builder.generic_normal(tree, g, info)
    gloss = values.get('_Shininess', values.get('_Glossiness', 0.))
    emission = None
    if '_Emission' in info['colores']:
        emission = builder.color_node(tree, info, '_Emission', linear_color(info['colores']['_Emission']), True)
    surface = builder.physical_surface(tree, g, base, 0., False, .04, max(.04, 1. - gloss),
                                       normal, .5 if double or '_Shininess' in values else 0., emission)
    material.use_backface_culling = material.use_backface_culling_shadow = not double
    material['kk_shader_compatible'] = 'Diffuse · ' + shader
    material['kk_modo'] = builder.mode
    builder.blended(material, tree, g, info, surface, alpha, 'blend' if '/Transparent/' in shader else 'opaque')


ANIMATED_FX = {'Custom/Fog': '_MainTex', 'Shader Forge/spotLaser': '_color',
               'LTZ/RGB_Disturbance': '_MainTex'}


def animated_fx(builder, material, info):
    """Approximate animated unlit props using the exported clock, UV transforms and masks."""
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    shader = info['shader']
    def val(key, default=0.):
        return builder.value_node(tree, info, key, info['valores'].get(key, default))
    def tint(key):
        return builder.color_node(tree, info, key, linear_color(info['colores'].get(key, [1.] * 4)), True)
    def offset(u, v):
        vec = g.n.new('ShaderNodeCombineXYZ')
        g._set(vec.inputs[0], u)
        g._set(vec.inputs[1], v)
        return g.add(uv.outputs[0], vec.outputs[0])
    def product(a, b):
        return g.f('MULTIPLY', a, b)
    uv = g.n.new('ShaderNodeUVMap')
    uv.uv_map = 'UVMap'
    time = studio_clock(builder, material, info, g).outputs[0]
    blend = 'blend'
    if shader == 'Custom/Fog':
        speed = product(time, product(.05, val('_Speed', 1.)))
        vector = offset(product(val('_ScrollDirX'), speed), product(val('_ScrollDirY'), speed))
        tex = builder.texture(tree, info, '_MainTex', vector=vector)
        base = g.mul(tex.outputs[0], tint('_Color'))
        alpha = product(tex.outputs['Alpha'], info['colores'].get('_Color', [1.] * 4)[3])
        mask = builder.texture(tree, info, '_Mask')
        if mask:
            alpha = product(alpha, g.sep(mask.outputs[0])[0])
    elif shader == 'Shader Forge/spotLaser':
        phase = g.f('ADD', val('_uvoffset'), product(time, val('_colorphasespped')))
        tex = builder.texture(tree, info, '_color', vector=offset(phase, 0.))
        hue = g.n.new('ShaderNodeHueSaturation')
        g._set(hue.inputs['Color'], tex.outputs[0])
        g._set(hue.inputs['Saturation'], val('_saturation', 1.))
        base = g.mul(hue.outputs[0], val('_brightness', 1.))
        mask = builder.texture(tree, info, '_mask')
        if mask:
            base = g.mul(base, mask.outputs[0])
        alpha, blend = 1., 'add'
    else:
        def wave(key):
            return product(val(key+'Amplitude'), g.f('SINE', product(time, val(key+'Frequency', 1.))))
        rgb = g.n.new('ShaderNodeCombineXYZ')
        for i, channel in enumerate(('Red', 'Green', 'Blue')):
            key = '_Scroll' + channel
            def axis(letter):
                name = key + letter
                phase = g.f('ADD', val(name+'Delay'), product(time, val(name+'Speed')))
                return product(val(name+'Scale'), product(val(key+'Amplitude', 1.), g.f('SINE', phase)))
            tex = builder.texture(tree, info, '_MainTex', vector=offset(axis('X'), axis('Y')))
            g._set(rgb.inputs[i], g.sep(tex.outputs[0])[i])
        base = g.mul(rgb.outputs[0], g.add(tint('_GlowColorOffset'), g.mul(tint('_GlowColor'), wave('_Glow'))))
        alpha = g.f('ADD', val('_FadeBaseAlpha', 1.), wave('_Fade'), clamp=True)
    material.use_backface_culling = material.use_backface_culling_shadow = False
    material['kk_shader_compatible'] = 'Animated effect · ' + shader
    material['kk_modo'] = builder.mode
    builder.blended(material, tree, g, info, builder.glow_surface(tree, g, base), alpha, blend)


def special_prop(builder, material, info):
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    shader = info['shader']
    def value(name, default):
        return builder.value_node(tree, info, name, info['valores'].get(name, default))
    blend = 'blend'
    if shader == 'Shader Forge/shadowcast':
        # Invisible to camera rays. Keep its geometry in the shadow pass.
        alpha = g.n.new('ShaderNodeLightPath').outputs['Is Shadow Ray']
        surface = g.n.new('ShaderNodeBsdfDiffuse').outputs[0]
        blend = 'cut'
    elif shader == 'Custom/AlphaDependingDistance':
        base, alpha = builder.koikatsu_color(tree, g, info)
        depth = g.n.new('ShaderNodeCameraData').outputs['View Distance']
        fade = g.f('DIVIDE', depth, g.f('MAXIMUM', .001, value('_Radius', 1.)))
        alpha = g.f('MULTIPLY', alpha, g.f('SUBTRACT', 1., fade, clamp=True))
        surface = builder.glow_surface(tree, g, base)
    else:
        rgba = linear_color(info['colores'].get('_MainTint', [1.]*4))
        tint = builder.color_node(tree, info, '_MainTint', rgba, True)
        geo = g.n.new('ShaderNodeNewGeometry')
        facing = g.v('DOT_PRODUCT', geo.outputs['Normal'], geo.outputs['Incoming'])
        edge = g.f('POWER', g.f('SUBTRACT', 1., facing, clamp=True), value('_FresnelPower', 1.))
        alpha = g.flerp(value('_AlphaVal', .2), 1., g.f('MULTIPLY', edge, value('_ReflPower', .5), clamp=True))
        surface = builder.physical_surface(tree, g, tint, 0., False, .04, .06, None, 1., None)
    material['kk_shader_compatible'] = shader
    material['kk_modo'] = builder.mode
    builder.blended(material, tree, g, info, surface, alpha, blend)


def water(builder, material, info):
    """Keep the exported surface. Use dielectric reflections instead of a Unity framebuffer grab."""
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    colors, values = info['colores'], info['valores']
    key = '_WaterColor' if '_WaterColor' in colors else '_Color'
    rgba = linear_color(colors.get(key, [.64, .88, .96, 1.]))
    base = builder.color_node(tree, info, key, rgba, True)
    opacity = builder.value_node(tree, info, key + '.a', rgba[3])
    main = builder.texture(tree, info, '_MainTex')
    if main:
        base = g.mul(base, main.outputs[0])
        opacity = g.f('MULTIPLY', opacity, main.outputs['Alpha'])
    normal = None
    for name, strength in (('_Normals', '_NormalStrength'), ('_BumpMap', '_BumpStrength'),
                           ('_BumpMapLarge', '_BumpLargeStrength')):
        tex = builder.texture(tree, info, name)
        if not tex:
            continue
        node = g.n.new('ShaderNodeNormalMap')
        node.uv_map = 'UVMap'
        g._set(node.inputs['Strength'], builder.value_node(tree, info, strength, values.get(strength, .5)))
        g._set(node.inputs['Color'], tex.outputs[0])
        normal = node.outputs[0] if normal is None else g.v('NORMALIZE', g.add(normal, node.outputs[0]))
    fresnel = g.n.new('ShaderNodeFresnel')
    fresnel.inputs['IOR'].default_value = 1.333
    if normal is not None:
        g._set(fresnel.inputs['Normal'], normal)
    alpha = g.flerp(g.f('MULTIPLY', opacity, .45), 1., fresnel.outputs[0])
    foam = builder.texture(tree, info, '_FoamTex') if '_FOAM_ON' in info['palabras'] else None
    if foam:
        tint = linear_color(colors.get('_FoamColor', [1.] * 4))
        mask = g.sep(foam.outputs[0])[0]
        base = g.lerp(base, tint[:3], mask)
        alpha = g.f('MAXIMUM', alpha, mask)
    roughness = .16 / max(.2, values.get('_Smoothness', 1.))
    surface = builder.physical_surface(tree, g, base, 0., False, .02, roughness, normal, 1., None)
    surface.node.inputs['IOR'].default_value = 1.333
    double = 'Double Sided' in info['shader'] or shader_catalog.culls_back(info) is False
    material.use_backface_culling = material.use_backface_culling_shadow = not double
    material['kk_shader_compatible'] = 'Water · reflection and normals'
    material['kk_modo'] = builder.mode
    builder.blended(material, tree, g, info, surface, alpha, 'blend')


def refraction(builder, material, info):
    """Replace grab passes with a refractive surface on the actual mesh."""
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    shader, v = info['shader'], info['valores']
    prism = shader == 'HOTATE/PrismGeom/Front'
    heat = shader == 'Xffect/heat_distortion'
    alpha = 1.
    surface = g.n.new('ShaderNodeBsdfGlass' if prism else 'ShaderNodeBsdfRefraction')
    surface.inputs['Roughness'].default_value = .01
    surface.inputs['IOR'].default_value = 1.5 if prism else 1.04
    if prism:
        color = linear_color(info['colores'].get('_Color', [1.] * 4))
        g._set(surface.inputs['Color'], builder.color_node(tree, info, '_Color', color, True))
        material['kk_aviso_shader'] = 'Approximate prism without Unity\'s spectral split'
    else:
        main = builder.texture(tree, info, '_MainTex')
        if main:
            alpha = main.outputs['Alpha']
        if heat:
            uv = g.n.new('ShaderNodeUVMap')
            uv.uv_map = 'UVMap'
            clock = studio_clock(builder, material, info, g)
            shift = g.f('MULTIPLY', clock.outputs[0], v.get('_HeatTime', .01))
            noise = builder.texture(tree, info, '_NoiseTex', vector=g.add(uv.outputs[0], shift))
            if noise:
                bump = g.n.new('ShaderNodeBump')
                bump.inputs['Distance'].default_value = abs(v.get('_HeatForce', .005))
                g._set(bump.inputs['Height'], noise.outputs[0])
                g._set(surface.inputs['Normal'], bump.outputs[0])
            if main:
                alpha = g.f('MULTIPLY', alpha, g.sep(main.outputs[0])[0])
        else:
            bump = builder.texture(tree, info, '_BumpMap')
            if bump:
                normal = g.n.new('ShaderNodeNormalMap')
                normal.inputs['Strength'].default_value = max(0., v.get('_BumpAmt', 100.) / 100.)
                g._set(normal.inputs['Color'], bump.outputs[0])
                g._set(surface.inputs['Normal'], normal.outputs[0])
            cutout = builder.texture(tree, info, '_CutOut')
            if cutout:
                alpha = g.f('MULTIPLY', alpha, g.sep(cutout.outputs[0])[0])
            tint = linear_color(info['colores'].get('_TintColor', [1.] * 4))
            color = g.mul(main.outputs[0], tint[:3]) if main else tint[:3]
            g._set(surface.inputs['Color'], g.lerp(1., color, v.get('_ColorStrength', .1)))
    material['kk_shader_compatible'] = 'Refraction · ' + shader
    material['kk_modo'] = builder.mode
    builder.blended(material, tree, g, info, surface.outputs[0], alpha, 'opaque' if prism else 'blend')
    material.surface_render_method = 'DITHERED'
    if hasattr(material, 'use_raytrace_refraction'):
        material.use_raytrace_refraction = True


def item_glow(builder, tree, info, albedo):
    """Own light of Studio's items (light sticks, neon signs): the red parts of the detail mask, by the Glow slider."""
    power = info['valores'].get('_EmissionPower', 0.)
    if power <= 0 or not info['shader'].startswith('Shader Forge/main_item_') or '_DetailMask' not in info['texturas']:
        return None
    g = Graph(tree)
    x = MaterialInputs(builder, tree, info, g)
    red, green, _ = x.channels(x.texture('_DetailMask'), alpha=False)
    where = g.f('MULTIPLY', red, g.f('SUBTRACT', 1., green))
    return g.v('SCALE', albedo, scale=g.f('MULTIPLY', where, g.f('MULTIPLY', x.value('_EmissionPower', 0.), 2.)))


def lightbeam(builder, material, info):
    """A shaft of light: the picture of the beam from its axis, where the cone faces the camera, to its edge. It fades close
    to the camera."""
    tree = material.node_tree
    tree.nodes.clear()
    g = Graph(tree)
    geo = g.n.new('ShaderNodeNewGeometry')
    facing = g.v('DOT_PRODUCT', geo.outputs['Normal'], geo.outputs['Incoming'])
    side = g.f('SQRT', g.f('SUBTRACT', 1., g.f('MULTIPLY', facing, facing), clamp=True))
    uv = g.n.new('ShaderNodeUVMap')
    uv.uv_map = 'UVMap'
    coords = g.n.new('ShaderNodeCombineXYZ')
    g._set(coords.inputs[0], g.f('MULTIPLY_ADD', side, .5, .5))
    g._set(coords.inputs[1], g.sep(uv.outputs[0])[1])
    beam = builder.texture(tree, info, '_MainTex', vector=coords.outputs[0])
    rgba = info['colores'].get('_Color', [1, 1, 1, 1])
    tint = builder.color_node(tree, info, '_Color', linear_color(rgba), always=True)
    near = g.f('MULTIPLY', g.n.new('ShaderNodeCameraData').outputs['View Z Depth'], .2, clamp=True)
    alpha = g.f('MULTIPLY', g.sep(beam.outputs['Color'])[0], g.f('MULTIPLY', builder.value_node(tree, info, '_Color.a', rgba[3]), near), clamp=True)
    material.use_backface_culling = True
    material['kk_haz'] = 1
    builder.blended(material, tree, g, info, builder.glow_surface(tree, g, tint), alpha, 'blend')
