#!/usr/bin/env python3
"""自动绑定通用工具：给没有骨骼的网格（FBX/GLB）自动补骨架与蒙皮。

实际建骨/权重/导出在 `tools/blender/auto_rig.py`（headless Blender 或 UniMate 环境的 bpy 里跑）；
本工具负责：找 Blender → 探测输入有没有骨架 → 无骨架时调用它 → 读报告并打印输出路径。

用法：
    python pipelines/unimate/tools/auto_rig.py --input mesh.glb
    python pipelines/unimate/tools/auto_rig.py --input mesh.glb --out outputs/rig/mesh_auto --kind auto
    python pipelines/unimate/tools/auto_rig.py --input mesh.glb --check-only

输出（默认 outputs/rig/<名字>_auto/）：
    <名字>_rigged.glb        带骨架 + 蒙皮的资产
    <名字>_rig_report.json   闸门细目（权重覆盖 / 逐骨 30° 拉伸 / 结论）

已有骨架的输入默认不动它（打印跳过）；要重绑加 --force。
找 Blender 的顺序：--blender > 环境变量 AUTO_RIG_BLENDER / BLENDER > PATH 里的 blender
> 当前 Python 同目录下的 blender（UniMate 环境里的 bpy 假命令）。
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

LOGGER = logging.getLogger("auto_rig")


def project_root() -> Path:
    # pipelines/unimate/tools/auto_rig.py -> AIGenAnimPrj
    return Path(__file__).resolve().parents[3]


def blender_script() -> Path:
    return project_root() / "tools" / "blender" / "auto_rig.py"


def find_blender(explicit: str | None) -> str:
    """按 --blender / 环境变量 / PATH / 同目录顺序找 Blender 可执行文件。"""
    candidates = []
    if explicit:
        candidates.append(explicit)
    for key in ("AUTO_RIG_BLENDER", "BLENDER"):
        value = os.environ.get(key)
        if value:
            candidates.append(value)
    found = shutil.which("blender")
    if found:
        candidates.append(found)
    names = ("blender.exe", "blender") if os.name == "nt" else ("blender",)
    for name in names:
        sibling = Path(sys.executable).parent / name
        if sibling.is_file():
            candidates.append(str(sibling))
    for candidate in candidates:
        resolved = shutil.which(candidate) or candidate
        if resolved and Path(resolved).exists():
            return str(resolved)
    raise SystemExit(
        "找不到 Blender：用 --blender 指定，或设环境变量 AUTO_RIG_BLENDER，"
        "或把 blender 加入 PATH（UniMate 环境装过 blender shim 时同目录就有）。")


def run_blender(blender: str, script: Path, arguments: list[str]) -> tuple[int, str, str]:
    """调用 Blender 无头执行 auto_rig.py（兼容 Windows Blender 与 WSL 的 bpy 假命令）。"""
    # --python-exit-code 1：Blender 里 Python 抛异常默认仍退 0，不加会掩盖失败。
    command = [blender, "-b", "--factory-startup", "--python-exit-code", "1",
               "--python", str(script), "--"] + arguments
    completed = subprocess.run(command, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
    return completed.returncode, completed.stdout or "", completed.stderr or ""


def probe(blender: str, input_path: Path) -> dict:
    """探测输入有没有骨架（经 Blender）；返回 {has_skeleton, bones, meshes, ...}。"""
    code, stdout, stderr = run_blender(blender, blender_script(), ["--check", "--input", str(input_path)])
    for line in (stdout + "\n" + stderr).splitlines():
        if line.strip().startswith("AUTO_RIG_PROBE "):
            return json.loads(line.strip()[len("AUTO_RIG_PROBE "):])
    raise SystemExit(
        f"自动绑定探测失败（Blender 退出码 {code}，没输出 AUTO_RIG_PROBE）。\n"
        + (stdout + stderr)[-800:])


def safe_name(text: str) -> str:
    return re.sub(r"[- \t\[\]?*]+", "_", text).strip("_") or "asset"


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    parser = argparse.ArgumentParser(description="自动绑定通用工具（网格 -> 骨架 + 蒙皮）")
    parser.add_argument("--input", required=True, help="FBX / GLB / glTF 资产")
    parser.add_argument("--out", default=None, help="输出目录（默认 outputs/rig/<名字>_auto）")
    parser.add_argument("--name", default=None, help="资产名（默认输入文件名）")
    parser.add_argument("--kind", choices=("auto", "humanoid", "quadruped"), default="auto")
    parser.add_argument("--check-only", action="store_true",
                        help="只探测骨架状态：skeleton N / mesh_only / unskinned_skeleton N / multi_skeleton N")
    parser.add_argument("--force", action="store_true", help="已有骨架也重新绑")
    parser.add_argument("--blender", default=None, help="Blender 可执行文件路径")
    args = parser.parse_args()

    source = Path(args.input).expanduser().resolve()
    if not source.is_file():
        raise SystemExit(f"找不到输入文件：{source}")
    if source.suffix.lower() not in (".fbx", ".glb", ".gltf"):
        raise SystemExit(f"不支持的格式：{source}（要 .fbx / .glb / .gltf）")

    blender = find_blender(args.blender)
    name = args.name or safe_name(source.stem)
    info = probe(blender, source)

    armatures = int(info.get("armatures") or 0)
    bones = max(info.get("bones") or [0])
    skinned = int(info.get("skinned_meshes") or 0)
    if args.check_only:
        if armatures == 0:
            print("mesh_only")
        elif armatures > 1:
            print(f"multi_skeleton {bones}")
        elif skinned == 0:
            print(f"unskinned_skeleton {bones}")
        else:
            print(f"skeleton {bones}")
        return 0

    if armatures > 1 and not args.force:
        raise SystemExit(
            f"输入有 {armatures} 个 armature（{info.get('bones')}）；UniMate 要求单骨架，"
            "请先合并/删除多余骨架，或加 --force 让自动绑定丢掉旧骨架重新绑定。")
    if armatures == 1 and skinned > 0 and not args.force:
        LOGGER.info("已有骨架且已蒙皮（骨骼 %s），跳过自动绑定：%s", info.get("bones"), source)
        return 0
    if armatures > 0 and skinned == 0:
        LOGGER.info("已有骨架但没有蒙皮（armature %d 个），按无骨骼处理重新绑定", armatures)

    out_dir = (Path(args.out).expanduser().resolve() if args.out
               else project_root() / "outputs" / "rig" / f"{name}_auto")
    out_dir.mkdir(parents=True, exist_ok=True)
    LOGGER.info("输入没有骨架，开始自动绑定（kind=%s）：%s", args.kind, source)
    report_path = out_dir / f"{name}_rig_report.json"
    # 上一次的旧报告不能当成本次结果（重跑同一输出目录时尤其危险）。
    if report_path.exists():
        report_path.unlink()
    code, stdout, stderr = run_blender(blender, blender_script(),
                                        ["--input", str(source), "--kind", args.kind,
                                         "--out", str(out_dir), "--name", name])
    for line in (stdout + "\n" + stderr).splitlines():
        text = line.strip()
        if not text:
            continue
        if text.startswith("[auto_rig] "):
            text = text[len("[auto_rig] "):]
        LOGGER.info(text)
    if not report_path.is_file():
        raise SystemExit(f"自动绑定失败（退出码 {code}），没有生成报告：{report_path}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    glb = Path(report.get("output") or (out_dir / f"{name}_rigged.glb"))
    gates = report.get("gates") or {}
    LOGGER.info("骨架 %s 根，权重方法 %s，p99 %s / max %s",
                report.get("bones"), report.get("weight_method"),
                gates.get("stretch_p99"), gates.get("stretch_max"))
    LOGGER.info("输出目录 %s", out_dir)
    if code != 0 or not report.get("ok"):
        raise SystemExit(f"自动绑定闸门未通过（退出码 {code}，报告：{report_path}）；可改用外部绑定工具")
    print(f"AUTO_RIG_OUTPUT: {glb}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
