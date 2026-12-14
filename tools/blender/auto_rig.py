"""自动绑定 v0：网格 -> 模板骨架 -> 自动权重 -> 闸门报告（headless Blender）。

跑法（Windows）：

    blender -b --factory-startup --python tools/blender/auto_rig.py -- \\
        --input assets/xxx.glb --kind quadruped --out outputs/rig/xxx_auto

设计取舍见 docs/自动绑定路线评估.md §9：Blender 负责「执行」（建骨、权重、导出），
关节位置用**比例模板 + 包围盒**给初值。输入里自带的旧骨架会被删掉，只保留网格。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

LOGGER = logging.getLogger("auto_rig")

# 人形 22 关节：名字、父级、按身高比例的 head->tail（x 为横向偏移，随身高缩放）
HUMANOID_BONES = [
    ("hips", None, (0.0, 0.53, 0.0), (0.0, 0.60, 0.0)),
    ("spine", "hips", (0.0, 0.60, 0.0), (0.0, 0.72, 0.0)),
    ("chest", "spine", (0.0, 0.72, 0.0), (0.0, 0.80, 0.0)),
    ("neck", "chest", (0.0, 0.80, 0.0), (0.0, 0.86, 0.0)),
    ("head", "neck", (0.0, 0.86, 0.0), (0.0, 0.98, 0.0)),
    ("left_shoulder", "chest", (-0.04, 0.78, 0.0), (-0.14, 0.78, 0.0)),
    ("left_arm", "left_shoulder", (-0.14, 0.78, 0.0), (-0.18, 0.60, 0.0)),
    ("left_forearm", "left_arm", (-0.18, 0.60, 0.0), (-0.20, 0.46, 0.0)),
    ("left_hand", "left_forearm", (-0.20, 0.46, 0.0), (-0.21, 0.40, 0.0)),
    ("right_shoulder", "chest", (0.04, 0.78, 0.0), (0.14, 0.78, 0.0)),
    ("right_arm", "right_shoulder", (0.14, 0.78, 0.0), (0.18, 0.60, 0.0)),
    ("right_forearm", "right_arm", (0.18, 0.60, 0.0), (0.20, 0.46, 0.0)),
    ("right_hand", "right_forearm", (0.20, 0.46, 0.0), (0.21, 0.40, 0.0)),
    ("left_thigh", "hips", (-0.07, 0.53, 0.0), (-0.08, 0.30, 0.0)),
    ("left_shin", "left_thigh", (-0.08, 0.30, 0.0), (-0.08, 0.08, 0.0)),
    ("left_foot", "left_shin", (-0.08, 0.08, 0.0), (-0.08, 0.01, -0.08)),
    ("right_thigh", "hips", (0.07, 0.53, 0.0), (0.08, 0.30, 0.0)),
    ("right_shin", "right_thigh", (0.08, 0.30, 0.0), (0.08, 0.08, 0.0)),
    ("right_foot", "right_shin", (0.08, 0.08, 0.0), (0.08, 0.01, -0.08)),
]

# 四足 20 关节：沿 +X 为前，-X 为后，Z 向上；坐标为 (前后, 高度, 横向) 的比例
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
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description="网格自动绑定 v0")
    parser.add_argument("--input", required=True)
    parser.add_argument("--kind", choices=("humanoid", "quadruped"), default="humanoid")
    parser.add_argument("--out", required=True)
    parser.add_argument("--name", default=None)
    return parser.parse_args(argv)


def import_mesh(path: Path) -> list:
    """导入网格并删掉自带骨架，只留一个 mesh 对象。"""
    if path.suffix.lower() == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    else:
        bpy.ops.import_scene.gltf(filepath=str(path))

    for obj in list(bpy.data.objects):
        if obj.type == "ARMATURE":
            bpy.data.objects.remove(obj, do_unlink=True)

    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if not meshes:
        raise SystemExit("输入里没有网格")

    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    mesh = bpy.context.view_layer.objects.active
    mesh.animation_data_clear()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # 关键：旧骨架的顶点组/修改器必须清掉，否则自动权重会以为网格已经绑过，
    # 热扩散不写新组，闸门量到的其实是旧绑定（这一条骗过我们一次）。
    for modifier in list(mesh.modifiers):
        if modifier.type == "ARMATURE":
            mesh.modifiers.remove(modifier)
    for group in list(mesh.vertex_groups):
        mesh.vertex_groups.remove(group)
    mesh.parent = None
    return mesh


def measure(mesh) -> dict:
    """世界坐标包围盒与主轴；四足用最长水平轴当前后向。"""
    coords = np.array([mesh.matrix_world @ v.co for v in mesh.data.vertices]).reshape(-1, 3)
    low, high = coords.min(axis=0), coords.max(axis=0)
    size = high - low
    axis = int(np.argmax(size[:2])) if size[0] >= size[1] else 1
    return {"low": low, "high": high, "size": size, "axis": axis,
            "height": float(size[2]), "length": float(size[axis]), "coords": coords}


def quadrant_legs(coords, up: int, horizontal: tuple) -> dict:
    """在最低 8% 的切片里按左右/前后四分，取每象限质心当腿的落点。

    固定比例偏移在异形/非标准比例的模型上会落空（alpaca 的左腿就只分到 1-2 个顶点），
    所以腿的位置必须从网格自己量出来。
    """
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
    quadrants = {}
    for name, (f_front, l_left) in {
        "left_front": (True, True), "right_front": (True, False),
        "left_hind": (False, True), "right_hind": (False, False),
    }.items():
        mask = ((feet[:, fwd] >= mid_f) if f_front else (feet[:, fwd] < mid_f))
        mask &= ((feet[:, lat] >= mid_l) if l_left else (feet[:, lat] < mid_l))
        cluster = feet[mask]
        if len(cluster) < 4:
            continue
        quadrants[name] = {"center": cluster.mean(axis=0), "count": len(cluster)}
    return quadrants


def quadruped_bones_from_mesh(coords) -> list:
    """四足：腿的位置从最低切片量出来，身体的几节按腿的中线插值。

    返回与 QUADRUPED_BONES 同格式的 (名字, 父级, head, tail) 列表，坐标是世界坐标。
    """
    ground = float(coords[:, 2].min())
    top = float(coords[:, 2].max())
    height = max(top - ground, 1e-6)
    fwd, lat = (0, 1) if np.ptp(coords[:, 1]) >= np.ptp(coords[:, 0]) else (1, 0)
    legs = quadrant_legs(coords, 2, (fwd, lat))
    if len(legs) < 4:
        LOGGER.warning("只识别到 %d 条腿，退回比例模板", len(legs))
        return None

    def point(leg, ratio):
        center = leg["center"]
        return (float(center[0]), float(center[1]), ground + height * ratio)

    def along(a, b, ratio):
        return tuple(float(a[i] + (b[i] - a[i]) * ratio) for i in range(3))

    body = 0.58
    hip_z = ground + height * body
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
                neck_end[2] + height * 0.05)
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
    dynamic = quadruped_bones_from_mesh(coords) if (kind == "quadruped" and coords is not None) else None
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
        forward, up, lateral = triple
        if kind == "humanoid":
            # 人形模板是 (横向, 高度, 前后)
            return Vector((center[0] + lateral * height,
                           center[1] + forward * height,
                           box["low"][2] + up * height))
        x = center[0] + (forward - 0.05) * length
        y = center[1] + lateral * box["size"][1]
        z = box["low"][2] + up * height
        return Vector((x, y, z))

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

    normalize_and_prune(mesh, max_influences=4)
    return method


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


def fallback_weights(mesh, arm) -> None:
    """每个顶点取最近的 2 根骨，按距离反比给权重。"""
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
        point = mesh.matrix_world @ vertex.co
        ranked = sorted(((distance(point, h, t), name) for name, h, t in bones))[:3]
        weights = [(name, 1.0 / max(dist, 1e-4) ** 2) for dist, name in ranked]
        total = sum(w for _n, w in weights)
        for name, weight in weights:
            groups[name].add([vertex.index], weight / total, "REPLACE")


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
    for pose_bone in arm.pose.bones:
        if pose_bone.name in ("hips", "root", "spine", "chest", "neck", "head", "tail"):
            continue
        pose_bone.rotation_mode = "XYZ"
        # 绕骨骼局部 X 轴弯曲（Y 是沿骨方向，转它是拧）
        pose_bone.rotation_euler = (np.radians(degrees), 0.0, 0.0)
        bpy.context.view_layer.update()
        moved = edge_lengths()
        ratio = moved / safe
        worst_p99 = max(worst_p99, float(np.percentile(ratio, 99)))
        worst_max = max(worst_max, float(ratio.max()))
        pose_bone.rotation_euler = (0.0, 0.0, 0.0)
        bpy.context.view_layer.update()

    return {"bend_degrees": degrees, "stretch_p99": worst_p99, "stretch_max": worst_max}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    args = parse_args()
    source = Path(args.input).expanduser().resolve()
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    name = args.name or source.stem

    LOGGER.info("导入 %s", source)
    mesh = import_mesh(source)
    box = measure(mesh)
    LOGGER.info("网格：%d 顶点，高 %.3f，长 %.3f", len(mesh.data.vertices), box["height"], box["length"])

    arm = build_armature(name, args.kind, box, coords=box["coords"])
    method = bind(mesh, arm)
    gates = weight_gates(mesh)
    gates.update(bend_gate(mesh, arm))

    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    glb = out_dir / f"{name}_rigged.glb"
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", use_selection=True)

    report = {
        "input": str(source),
        "kind": args.kind,
        "bones": len(arm.data.bones),
        "vertices": len(mesh.data.vertices),
        "weight_method": method,
        "gates": gates,
        "ok": bool(gates["unweighted"] == 0 and gates["over_four"] == 0
                   and gates["stretch_p99"] <= 1.30 and gates["stretch_max"] <= 2.50),
        "output": str(glb),
    }
    report_path = out_dir / f"{name}_rig_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("写出 %s", glb)
    LOGGER.info("闸门：%s", json.dumps(gates, ensure_ascii=False))
    LOGGER.info("结论：%s", "通过" if report["ok"] else "未通过（建议外部工具）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
