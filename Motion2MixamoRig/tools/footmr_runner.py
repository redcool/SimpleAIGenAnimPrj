"""FootMR 无渲染运行器：只做「预处理 + 预测 + 存 hmr4d_results.pt」。

为什么需要它：FootMR 官方的 tools/demo.py 会顺带渲染预览视频，而渲染需要 SMPL 模型
（`SMPL_NEUTRAL.pkl`，与 SMPL-X 是两份不同的注册文件）。我们只要动作数据，
所以复用它的预处理与推理函数，跳过渲染那一段——既不修改上游仓库，也不用再申请 SMPL。

在 FootMR 的 conda 环境里跑（它需要 hmr4d 与 pytorch3d）：

    <footmr python> footmr_runner.py --repo /home/<user>/FootMR \\
        --video /mnt/h/.../test1_fingers.mp4 --output-root /mnt/h/.../tmp/footmr_run -s

输出：<output-root>/<视频名>/.../hmr4d_results.pt（路径由 FootMR 的配置决定）。
"""

from __future__ import annotations

import argparse
import importlib.util
import logging
import os
import sys
from pathlib import Path

LOGGER = logging.getLogger("footmr.runner")


def stub_visualization_modules() -> None:
    """给 wis3d 一个空壳：它只用于交互查看，导入却会拖进 cherrypy 一整串依赖。

    我们的运行器不渲染也不开浏览器，`get_colors_by_conf` 这类函数根本不用 Wis3D，
    所以在这里把模块顶掉，比装一条可视化依赖链干净。
    """
    import types

    if "wis3d" in sys.modules:
        return

    module = types.ModuleType("wis3d")

    class Wis3D:
        """空壳：任何 add_* 调用都忽略。"""

        def __init__(self, *args, **kwargs) -> None:
            self.args = args
            self.kwargs = kwargs

        def __getattr__(self, name: str):
            def _ignore(*args, **kwargs):
                return None

            return _ignore

    module.Wis3D = Wis3D
    sys.modules["wis3d"] = module


def relax_torch_load_default() -> None:
    """torch>=2.6 把 torch.load 的默认值改成 weights_only=True，

    而 ultralytics 8.2.42 加载 YOLO 权重时没传这个参数，于是直接抛
    UnpicklingError。我们的权重都是本机下载的可信文件，这里把默认值改回 False。
    """
    import torch

    original = torch.load

    def load(*args, **kwargs):
        kwargs.setdefault("weights_only", False)
        return original(*args, **kwargs)

    torch.load = load


def load_demo_module(repo: Path):
    """按路径加载 FootMR 的 tools/demo.py（它不是包，只能用 importlib）。"""
    demo_path = repo / "tools" / "demo.py"
    if not demo_path.is_file():
        raise SystemExit("找不到 %s" % demo_path)
    spec = importlib.util.spec_from_file_location("footmr_demo", demo_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def build_argv(arguments: argparse.Namespace) -> list[str]:
    """还原成 demo.py 认识的命令行（它自己会解析 argv）。"""
    argv = ["demo.py", "--video", str(arguments.video),
            "--output_root", str(arguments.output_root)]
    if arguments.static_camera:
        argv.append("-s")
    if arguments.use_sapiens:
        argv.append("--use_sapiens")
    if arguments.no_postproc:
        argv.append("--no_postproc")
    if arguments.focal_mm:
        argv += ["--f_mm", str(arguments.focal_mm)]
    return argv


def export_hands_cache(target: Path, footmr_cache: Path) -> None:
    """把 HaMeR 需要的三个文件摆到 target（Windows 侧能读的路径上）。"""
    import shutil

    target.mkdir(parents=True, exist_ok=True)
    (target / "preprocess").mkdir(parents=True, exist_ok=True)
    pairs = (
        (footmr_cache / "0_input_video.mp4", target / "0_input_video.mp4"),
        # HaMeR expects BOTH files under <cache>/preprocess/ (see hamer._load_pose_and_boxes).
        (footmr_cache / "preprocess" / "vitpose.pt", target / "preprocess" / "vitpose.pt"),
        (footmr_cache / "preprocess" / "bbx.pt", target / "preprocess" / "bbx.pt"),
    )
    for source, destination in pairs:
        if source.is_file():
            shutil.copy2(source, destination)
    LOGGER.info("手部缓存已就绪 %s", target)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    parser = argparse.ArgumentParser(description="FootMR 无渲染运行器")
    parser.add_argument("--repo", required=True, help="FootMR 仓库根")
    parser.add_argument("--video", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--static-camera", action="store_true")
    parser.add_argument("--use-sapiens", action="store_true")
    parser.add_argument("--no-postproc", action="store_true")
    parser.add_argument("--focal-mm", type=int, default=None)
    parser.add_argument("--hands-cache", default=None)
    arguments = parser.parse_args()

    repo = Path(arguments.repo).resolve()
    # FootMR 内部大量使用相对路径（inputs/checkpoints/...），必须在仓库根下运行。
    os.chdir(repo)
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    sys.argv = build_argv(arguments)

    import torch
    from hmr4d.configs import register_store_footmr  # noqa: F401  （demo 内部也会注册）
    from hmr4d.model.footmr.footmr_pl_demo import DemoPL
    from hmr4d.utils.net_utils import detach_to_cpu
    import hydra

    stub_visualization_modules()
    relax_torch_load_default()
    demo = load_demo_module(repo)
    cfg = demo.parse_args_to_cfg()
    paths = cfg.paths
    LOGGER.info("输出目录 %s", cfg.output_dir)

    demo.run_preprocess(cfg)
    data = demo.load_data_dict(cfg)

    results_path = Path(paths.hmr4d_results)
    if arguments.hands_cache and results_path.is_file():
        export_hands_cache(Path(arguments.hands_cache), results_path.parent)
    if results_path.is_file():
        LOGGER.info("已有结果，跳过推理：%s", results_path)
        return 0

    model = hydra.utils.instantiate(cfg.model, _recursive_=False)
    model.load_pretrained_model(cfg.ckpt_path)
    model = model.eval().cuda()
    with torch.no_grad():
        prediction = model.predict(data, static_cam=cfg.static_cam, no_postproc=cfg.no_postproc)
        prediction = detach_to_cpu(prediction)
    results_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(prediction, results_path)
    LOGGER.info("写出 %s", results_path)
    if arguments.hands_cache:
        export_hands_cache(Path(arguments.hands_cache), results_path.parent)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
