"""面部动捕：视频 → MediaPipe Face Landmarker → 关键点 / 52 个表情系数 / 头部姿态。

依赖：mediapipe（Apache 2.0）+ 官方 `face_landmarker.task`（约 3.8 MB，首次自动下载到
`assets/weights/mediapipe/`）。CPU 可跑，不需要任何 gated 权重。

用法：

    <venv python> Motion2MixamoRig/tools/face_capture.py --video assets/video/test1_fingers.mp4 \\
        --output-dir outputs/video_cap/test1_fingers_face

输出：
    face_blendshapes.npy  (F, 52) float32   MediaPipe 系数（含 _neutral 列时 52 列）
    face_blendshapes.csv  frame + 模型列名
    face_arkit.npy        (F, 51) float32   ARKit 标准名（去掉 _neutral；MediaPipe 实际 51 个，缺 tongueOut）
    face_arkit.csv / .txt 文本导出（ARKit 风格，按标准名对齐）
    face_landmarks.npy    (F, 478, 3)      归一化面部关键点
    face_head_pose.npy    (F, 4, 4)        头部变换矩阵
    face_presence.npy     (F,) bool        该帧是否检测到脸
    meta.json              输入、帧率、模型、统计
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
import time
from pathlib import Path

import numpy as np

from mediapipe_model import ensure_model

LOGGER = logging.getLogger("face_capture")

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
MODEL_NAME = "face_landmarker.task"

# ARKit 52 个标准表情名（与角色 ARKit shape key 对齐时用这一套名字）。
ARKIT_NAMES = (
    "browDownLeft", "browDownRight", "browInnerUp", "browOuterUpLeft", "browOuterUpRight",
    "cheekPuff", "cheekSquintLeft", "cheekSquintRight",
    "eyeBlinkLeft", "eyeBlinkRight", "eyeLookDownLeft", "eyeLookDownRight", "eyeLookInLeft",
    "eyeLookInRight", "eyeLookOutLeft", "eyeLookOutRight", "eyeLookUpLeft", "eyeLookUpRight",
    "eyeSquintLeft", "eyeSquintRight", "eyeWideLeft", "eyeWideRight",
    "jawForward", "jawLeft", "jawOpen", "jawRight",
    "mouthClose", "mouthDimpleLeft", "mouthDimpleRight", "mouthFrownLeft", "mouthFrownRight",
    "mouthFunnel", "mouthLeft", "mouthLowerDownLeft", "mouthLowerDownRight", "mouthPressLeft",
    "mouthPressRight", "mouthPucker", "mouthRight", "mouthRollLower", "mouthRollUpper",
    "mouthShrugLower", "mouthShrugUpper", "mouthSmileLeft", "mouthSmileRight",
    "mouthStretchLeft", "mouthStretchRight", "mouthUpperUpLeft", "mouthUpperUpRight",
    "noseSneerLeft", "noseSneerRight", "tongueOut",
)

# MediaPipe Face Landmarker 的输出类别：_neutral + ARKit 51 个（没有 tongueOut），顺序与 ARKit 标准一致。
MEDIAPIPE_ARKIT_NAMES = tuple(name for name in ARKIT_NAMES if name != "tongueOut")
MEDIAPIPE_BLENDSHAPE_NAMES = ("_neutral",) + MEDIAPIPE_ARKIT_NAMES


def arkit_columns(names: list[str], blendshapes: np.ndarray) -> tuple:
    """去掉 MediaPipe 自带的 _neutral 列，得到与 ARKit 51 个标准名对齐的数组。

    没有检出过脸时（names 为空）按已知的 MediaPipe 列顺序兜底，避免列数/列名随是否检出变化。
    """
    if not names:
        if blendshapes.shape[1] == len(MEDIAPIPE_BLENDSHAPE_NAMES):
            return list(MEDIAPIPE_ARKIT_NAMES), blendshapes[:, 1:]
        if blendshapes.shape[1] == len(MEDIAPIPE_ARKIT_NAMES):
            return list(MEDIAPIPE_ARKIT_NAMES), blendshapes
        return [], blendshapes
    # 按名字取到固定的 ARKit 51 列（顺序固定、缺列补 0），不依赖模型输出顺序。
    index = {name: position for position, name in enumerate(names) if not name.startswith("_")}
    out = np.zeros((blendshapes.shape[0], len(MEDIAPIPE_ARKIT_NAMES)), dtype=blendshapes.dtype)
    for column, name in enumerate(MEDIAPIPE_ARKIT_NAMES):
        source = index.get(name)
        if source is not None:
            out[:, column] = blendshapes[:, source]
    return list(MEDIAPIPE_ARKIT_NAMES), out


def project_root() -> Path:
    """tools/face_capture.py → AIGenAnimPrj。"""
    return Path(__file__).resolve().parents[2]


def default_model_path() -> Path:
    return project_root() / "assets" / "weights" / "mediapipe" / MODEL_NAME


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="面部动捕（MediaPipe Face Landmarker）")
    parser.add_argument("--video", required=True, help="输入视频")
    parser.add_argument("--output-dir", default=None, help="输出目录（默认 outputs/video_cap/<视频名>_face）")
    parser.add_argument("--model", default=None, help="face_landmarker.task 路径（默认 assets/weights/mediapipe/）")
    parser.add_argument("--num-faces", type=int, default=1, help="最多检测几张脸（输出只取第一张）")
    parser.add_argument("--max-frames", type=int, default=0)
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    args = parse_args()
    import cv2
    import mediapipe as mp
    from mediapipe.tasks import python as mp_tasks
    from mediapipe.tasks.python import vision

    video = Path(args.video).expanduser().resolve()
    if args.output_dir:
        out_dir = Path(args.output_dir).expanduser().resolve()
    else:
        out_dir = project_root() / "outputs" / "video_cap" / f"{video.stem}_face"
    out_dir.mkdir(parents=True, exist_ok=True)

    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise SystemExit(f"打不开视频 {video}")
    model_path = Path(args.model) if args.model else default_model_path()
    model = ensure_model(MODEL_URL, model_path)
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 30.0)
    if not (fps > 0 and fps < 1000):
        fps = 30.0

    options = vision.FaceLandmarkerOptions(
        base_options=mp_tasks.BaseOptions(model_asset_path=str(model)),
        running_mode=vision.RunningMode.VIDEO,
        num_faces=args.num_faces,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
    )
    blendshape_names: list[str] = []
    landmarks: list[np.ndarray] = []
    blendshapes: list[np.ndarray] = []
    transforms: list[np.ndarray] = []
    presence: list[bool] = []
    started = time.time()
    frame_index = 0
    with vision.FaceLandmarker.create_from_options(options) as landmarker:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if args.max_frames > 0 and frame_index >= args.max_frames:
                break
            rgb = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            timestamp_ms = int(round(frame_index * 1000.0 / fps))
            result = landmarker.detect_for_video(mp_image, timestamp_ms)
            has_face = bool(result.face_landmarks)
            presence.append(has_face)
            if has_face:
                face_points = result.face_landmarks[0]
                landmarks.append([[p.x, p.y, p.z] for p in face_points])
                categories = result.face_blendshapes[0] if result.face_blendshapes else []
                if len(categories) != len(MEDIAPIPE_BLENDSHAPE_NAMES):
                    raise SystemExit(
                        f"MediaPipe 返回 {len(categories)} 个 blendshape，期望 "
                        f"{len(MEDIAPIPE_BLENDSHAPE_NAMES)} 个（mediapipe 版本不匹配？）")
                if not blendshape_names:
                    blendshape_names = [item.category_name for item in categories]
                blendshapes.append([float(item.score) for item in categories])
                matrix = result.facial_transformation_matrixes[0] if result.facial_transformation_matrixes else np.eye(4)
                transforms.append(np.asarray(matrix, dtype=np.float32))
            else:
                landmarks.append(np.zeros((478, 3), dtype=np.float32))
                blendshapes.append(np.zeros((len(MEDIAPIPE_BLENDSHAPE_NAMES),), dtype=np.float32))
                transforms.append(np.zeros((4, 4), dtype=np.float32))
            frame_index += 1
    capture.release()
    elapsed = time.time() - started
    if frame_index == 0:
        raise SystemExit("视频没有可读帧")
    if not blendshape_names:
        # 整段没检出脸：用模型已知的 52 个类别名占位，保证 CSV 列数与正常片段一致。
        blendshape_names = list(MEDIAPIPE_BLENDSHAPE_NAMES)

    landmarks_array = np.asarray(landmarks, dtype=np.float32)
    blendshapes_array = np.asarray(blendshapes, dtype=np.float32)
    transforms_array = np.asarray(transforms, dtype=np.float32)
    presence_array = np.asarray(presence, dtype=bool)

    np.save(out_dir / "face_landmarks.npy", landmarks_array)
    np.save(out_dir / "face_blendshapes.npy", blendshapes_array)
    np.save(out_dir / "face_head_pose.npy", transforms_array)
    np.save(out_dir / "face_presence.npy", presence_array)

    with open(out_dir / "face_blendshapes.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["frame"] + blendshape_names)
        for index, row in enumerate(blendshapes_array):
            writer.writerow([index] + [f"{value:.4f}" for value in row])

    # ARKit 52 标准名导出（去掉 MediaPipe 的 _neutral 列），给角色 shape key 对接用。
    arkit_names, arkit_array = arkit_columns(blendshape_names, blendshapes_array)
    np.save(out_dir / "face_arkit.npy", arkit_array)
    with open(out_dir / "face_arkit.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["frame"] + arkit_names)
        for index, row in enumerate(arkit_array):
            writer.writerow([index] + [f"{value:.4f}" for value in row])
    with open(out_dir / "face_arkit.txt", "w", encoding="utf-8") as handle:
        handle.write("\t".join(["frame"] + arkit_names) + "\n")
        for index, row in enumerate(arkit_array):
            handle.write("\t".join([str(index)] + [f"{value:.4f}" for value in row]) + "\n")
    detected = int(presence_array.sum())
    meta = {
        "video": str(video),
        "model": str(model),
        "model_name": "mediapipe-face-landmarker",
        "frames": int(frame_index),
        "fps": float(fps),
        "faces_detected_frames": detected,
        "faces_detected_ratio": round(detected / frame_index, 4),
        "blendshape_count": int(blendshapes_array.shape[1]),
        "blendshape_names": blendshape_names,
        "arkit_blendshape_count": int(arkit_array.shape[1]),
        "arkit_blendshape_names": arkit_names,
        "landmark_count": int(landmarks_array.shape[1]),
        "elapsed_seconds": round(elapsed, 1),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("帧 %d，检测到脸 %d 帧（%.1f%%），用时 %.1fs", frame_index, detected, 100.0 * detected / frame_index, elapsed)
    if len(blendshape_names) >= 5:
        LOGGER.info("表情系数示例：%s", ", ".join(blendshape_names[:5]))
    LOGGER.info("输出目录 %s", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
