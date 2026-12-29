"""Independent readback of an agent-created .blend. Never saves to its source."""
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

out = Path(sys.argv[sys.argv.index("--") + 1])
meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
objects = []
points = []
for obj in meshes:
    world = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    points.extend(world)
    objects.append({
        "name": obj.name,
        "vertices": len(obj.data.vertices),
        "edges": len(obj.data.edges),
        "faces": len(obj.data.polygons),
        "location": [round(v, 3) for v in obj.location],
        "dimensions": [round(v, 3) for v in obj.dimensions],
        "rotation": [round(v, 3) for v in obj.rotation_euler],
        "materials": [m.name for m in obj.data.materials if m],
    })
result = {"mesh_count": len(objects), "vertices": sum(o["vertices"] for o in objects),
          "faces": sum(o["faces"] for o in objects), "objects": objects,
          "materials": sorted({m for o in objects for m in o["materials"]})}
(out / "geometry.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
if not points:
    sys.exit(0)
center = sum(points, Vector((0, 0, 0))) / len(points)
radius = max(0.5, max((p-center).length for p in points))
scene = bpy.context.scene
# Workbench uses diffuse_color instead of the shader color. Mirror the actual
# unlinked base colors in this unsaved verifier copy only.
for material in bpy.data.materials:
    if material.node_tree:
        node = next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
        if node:
            color = node.inputs.get("Base Color")
            if color is not None and not color.is_linked:
                material.diffuse_color = list(color.default_value)
scene.render.engine = "BLENDER_WORKBENCH"
scene.render.resolution_x = 800
scene.render.resolution_y = 800
scene.render.resolution_percentage = 100
scene.display.shading.color_type = "MATERIAL"
scene.display.shading.light = "STUDIO"
scene.display.shading.show_cavity = True
scene.display.shading.background_type = "WORLD"
scene.world.color = (0.23, 0.23, 0.23)
camera_data = bpy.data.cameras.new("Verifier camera")
camera = bpy.data.objects.new("Verifier camera", camera_data)
scene.collection.objects.link(camera)
scene.camera = camera
camera_data.type = "ORTHO"
camera_data.ortho_scale = max(2.0, radius * 2.7)
for i, direction in enumerate(((1,-1,.72),(-1,1,.85)), 1):
    camera.location = center + Vector(direction).normalized() * radius * 3.5
    camera.rotation_euler = (center-camera.location).to_track_quat("-Z","Y").to_euler()
    scene.render.filepath = str(out / f"model-view-{i}.png")
    bpy.ops.render.render(write_still=True)
