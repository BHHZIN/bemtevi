"""Fixed mesh constructors and additive transactions for a new managed scene."""
from __future__ import annotations

import math

SEGMENTS = 24
LATITUDES = 12


def _box(x, y, z):
    return [
        (-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z),
        (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z),
    ], [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
        (2, 3, 7, 6), (3, 0, 4, 7)]


def _ring(x, y, z):
    return [(x * math.cos(2 * math.pi * i / SEGMENTS),
             y * math.sin(2 * math.pi * i / SEGMENTS), z) for i in range(SEGMENTS)]


def _join_rings(faces, lower, upper):
    for i in range(SEGMENTS):
        j = (i + 1) % SEGMENTS
        faces.append((lower + i, lower + j, upper + j, upper + i))


def _cylinder(x, y, z):
    vertices = _ring(x, y, -z) + _ring(x, y, z)
    faces = [tuple(reversed(range(SEGMENTS))), tuple(range(SEGMENTS, 2 * SEGMENTS))]
    _join_rings(faces, 0, SEGMENTS)
    return vertices, faces


def _sphere(x, y, z):
    vertices = [(0, 0, -z)]
    for j in range(1, LATITUDES):
        angle = math.pi * j / LATITUDES
        vertices.extend(_ring(x * math.sin(angle), y * math.sin(angle), -z * math.cos(angle)))
    top = len(vertices)
    vertices.append((0, 0, z))
    faces = [(0, 1 + (i + 1) % SEGMENTS, 1 + i) for i in range(SEGMENTS)]
    for j in range(LATITUDES - 2):
        _join_rings(faces, 1 + j * SEGMENTS, 1 + (j + 1) * SEGMENTS)
    last = top - SEGMENTS
    faces.extend((last + i, last + (i + 1) % SEGMENTS, top) for i in range(SEGMENTS))
    return vertices, faces


def _triangular_prism(x, y, z):
    return [(-x, -y, -z), (x, -y, -z), (0, -y, z), (-x, y, -z), (x, y, -z), (0, y, z)], [
        (0, 1, 2), (3, 5, 4), (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0),
    ]


def _pyramid(x, y, z):
    return [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z), (0, 0, z)], [
        (3, 2, 1, 0), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4),
    ]


_GENERATORS = {
    "box": _box, "sphere": _sphere, "cylinder": _cylinder,
    "triangular_prism": _triangular_prism, "pyramid": _pyramid,
}


def geometry(primitive):
    """Closed, fixed-resolution mesh with the requested local bounding dimensions."""
    return _GENERATORS[primitive["kind"]](*(value / 2 for value in primitive["dimensions"]))


class SceneBatch:
    """Only own data-block references created during this one request."""

    def __init__(self, bpy, scene):
        self.bpy = bpy
        self.scene = scene
        self.objects = []
        self.meshes = []
        self.materials = []

    def add(self, primitive):
        vertices, faces = geometry(primitive)
        mesh = self.bpy.data.meshes.new(primitive["name"])
        self.meshes.append(mesh)
        mesh.from_pydata(vertices, [], faces)
        mesh.update()

        obj = self.bpy.data.objects.new(primitive["name"], mesh)
        self.objects.append(obj)
        obj.location = primitive["position"]
        obj.rotation_euler = tuple(math.radians(value) for value in primitive["rotation"])
        obj.color = primitive["color"]

        material = self.bpy.data.materials.new(primitive["name"] + " Material")
        self.materials.append(material)
        material.diffuse_color = primitive["color"]
        material.use_nodes = True
        shader = material.node_tree.nodes.get("Principled BSDF")
        if shader is not None:
            shader.inputs["Base Color"].default_value = primitive["color"]
            shader.inputs["Alpha"].default_value = primitive["color"][3]
        mesh.materials.append(material)
        self.scene.collection.objects.link(obj)

    def rollback(self):
        """Unlink only transaction-owned objects. Preserve other users of data-blocks."""
        ok = True
        for collection, records in (
            (self.bpy.data.objects, self.objects),
            (self.bpy.data.meshes, self.meshes),
            (self.bpy.data.materials, self.materials),
        ):
            for block in reversed(records):
                try:
                    if records is self.objects or block.users == 0:
                        collection.remove(block, do_unlink=True)
                except ReferenceError:
                    # Already removed from Blender by the operator.
                    pass
                except Exception:
                    ok = False
            records.clear()
        return ok

    def commit(self):
        # The scene owns the created pieces now; never retain or remove them on
        # cancellation of a later independent request.
        self.objects.clear()
        self.meshes.clear()
        self.materials.clear()


class SceneSession:
    """Bind scene creation to the original empty in-memory scene."""

    def __init__(self, bpy):
        self.bpy = bpy
        self.scene = None
        self.scene_pointer = None
        self.collection_pointer = None
        self.revoked = False
        self.seen = set()
        self.created = 0

    def bind(self, window):
        scene = window.scene
        if len(self.bpy.data.scenes) != 1 or len(scene.objects):
            self.revoked = True
            raise RuntimeError("Managed scene must start empty.")
        self.scene = scene
        self.scene_pointer = scene.as_pointer()
        self.collection_pointer = scene.collection.as_pointer()

    def verify(self, window):
        if self.revoked or self.scene is None:
            raise RuntimeError("Managed scene authorization is unavailable.")
        if (window.scene.as_pointer() != self.scene_pointer
                or window.scene.collection.as_pointer() != self.collection_pointer
                or len(self.bpy.data.scenes) != 1):
            self.revoked = True
            raise RuntimeError("Managed scene identity changed.")
        if self.bpy.context.mode != "OBJECT":
            raise RuntimeError("Managed scene requires Object Mode.")

    def revoke(self, *_args):
        self.revoked = True
