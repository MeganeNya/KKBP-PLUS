"""Small toolkit over Blender's SDF grid nodes (OpenVDB), driven from numpy.

Every function works with plain arrays: vertices (n, 3) in millimetres and triangles (m, 3).
Nothing here needs extra Python packages, so it runs on any Blender 5.0+ build.
"""
import bpy
import numpy as np


def new_mesh(name, verts, tris):
    """Fast Mesh from arrays."""
    verts = np.asarray(verts, np.float32)
    tris = np.asarray(tris, np.int32)
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(verts))
    me.vertices.foreach_set("co", verts.ravel())
    sides = tris.shape[1] if len(tris) else 3
    me.loops.add(tris.size)
    me.loops.foreach_set("vertex_index", tris.ravel())
    me.polygons.add(len(tris))
    me.polygons.foreach_set("loop_start", np.arange(0, tris.size, sides, dtype=np.int32))
    me.update(calc_edges=True)
    return me


def read_mesh(me):
    """Vertices and triangles of a Mesh (quads are split)."""
    v = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", v)
    me.calc_loop_triangles()
    t = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", t)
    return v.reshape(-1, 3), t.reshape(-1, 3)


class Graph:
    """Builds a geometry node tree with calls and evaluates it once.

        g = Graph()
        body = g.sdf(verts, tris, voxel)
        result = g.run(g.to_mesh(g.offset(body, 0.5)))
    """

    def __init__(self):
        self.tree = bpy.data.node_groups.new("KKPrint", "GeometryNodeTree")
        self.tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        self.out = self.tree.nodes.new("NodeGroupOutput")
        self.objects, self.meshes = [], []

    # -- nodes ------------------------------------------------------------
    def node(self, kind, inputs=(), **props):
        n = self.tree.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        items = inputs.items() if isinstance(inputs, dict) else enumerate(inputs)
        for k, v in items:
            if v is None:
                continue
            s = n.inputs[k]
            if isinstance(v, bpy.types.NodeSocket):
                self.tree.links.new(v, s)
            else:
                s.default_value = v
        return n

    def geometry(self, verts, tris):
        me = new_mesh("KKPrint", verts, tris)
        ob = bpy.data.objects.new("KKPrint", me)
        self.meshes.append(me)
        self.objects.append(ob)
        n = self.node("GeometryNodeObjectInfo", {"Object": ob}, transform_space="ORIGINAL")
        return n.outputs["Geometry"]

    def sdf(self, verts, tris, voxel, band=3):
        return self.sdf_of(self.geometry(verts, tris), voxel, band)

    def sdf_of(self, geometry, voxel, band=3):
        return self.node("GeometryNodeMeshToSDFGrid", [geometry, voxel, int(band)]).outputs[0]

    def offset(self, grid, distance):
        """Grows the solid when distance > 0."""
        return self.node("GeometryNodeSDFGridOffset", [grid, distance]).outputs[0]

    def smooth(self, grid, width=1, steps=1):
        """Takes the steps out of a blocky solid."""
        n = self.node("GeometryNodeSDFGridMean", {"Grid": grid, "Width": width, "Iterations": steps})
        return n.outputs[0]

    def close(self, grid, gap):
        """Fills the cracks narrower than `gap` mm and leaves the rest of the surface where it was."""
        return self.offset(self.offset(grid, gap / 2), -gap / 2) if gap > 0 else grid

    def fillet(self, grid, steps=2):
        """Rounds the inner corners where two surfaces meet; sharp ones come out of the voxels as a row of teeth."""
        return self.node("GeometryNodeSDFGridFillet", {"Grid": grid, "Iterations": steps}).outputs[0]

    def boolean(self, op, a, *others):
        for b in others:
            n = self.node("GeometryNodeSDFGridBoolean", operation=op)
            if op == "DIFFERENCE":
                self.tree.links.new(a, n.inputs[0])
                self.tree.links.new(b, n.inputs[1])
            else:
                multi = next(s for s in n.inputs if s.is_multi_input)
                self.tree.links.new(a, multi)
                self.tree.links.new(b, multi)
            a = n.outputs[0]
        return a

    def union(self, *g):
        return self.boolean("UNION", *g)

    def to_mesh(self, grid, threshold=0.0, adaptivity=0.0):
        return self.node("GeometryNodeGridToMesh", [grid, threshold, adaptivity]).outputs[0]

    # -- evaluation -------------------------------------------------------
    def run(self, geometry, attributes=()):
        """Evaluates the tree. Returns (verts, tris) or (verts, tris, {attribute: array})."""
        self.tree.links.new(geometry, self.out.inputs[0])
        host_mesh = bpy.data.meshes.new("KKPrintHost")
        host = bpy.data.objects.new("KKPrintHost", host_mesh)
        scene = bpy.data.scenes.new("KKPrintScene")
        try:
            scene.collection.objects.link(host)
            host.modifiers.new("KKPrint", "NODES").node_group = self.tree
            layer = scene.view_layers[0]
            layer.update()                       # creates and evaluates this scene's own depsgraph
            depsgraph = layer.depsgraph
            me = host.evaluated_get(depsgraph).data
            v, t = read_mesh(me)
            if not attributes:
                return v, t
            data = {}
            for name in attributes:
                a = me.attributes.get(name)
                if a is None:
                    continue
                width, key, kind = {"FLOAT_VECTOR": (3, "vector", np.float32), "FLOAT": (1, "value", np.float32),
                                    "INT": (1, "value", np.int32), "FLOAT2": (2, "vector", np.float32),
                                    "BOOLEAN": (1, "value", bool)}[a.data_type]
                buf = np.empty(len(a.data) * width, kind)
                a.data.foreach_get(key, buf)
                data[name] = buf.reshape(-1, width) if width > 1 else buf
            return v, t, data
        finally:
            bpy.data.scenes.remove(scene)
            bpy.data.objects.remove(host)
            bpy.data.meshes.remove(host_mesh)
            self.free()

    def free(self):
        for ob in self.objects:
            bpy.data.objects.remove(ob)
        for me in self.meshes:
            bpy.data.meshes.remove(me)
        self.objects, self.meshes = [], []
        bpy.data.node_groups.remove(self.tree)


def decimate(verts, tris, target):
    """Fewer triangles where the surface is flat (Blender's edge collapse)."""
    if len(tris) <= target:
        return verts, tris
    me = new_mesh("KKPrint", verts, tris)
    ob = bpy.data.objects.new("KKPrint", me)
    scene = bpy.data.scenes.new("KKPrint")
    try:
        scene.collection.objects.link(ob)
        m = ob.modifiers.new("d", "DECIMATE")
        m.ratio = target / len(tris)
        m.use_collapse_triangulate = True
        layer = scene.view_layers[0]
        layer.update()
        return read_mesh(ob.evaluated_get(layer.depsgraph).data)
    finally:
        bpy.data.objects.remove(ob)
        bpy.data.scenes.remove(scene)
        bpy.data.meshes.remove(me)


def polish(verts, tris, steps=4, soft=0.55, back=-0.58):
    """Taubin smoothing: removes voxel-sized noise without shrinking the figure."""
    n = len(verts)
    a = np.concatenate([tris[:, 0], tris[:, 1], tris[:, 2]])
    b = np.concatenate([tris[:, 1], tris[:, 2], tris[:, 0]])        # every edge is seen once from each side
    count = np.maximum(np.bincount(a, minlength=n), 1)
    v = verts.astype(np.float64)
    for _ in range(steps):
        for k in (soft, back):
            mean = np.stack([np.bincount(a, v[b, i], minlength=n) for i in range(3)], 1) / count[:, None]
            v += k * (mean - v)
    return v
