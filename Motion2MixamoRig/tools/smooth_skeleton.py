"""给动补骨架做时间低通(消腿抖),手指姿态原样保留。

为什么需要:实测关掉脚锁后腿部旋转抖动从 0.48°/帧² 降到 0.24°/帧² —— 一半是
脚锁 IK 拿到带噪声的着地目标后逐帧解出来的。上游没提供身体平滑开关,
所以在"送进 retarget 之前"先把关节位置低通一次;手部单独保留(手指本来就需要高频)。

做法:零相位高斯低通(前后各取一段对称窗),只作用于 joints_3d 与 root_translation,
foot_contact / hand_pose / 其余字段原样带过。因为脚锁会在后面重跑,着地帧仍会被钉住。

用法:
    python smooth_skeleton.py <run目录或 npz> --sigma 2.0 --out <新 npz>
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np

LOGGER = logging.getLogger("motion2mixamo.smooth")

DEFAULT_SIGMA_FRAMES = 2.0


def gaussian_kernel(sigma: float, radius: int) -> np.ndarray:
    """对称高斯窗,总和归一。"""
    offsets = np.arange(-radius, radius + 1, dtype=np.float64)
    weights = np.exp(-0.5 * (offsets / sigma) ** 2)
    return weights / weights.sum()


def smooth_series(values: np.ndarray, sigma: float) -> np.ndarray:
    """沿第 0 维(时间)做零相位低通;端点用边缘复制,避免把幅度拉向 0。"""
    if sigma <= 0 or values.shape[0] < 3:
        return values
    radius = max(1, int(round(3.0 * sigma)))
    kernel = gaussian_kernel(sigma, radius)
    flat = values.reshape(values.shape[0], -1)
    padded = np.pad(flat, ((radius, radius), (0, 0)), mode="edge")
    result = np.empty_like(flat)
    for index in range(len(kernel)):
        result += kernel[index] * padded[index:index + flat.shape[0]]
    return result.reshape(values.shape)


def smooth_file(source: Path, output: Path, sigma: float) -> Path:
    """把一份 skeleton npz 低通后写到 output;手指与着地字段原样保留。"""
    data = np.load(source, allow_pickle=True)
    contents = {key: data[key] for key in data.files}
    joints = np.asarray(contents["joints_3d"], dtype=np.float64)
    root = np.asarray(contents["root_translation"], dtype=np.float64)
    before = np.median(np.linalg.norm(np.diff(joints, n=2, axis=0), axis=-1)) * 1000
    contents["joints_3d"] = smooth_series(joints, sigma).astype(np.float32)
    contents["root_translation"] = smooth_series(root, sigma).astype(np.float32)
    after = np.median(
        np.linalg.norm(np.diff(contents["joints_3d"].astype(np.float64), n=2, axis=0), axis=-1)
    ) * 1000
    LOGGER.info("关节二阶差分中位:%.2f -> %.2f mm/帧²(sigma=%.2f)", before, after, sigma)
    output.parent.mkdir(parents=True, exist_ok=True)
    np.savez(output, **contents)
    LOGGER.info("已写出 %s", output)
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description="动补骨架时间低通")
    parser.add_argument("source", help="run 目录或 skeleton_motion.npz")
    parser.add_argument("--sigma", type=float, default=None,
                        help="高斯 sigma(帧);缺省读 config 的 MOTION2MIXAMO_SMOOTH_SIGMA(默认 1.5)")
    parser.add_argument("--out", default=None, help="输出 npz 路径")
    arguments = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import motion2mixamo_config as config

    sigma = float(arguments.sigma) if arguments.sigma is not None else config.smooth_sigma_frames()
    LOGGER.info("平滑参数 sigma=%.2f 帧(来自 %s)", sigma,
                "命令行" if arguments.sigma is not None else "config")
    source = Path(arguments.source)
    npz_path = source / "skeleton_motion.npz" if source.is_dir() else source
    if not npz_path.is_file():
        LOGGER.error("找不到 %s", npz_path)
        return 2

    data = np.load(npz_path, allow_pickle=True)
    contents = {key: data[key] for key in data.files}
    joints = np.asarray(contents["joints_3d"], dtype=np.float64)
    root = np.asarray(contents["root_translation"], dtype=np.float64)

    before = np.median(np.linalg.norm(np.diff(joints, n=2, axis=0), axis=-1)) * 1000
    contents["joints_3d"] = smooth_series(joints, sigma).astype(np.float32)
    contents["root_translation"] = smooth_series(root, sigma).astype(np.float32)
    after = np.median(np.linalg.norm(np.diff(contents["joints_3d"].astype(np.float64), n=2, axis=0), axis=-1)) * 1000

    LOGGER.info("关节二阶差分中位:%.2f -> %.2f mm/帧²(sigma=%.2f)", before, after, sigma)
    LOGGER.info("手指姿态保持不变(hand_pose %s)", contents.get("hand_pose", np.zeros(1)).shape)

    output = Path(arguments.out) if arguments.out else npz_path.with_name("skeleton_motion_smoothed.npz")
    output.parent.mkdir(parents=True, exist_ok=True)
    np.savez(output, **contents)
    LOGGER.info("已写出 %s", output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
