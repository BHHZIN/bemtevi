"""Initialize disposable preferences and the locally selected factory scene."""
import os
import re
from pathlib import Path

import bpy

bpy.context.preferences.view.show_splash = False
bpy.context.preferences.filepaths.use_scripts_auto_execute = False
bpy.ops.wm.save_userpref()

new_project = os.environ.pop("BTV_BLENDER_NEW_PROJECT", "")
empty_scene = os.environ.pop("BTV_BLENDER_EMPTY_SCENE", "") == "1"
if empty_scene and not new_project:
    raise RuntimeError("Empty scene requires a new managed project.")
if new_project:
    path = Path(new_project)
    if (not path.is_absolute() or path.parent.resolve(strict=True) != path.parent or path.name != "Untitled.blend"
            or not re.fullmatch(r"managed-[0-9a-f]{32}", path.parent.name) or path.exists() or path.is_symlink()):
        raise RuntimeError("Invalid disposable Blender project path.")
    # Only the explicit scene launcher starts with an empty factory scene.
    if empty_scene:
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
