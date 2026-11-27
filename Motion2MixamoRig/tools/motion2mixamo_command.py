"""本工程对 Motion2MixamoRig 的唯一切入点(库保持只读,不做任何修改)。

作用有两个:
1. 把相机焦距注入 GVHMR —— 上游 m2mr 没有把它透出来,但它是最主要的深度/尺度误差源;
2. 作为统一的命令行入口,后续任何补丁式增强都加在这里,而不是改引用库。

做法是在运行时给 `gvhmr.recover` 套一层,读取环境变量后补上 f_px / f_mm,
再调用 m2mr 自己的命令行。引用库与 site-packages 都不落地任何改动。

三种给"尺度"的方式,优先级从高到低:
    1. --focal-pixels（或 MOTION2MIXAMO_FOCAL_PIXELS）  相机焦距,像素
    2. --distance（或 MOTION2MIXAMO_DISTANCE_METRES）   人到相机的距离,米
       本入口会用 YOLO 量出画面里人的像素身高,按
       焦距 = 像素身高 × 距离 / 真人身高 反推焦距(真人身高默认 1.70m,可用
       --person-height 或 MOTION2MIXAMO_PERSON_HEIGHT_METRES 改)
    3. 都不给 —— 上游按 ~43mm 等效镜头估算(手机主摄会高估深度约 65%)

用法:
    <m2mr venv python> motion2mixamo_command.py run --video x.mp4 --device cuda --distance 3.4
"""
from __future__ import annotations

import datetime
import logging
import os
import sys
from pathlib import Path
from typing import Any, Callable

TOOLS_ROOT = Path(__file__).resolve().parent
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

import camera_distance as camera  # noqa: E402
import motion2mixamo_config as config  # noqa: E402

LOGGER = logging.getLogger("motion2mixamo")

FOCAL_PIXELS_ENV_NAME = "MOTION2MIXAMO_FOCAL_PIXELS"
FOCAL_MILLIMETRES_ENV_NAME = "MOTION2MIXAMO_FOCAL_MILLIMETRES"

# 同一个视频可能被 recover 调两次(校正 2D 后重跑抬升),推出焦距只算一次
_FOCAL_FROM_DISTANCE_CACHE: dict[str, float] = {}


def _read_focal_override() -> dict[str, float]:
    """读取焦距覆盖参数;像素优先于毫米;都没有就返回空(上游走启发式)。"""
    pixels_text = os.environ.get(FOCAL_PIXELS_ENV_NAME, "").strip()
    millimetres_text = os.environ.get(FOCAL_MILLIMETRES_ENV_NAME, "").strip()
    if pixels_text:
        return {"f_px": float(pixels_text)}
    if millimetres_text:
        return {"f_mm": float(millimetres_text)}
    return {}


def _focal_from_distance(video_path: str) -> dict[str, float]:
    """给了距离就用它反推焦距;量不到人就返回空,让上游走启发式。"""
    distance = config.distance_metres()
    if distance is None:
        return {}
    cached = _FOCAL_FROM_DISTANCE_CACHE.get(video_path)
    if cached is not None:
        return {"f_px": cached}
    weights = config.motion2mixamo_home() / "weights" / "yolo" / "yolov8x.pt"
    focal = camera.focal_pixels_from_distance_for_video(
        Path(video_path), distance, config.person_height_metres(), weights=weights)
    if focal is None:
        LOGGER.warning("给了距离 %.2fm 但没在画面里量到人,退回启发式焦距", distance)
        return {}
    _FOCAL_FROM_DISTANCE_CACHE[video_path] = focal
    LOGGER.info("由距离推出焦距 %.0f px（距离 %.2fm / 身高 %.2fm）",
                focal, distance, config.person_height_metres())
    return {"f_px": focal}


def _report_focal_state(video_path: str) -> None:
    """没有焦距时要说出来 —— 否则用户不知道世界尺度是按 43mm 估的。"""
    LOGGER.warning(
        "未提供相机焦距或距离:世界位移会按 ~43mm 等效镜头估算(手机主摄约高估 65%%)。"
        "可用 --focal-pixels / --distance,或写进 Motion2MixamoRig/config.env。")


def ensure_ssl_certificates() -> None:
    """让 urllib 找得到 CA 包。

    Windows 上 python 自带的 ssl 常常没有系统根证书,引用库首次跑 --detect-hands
    下载 HaMeR 权重时会报 CERTIFICATE_VERIFY_FAILED。这里把 SSL_CERT_FILE
    指到 certifi 的包(没装 certifi 就什么都不做,不改变原有行为)。
    """
    if os.environ.get("SSL_CERT_FILE"):
        return
    try:
        import certifi
    except ImportError:
        return
    os.environ["SSL_CERT_FILE"] = certifi.where()
    os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
    LOGGER.debug("SSL_CERT_FILE -> %s", os.environ["SSL_CERT_FILE"])


def install_focal_injection() -> None:
    """给 gvhmr.recover 套一层,把焦距补进去。重复调用是幂等的。

    顺序很关键:gvhmr 在 import 时就把权重与体模的根目录固定下来,所以必须先让
    m2mr 的 paths 把 GVHMR_BODY_MODELS / GVHMR_CHECKPOINTS 导出,再 import gvhmr。
    否则会在 site-packages 下找 SMPL-X,报 "body model not found"。
    """
    from motion2mixamorig import paths

    paths.export_gvhmr_env()
    import gvhmr

    original_recover: Callable[..., Any] = gvhmr.recover
    if getattr(original_recover, "_motion2mixamo_focal_wrapped", False):
        return

    def recover_with_focal(video: str, **kwargs: Any) -> Any:
        override = _read_focal_override() or _focal_from_distance(str(video))
        if override:
            LOGGER.info("注入相机焦距 %s", override)
            for key, value in override.items():
                kwargs.setdefault(key, value)
        else:
            _report_focal_state(str(video))
        return original_recover(video, **kwargs)

    recover_with_focal._motion2mixamo_focal_wrapped = True  # type: ignore[attr-defined]
    gvhmr.recover = recover_with_focal


def inject_smoothing_defaults(arguments: list[str]) -> list[str]:
    """把 config.env 里的平滑默认值补成显式参数,用户仍可用命令行覆盖。

    只处理 run:--foot-lock-smooth(脚锁 IK 低通)。骨架预平滑是独立一步
    (smooth_skeleton.py),它的 sigma 也从配置读,不在这里偷偷改流程。
    """
    if "run" not in arguments:
        return arguments
    if any(item == "--no-foot-lock" for item in arguments):
        return arguments
    if not any(item == "--foot-lock-smooth" or item.startswith("--foot-lock-smooth=") for item in arguments):
        arguments = arguments + ["--foot-lock-smooth", str(config.foot_lock_smooth_seconds())]
    if not any(item == "--foot-rotate-smooth" or item.startswith("--foot-rotate-smooth=") for item in arguments):
        arguments = arguments + ["--foot-rotate-smooth", str(config.foot_rotate_smooth_seconds())]
    if not any(item == "--foot-blend" or item.startswith("--foot-blend=") for item in arguments):
        arguments = arguments + ["--foot-blend", str(config.foot_blend_seconds())]
    return arguments


def inject_default_output_directory(arguments: list[str]) -> list[str]:
    """没给 --output-dir 时,默认落到主工程 outputs/video_cap/<名字>_<时间>。

    引用库默认写在 <引用库>/outputs/ —— 那是别人的目录,不符合本项目
    "交付一律落 AIGenAnimPrj/outputs" 的约定,所以在这里兜底。
    """
    if "run" not in arguments and not any(item.startswith("--video") or item == "--image" for item in arguments):
        return arguments
    explicit = None
    for index, token in enumerate(arguments):
        if token == "--output-dir" and index + 1 < len(arguments):
            explicit = arguments[index + 1]
        elif token.startswith("--output-dir="):
            explicit = token.split("=", 1)[1]
    if explicit is not None:
        # 规则:每次运行都要把输出路径打印一次,便于用户直接去取
        LOGGER.info("输出目录 %s", explicit)
        return arguments
    source = ""
    for index, token in enumerate(arguments):
        for flag in ("--video", "--image"):
            if token == flag and index + 1 < len(arguments):
                source = arguments[index + 1]
            elif token.startswith(flag + "="):
                source = token.split("=", 1)[1]
    stem = Path(source).stem if source else "capture"
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    target = config.video_cap_output_root() / ("%s_%s" % (stem, stamp))
    LOGGER.info("未指定 --output-dir,输出落到 %s", target)
    return arguments + ["--output-dir", str(target)]


SCALE_ARGUMENTS = {
    "--distance": "MOTION2MIXAMO_DISTANCE_METRES",
    "--person-height": "MOTION2MIXAMO_PERSON_HEIGHT_METRES",
    "--focal-pixels": FOCAL_PIXELS_ENV_NAME,
}


def consume_scale_arguments(arguments: list[str]) -> list[str]:
    """摘掉本入口自己的尺度参数(写进环境变量),其余原样交给 m2mr 命令行。

    m2mr 的 CLI 不认识 --distance 这类参数,所以必须在委派之前摘掉。
    """
    remaining: list[str] = []
    index = 0
    while index < len(arguments):
        token = arguments[index]
        consumed = False
        for flag, env_name in SCALE_ARGUMENTS.items():
            if token == flag and index + 1 < len(arguments):
                os.environ[env_name] = arguments[index + 1]
                index += 2
                consumed = True
                break
            if token.startswith(flag + "="):
                os.environ[env_name] = token.split("=", 1)[1]
                index += 1
                consumed = True
                break
        if not consumed:
            remaining.append(token)
            index += 1
    return remaining



BODY_SMOOTH_FLAGS = ("--body-smooth",)


def _pop_option(arguments: list[str], flag: str) -> tuple[list[str], str | None]:
    """摘掉一个 `--flag value` / `--flag=value`,返回值与是否出现过。"""
    remaining: list[str] = []
    value: str | None = None
    index = 0
    while index < len(arguments):
        token = arguments[index]
        if token == flag and index + 1 < len(arguments):
            value = arguments[index + 1]
            index += 2
            continue
        if token.startswith(flag + "="):
            value = token.split("=", 1)[1]
            index += 1
            continue
        remaining.append(token)
        index += 1
    return remaining, value


def _replace_option(arguments: list[str], flag: str, value: str) -> list[str]:
    """把 `--flag value` 的值换成 value(没有就追加)。"""
    remaining, _ = _pop_option(arguments, flag)
    return remaining + [flag, value]


def _ensure_flag(arguments: list[str], flag: str) -> list[str]:
    """确保布尔开关在参数里(它不吃值,不能用 _pop_option 处理)。"""
    return arguments if flag in arguments else arguments + [flag]


def run_with_body_smooth(arguments: list[str], sigma_frames: float) -> int:
    """先把骨架低通一次,再用平滑后的骨架重跑 —— 一条命令完成两步。

    第一阶段只做抽取(--no-preview),产物放 <最终目录>/_extract;第二阶段用
    --skeleton 复用,输出到最终目录。这样既不多花抽取时间,也保留了中间产物。
    """
    import subprocess

    import smooth_skeleton

    final_arguments, output_dir = _pop_option(arguments, "--output-dir")
    if not output_dir:
        LOGGER.error("--body-smooth 需要明确的输出目录(先给 --output-dir)")
        return 2
    final_dir = Path(output_dir)
    stage_dir = final_dir / "_extract"
    stage_dir.mkdir(parents=True, exist_ok=True)

    skeleton_argument, existing_skeleton = _pop_option(final_arguments, "--skeleton")
    if existing_skeleton:
        # 已经有骨架就直接平滑它,跳过抽取。
        source_npz = Path(existing_skeleton)
        LOGGER.info("复用已有骨架 %s", source_npz)
    else:
        stage_arguments = _ensure_flag(
            _replace_option(final_arguments, "--output-dir", str(stage_dir)), "--no-preview")
        LOGGER.info("阶段 1/2 抽取骨架 -> %s", stage_dir)
        completed = subprocess.run([sys.executable, "-m", "motion2mixamorig.cli", *stage_arguments])
        if completed.returncode != 0:
            LOGGER.error("阶段 1 失败(退出码 %d)", completed.returncode)
            return completed.returncode
        source_npz = stage_dir / "skeleton_motion.npz"

    if not source_npz.is_file():
        LOGGER.error("找不到骨架文件:%s", source_npz)
        return 2
    smoothed_npz = source_npz.with_name("skeleton_smoothed_b%d.npz" % round(sigma_frames * 10))
    written = smooth_skeleton.smooth_file(source_npz, smoothed_npz, sigma_frames)
    LOGGER.info("阶段 2/2 用平滑骨架重跑 -> %s", final_dir)

    stage_two = _replace_option(_replace_option(final_arguments, "--skeleton", str(written)), "--output-dir", str(final_dir))
    return subprocess.run([sys.executable, "-m", "motion2mixamorig.cli", *stage_two]).returncode


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    arguments = inject_default_output_directory(
        inject_smoothing_defaults(consume_scale_arguments(sys.argv[1:])))
    ensure_ssl_certificates()

    smoothed_arguments, body_smooth = _pop_option(arguments, "--body-smooth")
    if body_smooth is not None:
        sigma = float(body_smooth)
        if sigma > 0.0 and "run" in smoothed_arguments:
            return run_with_body_smooth(smoothed_arguments, sigma)

    sys.argv = [sys.argv[0]] + smoothed_arguments
    install_focal_injection()
    from motion2mixamorig.cli import main as m2mr_main

    return int(m2mr_main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
