#!/usr/bin/env python3
"""慢测基线(不跑模型):从已有 run 目录复算指标,超过阈值就失败。

为什么需要:腿抖 / 脚部扭转 / 手指强度这些是"眼睛看得见、代码测不到"的量。
这套脚本把它们当成回归基线 —— 谁改了平滑、重定向或脚锁,数字一漂就报警。

跑法(用动补 venv,不跑推理,十几秒):
    AIGenAnimPrj\.venv_m2mr\Scripts\python.exe tests/slow.py
    ... tests/slow.py --run outputs/video_cap/cap_test1_fingers_v2

默认基线来自 test1_fingers(近景 366 帧):
    腿部旋转二阶差分 0.19°/帧² | 足部着地偏航 0.00°/帧 | 手指总行程 775°
    自穿插 1.9% / 1.58cm | 落地 0 帧陷地
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_DIR = os.path.join(ROOT, "Motion2MixamoRig", "tools")
sys.path.insert(0, TOOLS_DIR)

PASS, FAIL, SKIP = [], [], []

# 回归阈值:比实测值放宽,只拦"明显退化"
MAX_LEG_JITTER = 0.30          # °/帧²,实测 0.19
MAX_FOOT_YAW_STEP = 0.15       # °/帧,实测 0.00
MAX_FOOT_ROLL_STEP = 0.15      # °/帧,实测 0.00
MIN_FINGER_TRAVEL = 300.0      # °,实测 775
MAX_INTERSECTION_SHARE = 0.05  # 实测 0.019
MAX_INTERSECTION_CM = 3.0      # 实测 1.58
MAX_SINKING_FRAMES = 0
MAX_TRANSITION_POP_MM = 30.0   # 着地/离地那一下的脚位移,实测 20~22mm(blend 0.25)
MIN_FACE_PRESENCE = 0.50       # 面部检测覆盖率下限(有脸的片段)
MAX_FACE_JITTER = 0.15         # 表情系数二阶差分 p99(实测合成肖像 ~0.01)
MIN_FACE_ACTIVITY = 0.02       # 表情系数最大变化幅度(静态脸不该动;实测合成肖像 0.085)


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASS.append(name)
        print("  [ok]   %s %s" % (name, detail))
    else:
        FAIL.append(name)
        print("  [FAIL] %s %s" % (name, detail))


def skip(name: str, why: str) -> None:
    SKIP.append(name)
    print("  [skip] %s (%s)" % (name, why))


def _quat_to_matrix(q):
    """glTF 的四元数是 XYZW。"""
    import numpy as np

    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])


def leg_jitter(npz_path: str) -> float:
    """腿部(UpLeg/Leg/Foot)旋转的二阶差分中位,单位 °/帧²。"""
    import numpy as np

    data = np.load(npz_path, allow_pickle=True)
    quats = np.asarray(data["quat_wxyz_rig"], dtype=np.float64)
    names = [str(n) for n in data["bone_names"]]
    values = []
    for index, name in enumerate(names):
        if not any(key in name for key in ("UpLeg", "Leg", "Foot")):
            continue
        q = quats[:, index, :] / np.linalg.norm(quats[:, index, :], axis=1, keepdims=True)
        dot = np.abs((q[1:] * q[:-1]).sum(-1)).clip(0, 1)
        step = 2 * np.degrees(np.arccos(dot))
        values.append(float(np.median(np.abs(np.diff(step)))))
    return float(np.median(values)) if values else 0.0


def foot_twist(glb_path: str, contact_path: str):
    """着地帧里足骨世界朝向的逐帧变化(偏航/横滚中位,°/帧)。"""
    import numpy as np

    import ground_character_on_floor as ground

    gltf, binary = ground.read_glb(glb_path)
    nodes = gltf["nodes"]
    names = {i: node.get("name", "") for i, node in enumerate(nodes)}
    parent = {}
    for index, node in enumerate(nodes):
        for child in node.get("children", []):
            parent[child] = index

    def accessor(index: int):
        acc = gltf["accessors"][index]
        view = gltf["bufferViews"][acc["bufferView"]]
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        comps = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc["type"]]
        return np.frombuffer(bytes(binary[start:start + acc["count"] * comps * 4]),
                             dtype=np.float32).reshape(acc["count"], comps)

    animation = gltf["animations"][0]
    rotations = {}
    for channel in animation["channels"]:
        if channel["target"]["path"] == "rotation":
            rotations[channel["target"]["node"]] = accessor(
                animation["samplers"][channel["sampler"]]["output"]).astype(np.float64)
    frames = len(next(iter(rotations.values())))

    def local_rotation(node: int, frame: int):
        if node in rotations:
            return rotations[node][frame]
        return np.array(nodes[node].get("rotation", [0, 0, 0, 1]), dtype=np.float64)

    def world_rotation(node: int, frame: int):
        chain = []
        current = node
        while current is not None:
            chain.append(current)
            current = parent.get(current)
        matrix = np.eye(3)
        for item in reversed(chain):
            matrix = matrix @ _quat_to_matrix(local_rotation(item, frame))
        return matrix

    contact = np.load(contact_path, allow_pickle=True)["foot_contact"]
    yaw_steps, roll_steps = [], []
    for side, channel in (("Left", 0), ("Right", 2)):
        node = next(i for i, name in names.items() if name == "mixamorig:%sFoot" % side)
        previous = None
        for frame in range(frames):
            forward = world_rotation(node, frame) @ np.array([0.0, 0.0, 1.0])
            yaw = np.degrees(np.arctan2(forward[0], forward[2]))
            roll = np.degrees(np.arctan2(forward[1], np.hypot(forward[0], forward[2])))
            if previous is not None and contact[frame, channel] > 0.5:
                yaw_steps.append((yaw - previous[0] + 180) % 360 - 180)
                roll_steps.append(roll - previous[1])
            previous = (yaw, roll)
    if not yaw_steps:
        return 0.0, 0.0
    return float(np.median(np.abs(yaw_steps))), float(np.median(np.abs(roll_steps)))


def finger_travel(glb_path: str) -> float:
    """手指骨总行程中位(°);没有手指通道时返回 0。"""
    import numpy as np

    import ground_character_on_floor as ground

    gltf, binary = ground.read_glb(glb_path)
    names = {i: node.get("name", "") for i, node in enumerate(gltf["nodes"])}
    finger_nodes = [i for i, name in names.items()
                    if any(word in name for word in ("Thumb", "Index", "Middle", "Ring", "Pinky"))]

    def accessor(index: int):
        acc = gltf["accessors"][index]
        view = gltf["bufferViews"][acc["bufferView"]]
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        comps = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc["type"]]
        return np.frombuffer(bytes(binary[start:start + acc["count"] * comps * 4]),
                             dtype=np.float32).reshape(acc["count"], comps)

    animation = gltf["animations"][0]
    totals = []
    for channel in animation["channels"]:
        if channel["target"]["node"] not in finger_nodes or channel["target"]["path"] != "rotation":
            continue
        q = accessor(animation["samplers"][channel["sampler"]]["output"]).astype(np.float64)
        q = q / np.linalg.norm(q, axis=1, keepdims=True)
        dot = np.abs((q[1:] * q[:-1]).sum(-1)).clip(0, 1)
        totals.append(float((2 * np.degrees(np.arccos(dot))).sum()))
    return float(np.median(totals)) if totals else 0.0


def transition_pop(glb_path: str, contact_path: str):
    """接触切换那一帧脚位移的中位(mm);平稳段的中位一并返回做参照。"""
    import numpy as np

    import ground_character_on_floor as ground

    gltf, binary = ground.read_glb(glb_path)
    nodes = gltf["nodes"]
    names = {i: node.get("name", "") for i, node in enumerate(nodes)}
    parent = {}
    for index, node in enumerate(nodes):
        for child in node.get("children", []):
            parent[child] = index

    def accessor(index: int):
        acc = gltf["accessors"][index]
        view = gltf["bufferViews"][acc["bufferView"]]
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        comps = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc["type"]]
        return np.frombuffer(bytes(binary[start:start + acc["count"] * comps * 4]),
                             dtype=np.float32).reshape(acc["count"], comps)

    animation = gltf["animations"][0]
    tracks = {}
    for channel in animation["channels"]:
        node = channel["target"]["node"]
        path = channel["target"]["path"]
        if path in ("translation", "rotation", "scale"):
            tracks.setdefault(node, {})[path] = accessor(
                animation["samplers"][channel["sampler"]]["output"]).astype(np.float64)
    frames = np.load(contact_path, allow_pickle=True)["foot_contact"].shape[0]

    def local(node: int, frame: int):
        position = np.array(nodes[node].get("translation", [0.0, 0.0, 0.0]), dtype=np.float64)
        rotation = np.array(nodes[node].get("rotation", [0.0, 0.0, 0.0, 1.0]), dtype=np.float64)
        scale = np.array(nodes[node].get("scale", [1.0, 1.0, 1.0]), dtype=np.float64)
        data = tracks.get(node, {})
        if "translation" in data:
            position = data["translation"][frame]
        if "rotation" in data:
            rotation = data["rotation"][frame]
        if "scale" in data:
            scale = data["scale"][frame]
        return position, rotation, scale

    def world(node: int, frame: int):
        chain = []
        current = node
        while current is not None:
            chain.append(current)
            current = parent.get(current)
        matrix = np.eye(4)
        for item in reversed(chain):
            position, rotation, scale = local(item, frame)
            block = np.eye(4)
            block[:3, :3] = _quat_to_matrix(rotation) @ np.diag(scale)
            block[:3, 3] = position
            matrix = matrix @ block
        return matrix

    contact = np.load(contact_path, allow_pickle=True)["foot_contact"]
    pop, steady = [], []
    for side, pair in (("Left", (0, 1)), ("Right", (2, 3))):
        node = next(i for i, name in names.items() if name == "mixamorig:%sFoot" % side)
        positions = np.stack([world(node, f)[:3, 3] for f in range(frames)])
        planted = (contact[:, pair[0]] > 0.5) | (contact[:, pair[1]] > 0.5)
        steps = np.linalg.norm(np.diff(positions, axis=0), axis=1) * 1000.0
        switches = np.flatnonzero(planted[1:] != planted[:-1])
        both = planted[1:] & planted[:-1]
        pop.extend(steps[switches].tolist())
        steady.extend(steps[both].tolist())
    if not pop:
        return 0.0, 0.0
    return float(np.median(pop)), float(np.median(steady))


def find_run(explicit: str):
    if explicit:
        return explicit if os.path.isdir(explicit) else None
    preferred = os.path.join(ROOT, "outputs", "video_cap", "cap_test1_fingers_v3")
    if os.path.isdir(preferred):
        return preferred
    candidates = sorted(glob.glob(os.path.join(ROOT, "outputs", "video_cap", "cap_*")))
    return candidates[-1] if candidates else None


def main() -> int:
    parser = argparse.ArgumentParser(description="动补慢测基线")
    parser.add_argument("--run", default=None, help="run 目录;缺省用 test1_fingers 的近景产物")
    parser.add_argument("--face-run", default=None, help="面部抓取输出目录（含 face_arkit/face_blendshapes 与 face_presence）")
    arguments = parser.parse_args()

    print("慢测基线（工程根 %s）" % ROOT)
    run_dir = find_run(arguments.run)
    if not run_dir:
        skip("整个慢测", "没有找到任何 run 目录")
        print("\n结果：通过 0，失败 0（全部跳过）")
        return 0
    print("  待测 run: %s" % run_dir)

    try:
        import ground_character_on_floor  # noqa: F401
        import numpy as np
    except (Exception, SystemExit) as error:
        skip("整个慢测", "当前解释器拿不到动补依赖：%r" % (error,))
        print("\n结果：通过 0，失败 0（全部跳过）")
        return 0

    rotations = os.path.join(run_dir, "mixamo_rotations.npz")
    skeleton = os.path.join(run_dir, "skeleton_motion.npz")
    glb = os.path.join(run_dir, "mixamo_character.glb")
    grounded = os.path.join(run_dir, "mixamo_character_grounded.glb")
    diagnostics = os.path.join(run_dir, "diagnostics.json")

    print("\n1) 腿部抖动")
    if os.path.isfile(rotations):
        value = leg_jitter(rotations)
        check("腿部旋转二阶差分 ≤ %.2f°/帧²" % MAX_LEG_JITTER, value <= MAX_LEG_JITTER,
              "%.3f" % value)
    else:
        skip("腿部抖动", "缺 mixamo_rotations.npz")

    print("\n2) 足部扭转(着地帧)")
    if os.path.isfile(glb) and os.path.isfile(skeleton):
        yaw, roll = foot_twist(glb, skeleton)
        check("足部偏航 ≤ %.2f°/帧" % MAX_FOOT_YAW_STEP, yaw <= MAX_FOOT_YAW_STEP, "%.3f" % yaw)
        check("足部横滚 ≤ %.2f°/帧" % MAX_FOOT_ROLL_STEP, roll <= MAX_FOOT_ROLL_STEP, "%.3f" % roll)
    else:
        skip("足部扭转", "缺 GLB 或骨架")

    print("\n2b) 着地切换的顿挫")
    if os.path.isfile(glb) and os.path.isfile(skeleton):
        pop, steady = transition_pop(glb, skeleton)
        check("切换帧脚位移 ≤ %.0fmm" % MAX_TRANSITION_POP_MM,
              pop <= MAX_TRANSITION_POP_MM, "%.2fmm(平稳段 %.2fmm)" % (pop, steady))
    else:
        skip("切换顿挫", "缺 GLB 或骨架")

    print("\n3) 手指强度")
    if os.path.isfile(glb):
        travel = finger_travel(glb)
        check("手指总行程 ≥ %.0f°" % MIN_FINGER_TRAVEL, travel >= MIN_FINGER_TRAVEL,
              "%.1f°(0 = 没有手指通道)" % travel)
    else:
        skip("手指强度", "缺 GLB")

    print("\n4) 自穿插")
    if os.path.isfile(diagnostics):
        payload = json.load(open(diagnostics, encoding="utf-8"))
        summary = (payload.get("summary") or {}).get("self_intersection", {})
        frames = summary.get("frame_count") or 0
        total = summary.get("frame_total") or payload.get("frame_count") or 0
        depth = summary.get("max_depth_cm") or 0.0
        share = (frames / total) if total else 0.0
        check("自穿插帧占比 ≤ %.0f%%" % (MAX_INTERSECTION_SHARE * 100),
              share <= MAX_INTERSECTION_SHARE, "%.1f%%(%d 帧)" % (share * 100, frames))
        check("自穿插最深 ≤ %.1fcm" % MAX_INTERSECTION_CM, depth <= MAX_INTERSECTION_CM,
              "%.2fcm" % depth)
    else:
        skip("自穿插", "缺 diagnostics.json")

    print("\n5) 落地")
    if os.path.isfile(grounded):
        import ground_character_on_floor as ground
        from motion2mixamorig.diagnose import SkinnedClip

        clip = SkinnedClip(grounded)
        lowest = ground.measure_lowest_vertex_per_frame(clip) * 100.0
        sinking = int((lowest < -0.01).sum())
        check("没有陷地帧", sinking <= MAX_SINKING_FRAMES,
              "陷地 %d 帧,最低 %.3fcm" % (sinking, float(lowest.min())))
    else:
        skip("落地", "缺 *_grounded.glb")

    print("\n6) 面部")
    face_run = arguments.face_run
    if not face_run:
        skip("面部", "未给 --face-run")
    else:
        import numpy as np

        blendshape_path = os.path.join(face_run, "face_blendshapes.npy")
        presence_path = os.path.join(face_run, "face_presence.npy")
        if not os.path.isfile(blendshape_path) or not os.path.isfile(presence_path):
            skip("面部", "缺 face_blendshapes.npy / face_presence.npy")
        else:
            blendshapes = np.load(blendshape_path)
            presence = np.load(presence_path)
            if blendshapes.size == 0 or presence.size == 0:
                skip("面部", "面捕输出为空")
            else:
                ratio = float(presence.mean()) if len(presence) else 0.0
                check("面部检测覆盖率 ≥ %.0f%%" % (MIN_FACE_PRESENCE * 100), ratio >= MIN_FACE_PRESENCE, "%.1f%%" % (ratio * 100))
                finite = bool(np.isfinite(blendshapes).all())
                in_range = bool(blendshapes.min() >= 0.0 and blendshapes.max() <= 1.0 + 1e-4)
                arkit_path = os.path.join(face_run, "face_arkit.npy")
                if os.path.isfile(arkit_path):
                    arkit = np.load(arkit_path)
                    arkit_ok = (arkit.shape == (len(blendshapes), 51) and bool(np.isfinite(arkit).all())
                                and float(arkit.min()) >= 0.0 and float(arkit.max()) <= 1.0 + 1e-4)
                    check("表情系数(含 ARKit 51 列)无 NaN 且在 0~1", finite and in_range and arkit_ok,
                          "min %.3f max %.3f arkit %s" % (float(blendshapes.min()), float(blendshapes.max()), arkit.shape))
                else:
                    check("表情系数无 NaN 且在 0~1", finite and in_range,
                          "min %.3f max %.3f" % (float(blendshapes.min()), float(blendshapes.max())))
                active = blendshapes[np.asarray(presence, dtype=bool)]
                if active.shape[0] >= 3:
                    jitter = float(np.percentile(np.abs(np.diff(active, n=2, axis=0)), 99))
                    activity = float(np.max(active.max(axis=0) - active.min(axis=0)))
                    check("表情抖动(二阶差分 p99) ≤ %.2f" % MAX_FACE_JITTER, jitter <= MAX_FACE_JITTER, "%.4f" % jitter)
                    check("表情活动幅度 ≥ %.2f" % MIN_FACE_ACTIVITY, activity >= MIN_FACE_ACTIVITY, "%.3f" % activity)
                else:
                    skip("表情抖动/活动", "有效检出帧不足 3 帧")

    print("\n结果：通过 %d，失败 %d，跳过 %d" % (len(PASS), len(FAIL), len(SKIP)))
    if FAIL:
        print("失败项：" + ", ".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
