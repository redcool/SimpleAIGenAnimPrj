"""手部动捕：视频 → MediaPipe Hand Landmarker（双手 21 点）→ 可选 HaMeR 手指旋转。

依赖：mediapipe（Apache 2.0）+ 官方 `hand_landmarker.task`（约 7.8 MB，首次自动下载到
`assets/weights/mediapipe/`）；跑 HaMeR 还需要已有的 HaMeR 权重与 MANO（`--hamer` / `--skeleton`）。

Handedness：MediaPipe 的左右是按「镜像输入（自拍）」假设给的；非镜像视频要交换左右。
默认按非镜像处理（交换左右）；自拍/镜像素材加 `--mirrored`。

用法：

    <venv python> Motion2MixamoRig/tools/hand_capture.py --video assets/video/x.mp4 \\
        --output-dir outputs/video_cap/x_hands [--skeleton .../skeleton_motion.npz] [--hamer]

输出（默认 outputs/video_cap/<视频名>_hands/）：
    hand_landmarks.npy       (F, 2, 21, 3)  归一化图像坐标（slot: 0=左，1=右）
    hand_world_landmarks.npy (F, 2, 21, 3)  手部局部世界坐标（米）
    hand_boxes.npy           (F, 2, 4)      xyxy 像素框（供 HaMeR 裁切）
    hand_presence.npy        (F, 2) bool
    hand_scores.npy          (F, 2) float32
    hand_pose.npy / hand_valid.npy  仅跑 HaMeR 时：MANO 旋转 (F,2,15,3,3) 与有效标记
    meta.json
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

import numpy as np

from mediapipe_model import ensure_model

LOGGER = logging.getLogger("hand_capture")

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
MODEL_NAME = "hand_landmarker.task"


def project_root() -> Path:
    """tools/hand_capture.py → AIGenAnimPrj。"""
    return Path(__file__).resolve().parents[2]


def default_model_path() -> Path:
    return project_root() / "assets" / "weights" / "mediapipe" / MODEL_NAME


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="手部动捕（MediaPipe Hand Landmarker）")
    parser.add_argument("--video", required=True)
    parser.add_argument("--output-dir", default=None, help="默认 outputs/video_cap/<视频名>_hands")
    parser.add_argument("--model", default=None)
    parser.add_argument("--num-hands", type=int, default=2, help="最多检测几只手（>=1；输出固定左右两个槽）")
    parser.add_argument("--min-confidence", type=float, default=0.5)
    parser.add_argument("--max-frames", type=int, default=0)
    parser.add_argument("--mirrored", action="store_true", help="输入视频是镜像的（自拍）；默认不镜像")
    parser.add_argument("--skeleton", default=None, help="可选：把 HaMeR 手指写进 skeleton_motion.npz")
    parser.add_argument("--hamer", action="store_true", help="在 MediaPipe 框上跑 HaMeR（无 skeleton 时也跑）")
    parser.add_argument("--device", default=None, help="HaMeR 设备（默认 auto：有 cuda 用 cuda）")
    return parser.parse_args()


def hand_box(landmarks: np.ndarray, width: int, height: int) -> np.ndarray:
    """21 个归一化点 → 像素方框（外扩 1.3 倍，给 HaMeR 留边）。"""
    xs = landmarks[:, 0] * width
    ys = landmarks[:, 1] * height
    x0, x1 = float(xs.min()), float(xs.max())
    y0, y1 = float(ys.min()), float(ys.max())
    side = max(x1 - x0, y1 - y0, 8.0) * 1.3
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    half = side / 2.0
    return np.array([cx - half, cy - half, cx + half, cy + half], dtype=np.float32)


def detect_hands(video: Path, arguments: argparse.Namespace):
    """跑 MediaPipe Hand Landmarker，返回逐帧两侧的 21 点 / 框 / 置信度。"""
    import cv2
    import mediapipe as mp
    from mediapipe.tasks import python as mp_tasks
    from mediapipe.tasks.python import vision

    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise SystemExit(f"打不开视频 {video}")
    model = ensure_model(MODEL_URL, Path(arguments.model) if arguments.model else default_model_path())
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 30.0)
    if not (fps > 0 and fps < 1000):
        fps = 30.0
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

    options = vision.HandLandmarkerOptions(
        base_options=mp_tasks.BaseOptions(model_asset_path=str(model)),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=arguments.num_hands,
        min_hand_detection_confidence=arguments.min_confidence,
        min_hand_presence_confidence=arguments.min_confidence,
        min_tracking_confidence=arguments.min_confidence,
    )
    landmarks = []
    world = []
    boxes = []
    presence = []
    scores = []
    dropped_hands = 0
    frame_index = 0
    started = time.time()
    with vision.HandLandmarker.create_from_options(options) as landmarker:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if arguments.max_frames > 0 and frame_index >= arguments.max_frames:
                break
            if width <= 0 or height <= 0:
                height, width = frame.shape[:2]
            rgb = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            timestamp_ms = int(round(frame_index * 1000.0 / fps))
            result = landmarker.detect_for_video(mp_image, timestamp_ms)

            frame_landmarks = np.zeros((2, 21, 3), dtype=np.float32)
            frame_world = np.zeros((2, 21, 3), dtype=np.float32)
            frame_boxes = np.zeros((2, 4), dtype=np.float32)
            frame_presence = np.zeros((2,), dtype=bool)
            frame_scores = np.zeros((2,), dtype=np.float32)
            candidates = []
            for index, points in enumerate(result.hand_landmarks or []):
                categories = result.handedness[index] if result.handedness else []
                label = categories[0].category_name if categories else ""
                score = float(categories[0].score) if categories else 0.0
                # MediaPipe 按镜像输入假设给左右；非镜像视频要交换。
                if not arguments.mirrored:
                    label = "Right" if label == "Left" else ("Left" if label == "Right" else label)
                preferred = 0 if label == "Left" else (1 if label == "Right" else None)
                packed = np.array([[p.x, p.y, p.z] for p in points], dtype=np.float32)
                candidates.append((score, preferred, index, packed))
            # 高分优先；标签冲突或未知标签时落到空槽，两只手都标同一侧也不会丢手。
            candidates.sort(key=lambda item: item[0], reverse=True)
            for score, preferred, index, packed in candidates:
                order = ([preferred] if preferred is not None else []) + [slot for slot in (0, 1) if slot != preferred]
                slot = next((candidate for candidate in order if not frame_presence[candidate]), None)
                if slot is None:
                    dropped_hands += 1
                    continue
                frame_landmarks[slot] = packed
                if result.hand_world_landmarks and index < len(result.hand_world_landmarks):
                    frame_world[slot] = np.array(
                        [[p.x, p.y, p.z] for p in result.hand_world_landmarks[index]],
                        dtype=np.float32)
                frame_boxes[slot] = hand_box(packed, width, height)
                frame_presence[slot] = True
                frame_scores[slot] = score
            landmarks.append(frame_landmarks)
            world.append(frame_world)
            boxes.append(frame_boxes)
            presence.append(frame_presence)
            scores.append(frame_scores)
            frame_index += 1
    capture.release()
    if frame_index == 0:
        raise SystemExit("视频没有可读帧")

    return {
        "frames": frame_index,
        "fps": fps,
        "model": str(model),
        "landmarks": np.asarray(landmarks, dtype=np.float32),
        "world_landmarks": np.asarray(world, dtype=np.float32),
        "boxes": np.asarray(boxes, dtype=np.float32),
        "presence": np.asarray(presence, dtype=bool),
        "scores": np.asarray(scores, dtype=np.float32),
        "dropped_hands": dropped_hands,
        "elapsed": time.time() - started,
    }


def run_hamer(video: Path, boxes: np.ndarray, presence: np.ndarray, skeleton_path: Path | None,
              arguments: argparse.Namespace) -> dict:
    """用 MediaPipe 的框给 HaMeR 裁切，得到 MANO 手指旋转（F,2,15,3,3）。"""
    import cv2
    from motion2mixamorig.extractors.hamer import (
        BATCH, HAND_MODEL_NAME, HAND_POSE_CONVENTION, HamerHandModel,
        append_hands, ensure_mano_npz,
    )

    device = arguments.device
    if not device:
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
    frame_count = int(boxes.shape[0])
    if skeleton_path is not None:
        with np.load(skeleton_path, allow_pickle=True) as data:
            skeleton_frames = int(np.asarray(data["joints_3d"]).shape[0])
        if skeleton_frames != frame_count:
            raise SystemExit(
                f"skeleton 有 {skeleton_frames} 帧，手部有 {frame_count} 帧，对不上")
    # 默认单位阵 = 无手指弯曲；只依赖公开常量，不 import fork 的私有辅助函数。
    pose = np.tile(np.eye(3, dtype=np.float32), (frame_count, 2, 15, 1, 1))
    valid = np.zeros((frame_count, 2), dtype=bool)
    model: HamerHandModel | None = None
    pending: list = []
    started = time.time()

    def flush() -> None:
        nonlocal model
        if not pending:
            return
        if model is None:
            model = HamerHandModel(device=device, verbose=True)
        rotations = model.predict(
            np.stack([item[2] for item in pending]),
            np.array([item[3] for item in pending]),
        )
        for index, (frame, slot, *_rest) in enumerate(pending):
            pose[frame, slot] = rotations[index]
            valid[frame, slot] = True
        pending.clear()

    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise SystemExit(f"打不开视频 {video}")
    try:
        for frame_index in range(frame_count):
            ok, frame = capture.read()
            if not ok:
                raise SystemExit(
                    f"{video} 在第 {frame_index + 1} 帧提前结束（期望 {frame_count} 帧），放弃写手指")
            for slot, is_right in ((0, False), (1, True)):
                if not presence[frame_index, slot]:
                    continue
                if model is None:
                    model = HamerHandModel(device=device, verbose=True)
                patch, _center, _size = model.crop(frame, boxes[frame_index, slot], is_right)
                pending.append((frame_index, slot, patch, is_right))
            if len(pending) >= BATCH:
                flush()
            if frame_count > 1 and (frame_index == 0 or (frame_index + 1) % 60 == 0 or frame_index == frame_count - 1):
                LOGGER.info("HaMeR 帧 %d/%d  左 %d  右 %d  %.0fs", frame_index + 1, frame_count,
                            int(valid[: frame_index + 1, 0].sum()), int(valid[: frame_index + 1, 1].sum()),
                            time.time() - started)
        flush()
    finally:
        capture.release()
    with np.load(ensure_mano_npz()) as mano:
        template = np.asarray(mano["J"], dtype=np.float32)
    arrays = {
        "hand_pose": pose,
        "hand_valid": valid,
        "hand_template_joints": template,
        "hands": np.array(HAND_MODEL_NAME),
        "hand_pose_convention": np.array(HAND_POSE_CONVENTION),
    }
    if skeleton_path is not None:
        append_hands(skeleton_path, arrays)
        LOGGER.info("手指已写入 %s", skeleton_path)
    return arrays


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    arguments = parse_args()
    if arguments.num_hands < 1:
        raise SystemExit("--num-hands 至少为 1")
    video = Path(arguments.video).expanduser().resolve()
    if arguments.output_dir:
        out_dir = Path(arguments.output_dir).expanduser().resolve()
    else:
        out_dir = project_root() / "outputs" / "video_cap" / f"{video.stem}_hands"
    out_dir.mkdir(parents=True, exist_ok=True)

    detected = detect_hands(video, arguments)
    landmarks = detected["landmarks"]
    world = detected["world_landmarks"]
    boxes = detected["boxes"]
    presence = detected["presence"]
    scores = detected["scores"]
    frames = detected["frames"]
    left = int(presence[:, 0].sum())
    right = int(presence[:, 1].sum())
    both = int((presence[:, 0] & presence[:, 1]).sum())
    LOGGER.info("MediaPipe：%d 帧，左手 %d、右手 %d、双手同时 %d（%.1fs）",
                frames, left, right, both, detected["elapsed"])

    np.save(out_dir / "hand_landmarks.npy", landmarks)
    np.save(out_dir / "hand_world_landmarks.npy", world)
    np.save(out_dir / "hand_boxes.npy", boxes)
    np.save(out_dir / "hand_presence.npy", presence)
    np.save(out_dir / "hand_scores.npy", scores)

    meta = {
        "video": str(video),
        "model": detected["model"],
        "frames": frames,
        "fps": detected["fps"],
        "left_frames": left,
        "right_frames": right,
        "two_hands_frames": both,
        "model_name": "mediapipe-hand-landmarker",
        "mirrored": bool(arguments.mirrored),
        "handedness_swapped": not bool(arguments.mirrored),
        "dropped_hands": int(detected["dropped_hands"]),
    }

    if arguments.hamer or arguments.skeleton:
        if not bool(presence.any()):
            LOGGER.warning("没有检测到任何手，跳过 HaMeR 与 skeleton 写入（不覆盖已有手指数据）")
            meta["hamer_skipped"] = "no_hands"
        else:
            skeleton = Path(arguments.skeleton).expanduser().resolve() if arguments.skeleton else None
            arrays = run_hamer(video, boxes, presence, skeleton, arguments)
            np.save(out_dir / "hand_pose.npy", arrays["hand_pose"])
            np.save(out_dir / "hand_valid.npy", arrays["hand_valid"])
            meta["hamer"] = {
                "frames_left": int(arrays["hand_valid"][:, 0].sum()),
                "frames_right": int(arrays["hand_valid"][:, 1].sum()),
            }

    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("输出目录 %s", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
