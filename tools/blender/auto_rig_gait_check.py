"""自动绑定产物检查：套一段合成步态动画，量逐帧边长拉伸并导出带动画的 GLB。

用法（Blender headless）：

    blender -b --factory-startup --python tools/blender/auto_rig_gait_check.py -- \\
        --input outputs/rig/auto_rig_test/alpaca_rigged.glb --out tmp/gait_alpaca.glb

只做数值 + 动画导出；不做渲染（渲染是观感验证，由人看导出文件）。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import bpy
import numpy as np

LOGGER = logging.getLogger("gait_check")


def parse_args() -> argparse.Namespace:
    # Blender 原生调用有 `--`；WSL 里的 blender shim 会把 `--` 去掉，两种都要能解析。
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="自动绑定步态检查")
    parser.add_argument("--input", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--frames", type=int, default=24)
    parser.add_argument("--fps", type=int, default=24)
    return parser.parse_args(argv)


def import_rigged(path: Path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(path))
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if not arms or not meshes:
        raise SystemExit("没有骨架或网格")
    mesh = max(meshes, key=lambda obj: len(obj.data.vertices))
    return arms[0], mesh


def classify(bone_name: str) -> tuple:
    """返回 (部位, 侧, 端, 是否近端)：部位 limb/body；端 front/hind/None。

    骨名兼容两套：四足 front_left_upper/front_left_lower、人形 Mixamo LeftArm/LeftForeArm/LeftUpLeg/LeftLeg。
    """
    lower = bone_name.lower()
    side = "left" if "left" in lower else ("right" if "right" in lower else "")
    end = "front" if "front" in lower else ("hind" if "hind" in lower else "")
    upper = (any(key in lower for key in ("upper", "thigh", "upleg"))
             or (lower.endswith("arm") and not lower.endswith("forearm")))
    limb = upper or any(key in lower for key in ("lower", "shin", "arm", "forearm")) or lower.endswith("leg")
    return ("limb" if limb else "body"), side, end, upper


def make_gait(arm, frames: int, fps: int) -> None:
    """在四肢的 upper/lower 骨上打正弦关键帧：对角同相（小跑）。"""
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.frame_start = 0
    scene.frame_end = frames - 1
    arm.animation_data_create()
    action = bpy.data.actions.new("gait_test")
    arm.animation_data.action = action
    for pose_bone in arm.pose.bones:
        kind, side, end, upper = classify(pose_bone.name)
        if kind != "limb":
            continue
        pose_bone.rotation_mode = "XYZ"
        if end:
            # 四足：对角同相（左前+右后 / 右前+左后），小跑。
            phase = 0.0 if ((side == "left") == (end == "front")) else np.pi
        else:
            phase = 0.0 if side == "left" else np.pi
        amp = np.radians(18.0) if upper else np.radians(14.0)
        for frame in range(frames):
            angle = amp * np.sin(2.0 * np.pi * frame / frames + phase)
            pose_bone.rotation_euler = (angle, 0.0, 0.0)
            pose_bone.keyframe_insert(data_path="rotation_euler", frame=frame)


def edge_ratios(mesh, edges: np.ndarray, rest: np.ndarray, deps) -> np.ndarray:
    bpy.context.view_layer.update()
    evaluated = mesh.evaluated_get(deps)
    coords = np.array([mesh.matrix_world @ v.co for v in evaluated.data.vertices])
    lengths = np.linalg.norm(coords[edges[:, 0]] - coords[edges[:, 1]], axis=1)
    return lengths / rest


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    args = parse_args()
    source = Path(args.input).expanduser().resolve()
    output = Path(args.out).expanduser().resolve()
    arm, mesh = import_rigged(source)
    edges = np.array([list(edge.vertices) for edge in mesh.data.edges], dtype=int)
    deps = bpy.context.evaluated_depsgraph_get()
    evaluated = mesh.evaluated_get(deps)
    rest_coords = np.array([mesh.matrix_world @ v.co for v in evaluated.data.vertices])
    rest = np.maximum(np.linalg.norm(rest_coords[edges[:, 0]] - rest_coords[edges[:, 1]], axis=1), 1e-9)

    make_gait(arm, args.frames, args.fps)
    scene = bpy.context.scene
    frame_stats = []
    for frame in range(args.frames):
        scene.frame_set(frame)
        ratios = edge_ratios(mesh, edges, rest, deps)
        frame_stats.append({"frame": frame,
                            "p99": round(float(np.percentile(ratios, 99)), 3),
                            "max": round(float(ratios.max()), 3)})
    worst_p99 = max(item["p99"] for item in frame_stats)
    worst_max = max(item["max"] for item in frame_stats)

    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(output), export_format="GLB",
                              use_selection=True, export_animations=True)
    report = {"input": str(source), "output": str(output), "frames": args.frames,
              "fps": args.fps, "worst_p99": worst_p99, "worst_max": worst_max,
              "per_frame": frame_stats}
    report_path = output.with_suffix(".gait_report.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("步态检查：worst p99 %.3f / max %.3f → %s", worst_p99, worst_max, output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
