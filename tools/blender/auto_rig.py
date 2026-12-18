"""自动绑定：网格 -> 骨架 -> 自动权重 -> 闸门报告（headless Blender / bpy）。

一般由上层工具 `pipelines/unimate/tools/auto_rig.py` 调用；也可以直接跑：

    blender -b --factory-startup --python tools/blender/auto_rig.py -- \\
        --input assets/xxx.glb --kind auto --out outputs/rig/xxx_auto
    blender -b --factory-startup --python tools/blender/auto_rig.py -- --check --input assets/xxx.glb

`--check` 只探测有没有骨架（输出 `AUTO_RIG_PROBE {...}`）；`--kind auto` 按底部有多少团脚
判断人形（2）还是四足（4+）。人形骨架输出 Mixamo 22 个标准骨名（UniMate 人体权重可直接吃）；
四足 18 根。输入里自带的旧骨架会被删掉，只保留网格。

设计取舍见 docs/自动绑定路线评估.md §9：Blender 负责「执行」（建骨、权重、导出），
关节位置用**比例模板 + 网格量出来的脚簇/臂展**给初值。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

LOGGER = logging.getLogger("auto_rig")

# 人形 22 关节：用 Mixamo 标准骨名（UniMate 人体专用权重按这套名字校验与打标签），
# 三元组是 (横向, 高度, 前后)，随身高缩放；面朝 -Y 时左手在 +X。
HUMANOID_BONES = [
    ("Hips", None, (0.0, 0.53, 0.0), (0.0, 0.60, 0.0)),
    ("Spine", "Hips", (0.0, 0.60, 0.0), (0.0, 0.665, 0.0)),
    ("Spine1", "Spine", (0.0, 0.665, 0.0), (0.0, 0.73, 0.0)),
    ("Spine2", "Spine1", (0.0, 0.73, 0.0), (0.0, 0.80, 0.0)),
    ("Neck", "Spine2", (0.0, 0.80, 0.0), (0.0, 0.86, 0.0)),
    ("Head", "Neck", (0.0, 0.86, 0.0), (0.0, 0.98, 0.0)),
    ("LeftShoulder", "Spine2", (0.04, 0.78, 0.0), (0.14, 0.78, 0.0)),
    ("LeftArm", "LeftShoulder", (0.14, 0.78, 0.0), (0.18, 0.60, 0.0)),
    ("LeftForeArm", "LeftArm", (0.18, 0.60, 0.0), (0.20, 0.46, 0.0)),
    ("LeftHand", "LeftForeArm", (0.20, 0.46, 0.0), (0.21, 0.40, 0.0)),
    ("RightShoulder", "Spine2", (-0.04, 0.78, 0.0), (-0.14, 0.78, 0.0)),
    ("RightArm", "RightShoulder", (-0.14, 0.78, 0.0), (-0.18, 0.60, 0.0)),
    ("RightForeArm", "RightArm", (-0.18, 0.60, 0.0), (-0.20, 0.46, 0.0)),
    ("RightHand", "RightForeArm", (-0.20, 0.46, 0.0), (-0.21, 0.40, 0.0)),
    ("LeftUpLeg", "Hips", (0.07, 0.53, 0.0), (0.08, 0.30, 0.0)),
    ("LeftLeg", "LeftUpLeg", (0.08, 0.30, 0.0), (0.08, 0.08, 0.0)),
    ("LeftFoot", "LeftLeg", (0.08, 0.08, 0.0), (0.08, 0.02, -0.05)),
    ("LeftToeBase", "LeftFoot", (0.08, 0.02, -0.05), (0.08, 0.01, -0.10)),
    ("RightUpLeg", "Hips", (-0.07, 0.53, 0.0), (-0.08, 0.30, 0.0)),
    ("RightLeg", "RightUpLeg", (-0.08, 0.30, 0.0), (-0.08, 0.08, 0.0)),
    ("RightFoot", "RightLeg", (-0.08, 0.08, 0.0), (-0.08, 0.02, -0.05)),
    ("RightToeBase", "RightFoot", (-0.08, 0.02, -0.05), (-0.08, 0.01, -0.10)),
]

# 四足 18 关节：沿 +X 为前，-X 为后，Z 向上；坐标为 (前后, 高度, 横向) 的比例
QUADRUPED_BONES = [
    ("root", None, (0.0, 0.55, 0.0), (0.05, 0.55, 0.0)),
    ("spine", "root", (-0.05, 0.55, 0.0), (0.10, 0.55, 0.0)),
    ("chest", "spine", (0.10, 0.55, 0.0), (0.24, 0.56, 0.0)),
    ("neck", "chest", (0.24, 0.56, 0.0), (0.34, 0.66, 0.0)),
    ("head", "neck", (0.34, 0.66, 0.0), (0.46, 0.68, 0.0)),
    ("tail", "spine", (-0.10, 0.55, 0.0), (-0.40, 0.52, 0.0)),
    ("left_front_upper", "chest", (0.24, 0.52, -0.10), (0.24, 0.30, -0.11)),
    ("left_front_lower", "left_front_upper", (0.24, 0.30, -0.11), (0.24, 0.09, -0.11)),
    ("left_front_foot", "left_front_lower", (0.24, 0.09, -0.11), (0.27, 0.01, -0.11)),
    ("right_front_upper", "chest", (0.24, 0.52, 0.10), (0.24, 0.30, 0.11)),
    ("right_front_lower", "right_front_upper", (0.24, 0.30, 0.11), (0.24, 0.09, 0.11)),
    ("right_front_foot", "right_front_lower", (0.24, 0.09, 0.11), (0.27, 0.01, 0.11)),
    ("left_hind_thigh", "spine", (-0.20, 0.52, -0.10), (-0.18, 0.32, -0.11)),
    ("left_hind_shin", "left_hind_thigh", (-0.18, 0.32, -0.11), (-0.22, 0.09, -0.11)),
    ("left_hind_foot", "left_hind_shin", (-0.22, 0.09, -0.11), (-0.19, 0.01, -0.11)),
    ("right_hind_thigh", "spine", (-0.20, 0.52, 0.10), (-0.18, 0.32, 0.11)),
    ("right_hind_shin", "right_hind_thigh", (-0.18, 0.32, 0.11), (-0.22, 0.09, 0.11)),
    ("right_hind_foot", "right_hind_shin", (-0.22, 0.09, 0.11), (-0.19, 0.01, 0.11)),
]


def parse_args() -> argparse.Namespace:
    # Blender 原生调用有 `--`；WSL 里的 blender shim 会把 `--` 去掉，两种都要能解析。
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="网格自动绑定")
    parser.add_argument("--input", required=True)
    parser.add_argument("--kind", choices=("auto", "humanoid", "quadruped"), default="auto")
    parser.add_argument("--out", default=None)
    parser.add_argument("--name", default=None)
    parser.add_argument("--check", action="store_true", help="只探测有没有骨架")
    return parser.parse_args(argv)


def probe_file(path: Path) -> dict:
    """探测输入有没有骨架：输出 JSON（不修改输入）。"""
    if not path.is_file():
        raise SystemExit(f"找不到文件：{path}")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix.lower() == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif path.suffix.lower() in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        raise SystemExit(f"不支持的格式：{path}（要 .fbx / .glb / .gltf）")
    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    # glTF 导入器会给骨骼建一个 Icosphere 当显示形状（不在文件里），不算模型网格。
    helper_objects = {pose_bone.custom_shape
                      for arm in armatures for pose_bone in arm.pose.bones
                      if pose_bone.custom_shape}
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and o not in helper_objects]
    skinned = [m for m in meshes
               if len(m.vertex_groups) > 0
               and any(md.type == "ARMATURE" for md in m.modifiers)]
    return {
        "input": str(path),
        "has_skeleton": bool(armatures),
        "armatures": len(armatures),
        "bones": [len(a.data.bones) for a in armatures],
        "meshes": len(meshes),
        "skinned_meshes": len(skinned),
        "primary_vertices": max((len(m.data.vertices) for m in meshes), default=0),
    }


def import_mesh(path: Path) -> list:
    """导入网格并删掉自带骨架，只留一个 mesh 对象。"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix.lower() == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    else:
        bpy.ops.import_scene.gltf(filepath=str(path))

    # glTF 的网格挂在骨架下面，世界朝向是父级给的（alpaca 网格本地是 Y-up，
    # 靠父级旋成 Z-up）。先记住世界矩阵再断开父子，否则删掉骨架后网格会躺倒。
    helper_objects = {pose_bone.custom_shape
                      for obj in bpy.data.objects if obj.type == "ARMATURE"
                      for pose_bone in obj.pose.bones if pose_bone.custom_shape}
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and o not in helper_objects]
    for obj in meshes:
        world = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = world
    for obj in list(bpy.data.objects):
        if obj.type == "ARMATURE":
            bpy.data.objects.remove(obj, do_unlink=True)
    if not meshes:
        raise SystemExit("输入里没有网格")

    # 场景里常混着道具/环境球（alpaca.glb 就带一个 42 顶点的 Icosphere，
    # 比本体大一圈，会把包围盒和切片全带歪）。主网格取顶点最多的那个，
    # 其余小于主网格 5% 的对象当作道具丢掉。
    primary = max(meshes, key=lambda obj: len(obj.data.vertices))
    keep, dropped = [], []
    for obj in meshes:
        if obj is primary or len(obj.data.vertices) >= len(primary.data.vertices) * 0.05:
            keep.append(obj)
        else:
            dropped.append(obj)
    dropped_names = []
    for obj in dropped:
        LOGGER.info("忽略道具网格 %s（%d 顶点）", obj.name, len(obj.data.vertices))
        dropped_names.append(obj.name)
        bpy.data.objects.remove(obj, do_unlink=True)

    bpy.ops.object.select_all(action="DESELECT")
    for obj in keep:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = primary
    if len(keep) > 1:
        bpy.ops.object.join()
    mesh = bpy.context.view_layer.objects.active
    mesh.animation_data_clear()
    # 形态键（表情/耳朵等 blendshape）会把评估网格按旧坐标系算：实测 alpaca.glb 带 4 个
    # 形态键，烘完世界矩阵后评估网格又躺回 Y-up，热扩散因此判骨架在网格外直接失败。
    # 自动绑定是代理骨架，先用基形（清掉形态键），评估网格与顶点数据才一致。
    if mesh.data.shape_keys is not None:
        LOGGER.info("清理 %d 个形态键（自动绑定只绑基形）", len(mesh.data.shape_keys.key_blocks))
        mesh.shape_key_clear()
    # 把世界矩阵直接烘进顶点（transform_apply 在新版 Blender 里会走局部矩阵，不稳）。
    mesh.data.transform(mesh.matrix_world)
    mesh.matrix_world = Matrix.Identity(4)

    # 关键：旧骨架的顶点组/修改器必须清掉，否则自动权重会以为网格已经绑过，
    # 热扩散不写新组，闸门量到的其实是旧绑定（这一条骗过我们一次）。
    for modifier in list(mesh.modifiers):
        if modifier.type == "ARMATURE":
            mesh.modifiers.remove(modifier)
    for group in list(mesh.vertex_groups):
        mesh.vertex_groups.remove(group)
    mesh.parent = None
    return mesh, dropped_names


def measure(mesh) -> dict:
    """世界坐标包围盒与主轴；四足用最长水平轴当前后向。"""
    coords = np.array([mesh.matrix_world @ v.co for v in mesh.data.vertices]).reshape(-1, 3)
    low, high = coords.min(axis=0), coords.max(axis=0)
    size = high - low
    axis = int(np.argmax(size[:2])) if size[0] >= size[1] else 1
    return {"low": low, "high": high, "size": size, "axis": axis,
            "height": float(size[2]), "length": float(size[axis]), "coords": coords}


def _components_2d(points: np.ndarray, cells: int = 30, min_count: int = 4) -> list:
    """把二维点按「占用网格 + 8 邻域连通域」聚成几团，按点数从大到小返回。

    网格法不依赖 scipy，也不是简单的 k-means：左右腿在最低切片里可能是分开的，
    靠连通性能把跨进躯体的那部分点甩掉，比四分象限稳。
    """
    if len(points) < 8:
        return []
    low = points.min(axis=0)
    span = max(float(np.ptp(points[:, 0])), float(np.ptp(points[:, 1])), 1e-6)
    cell = span / cells
    keys = np.floor((points - low) / cell).astype(int)
    buckets: dict = {}
    for index, key in enumerate(keys):
        buckets.setdefault((int(key[0]), int(key[1])), []).append(index)
    visited = set()
    seen = set()
    components = []
    for start in buckets:
        if start in seen:
            continue
        stack = [start]
        seen.add(start)
        members = []
        while stack:
            key = stack.pop()
            members.extend(buckets[key])
            for da in (-1, 0, 1):
                for db in (-1, 0, 1):
                    neighbour = (key[0] + da, key[1] + db)
                    if neighbour in buckets and neighbour not in seen:
                        seen.add(neighbour)
                        stack.append(neighbour)
        if len(members) >= min_count:
            components.append(members)
    components.sort(key=len, reverse=True)
    return components


def foot_clusters(coords) -> list:
    """最低切片里按 XY 连通域找脚（返回 3D 点集群，按点数从大到小）。"""
    coords = np.asarray(coords).reshape(-1, 3)
    values = coords[:, 2]
    low, high = float(values.min()), float(values.max())
    for fraction in (0.06, 0.10, 0.15, 0.22, 0.30, 0.40):
        cut = low + (high - low) * fraction
        feet = coords[values <= cut]
        if len(feet) < 32:
            continue
        members = _components_2d(feet[:, [0, 1]], cells=30, min_count=max(4, len(feet) // 100))
        if members:
            return [feet[index] for index in members]
    return []


def detect_kind(coords) -> str:
    """按最低切片的脚团数判断：2 团 = 人形，3+ 团 = 四足；看不清再看高宽比。"""
    count = len(foot_clusters(coords))
    if count >= 3:
        return "quadruped"
    if count == 2:
        return "humanoid"
    coords = np.asarray(coords).reshape(-1, 3)
    size = coords.max(axis=0) - coords.min(axis=0)
    return "humanoid" if size[2] >= 0.8 * max(size[0], size[1]) else "quadruped"


def humanoid_bones_from_mesh(coords) -> list:
    """人形（Mixamo 22 名）：腿从两脚聚类量，T-pose 时手臂水平，否则垂臂模板。"""
    coords = np.asarray(coords).reshape(-1, 3)
    low = float(coords[:, 2].min())
    high = float(coords[:, 2].max())
    height = max(high - low, 1e-6)
    center = (coords.min(axis=0) + coords.max(axis=0)) / 2.0
    cx, cy = float(center[0]), float(center[1])

    def p(x, y, frac):
        return (float(x), float(y), low + height * frac)

    # 腿：取左右两团脚；缺一侧就按对称补
    left_center = right_center = None
    for cluster in foot_clusters(coords):
        mean_x = float(cluster[:, 0].mean())
        mean_y = float(cluster[:, 1].mean())
        entry = (mean_x, mean_y, len(cluster))
        if mean_x >= cx:
            if left_center is None or entry[2] > left_center[2]:
                left_center = entry
        elif right_center is None or entry[2] > right_center[2]:
            right_center = entry
    if left_center is not None and right_center is None:
        right_center = (2 * cx - left_center[0], left_center[1], left_center[2])
    if right_center is not None and left_center is None:
        left_center = (2 * cx - right_center[0], right_center[1], right_center[2])
    if left_center is None or right_center is None:
        left_center = (cx + 0.07 * height, cy, 0)
        right_center = (cx - 0.07 * height, cy, 0)

    bones = [
        ("Hips", None, p(cx, cy, 0.53), p(cx, cy, 0.60)),
        ("Spine", "Hips", p(cx, cy, 0.60), p(cx, cy, 0.665)),
        ("Spine1", "Spine", p(cx, cy, 0.665), p(cx, cy, 0.73)),
        ("Spine2", "Spine1", p(cx, cy, 0.73), p(cx, cy, 0.80)),
        ("Neck", "Spine2", p(cx, cy, 0.80), p(cx, cy, 0.86)),
        ("Head", "Neck", p(cx, cy, 0.86), p(cx, cy, 0.98)),
    ]
    for side, leg in (("Left", left_center), ("Right", right_center)):
        lx, ly = leg[0], leg[1]
        bones += [
            (f"{side}UpLeg", "Hips", p(lx, ly, 0.53), p(lx, ly, 0.30)),
            (f"{side}Leg", f"{side}UpLeg", p(lx, ly, 0.30), p(lx, ly, 0.08)),
            (f"{side}Foot", f"{side}Leg", p(lx, ly, 0.08), p(lx, ly - 0.05 * height, 0.02)),
            (f"{side}ToeBase", f"{side}Foot", p(lx, ly - 0.05 * height, 0.02), p(lx, ly - 0.10 * height, 0.01)),
        ]

    # 手臂：肩高带横向展开够宽就是 T-pose（如 Mixamo 默认 T-pose 角色）
    band = coords[(coords[:, 2] >= low + 0.68 * height) & (coords[:, 2] <= low + 0.90 * height)]
    width = float(np.ptp(band[:, 0])) if len(band) else 0.0
    if width > 0.60 * height:
        reach = float(np.max(np.abs(band[:, 0] - cx)))
        arm_points = band[np.abs(band[:, 0] - cx) > 0.5 * reach]
        arm_z = float(arm_points[:, 2].mean()) if len(arm_points) else low + 0.78 * height
        arm_y = float(arm_points[:, 1].mean()) if len(arm_points) else cy
        fractions = ((0.08, 0.28), (0.28, 0.60), (0.60, 0.84), (0.84, 1.0))
        names = ("Shoulder", "Arm", "ForeArm", "Hand")
        for sign, side in ((1.0, "Left"), (-1.0, "Right")):
            parent = "Spine2"
            for name, (a, b) in zip(names, fractions):
                bone_name = f"{side}{name}"
                head = (cx + sign * a * reach, arm_y, arm_z)
                tail = (cx + sign * b * reach, arm_y, arm_z)
                bones.append((bone_name, parent, head, tail))
                parent = bone_name
    else:
        for side, sign in (("Left", 1.0), ("Right", -1.0)):
            bones += [
                (f"{side}Shoulder", "Spine2", p(cx + sign * 0.04 * height, cy, 0.78), p(cx + sign * 0.14 * height, cy, 0.78)),
                (f"{side}Arm", f"{side}Shoulder", p(cx + sign * 0.14 * height, cy, 0.78), p(cx + sign * 0.18 * height, cy, 0.60)),
                (f"{side}ForeArm", f"{side}Arm", p(cx + sign * 0.18 * height, cy, 0.60), p(cx + sign * 0.20 * height, cy, 0.46)),
                (f"{side}Hand", f"{side}ForeArm", p(cx + sign * 0.20 * height, cy, 0.46), p(cx + sign * 0.21 * height, cy, 0.40)),
            ]
    return bones


def front_sign(coords, up: int, fwd: int) -> float:
    """用最高 15% 的顶点（头/颈）判断哪一端是前：返回 +1 或 -1。

    四足的头一定比尾巴高（羊驼、马、狗都是），靠高度判前后比靠坐标轴正负稳。
    """
    coords = np.asarray(coords).reshape(-1, 3)
    values = coords[:, up]
    low, high = float(values.min()), float(values.max())
    top = coords[values >= low + (high - low) * 0.85]
    middle = float(np.median(coords[:, fwd]))
    return -1.0 if float(top[:, fwd].mean()) < middle else 1.0


def detect_legs(coords, up: int, horizontal: tuple) -> dict:
    """在最低切片里用连通域找出四条腿，并沿高度追踪每条的质心折线。

    返回 {left_front, right_front, left_hind, right_hind} -> 点集/落点/半径。
    四分象限那个旧做法在 alpaca 上会把左侧两团落进躯体（左腿只分到 1-2 个顶点），
    改连通域后每团是独立的腿，不再受整体中位数偏移影响。
    """
    fwd, lat = horizontal
    coords = np.asarray(coords).reshape(-1, 3)
    values = coords[:, up]
    low, high = float(values.min()), float(values.max())
    span = max(float(np.ptp(coords[:, fwd])), float(np.ptp(coords[:, lat])), 1e-6)
    for fraction in (0.06, 0.10, 0.15, 0.22, 0.30, 0.40):
        cut = low + (high - low) * fraction
        feet = coords[values <= cut]
        if len(feet) < 32:
            continue
        components = _components_2d(feet[:, [fwd, lat]], cells=30,
                                    min_count=max(4, len(feet) // 100))
        if len(components) < 4:
            continue
        groups = [feet[members] for members in components[:4]]
        centers = np.array([group[:, [fwd, lat]].mean(axis=0) for group in groups])
        mid_f = float(np.median(centers[:, 0]))
        mid_l = float(np.median(centers[:, 1]))
        sign = front_sign(coords, up, fwd)
        # 动物面朝 +fwd 时左侧 = 上(+Z) × 前(+fwd)：fwd=X,lat=Y 时左侧是 +lat；fwd=Y,lat=X 时是 -lat。
        left_mult = sign if (fwd, lat) == (0, 1) else -sign
        named = {}
        for group, center in zip(groups, centers):
            front = (center[0] - mid_f) * sign >= 0
            left = (center[1] - mid_l) * left_mult >= 0
            name = ("left_" if left else "right_") + ("front" if front else "hind")
            if name in named:
                continue
            radius = float(np.percentile(
                np.linalg.norm(group[:, [fwd, lat]] - center, axis=1), 75))
            named[name] = {
                "center": tuple(float(v) for v in group.mean(axis=0)),
                "radius": max(radius, span * 0.015),
                "count": len(group),
                "feet": group,
            }
        if len(named) == 4:
            return named
    return {}


def track_leg(coords, up: int, horizontal: tuple, leg: dict,
              ground: float, body_height: float, bands: int = 6) -> list:
    """沿高度分带追踪一条腿的质心，返回 [(z, x, y), ...]（自下而上）。

    每带只接受离上一带质心一定半径内的点，避免到髋部时被躯体顶点拉走。
    """
    fwd, lat = horizontal
    coords = np.asarray(coords).reshape(-1, 3)
    reach = max(leg["radius"] * 1.6, body_height * 0.04)
    center = leg["center"]
    current = np.array([center[fwd], center[lat]], dtype=float)
    path = [(ground, float(current[0]), float(current[1]))]
    band_height = body_height / bands
    for index in range(1, bands + 1):
        z0 = ground + band_height * (index - 1)
        z1 = z0 + band_height
        mask = (coords[:, up] >= z0) & (coords[:, up] <= z1)
        band = coords[mask]
        if len(band):
            distance = np.linalg.norm(band[:, [fwd, lat]] - current, axis=1)
            inside = band[distance <= reach]
            if len(inside) >= 4:
                current = inside[:, [fwd, lat]].mean(axis=0)
        path.append((ground + band_height * index, float(current[0]), float(current[1])))
    return path


def leg_point(path: list, z: float, fwd: int, lat: int, up: int = 2) -> tuple:
    """在追踪出的折线上按高度插值出 (fwd, lat) 坐标，返回世界坐标三元组。"""
    if z <= path[0][0]:
        _, a, b = path[0]
    elif z >= path[-1][0]:
        _, a, b = path[-1]
    else:
        a = b = 0.0
        for (z0, a0, b0), (z1, a1, b1) in zip(path, path[1:]):
            if z0 <= z <= z1:
                t = (z - z0) / max(z1 - z0, 1e-9)
                a, b = a0 + (a1 - a0) * t, b0 + (b1 - b0) * t
                break
    values = [0.0, 0.0, 0.0]
    values[up] = z
    values[fwd] = a
    values[lat] = b
    return tuple(values)


def quadrant_legs(coords, up: int, horizontal: tuple) -> dict:
    """旧方案：最低切片四分象限质心；连通域失败时兜底。"""
    fwd, lat = horizontal
    values = coords[:, up]
    low, high = values.min(), values.max()
    feet = None
    coords = np.asarray(coords).reshape(-1, 3)
    for fraction in (0.08, 0.15, 0.25, 0.35):
        cut = low + (high - low) * fraction
        candidate = coords[values <= cut]
        if len(candidate) >= 64:
            feet = candidate
            break
    if feet is None:
        return {}
    mid_f = float(np.median(feet[:, fwd]))
    mid_l = float(np.median(feet[:, lat]))
    sign = front_sign(coords, up, fwd)
    left_mult = sign if (fwd, lat) == (0, 1) else -sign
    quadrants = {}
    for name, (f_front, l_left) in {
        "left_front": (True, True), "right_front": (True, False),
        "left_hind": (False, True), "right_hind": (False, False),
    }.items():
        mask = ((feet[:, fwd] >= mid_f) if (f_front == (sign > 0)) else (feet[:, fwd] < mid_f))
        mask &= (((feet[:, lat] - mid_l) * left_mult >= 0) if l_left
                 else ((feet[:, lat] - mid_l) * left_mult < 0))
        cluster = feet[mask]
        if len(cluster) < 4:
            continue
        center = cluster.mean(axis=0)
        spread = float(np.percentile(np.linalg.norm(cluster[:, [fwd, lat]] - center[[fwd, lat]], axis=1), 75))
        quadrants[name] = {"center": center, "count": len(cluster),
                            "radius": max(spread, float(np.ptp(coords[:, lat])) * 0.015)}
    return quadrants


def quadruped_bones_from_mesh(coords) -> list:
    """四足：腿的位置从最低切片量出来，身体的几节按腿的中线插值。

    返回与 QUADRUPED_BONES 同格式的 (名字, 父级, head, tail) 列表，坐标是世界坐标。
    """
    ground = float(coords[:, 2].min())
    top = float(coords[:, 2].max())
    height = max(top - ground, 1e-6)
    fwd, lat = (1, 0) if np.ptp(coords[:, 1]) >= np.ptp(coords[:, 0]) else (0, 1)
    legs = detect_legs(coords, 2, (fwd, lat))
    if len(legs) < 4:
        LOGGER.warning("连通域只识别到 %d 条腿，退回四分象限", len(legs))
        legs = quadrant_legs(coords, 2, (fwd, lat))
    if len(legs) < 4:
        LOGGER.warning("只识别到 %d 条腿，退回比例模板", len(legs))
        return None

    # 躯干高度按经验取 0.48 身高（羊驼参考骨架的髋/肩在 0.38-0.49 身高之间），
    # 头/颈按 0.9 身高收尾——羊驼的头几乎顶到最高点。
    body = 0.48
    hip_z = ground + height * body
    for leg in legs.values():
        # 只追踪到躯干下方（0.8 倍髋高）：再往上就进了肚子，质心会被躯干顶点带跑
        # （实测 alpaca 前腿的髋点被拉到了 x=0.13，参考骨架是 0.07）。
        leg["path"] = track_leg(coords, 2, (fwd, lat), leg, ground, (hip_z - ground) * 0.8)
        # 髋点按最后一段的坡度外推，腿本身近乎垂直，外推量很小。
        if len(leg["path"]) >= 2:
            (z0, a0, b0), (z1, a1, b1) = leg["path"][-2], leg["path"][-1]
            slope_a = (a1 - a0) / max(z1 - z0, 1e-9)
            slope_b = (b1 - b0) / max(z1 - z0, 1e-9)
            dz = hip_z - z1
            leg["path"].append((hip_z, a1 + slope_a * dz, b1 + slope_b * dz))
        else:
            leg["path"].append((hip_z, leg["path"][-1][1], leg["path"][-1][2]))

    def point(leg, ratio):
        """腿在给定高度比例处的世界坐标（用追踪折线，不是竖直线）。"""
        return leg_point(leg["path"], ground + height * ratio, fwd, lat, 2)

    def along(a, b, ratio):
        return tuple(float(a[i] + (b[i] - a[i]) * ratio) for i in range(3))

    front_mid = [legs[n]["center"] for n in ("left_front", "right_front")]
    hind_mid = [legs[n]["center"] for n in ("left_hind", "right_hind")]
    front_xy = tuple(float(np.mean([p[i] for p in front_mid])) for i in range(2))
    hind_xy = tuple(float(np.mean([p[i] for p in hind_mid])) for i in range(2))
    center_xy = tuple((front_xy[i] + hind_xy[i]) / 2 for i in range(2))
    span = max(abs(front_xy[fwd] - hind_xy[fwd]), 1e-6)

    chest = (front_xy[0], front_xy[1], hip_z + height * 0.03)
    hips = (hind_xy[0], hind_xy[1], hip_z)
    neck_end = (front_xy[0] + (front_xy[0] - center_xy[0]) * 0.18,
                front_xy[1] + (front_xy[1] - center_xy[1]) * 0.18,
                hip_z + height * 0.18)
    head_end = (neck_end[0] + (front_xy[0] - center_xy[0]) * 0.30,
                neck_end[1] + (front_xy[1] - center_xy[1]) * 0.30,
                ground + height * 0.90)
    tail_end = (hips[0] - (front_xy[0] - center_xy[0]) * 0.35,
                hips[1] - (front_xy[1] - center_xy[1]) * 0.35,
                hip_z - height * 0.05)

    bones = [
        ("root", None, center_xy + (hip_z,), chest),
        ("spine", "root", hips, chest),
        ("chest", "spine", chest, along(chest, neck_end, 0.35)),
        ("neck", "chest", along(chest, neck_end, 0.35), neck_end),
        ("head", "neck", neck_end, head_end),
        ("tail", "spine", hips, tail_end),
    ]
    for side, prefix in (("left", "left"), ("right", "right")):
        for part, bone_prefix in (("front", "front"), ("hind", "hind")):
            leg = legs[f"{side}_{part}"]
            hip_pt = point(leg, body)
            # 膝/踝按**腿长**的比例，不按全身高度：矮腿动物（羊驼）腿只占身高的四成，
            # 用全身比例会把膝踝塞进躯体里，下肢几乎分不到顶点。
            knee_pt = point(leg, body * 0.55)
            ankle_pt = point(leg, body * 0.15)
            toe_pt = point(leg, body * 0.02)
            toe_pt = (toe_pt[0] + (front_xy[0] - hind_xy[0]) * 0.02,
                      toe_pt[1] + (front_xy[1] - hind_xy[1]) * 0.02, toe_pt[2])
            parent = "chest" if part == "front" else "spine"
            bones.append((f"{bone_prefix}_{side}_upper", parent, hip_pt, knee_pt))
            bones.append((f"{bone_prefix}_{side}_lower", f"{bone_prefix}_{side}_upper", knee_pt, ankle_pt))
            bones.append((f"{bone_prefix}_{side}_foot", f"{bone_prefix}_{side}_lower", ankle_pt, toe_pt))
    return bones


def build_armature(name: str, kind: str, box: dict, coords=None):
    """按模板建骨：四足优先贴合网格量出来的腿，否则用比例表。"""
    arm_data = bpy.data.armatures.new(name + "_arm")
    arm = bpy.data.objects.new(name + "_arm", arm_data)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")

    table = HUMANOID_BONES if kind == "humanoid" else QUADRUPED_BONES
    created_bones = {}
    if coords is not None:
        dynamic = (quadruped_bones_from_mesh(coords) if kind == "quadruped"
                   else humanoid_bones_from_mesh(coords))
    else:
        dynamic = None
    if dynamic:
        table = dynamic
        for bone_name, parent, head, tail in table:
            bone = arm_data.edit_bones.new(bone_name)
            bone.head = Vector(head)
            bone.tail = Vector(tail)
            if parent:
                bone.parent = created_bones.get(parent)
                bone.use_connect = False
            created_bones[bone_name] = bone
        bpy.ops.object.mode_set(mode="OBJECT")
        return arm
    height = box["height"]
    length = box["length"]
    center = (box["low"] + box["high"]) / 2.0

    def to_world(triple):
        if kind == "humanoid":
            lateral, up, forward = triple   # 人形模板是 (横向, 高度, 前后)
            return Vector((center[0] + lateral * height,
                           center[1] + forward * height,
                           box["low"][2] + up * height))
        forward, up, lateral = triple       # 四足模板是 (前后, 高度, 横向)
        values = [0.0, 0.0, box["low"][2] + up * height]
        fwd_axis = int(box["axis"])
        lat_axis = 1 - fwd_axis
        values[fwd_axis] = center[fwd_axis] + (forward - 0.05) * length
        values[lat_axis] = center[lat_axis] + lateral * box["size"][lat_axis]
        return Vector(values)

    created = {}
    for bone_name, parent, head, tail in table:
        bone = arm_data.edit_bones.new(bone_name)
        bone.head = to_world(head)
        bone.tail = to_world(tail)
        if parent:
            bone.parent = created[parent]
            bone.use_connect = False
        created[bone_name] = bone

    bpy.ops.object.mode_set(mode="OBJECT")
    return arm


def bind(mesh, arm) -> str:
    """自动权重；热扩散失败时退回按最近骨加权的简单方案。"""
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")

    covered = coverage(mesh, arm)
    if covered < 0.5:
        LOGGER.warning("热扩散只覆盖 %.0f%% 顶点，改用平滑兜底", covered * 100)
        clear_weights(mesh)
        fallback_weights(mesh, arm)
        normalize_and_prune(mesh, max_influences=4)
        return "nearest-bone-smooth"

    zero = count_unweighted(mesh)
    method = "heat"
    if zero > 0:
        LOGGER.warning("热扩散留下 %d 个无权重顶点，只给它们补最近骨权重", zero)
        patch_unweighted(mesh, arm)
        method = "heat+patch"

    # 补出来的 1.0 权重是硬分界（实测手部边界 max 5.26x）；跟兜底路径一样沿边平滑。
    smooth_existing_weights(mesh, arm, iterations=18)
    normalize_and_prune(mesh, max_influences=4)
    return method


def smooth_existing_weights(mesh, arm, iterations: int = 18) -> None:
    """沿网格边平滑 Blender 自动权重（结果写回顶点组，最多 4 个影响）。"""
    bone_names = [bone.name for bone in arm.data.bones]
    column = {name: index for index, name in enumerate(bone_names)}
    groups = {g.name: g for g in mesh.vertex_groups}
    for name in bone_names:
        if name not in groups:
            groups[name] = mesh.vertex_groups.new(name=name)
    group_name_by_index = {g.index: g.name for g in mesh.vertex_groups}
    count = len(mesh.data.vertices)
    weights = np.zeros((count, len(bone_names)), dtype=float)
    for vertex in mesh.data.vertices:
        for element in vertex.groups:
            name = group_name_by_index.get(element.group)
            if name in column and element.weight > 0.0:
                weights[vertex.index, column[name]] = element.weight
    edges = np.array([list(edge.vertices) for edge in mesh.data.edges], dtype=int)
    if len(edges) and iterations > 0:
        degree = np.zeros(count, dtype=float)
        np.add.at(degree, edges[:, 0], 1)
        np.add.at(degree, edges[:, 1], 1)
        degree = np.maximum(degree, 1.0)
        for _iteration in range(iterations):
            neighbour = np.zeros_like(weights)
            np.add.at(neighbour, edges[:, 0], weights[edges[:, 1]])
            np.add.at(neighbour, edges[:, 1], weights[edges[:, 0]])
            weights = 0.5 * weights + 0.5 * (neighbour / degree[:, None])
    for index in range(count):
        row = weights[index]
        if row.sum() <= 0:
            continue
        top = np.argsort(row)[-4:]
        kept = np.zeros_like(row)
        kept[top] = row[top]
        kept[kept < 0.005] = 0.0
        weights[index] = kept / max(kept.sum(), 1e-9)
    for name in bone_names:
        groups[name].remove(list(range(count)))
    for name, index in column.items():
        values = weights[:, index]
        for vertex_index in np.nonzero(values > 0.0)[0]:
            groups[name].add([int(vertex_index)], float(values[vertex_index]), "REPLACE")


def coverage(mesh, arm) -> float:
    """被本骨架的骨头覆盖到的顶点比例（用来识别热扩散没生效）。"""
    own = {group.index for group in mesh.vertex_groups
           if group.name in {bone.name for bone in arm.data.bones}}
    if not own:
        return 0.0
    hit = 0
    for vertex in mesh.data.vertices:
        if any(element.group in own and element.weight > 1e-4 for element in vertex.groups):
            hit += 1
    return hit / max(len(mesh.data.vertices), 1)


def clear_weights(mesh) -> None:
    """清空所有顶点组，保证兜底权重叠加在干净状态上。"""
    for group in list(mesh.vertex_groups):
        mesh.vertex_groups.remove(group)


def normalize_and_prune(mesh, max_influences: int) -> None:
    """每个顶点只留最强的 k 个影响并把权重和归一化到 1。"""
    groups = list(mesh.vertex_groups)
    for vertex in mesh.data.vertices:
        pairs = [(element.group, element.weight) for element in vertex.groups
                 if element.weight > 1e-6]
        if not pairs:
            continue
        pairs.sort(key=lambda item: item[1], reverse=True)
        keep = pairs[:max_influences]
        drop = pairs[max_influences:]
        total = sum(weight for _index, weight in keep) or 1.0
        for index, weight in keep:
            groups[index].add([vertex.index], weight / total, "REPLACE")
        for index, _weight in drop:
            groups[index].remove([vertex.index])


def count_unweighted(mesh) -> int:
    total = np.zeros(len(mesh.data.vertices))
    for group in mesh.vertex_groups:
        for vertex in mesh.data.vertices:
            for element in vertex.groups:
                if element.group == group.index:
                    total[vertex.index] += element.weight
    return int((total <= 1e-6).sum())


def patch_unweighted(mesh, arm) -> None:
    """只处理热扩散漏掉的顶点：给最近的骨一根 1.0 的权重。"""
    bones = [(b.name, arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)
             for b in arm.data.bones]
    groups = {name: (mesh.vertex_groups.get(name) or mesh.vertex_groups.new(name=name))
              for name, _head, _tail in bones}

    def distance(point, head, tail):
        line = tail - head
        denom = max(line.dot(line), 1e-9)
        t = max(0.0, min(1.0, (point - head).dot(line) / denom))
        return (point - (head + line * t)).length

    for vertex in mesh.data.vertices:
        if any(element.weight > 1e-6 for element in vertex.groups):
            continue
        point = mesh.matrix_world @ vertex.co
        _dist, name = min((distance(point, h, t), n) for n, h, t in bones)
        groups[name].add([vertex.index], 1.0, "REPLACE")


def _bone_class(name: str) -> tuple:
    """返回 (类别, 侧别, 前后)。类别: body / leg / arm；侧别: +1 左 / -1 右 / 0 中。

    名字来自我们自己的两套模板，所以直接按名字分类比按坐标猜稳。
    """
    lower = name.lower()
    side = 1 if "left" in lower else (-1 if "right" in lower else 0)
    leg_tokens = ("front_", "hind_", "upleg", "thigh", "shin", "calf", "foot", "toe")
    if lower.endswith("leg") or any(token in lower for token in leg_tokens):
        kind = "leg"
    elif any(token in lower for token in ("shoulder", "arm", "hand")):
        kind = "arm"
    else:
        kind = "body"
    end = "front" if "front" in lower else ("hind" if "hind" in lower else "")
    return kind, side, end


def fallback_weights(mesh, arm) -> None:
    """骨距权重 + 门控：左右/前后不串、腿骨不越髋、躯干只吃躯干骨。

    纯最近骨会让中线附近的顶点同时吃到左右两条腿的权重（实测把肚子拽出 26x 拉伸），
    所以这里先按名字把骨分门别类，再只允许「同侧 + 同前后 + 高度够低」的腿骨参与。
    """
    bones = []
    for bone in arm.data.bones:
        name = bone.name
        head = arm.matrix_world @ bone.head_local
        tail = arm.matrix_world @ bone.tail_local
        kind, side, end = _bone_class(name)
        bones.append((name, head, tail, kind, side, end))
    groups = {name: (mesh.vertex_groups.get(name) or mesh.vertex_groups.new(name=name))
              for name, *_rest in bones}

    # 左右轴从左右成对的骨头量出来（不假设世界 X）：四足的前向常沿 X，按 X 分左右会把
    # 前后半身分到不同侧，右前腿会绑到左前骨上，而且拉伸闸门看不出来。
    pair_heads: dict = {}
    for name, head, _tail, kind, side, end in bones:
        if side == 0:
            continue
        key = (kind, end, name.lower().replace("left", "").replace("right", ""))
        pair_heads.setdefault(key, {})[side] = head
    lateral_vectors = []
    side_centers = []
    for sides in pair_heads.values():
        if 1 in sides and -1 in sides:
            vector = sides[1] - sides[-1]
            if vector.length > 1e-6:
                lateral_vectors.append(vector.normalized())
                side_centers.append((sides[1] + sides[-1]) * 0.5)
    lateral_axis = Vector((0.0, 0.0, 0.0))
    for vector in lateral_vectors:
        lateral_axis += vector
    if lateral_axis.length < 1e-6:
        lateral_axis = Vector((1.0, 0.0, 0.0))
    else:
        lateral_axis.normalize()
    if side_centers:
        side_center = sum(side_centers, Vector((0.0, 0.0, 0.0))) / len(side_centers)
    else:
        side_center = sum((head for _n, head, _t, *_rest in bones),
                          Vector((0.0, 0.0, 0.0))) / max(len(bones), 1)
    leg_heads = [head for _n, head, _t, kind, *_rest in bones if kind == "leg"]
    height = max(tail.z for _n, _h, tail, *_rest in bones) - min(head.z for _n, head, _t, *_rest in bones)
    hip_z = max((head.z for head in leg_heads), default=-1e9)
    margin = 0.10 * max(height, 1e-6)
    front_tail = [(head, tail) for name, head, tail, kind, side, end in bones if end == "front" and name.endswith("upper")]
    hind_tail = [(head, tail) for name, head, tail, kind, side, end in bones if end == "hind" and name.endswith("upper")]
    has_quad_end = bool(front_tail and hind_tail)
    leg_anchor = {}
    if has_quad_end:
        front_xy = np.mean([[h.x, h.y] for h, _t in front_tail], axis=0)
        hind_xy = np.mean([[h.x, h.y] for h, _t in hind_tail], axis=0)
        leg_spacing = float(np.linalg.norm(front_xy - hind_xy))
        # 腿骨只允许影响离它「那条腿的髋点」水平距离 0.35 个腿间距以内的顶点；
        # 肚皮中段远离前后腿，不该吃腿骨权重（实测那里是 2.6x 拉伸的来源）。
        leg_gate = max(0.35 * leg_spacing, 1e-6)
        for name, head, tail, kind, side, end in bones:
            lower_name = name.lower()
            if kind == "leg" and (lower_name.endswith("upper") or "thigh" in lower_name
                                    or lower_name.endswith("upleg")):
                leg_anchor[(side, end)] = np.array([head.x, head.y])

    def distance(point, head, tail):
        line = tail - head
        denom = max(line.dot(line), 1e-9)
        t = max(0.0, min(1.0, (point - head).dot(line) / denom))
        return (point - (head + line * t)).length

    names = [name for name, *_rest in bones]
    points = np.array([mesh.matrix_world @ v.co for v in mesh.data.vertices],
                      dtype=float).reshape(-1, 3)
    weights_matrix = np.zeros((len(points), len(bones)), dtype=float)
    for index, raw_point in enumerate(points):
        point = Vector(raw_point.tolist())
        side = 1 if (point - side_center).dot(lateral_axis) >= 0 else -1
        candidates = []
        for name, head, tail, kind, bone_side, bone_end in bones:
            if bone_side != 0 and bone_side != side:
                continue
            if kind == "leg":
                if point.z > hip_z + margin:
                    continue
                if has_quad_end:
                    anchor = leg_anchor.get((bone_side, bone_end))
                    if anchor is not None:
                        horizontal = float(np.hypot(point.x - anchor[0], point.y - anchor[1]))
                        if horizontal > leg_gate:
                            continue
            candidates.append((distance(point, head, tail), name))
        if not candidates:
            candidates = [(distance(point, h, t), n) for n, h, t, *_rest in bones]
        candidates.sort()
        ranked = candidates[:4]
        values = [(name, 1.0 / max(dist, 1e-4) ** 2.5) for dist, name in ranked]
        total = sum(weight for _n, weight in values)
        for name, weight in values:
            weights_matrix[index, names.index(name)] = weight / total

    # 沿网格边做几轮权重平滑：把左右腿接缝和中线附近的硬分界抹开，
    # 否则一条中线两侧顶点分属左右腿，弯腿时那排边会炸（实测 8-26 倍）。
    edges = np.array([list(edge.vertices) for edge in mesh.data.edges], dtype=int)
    if len(edges):
        degree = np.zeros(len(points), dtype=float)
        np.add.at(degree, edges[:, 0], 1)
        np.add.at(degree, edges[:, 1], 1)
        degree = np.maximum(degree, 1.0)
        for _iteration in range(18):
            neighbour = np.zeros_like(weights_matrix)
            np.add.at(neighbour, edges[:, 0], weights_matrix[edges[:, 1]])
            np.add.at(neighbour, edges[:, 1], weights_matrix[edges[:, 0]])
            weights_matrix = 0.5 * weights_matrix + 0.5 * (neighbour / degree[:, None])

    # 只留每个顶点最强的 4 根骨，砍掉 <0.5% 的碎权重并重新归一化。
    for index in range(len(points)):
        row = weights_matrix[index]
        if row.sum() <= 0:
            continue
        top = np.argsort(row)[-4:]
        kept = np.zeros_like(row)
        kept[top] = row[top]
        kept[kept < 0.005] = 0.0
        weights_matrix[index] = kept / max(kept.sum(), 1e-9)

    for column, name in enumerate(names):
        values = weights_matrix[:, column]
        for vertex_index in np.nonzero(values > 0.0)[0]:
            groups[name].add([int(vertex_index)], float(values[vertex_index]), "REPLACE")


def weight_gates(mesh) -> dict:
    """权重闸门：无权重顶点、权重和偏差、影响数。"""
    sums = np.zeros(len(mesh.data.vertices))
    influences = np.zeros(len(mesh.data.vertices), dtype=int)
    for vertex in mesh.data.vertices:
        for element in vertex.groups:
            if element.weight > 1e-6:
                sums[vertex.index] += element.weight
                influences[vertex.index] += 1
    names = {group.index: group.name for group in mesh.vertex_groups}
    per_bone = {name: 0 for name in names.values()}
    for vertex in mesh.data.vertices:
        for element in vertex.groups:
            if element.weight > 0.01:
                per_bone[names[element.group]] = per_bone.get(names[element.group], 0) + 1

    return {
        "unweighted": int((sums <= 1e-6).sum()),
        "per_bone_vertices": per_bone,
        "sum_mean": float(sums.mean()),
        "sum_p99_deviation": float(np.percentile(np.abs(sums - 1.0), 99)),
        "max_influences": int(influences.max()),
        "over_four": int((influences > 4).sum()),
    }


def bend_gate(mesh, arm, degrees: float = 30.0) -> dict:
    """逐个肢体骨弯 30°，量蒙皮边长拉伸（p99 / max）。"""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    edges = np.array([list(e.vertices) for e in mesh.data.edges])

    def edge_lengths():
        evaluated = mesh.evaluated_get(depsgraph)
        coords = np.array([mesh.matrix_world @ v.co for v in evaluated.data.vertices])
        return np.linalg.norm(coords[edges[:, 0]] - coords[edges[:, 1]], axis=1)

    rest = edge_lengths()
    safe = np.maximum(rest, 1e-6)
    worst_p99 = 0.0
    worst_max = 0.0
    per_bone = {}
    for pose_bone in arm.pose.bones:
        if pose_bone.name.lower() in ("hips", "root", "spine", "spine1", "spine2", "chest",
                                      "neck", "head", "tail"):
            continue
        pose_bone.rotation_mode = "XYZ"
        # 绕骨骼局部 X 轴弯曲（Y 是沿骨方向，转它是拧）
        pose_bone.rotation_euler = (np.radians(degrees), 0.0, 0.0)
        bpy.context.view_layer.update()
        moved = edge_lengths()
        ratio = moved / safe
        bone_p99 = float(np.percentile(ratio, 99))
        bone_max = float(ratio.max())
        per_bone[pose_bone.name] = [round(bone_p99, 2), round(bone_max, 2)]
        worst_p99 = max(worst_p99, bone_p99)
        worst_max = max(worst_max, bone_max)
        pose_bone.rotation_euler = (0.0, 0.0, 0.0)
        bpy.context.view_layer.update()

    return {"bend_degrees": degrees, "stretch_p99": worst_p99, "stretch_max": worst_max, "per_bone_stretch": per_bone}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    args = parse_args()
    source = Path(args.input).expanduser().resolve()
    if args.check:
        info = probe_file(source)
        print("AUTO_RIG_PROBE " + json.dumps(info, ensure_ascii=False), flush=True)
        return 0
    if not args.out:
        raise SystemExit("缺少 --out")
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    name = args.name or source.stem

    LOGGER.info("导入 %s", source)
    mesh, dropped_meshes = import_mesh(source)
    box = measure(mesh)
    kind = args.kind
    if kind == "auto":
        kind = detect_kind(box["coords"])
        LOGGER.info("自动判断类型：%s", kind)
    LOGGER.info("网格：%d 顶点，高 %.3f，长 %.3f", len(mesh.data.vertices), box["height"], box["length"])

    arm = build_armature(name, kind, box, coords=box["coords"])
    method = bind(mesh, arm)
    gates = weight_gates(mesh)
    gates.update(bend_gate(mesh, arm))
    gates["dead_bones"] = sorted(name for name, count in gates["per_bone_vertices"].items() if count == 0)

    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    glb = out_dir / f"{name}_rigged.glb"
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", use_selection=True)

    report = {
        "input": str(source),
        "kind": kind,
        "bones": len(arm.data.bones),
        "vertices": len(mesh.data.vertices),
        "weight_method": method,
        "gates": gates,
        "dropped_meshes": dropped_meshes,
        # 阈值按同一网格上参考绑定的实测校准（alpaca.glb 的 43 骨商用绑定：
        # 逐骨 30°，p99 2.27 / max 9.51）；我们要求至少不差于参考：p99≤1.30 / max≤3.50。
        # 另外权重和偏差与「完全没分到顶点的死骨」也算闸门（此前只记数不拦）。
        "ok": bool(gates["unweighted"] == 0 and gates["over_four"] == 0
                   and not gates["dead_bones"]
                   and gates["sum_p99_deviation"] <= 1e-3
                   and gates["stretch_p99"] <= 1.30 and gates["stretch_max"] <= 3.50),
        "output": str(glb),
    }
    report_path = out_dir / f"{name}_rig_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("写出 %s", glb)
    LOGGER.info("闸门：%s", json.dumps(gates, ensure_ascii=False))
    LOGGER.info("结论：%s", "通过" if report["ok"] else "未通过（建议外部工具）")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
