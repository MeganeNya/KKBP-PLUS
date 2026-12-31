"""Planar quads with Unity's particle shaders (Studio's round shadow, light cards...), drawn the way
CharaStudio does: on top of the finished surface, faded by soft particles,
    fade = saturate(InvFade * (scene depth - quad depth)),
so a big dark quad standing in a room darkens what is far behind it and leaves alone what touches it.

Blender has no scene depth in a material, but every scenario material knows its own point P: the quad
is the plane crossed by the ray from the camera C to P, at C + t (P - C), and its depth is t times the
depth of P. The node group "KK · Velos" does that for each quad (all its layers: Unity draws every
coplanar copy, both sides) and returns the factor F and colour C of  surface * (1 - F) + C.
"""
import json
import math

import bpy
import numpy as np
from mathutils import Vector

from .studio_scenery import UNITY, Nodes, linear_color, veil_group, visible_value

SOFT = 'kk_suave'   # per-vertex soft-particle fade of the particle meshes (fire, glows...)


def plane_of(obj):
    mesh, world = obj.data, np.array(obj.matrix_world)
    local = np.empty(len(mesh.vertices) * 3, np.float64)
    mesh.vertices.foreach_get('co', local)
    points = (np.c_[local.reshape(-1, 3), np.ones(len(mesh.vertices))] @ world.T)[:, :3]
    middle = points.mean(0)
    _, _, axes = np.linalg.svd(points - middle)
    eu, ev, normal = axes
    u, v = (points - middle) @ eu, (points - middle) @ ev
    centre = middle + eu * (u.min() + u.max()) / 2 + ev * (v.min() + v.max()) / 2
    u, v = (points - centre) @ eu, (points - centre) @ ev
    half = ((u.max() - u.min()) / 2, (v.max() - v.min()) / 2)
    area = 0.0
    for poly in mesh.polygons:
        ids = list(poly.vertices)
        for i in range(1, len(ids) - 1):
            a, b, c = points[ids[0]], points[ids[i]], points[ids[i + 1]]
            area += np.linalg.norm(np.cross(b - a, c - a)) / 2
    layers = max(1, int(round(area / max(4 * half[0] * half[1], 1e-9))))
    # texture coordinates are affine in the plane: fit  uv = [u v 1] @ A
    uv_layer = mesh.uv_layers.get('UVMap')
    fit = None
    if uv_layer is not None:
        rows, uvs = [], []
        for loop, data in zip(mesh.loops, uv_layer.data):
            rows.append((u[loop.vertex_index], v[loop.vertex_index], 1.0))
            uvs.append(tuple(data.uv))
        fit, *_ = np.linalg.lstsq(np.array(rows), np.array(uvs), rcond=None)
    return dict(centre=centre, normal=normal, eu=eu, ev=ev, half=half, layers=layers, uv=fit)


def setup(veils, data, builder, camera):
    group = veil_group(builder.tag)
    for node in list(group.nodes):
        if node.type != 'GROUP_OUTPUT':
            group.nodes.remove(node)
    out = next(node for node in group.nodes if node.type == 'GROUP_OUTPUT')
    g = Nodes(group)
    soft = (data.get('camara') or {}).get('particulas_suaves', True)
    geometry = group.nodes.new('ShaderNodeNewGeometry')
    view = group.nodes.new('ShaderNodeCameraData')
    position, incoming = geometry.outputs['Position'], geometry.outputs['Incoming']
    eye = g.vec('ADD', position, g.vec('SCALE', incoming, scale=view.outputs['View Distance']))   # camera C
    ray = g.vec('SUBTRACT', position, eye)                                                       # P - C
    depth = view.outputs['View Z Depth']
    factor, colour = 0.0, (0.0, 0.0, 0.0, 1.0)
    # farthest from the exported camera first, as Unity sorts transparent objects
    origin = np.array(camera.matrix_world.translation) if camera else np.zeros(3)
    planes = [(obj, plane_of(obj)) for obj in veils]
    planes.sort(key=lambda item: -np.linalg.norm(item[1]['centre'] - origin))
    for obj, plane in planes:
        info = json.loads(obj['kk_velo'])
        additive = info['shader'] == 'Particles/Additive'
        tint = linear_color(info['colores'].get('_TintColor', [0.5, 0.5, 0.5, 0.5]))
        normal = tuple(plane['normal'])
        t = g.math('DIVIDE', g.math('SUBTRACT', float(np.dot(plane['normal'], plane['centre'])),
                                    g.vec('DOT_PRODUCT', eye, normal)),
                   g.vec('DOT_PRODUCT', ray, normal))
        valid = g.math('MULTIPLY', g.math('GREATER_THAN', t, 0.0), g.math('LESS_THAN', t, 1.0))
        hit = g.vec('SUBTRACT', g.vec('ADD', eye, g.vec('SCALE', ray, scale=t)), tuple(plane['centre']))
        u, v = g.vec('DOT_PRODUCT', hit, tuple(plane['eu'])), g.vec('DOT_PRODUCT', hit, tuple(plane['ev']))
        inside = g.math('MULTIPLY', g.math('LESS_THAN', g.math('ABSOLUTE', u), plane['half'][0] + 1e-4),
                        g.math('LESS_THAN', g.math('ABSOLUTE', v), plane['half'][1] + 1e-4))
        alpha = g.math('MULTIPLY', valid, inside)
        if soft:
            behind = g.math('MULTIPLY', g.math('SUBTRACT', 1.0, t), depth)
            fade = g.math('MULTIPLY', behind, info['valores'].get('_InvFade', 1.0), clamp=True)
            alpha = g.math('MULTIPLY', alpha, fade)
        rgb = tuple(2 * c for c in tint[:3]) + (1.0,)
        strength = 2 * tint[3]
        entry = info['texturas'].get('_MainTex')
        if entry is not None and plane['uv'] is not None:
            a = plane['uv']
            coords = group.nodes.new('ShaderNodeCombineXYZ')
            for axis in range(2):
                value = g.math('MULTIPLY_ADD', u, float(a[0, axis]),
                               g.math('MULTIPLY_ADD', v, float(a[1, axis]), float(a[2, axis])))
                scale, offset = entry['escala'][axis], entry['desplazamiento'][axis]
                g.l.new(g.math('MULTIPLY_ADD', value, scale, offset), coords.inputs[axis])
            image = group.nodes.new('ShaderNodeTexImage')
            image.image = builder.image(entry['textura'])
            image.extension = 'REPEAT'
            g.l.new(coords.outputs[0], image.inputs[0])
            rgb = g.mix('MULTIPLY', 1.0, rgb, image.outputs['Color'])
            alpha = g.math('MULTIPLY', alpha, image.outputs['Alpha'])
        alpha = g.math('MULTIPLY', alpha, visible_value(group, obj))   # Timeline switches it on and off
        alpha = g.math('MULTIPLY', alpha, strength, clamp=not additive)
        alpha_node = alpha.node
        alpha_node.name = alpha_node.label = 'Alfa ' + obj.name
        for _ in range(plane['layers']):
            if additive:
                colour = g.mix('ADD', alpha, colour, rgb)
            else:
                colour = g.mix('MIX', alpha, colour, rgb)
                factor = g.math('MULTIPLY_ADD', alpha, g.math('SUBTRACT', 1.0, factor), factor)
        obj['kk_velo_capas'] = plane['layers']
    if not hasattr(factor, 'is_output'):
        node = group.nodes.new('ShaderNodeValue'); node.outputs[0].default_value = factor
        factor = node.outputs[0]
    if not hasattr(colour, 'is_output'):
        node = group.nodes.new('ShaderNodeRGB'); node.outputs[0].default_value = colour
        colour = node.outputs[0]
    g.l.new(factor, out.inputs['Factor'])
    g.l.new(colour, out.inputs['Color'])


# ---------------------------------------------------------------- soft particles of the other effects

def subdivide(mesh, cuts):
    """Billboards come as pairs of triangles: back to quads, then a grid, so the fade can vary across them."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.join_triangles(bm, faces=bm.faces[:], cmp_uvs=True, angle_face_threshold=0.05,
                             angle_shape_threshold=math.pi)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    bm.to_mesh(mesh)
    bm.free()


def opaque_bvh(objects):
    """One BVH of everything that writes Unity's depth texture (opaque and cut-out surfaces)."""
    from mathutils.bvhtree import BVHTree
    points, triangles, offset = [], [], 0
    for obj in objects:
        mesh = obj.data
        count = len(mesh.vertices)
        if not count:
            continue
        co = np.empty(count * 3, np.float64)
        mesh.vertices.foreach_get('co', co)
        world = np.array(obj.matrix_world)
        points.append(co.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3])
        if hasattr(mesh, 'calc_loop_triangles'):
            mesh.calc_loop_triangles()
        tris = np.empty(len(mesh.loop_triangles) * 3, np.int64)
        mesh.loop_triangles.foreach_get('vertices', tris)
        triangles.append(tris.reshape(-1, 3) + offset)
        offset += count
    if not points:
        return None
    return BVHTree.FromPolygons(np.concatenate(points).tolist(), np.concatenate(triangles).tolist(),
                                all_triangles=True)


def soft_fade(obj, bvh, camera):
    """saturate(InvFade * (scene depth - particle depth)) at each vertex, as seen from this camera."""
    mesh = obj.data
    invfade = obj[SOFT]
    count = len(mesh.vertices)
    co = np.empty(count * 3, np.float64)
    mesh.vertices.foreach_get('co', co)
    world = np.array(obj.matrix_world)
    points = co.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
    view = camera.matrix_world
    origin = view.translation.copy()
    forward = -(view.to_3x3() @ Vector((0, 0, 1))).normalized()
    fade = np.ones(count, np.float32)
    for i, point in enumerate(points):
        ray = Vector(point) - origin
        part = ray.dot(forward)
        direction = ray.normalized()
        start = origin
        for _ in range(8):
            hit, normal, _, _ = bvh.ray_cast(start, direction, 1e4)
            if hit is None or normal.dot(direction) < 0:
                break
            start = hit + direction * 1e-4   # a back face: Unity culls it, so it writes no depth
        if hit is not None:
            fade[i] = min(max(invfade * ((hit - origin).dot(forward) - part), 0.0), 1.0)
    return fade


def write_fade(mesh, fade):
    attribute = mesh.attributes.get(SOFT) or mesh.attributes.new(SOFT, 'FLOAT', 'POINT')
    attribute.data.foreach_set('value', fade)
    mesh.update()


_BVH = {}


def bake_soft_fade(particles, opaque, data, camera, key=None):
    """Unity's soft particles for the particle meshes that are not one plane (fire, glows): their alpha
    fades where they come close to the surfaces behind them. Baked per vertex (attribute kk_suave,
    which the particle materials multiply in) for the exported camera; update_soft_fade redoes it
    for another camera."""
    soft = (data.get('camara') or {}).get('particulas_suaves', True)
    bvh = opaque_bvh(opaque) if soft and camera is not None else None
    if key is not None and bvh is not None:
        _BVH[key] = bvh
    for obj in particles:
        mesh = obj.data
        material = next((m for m in mesh.materials if m is not None and UNITY in m), None)
        invfade = json.loads(material[UNITY])['valores'].get('_InvFade', 0.0) if material else 0.0
        if bvh is None or invfade <= 0:
            write_fade(mesh, np.ones(len(mesh.vertices), np.float32))
            continue
        # cells of about a quarter of the fade distance
        co = np.empty(len(mesh.vertices) * 3, np.float64)
        mesh.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3) * np.array(obj.matrix_world.to_scale())
        edges = np.empty(len(mesh.edges) * 2, np.int64)
        mesh.edges.foreach_get('vertices', edges)
        edges = edges.reshape(-1, 2)
        side = float(np.median(np.linalg.norm(co[edges[:, 0]] - co[edges[:, 1]], axis=1))) if len(edges) else 0.0
        cuts = int(min(16, max(1, math.ceil(side * invfade * 4) - 1)))
        subdivide(mesh, cuts)
        obj[SOFT] = invfade
        obj['kk_suave_cortes'] = cuts
        write_fade(mesh, soft_fade(obj, bvh, camera))


def update_soft_fade(scene, camera=None, opaque=None):
    """Recompute the soft-particle fade for the scene's camera (call it per frame when the camera moves)."""
    camera = camera or scene.camera
    targets = [o for o in scene.objects if o.type == 'MESH' and SOFT in o and o[SOFT] > 0]
    if camera is None or not targets:
        return 0
    key = scene.name
    if key not in _BVH:
        if opaque is None:
            return 0
        _BVH[key] = opaque_bvh(opaque)
    for obj in targets:
        write_fade(obj.data, soft_fade(obj, _BVH[key], camera))
    return len(targets)
