#!/usr/bin/env python3
"""写一份动作元数据 action.json —— 每个动作目录的统一"身份证"。

两条产线（模型生成、动作库接入）都写同一个格式，
下游（Unity 打包、状态机、资产盘点）只需要认这一份。

字段
----
  name        动作名（建议 gen_* / lib_* / act_* / cap_*，见 docs/动作产线规范.md）
  source      model | library | hybrid | capture
  origin      模型产线写 prompt；库产线写片段文件名；动补写视频文件名
  rig         角色名
  frames/fps  时长
  loopable    是否可循环
  in_place    是否原地动作
  qa          质量检查结果（verify_anim / 循环报告）
  hands       可选：手部标记（--hands-model 或从 --capture-run 的 skeleton_motion.npz 自动识别）
  face        可选：面部标记（--face-run 的 meta.json：模型/帧数/检出比/blendshape 数）
  files       目录里的 fbx/glb

用法
----
  python tools/action_meta.py --dir outputs/actions/act_roll_fwd \
      --name act_roll_fwd --source library --rig X_Bot \
      --origin "Sprinting Forward Roll.fbx" --qa outputs/actions/act_roll_fwd/qa.json

  # 模型生成的动作，从循环报告取帧数与接缝
  python tools/action_meta.py --dir outputs/samples/X_Bot_locomotion_cycle \
      --name gen_locomotion --source model --rig X_Bot --origin "walks/runs/stands" \
      --loop-report outputs/samples/X_Bot_locomotion_cycle/loop_report.json
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pipeline_config as cfg
from action_schema import KIND, SOURCES, validate


def _scalar_text(value, np) -> str:
    """把 npz 里的 0 维字符串/字节值安全转成 str（np.str_ / bytes 都处理）。"""
    array = np.asarray(value)
    if array.shape == ():
        value = array.item()
    elif array.size:
        value = array.reshape(-1)[0]
    else:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").strip()
    return str(value).strip()


def main():
    ap = argparse.ArgumentParser(description="写动作元数据 action.json")
    ap.add_argument("--dir", required=True, help="动作输出目录")
    ap.add_argument("--name", required=True, help="动作名")
    # 取值来源是 core/action_schema.py，加新来源只改那一处
    ap.add_argument("--source", required=True, choices=sorted(SOURCES),
                    help="动作来源：%s" % "，".join("%s=%s" % (k, v) for k, v in SOURCES.items()))
    ap.add_argument("--rig", default=None, help="角色名")
    ap.add_argument("--origin", default=None, help="prompt 或片段文件名")
    ap.add_argument("--loopable", action="store_true", help="可循环")
    ap.add_argument("--not-in-place", action="store_true", help="带根位移（默认原地）")
    ap.add_argument("--qa", default=None, help="verify_anim 产的 qa.json")
    ap.add_argument("--loop-report", default=None, help="make_loop 产的 loop_report.json")
    ap.add_argument("--capture-run", default=None,
                    help="动补产线的 run 目录（读 run.json 与 diagnostics.json 填 qa）")
    ap.add_argument("--hands-model", default=None,
                    help="手部模型标记（默认从 capture-run 的 skeleton_motion.npz 自动识别 hand_valid）")
    ap.add_argument("--face-run", default=None,
                    help="面部抓取输出目录（含 meta.json）；默认找 capture-run 的 face/ 或 <run>_face/")
    args = ap.parse_args()

    out = os.path.abspath(args.dir)
    if not os.path.isdir(out):
        raise SystemExit("目录不存在：%s" % out)

    qa = {}
    if args.qa and os.path.isfile(args.qa):
        with open(args.qa, encoding="utf-8") as fh:
            data = json.load(fh)
        item = (data.get("items") or [{}])[0]
        qa = {
            "check": "verify_anim",
            "expect": data.get("expect"),
            "ok": item.get("ok"),
            "note": item.get("note"),
            "root_rotation_deg": item.get("root_rotation_deg"),
            "limb_rel": item.get("limb_rel"),
        }
    elif args.loop_report and os.path.isfile(args.loop_report):
        with open(args.loop_report, encoding="utf-8") as fh:
            data = json.load(fh)
        items = data.get("items", {})
        ratios = [v.get("seam_ratio_before") for v in items.values()
                  if isinstance(v, dict) and v.get("seam_ratio_before") is not None]
        frames = [v.get("frames_out") for v in items.values()
                  if isinstance(v, dict) and v.get("frames_out")]
        qa = {
            "check": "loop_report",
            "clips": len(items),
            "best_seam_ratio": round(min(ratios), 2) if ratios else None,
            "worst_seam_ratio": round(max(ratios), 2) if ratios else None,
            "frames": sorted({int(f) for f in frames}) if frames else [],
        }
    elif args.capture_run and os.path.isdir(args.capture_run):
        # 动补产线没有循环接缝的概念，质量看三件事：自穿插、脚锁修正、是否已落地
        qa = {"check": "motion_capture"}
        run_json = os.path.join(args.capture_run, "run.json")
        diagnostics_json = os.path.join(args.capture_run, "diagnostics.json")
        if os.path.isfile(run_json):
            with open(run_json, encoding="utf-8") as fh:
                run_data = json.load(fh)
            intersection = ((run_data.get("diagnostics") or {}).get("self_intersection") or {})
            foot_lock = run_data.get("foot_lock") or {}
            frame_count = run_data.get("n_frames")
            qa.update({
                "frames": frame_count,
                "fps": round(float(run_data.get("fps") or 0.0), 2),
                "self_intersection_frames": intersection.get("frame_count"),
                "self_intersection_share": (round(float(intersection.get("frame_count") or 0) / frame_count, 4)
                                            if frame_count else None),
                "self_intersection_max_cm": intersection.get("max_depth_cm"),
                "foot_lock_mean_cm": foot_lock.get("mean_correction_cm"),
                "foot_lock_max_cm": foot_lock.get("max_correction_cm"),
            })
        if os.path.isfile(diagnostics_json):
            with open(diagnostics_json, encoding="utf-8") as fh:
                diagnostics_data = json.load(fh)
            summary = ((diagnostics_data.get("summary") or {}).get("self_intersection") or {})
            qa["self_intersection_issues"] = summary.get("issue_count")
        qa["grounded_variant"] = os.path.isfile(os.path.join(args.capture_run, "mixamo_character_grounded.glb"))

    # 手部/面部标记（可选）：有就写进 action.json，没有就保持旧形状。
    markers = {}
    if args.hands_model or args.capture_run:
        skeleton = os.path.join(args.capture_run, "skeleton_motion.npz") if args.capture_run else None
        hands = {"model": args.hands_model or "hamer"}
        if skeleton and os.path.isfile(skeleton):
            try:
                import numpy as np
            except ImportError as exc:
                raise SystemExit(f"读手部标记需要 numpy：{exc}")
            try:
                with np.load(skeleton, allow_pickle=True) as data:
                    if "hand_valid" in data.files:
                        valid = np.asarray(data["hand_valid"])
                        if valid.ndim != 2 or valid.shape[1] != 2:
                            raise SystemExit(
                                f"{skeleton} 的 hand_valid 形状应为 (F, 2)，实际 {valid.shape}")
                        hands.update({
                            "frames": int(valid.shape[0]),
                            "left_frames": int(valid[:, 0].sum()),
                            "right_frames": int(valid[:, 1].sum()),
                        })
                        # 命令行显式指定的模型优先；否则读骨架里记录的 hands 字段。
                        if args.hands_model is None:
                            for key in ("hands", "hands_extractor"):
                                if key in data.files:
                                    label = _scalar_text(data[key], np)
                                    if label:
                                        hands["model"] = label
                                    break
            except SystemExit:
                raise
            except Exception as exc:
                raise SystemExit(f"读取手部数据失败（{skeleton}）：{exc}")
        if args.hands_model or "left_frames" in hands:
            markers["hands"] = hands

    face_dir = args.face_run
    explicit_face = bool(args.face_run)
    if not face_dir and args.capture_run:
        run_path = os.path.normpath(args.capture_run)
        candidates = [os.path.join(run_path, "face"), run_path + "_face"]
        run_json = os.path.join(run_path, "run.json")
        if os.path.isfile(run_json):
            with open(run_json, encoding="utf-8") as fh:
                run_data = json.load(fh)
            video = run_data.get("video") or run_data.get("origin") or ""
            if video:
                stem = os.path.splitext(os.path.basename(str(video)))[0]
                candidates.append(os.path.join(os.path.dirname(run_path), f"{stem}_face"))
        for candidate in candidates:
            if os.path.isdir(candidate):
                face_dir = candidate
                break
    if face_dir:
        if not os.path.isfile(os.path.join(face_dir, "meta.json")):
            if explicit_face:
                raise SystemExit(f"--face-run 目录里没有 meta.json：{face_dir}")
            face_dir = None
    if face_dir:
        with open(os.path.join(face_dir, "meta.json"), encoding="utf-8") as fh:
            face_meta = json.load(fh)
        markers["face"] = {
            "model": face_meta.get("model_name") or "mediapipe-face-landmarker",
            "frames": face_meta.get("frames"),
            "detected_frames": face_meta.get("faces_detected_frames"),
            "detected_ratio": face_meta.get("faces_detected_ratio"),
            "blendshapes": face_meta.get("arkit_blendshape_count") or face_meta.get("blendshape_count"),
            "dir": os.path.basename(os.path.normpath(face_dir)),
        }

    # 动作文件可能在一层子目录里（animated/、animated_inplace/、anim/），一并收进来
    files = []
    for name in sorted(os.listdir(out)):
        full = os.path.join(out, name)
        if name.endswith((".fbx", ".glb")):
            files.append(name)
        elif os.path.isdir(full):
            for sub in sorted(os.listdir(full)):
                if sub.endswith((".fbx", ".glb")):
                    files.append(os.path.join(name, sub))
    meta = {
        "kind": KIND,
        "version": cfg.version(),
        "name": args.name,
        "source": args.source,
        "origin": args.origin,
        "rig": args.rig,
        "loopable": bool(args.loopable),
        "in_place": not args.not_in_place,
        "files": files,
        "qa": qa,
        **markers,
        "created": datetime.date.today().isoformat(),
    }
    problems = validate(meta)
    if problems:
        raise SystemExit("action.json 不符合契约：%s" % "；".join(problems))

    path = os.path.join(out, "action.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2, ensure_ascii=False)
    print("已写出 %s（source=%s, files=%d）" % (path, args.source, len(files)))


if __name__ == "__main__":
    main()