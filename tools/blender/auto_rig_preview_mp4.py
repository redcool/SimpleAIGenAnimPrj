"""把带动画的 GLB 录成 MP4（Blender Workbench 无头渲染 + ffmpeg 编码）。

用法（Windows）：

    blender -b --factory-startup --python tools/blender/auto_rig_preview_mp4.py -- \\
        --input outputs/rig/auto_rig_test/alpaca_gait.glb \\
        --output outputs/rig/auto_rig_test/alpaca_gait.mp4 --loops 2

没有动画的 GLB 会走 360° 转台（转一圈即可看绑定轮廓）。相机与地板按网格包围盒自动适配。
"""

from __future__ import annotations

import argparse
import logging
import math
import shutil
import subprocess
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

LOGGER = logging.getLogger("preview_mp4")


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description="GLB 动画预览 MP4")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--loops", type=int, default=2)
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--ffmpeg", default=None)
    return parser.parse_args(argv)


def import_glb(path: Path) -> list:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(path))
    for obj in list(bpy.context.scene.objects):
        if obj.type == "MESH" and obj.name.startswith("Icosphere"):
            bpy.data.objects.remove(obj, do_unlink=True)
    return [o for o in bpy.context.scene.objects if o.type == "MESH"]


def mesh_bounds(meshes) -> tuple:
    coords = []
    for mesh in meshes:
        for corner in mesh.bound_box:
            coords.append(mesh.matrix_world @ Vector(corner))
    array = np.array([list(point) for point in coords])
    return array.min(axis=0), array.max(axis=0)


def build_stage(low: np.ndarray, high: np.ndarray, width: int, height: int) -> None:
    scene = bpy.context.scene
    center = (low + high) / 2.0
    size = float(np.max(high - low))

    # 地板：放在网格最低点，避免角色悬空
    bpy.ops.mesh.primitive_plane_add(size=size * 8.0, location=(float(center[0]), float(center[1]), float(low[2])))
    floor = bpy.context.active_object
    floor.name = "PreviewFloor"
    material = bpy.data.materials.new("PreviewFloorMaterial")
    material.diffuse_color = (0.33, 0.33, 0.36, 1.0)
    floor.data.materials.append(material)

    camera_data = bpy.data.cameras.new("PreviewCamera")
    camera = bpy.data.objects.new("PreviewCamera", camera_data)
    bpy.context.collection.objects.link(camera)
    direction = Vector((0.8, -1.0, 0.5)).normalized()
    distance = size * 2.5
    target = Vector((float(center[0]), float(center[1]), float(center[2])))
    camera.location = target + direction * distance
    camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera_data.lens = 50.0
    scene.camera = camera

    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.fps = 24
    shading = scene.display.shading
    shading.light = "STUDIO"
    shading.color_type = "TEXTURE"
    shading.show_shadows = True
    shading.show_cavity = True
    shading.background_type = "WORLD"
    if scene.world is None:
        scene.world = bpy.data.worlds.new("PreviewWorld")
    scene.world.use_nodes = False
    scene.world.color = (0.20, 0.21, 0.24)


def action_frame_range() -> tuple:
    """取场景里最长的动画范围；没有动画返回 None。"""
    ranges = []
    for action in bpy.data.actions:
        start, end = action.frame_range
        if end > start:
            ranges.append((int(round(start)), int(round(end))))
    if not ranges:
        return None
    return max(ranges, key=lambda item: item[1] - item[0])


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    args = parse_args()
    source = Path(args.input).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    frames_dir = output.parent / (output.stem + "_frames")
    frames_dir.mkdir(parents=True, exist_ok=True)

    meshes = import_glb(source)
    if not meshes:
        raise SystemExit("没有网格")
    low, high = mesh_bounds(meshes)
    build_stage(low, high, args.width, args.height)
    scene = bpy.context.scene
    scene.render.fps = args.fps

    frame_range = action_frame_range()
    animated = frame_range is not None
    if animated:
        start, end = frame_range
        loop_length = end - start + 1
        output_frames = loop_length * max(args.loops, 1)
        LOGGER.info("动画帧 %d-%d（一循环 %d 帧），录 %d 帧", start, end, loop_length, output_frames)
    else:
        output_frames = max(args.loops, 1) * args.fps
        armatures = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
        LOGGER.info("无动画，走转台 %d 帧", output_frames)

    scene.render.image_settings.file_format = "PNG"
    for index in range(output_frames):
        if animated:
            frame = start + (index % (end - start + 1))
            scene.frame_set(frame)
        else:
            angle = 2.0 * math.pi * index / output_frames
            for armature in armatures:
                armature.rotation_euler[2] = angle
            scene.frame_set(0)
        scene.render.filepath = str(frames_dir / f"frame_{index:04d}.png")
        bpy.ops.render.render(write_still=True)
        if index % 12 == 0:
            LOGGER.info("渲染 %d/%d", index + 1, output_frames)

    ffmpeg = args.ffmpeg or shutil.which("ffmpeg") or r"H:\Program Files\ffmpeg\bin\ffmpeg.exe"
    command = [str(ffmpeg), "-y", "-framerate", str(args.fps),
               "-i", str(frames_dir / "frame_%04d.png"),
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", str(output)]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0:
        raise SystemExit(f"ffmpeg 失败：{completed.stderr[-400:]}")
    # 帧序列是中间产物，编码成功就删掉，输出目录里只留 MP4。
    for frame_file in frames_dir.glob("frame_*.png"):
        frame_file.unlink()
    try:
        frames_dir.rmdir()
    except OSError:
        pass
    LOGGER.info("输出视频 %s（%d 帧 @ %d fps）", output, output_frames, args.fps)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
