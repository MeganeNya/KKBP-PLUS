"""Evaluates a Blender material's node tree on many samples at once with numpy, the way EEVEE shades them,
to check it without rendering.

Samples, in Blender world space: N (smooth vertex normal, not turned), V (towards the camera), T (the
UVMap MikkTSpace tangent) and w (its sign: B = w cross(N, T)), front (bool), uv {'UVMap': (n, 2), ...}.
EEVEE turns N, T and w on back faces; the Normal Map node builds w' cross(N', T') from those.
Image nodes are sampled through textures[label](uv) -> (n, 4) after their wrapping.
Groups whose name starts with a key of overrides return those outputs (the light group's drivers, veils)."""

import numpy as np


def normalize(v):
    length = np.linalg.norm(v, axis=1, keepdims=True)
    return np.where(length > 0, v / np.where(length > 0, length, 1.0), 0.0)


def compatible_pow(a, b):
    with np.errstate(all='ignore'):
        result = np.where(b == 0, 1.0, np.where(a == 0, 0.0, np.power(np.abs(a), b)))
    return np.where(a < 0, np.nan, result)   # flagged: the copies never raise negatives to a power


class Evaluator:
    def __init__(self, samples, textures, overrides, n):
        self.s, self.textures, self.overrides, self.n = samples, textures, overrides, n
        self.flip = np.where(samples['front'], 1.0, -1.0)[:, None]
        self.memo = {}
        self.warnings = set()

    # ------------------------------------------------------------ shaders

    def shade(self, material):
        tree = material.node_tree
        out = next(n for n in tree.nodes if n.bl_idname == 'ShaderNodeOutputMaterial' and n.is_active_output)
        return self.shader(tree, out.inputs['Surface'], ())

    def shader(self, tree, socket, path):
        n = self.n
        if not socket.is_linked:
            return np.zeros((n, 3)), np.zeros(n)
        node = socket.links[0].from_node
        kind = node.bl_idname
        if kind == 'ShaderNodeEmission':
            color = self.value(tree, node.inputs['Color'], path)
            return color * self.value(tree, node.inputs['Strength'], path)[:, None], np.ones(n)
        if kind == 'ShaderNodeBsdfTransparent':
            transmission = self.value(tree, node.inputs['Color'], path)
            return np.zeros((n, 3)), 1.0 - transmission.mean(1)
        if kind == 'ShaderNodeMixShader':
            f = self.value(tree, node.inputs[0], path)
            ca, aa = self.shader(tree, node.inputs[1], path)
            cb, ab = self.shader(tree, node.inputs[2], path)
            return ca * (1 - f)[:, None] + cb * f[:, None], aa * (1 - f) + ab * f
        if kind == 'ShaderNodeAddShader':
            ca, aa = self.shader(tree, node.inputs[0], path)
            cb, ab = self.shader(tree, node.inputs[1], path)
            # Add Shader sums transmittances. Each coverage is one minus transmission.
            return ca + cb, np.clip(aa + ab - 1.0, 0.0, 1.0)
        raise ValueError('shader node ' + kind)

    # ------------------------------------------------------------ data

    def value(self, tree, socket, path):
        """An input socket's value: (n,) for numbers, (n, 3) for vectors and colours."""
        want = socket.type
        if socket.is_linked:
            link = socket.links[0]
            got = self.output(tree, link.from_node, link.from_socket, path)
            have = link.from_socket.type
            if want in ('VALUE', 'INT', 'BOOLEAN'):
                if have in ('VECTOR', 'RGBA'):
                    self.warnings.add('vector/colour into a number: %s -> %s' % (link.from_node.name, link.to_node.name))
                    return got.mean(1)
                return got
            if have in ('VALUE', 'INT', 'BOOLEAN'):
                return np.repeat(got[:, None], 3, 1)
            return got
        d = socket.default_value
        if want in ('VALUE', 'INT', 'BOOLEAN'):
            return np.full(self.n, float(d))
        return np.tile(np.array(tuple(d)[:3], float), (self.n, 1))

    def output(self, tree, node, socket, path):
        key = (tuple(p[1].name for p in path), tree.name, node.name, socket.identifier)
        if key not in self.memo:
            self.memo[key] = self.compute(tree, node, socket, path)
        return self.memo[key]

    def compute(self, tree, node, socket, path):
        n, kind = self.n, node.bl_idname
        val = lambda i: self.value(tree, node.inputs[i], path)
        if kind == 'NodeReroute':
            return val(0)
        if kind == 'ShaderNodeValue':
            return np.full(n, float(node.outputs[0].default_value))
        if kind == 'ShaderNodeRGB':
            return np.tile(np.array(tuple(node.outputs[0].default_value)[:3], float), (n, 1))
        if kind == 'ShaderNodeMath':
            a, b, c = val(0), val(1), val(2)
            op = node.operation
            with np.errstate(all='ignore'):
                r = {'ADD': lambda: a + b, 'SUBTRACT': lambda: a - b, 'MULTIPLY': lambda: a * b,
                     'DIVIDE': lambda: np.where(b != 0, a / np.where(b != 0, b, 1), 0.0),
                     'MULTIPLY_ADD': lambda: a * b + c, 'MINIMUM': lambda: np.minimum(a, b),
                     'MAXIMUM': lambda: np.maximum(a, b), 'POWER': lambda: compatible_pow(a, b),
                     'ABSOLUTE': lambda: np.abs(a), 'GREATER_THAN': lambda: (a > b).astype(float),
                     'LESS_THAN': lambda: (a < b).astype(float), 'FLOOR': lambda: np.floor(a),
                     'CEIL': lambda: np.ceil(a), 'INVERSE_SQRT': lambda: np.where(a > 0, 1 / np.sqrt(np.where(a > 0, a, 1)), 0.0),
                     'SQRT': lambda: np.sqrt(np.maximum(a, 0)), 'FRACT': lambda: a - np.floor(a), 'ROUND': lambda: np.floor(a + .5),
                     'TRUNC': lambda: np.trunc(a), 'SINE': lambda: np.sin(a), 'COSINE': lambda: np.cos(a),
                     'COMPARE': lambda: (np.abs(a - b) <= np.maximum(c, 1e-5)).astype(float),
                     'LOGARITHM': lambda: np.where((a > 0) & (b > 0), np.log(np.where(a > 0, a, 1)) / np.log(np.where(b > 0, b, 2)), 0.0)}[op]()
            if op == 'POWER' and np.any(a < 0):
                self.warnings.add('power of a negative number: ' + node.name)
            return np.clip(r, 0, 1) if node.use_clamp else r
        if kind == 'ShaderNodeVectorMath':
            op = node.operation
            a, b, c, s = val(0), val(1), val(2), val(3)
            with np.errstate(all='ignore'):
                if op == 'DOT_PRODUCT':
                    r = (a * b).sum(1)
                    return r if socket.identifier == 'Value' else np.repeat(r[:, None], 3, 1)
                if op == 'LENGTH':
                    return np.linalg.norm(a, axis=1)
                r = {'ADD': lambda: a + b, 'SUBTRACT': lambda: a - b, 'MULTIPLY': lambda: a * b,
                     'DIVIDE': lambda: np.where(b != 0, a / np.where(b != 0, b, 1), 0.0),
                     'MULTIPLY_ADD': lambda: a * b + c, 'SCALE': lambda: a * s[:, None],
                     'NORMALIZE': lambda: normalize(a), 'MINIMUM': lambda: np.minimum(a, b),
                     'MAXIMUM': lambda: np.maximum(a, b), 'CEIL': lambda: np.ceil(a), 'FLOOR': lambda: np.floor(a), 'FRACTION': lambda: a - np.floor(a),
                     'ABSOLUTE': lambda: np.abs(a), 'CROSS_PRODUCT': lambda: np.cross(a, b),
                     'REFLECT': lambda: a - 2 * (a * normalize(b)).sum(1, keepdims=True) * normalize(b)}[op]()
            return r if socket.identifier != 'Value' else r.mean(1)
        if kind == 'ShaderNodeSeparateXYZ':
            return val(0)[:, 'XYZ'.index(socket.name)]
        if kind == 'ShaderNodeCombineXYZ':
            return np.stack([val(0), val(1), val(2)], 1)
        if kind == 'ShaderNodeSeparateColor':
            if node.mode != 'RGB':
                raise ValueError('separate colour mode ' + node.mode)
            return val(0)[:, ['Red', 'Green', 'Blue'].index(socket.name)]
        if kind == 'ShaderNodeMix':
            if node.data_type == 'RGBA':
                f, a, b = val(0), val(6), val(7)
            elif node.data_type == 'FLOAT':
                f, a, b = val(0), val(2), val(3)
            else:
                f, a, b = val(0), val(4), val(5)
            if node.clamp_factor:
                f = np.clip(f, 0, 1)
            f = f[:, None] if a.ndim == 2 else f
            blend = node.blend_type if node.data_type == 'RGBA' else 'MIX'
            r = {'MIX': lambda: a + (b - a) * f, 'ADD': lambda: a + b * f, 'SUBTRACT': lambda: a - b * f,
                 'MULTIPLY': lambda: a * (1 - f + b * f)}[blend]()
            return np.clip(r, 0, 1) if getattr(node, 'clamp_result', False) else r
        if kind == 'ShaderNodeUVMap':
            uv = self.s['uv'][node.uv_map]
            return np.concatenate([uv, np.zeros((n, 1))], 1)
        if kind == 'ShaderNodeTexCoord':
            assert socket.name == 'Window'
            return np.concatenate([self.s['dot'], np.zeros((n, 1))], 1)
        if kind == 'ShaderNodeMapping':
            if node.vector_type != 'POINT' or any(node.inputs['Rotation'].default_value):
                raise ValueError('mapping ' + node.vector_type)
            return val('Location') + val('Vector') * val('Scale')
        if kind == 'ShaderNodeTexImage':
            uv = val('Vector')[:, :2]
            uv = uv - np.floor(uv) if node.extension == 'REPEAT' else np.clip(uv, 0, 1)
            rgba = self.textures[node.label](uv)
            return rgba[:, :3] if socket.name == 'Color' else rgba[:, 3]
        if kind == 'ShaderNodeNewGeometry':
            if socket.name == 'Normal':
                return self.s['N'] * self.flip
            if socket.name == 'Position':   # the surface point is the world origin
                return np.zeros((n, 3))
            if socket.name == 'Incoming':
                return self.s['V']
            if socket.name == 'Backfacing':
                return 1.0 - self.s['front'].astype(float)
            raise ValueError('geometry output ' + socket.name)
        if kind == 'ShaderNodeNormalMap':
            if node.space != 'TANGENT' or node.uv_map not in ('', 'UVMap'):
                raise ValueError('normal map %s %s' % (node.space, node.uv_map))
            texel = val('Color') * 2.0 - 1.0
            normal = self.s['N'] * self.flip
            tangent = self.s['T'] * self.flip
            sign = self.s['w'][:, None] * self.flip
            bitangent = sign * np.cross(normal, tangent)
            bent = normalize(texel[:, :1] * tangent + texel[:, 1:2] * bitangent + texel[:, 2:3] * normal)
            strength = np.maximum(val('Strength'), 0.0)[:, None]
            return normalize(normal + (bent - normal) * strength)
        if kind == 'ShaderNodeVertexColor':
            return np.ones(n) if socket.type == 'VALUE' else np.ones((n, 3))
        if kind == 'ShaderNodeAttribute':
            return np.zeros(n) if socket.type == 'VALUE' else np.zeros((n, 3))
        if kind == 'ShaderNodeGroup':
            name = node.node_tree.name
            for prefix, outputs in self.overrides.items():
                if name.startswith(prefix):
                    if socket.name in outputs:
                        return outputs[socket.name]
                    return np.zeros(n) if socket.type == 'VALUE' else np.zeros((n, 3))
            inner = node.node_tree
            out = next(x for x in inner.nodes if x.bl_idname == 'NodeGroupOutput' and x.is_active_output)
            target = next(x for x in out.inputs if x.identifier == socket.identifier)
            return self.value(inner, target, path + ((tree, node),))
        if kind == 'NodeGroupInput':
            outer_tree, group_node = path[-1]
            source = next(x for x in group_node.inputs if x.identifier == socket.identifier)
            return self.value(outer_tree, source, path[:-1])
        raise ValueError('node ' + kind)
