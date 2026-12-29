"""Initialize only the disposable managed Blender preferences, without scene edits."""
import os
import re
from pathlib import Path

import bpy

bpy.context.preferences.view.show_splash = False
bpy.context.preferences.filepaths.use_scripts_auto_execute = False
bpy.ops.wm.save_userpref()

new_project = os.environ.pop("BTV_BLENDER_NEW_PROJECT", "")
if new_project:
    path = Path(new_project)
    if (not path.is_absolute() or path.parent.resolve(strict=True) != path.parent or path.name != "Untitled.blend"
            or not re.fullmatch(r"managed-[0-9a-f]{32}", path.parent.name) or path.exists() or path.is_symlink()):
        raise RuntimeError("Invalid disposable Blender project path.")
    # Serialize the unchanged factory-startup scene once. No geometry or
    # model-supplied script is involved, and the user can save normally later.
    bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
