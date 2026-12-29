"""Blender headless blockout builder. Run with: blender --background --python build_blockout.py -- args.json"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy  # type: ignore


def _argv_after_double_dash() -> list[str]:
    if "--" not in sys.argv:
        return []
    return sys.argv[sys.argv.index("--") + 1 :]


def _clear_scene() -> None:
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for block in bpy.data.meshes:
        bpy.data.meshes.remove(block)


def _add_cube(name: str, location: tuple[float, float, float], scale: tuple[float, float, float]) -> None:
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=location)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale


def _look_at(obj: bpy.types.Object, target: tuple[float, float, float]) -> None:
    direction = (
        target[0] - obj.location.x,
        target[1] - obj.location.y,
        target[2] - obj.location.z,
    )
    obj.rotation_euler = (
        math.atan2(math.hypot(direction[0], direction[1]), direction[2] if direction[2] else 0.0001),
        0.0,
        math.atan2(direction[0], direction[1] if direction[1] else 0.0001),
    )


def build(mission: dict, out_dir: Path) -> None:
    _clear_scene()
    terrain = mission["environment"]["base_terrain_size"]
    _add_cube(
        "Ground_Blockout",
        (terrain[0] * 0.25, terrain[2] * 0.25, -0.5),
        (terrain[0], terrain[2], 1.0),
    )

    routes = mission.get("route_splines") or []
    for route in routes:
        points = route.get("points") or []
        for index in range(len(points) - 1):
            a = points[index]["pos"]
            b = points[index + 1]["pos"]
            mid = ((a[0] + b[0]) * 0.5, (a[2] + b[2]) * 0.5, (a[1] + b[1]) * 0.5)
            dx = b[0] - a[0]
            dy = b[2] - a[2]
            dz = b[1] - a[1]
            length = math.sqrt(dx * dx + dy * dy + dz * dz)
            width = max(2.0, float(points[index].get("width", 6.5)))
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=mid)
            seg = bpy.context.active_object
            seg.name = f"Road_{route.get('id', 'route')}_{index}"
            seg.scale = (width, max(length, 0.1), 0.2)
            seg.rotation_euler[2] = math.atan2(dx, dy)

    for hazard in mission.get("hazards") or []:
        pos = hazard["position"]
        size = hazard["size"]
        _add_cube(
            f"Hazard_{hazard['type']}_{hazard['id']}",
            (pos[0], pos[2], pos[1]),
            (size[0], size[2], size[1]),
        )

    for anchor in mission.get("winch_anchors") or []:
        pos = anchor["position"]
        _add_cube(f"WinchAnchor_{anchor['id']}", (pos[0], pos[2], pos[1]), (1.2, 1.2, 1.2))

    for prop in mission.get("props_scatter") or []:
        pos = prop["position"]
        _add_cube(f"Prop_{prop['prefab_id']}", (pos[0], pos[2], pos[1] + 0.5), (1.0, 1.0, 1.0))

    delivery = mission["delivery_zone"]
    pos = delivery["position"]
    radius = max(0.5, float(delivery["radius"]))
    bpy.ops.mesh.primitive_cylinder_add(radius=radius, depth=0.5, location=(pos[0], pos[2], pos[1]))
    bpy.context.active_object.name = f"DeliveryZone_{delivery['id']}"

    camera_data = bpy.data.cameras.new("TopDown")
    camera = bpy.data.objects.new("TopDown", camera_data)
    bpy.context.scene.collection.objects.link(camera)
    camera.location = (terrain[0] * 0.25, terrain[2] * 0.25, max(terrain[0], terrain[2]) * 0.9)
    camera.rotation_euler = (0.0, 0.0, 0.0)
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = max(terrain[0], terrain[2]) * 1.05
    bpy.context.scene.camera = camera

    light_data = bpy.data.lights.new(name="Sun", type="SUN")
    light = bpy.data.objects.new(name="Sun", object_data=light_data)
    bpy.context.scene.collection.objects.link(light)
    light.location = (0.0, 0.0, 80.0)

    out_dir.mkdir(parents=True, exist_ok=True)
    blend_path = out_dir / "blockout.blend"
    glb_path = out_dir / "blockout.glb"
    fbx_path = out_dir / "blockout.fbx"
    png_path = out_dir / "preview_topdown.png"

    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    bpy.ops.export_scene.gltf(filepath=str(glb_path), export_format="GLB")
    try:
        bpy.ops.export_scene.fbx(filepath=str(fbx_path))
    except Exception:
        pass

    scene = bpy.context.scene
    scene.render.filepath = str(png_path)
    scene.render.resolution_x = 1024
    scene.render.resolution_y = 1024
    scene.render.image_settings.file_format = "PNG"
    bpy.ops.render.render(write_still=True)


def main() -> None:
    args = _argv_after_double_dash()
    if len(args) < 2:
        raise SystemExit("Usage: blender --background --python build_blockout.py -- mission.json out_dir")
    mission_path = Path(args[0])
    out_dir = Path(args[1])
    mission = json.loads(mission_path.read_text(encoding="utf-8"))
    build(mission, out_dir)


if __name__ == "__main__":
    main()
