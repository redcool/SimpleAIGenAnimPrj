"""抓 HaMeR 手部权重(官方 6 GB 包),只留需要的两个文件。

为什么单独一个入口:引用库自己在 --detect-hands 首次运行时边下边解,
不带进度、不带超时、也不设 CA —— 网络差的时候看起来就是"卡住不动"。
这里用可续传的请求下载,并把 SSL 证书指向 certifi,失败会明确报。

产物:
    weights/hamer/hamer.ckpt            HaMeR 主干权重(约 2.5 GB)
    weights/hamer/mano_mean_params.npz  MANO 均值参数(很小)

用法:
    <m2mr venv python> fetch_hamer_weights.py [--url ...] [--workdir tmp]
"""
from __future__ import annotations

import argparse
import logging
import os
import pathlib
import sys
import tarfile

LOGGER = logging.getLogger("motion2mixamo.fetch_hamer")

DEFAULT_URL = "https://www.cs.utexas.edu/~pavlakos/hamer/data/hamer_demo_data.tar.gz"
WANTED_MEMBERS = {
    "_DATA/hamer_ckpts/checkpoints/hamer.ckpt": "hamer.ckpt",
    "_DATA/data/mano_mean_params.npz": "mano_mean_params.npz",
}


def _configure_ssl() -> None:
    """Windows 上 python 的 urllib 常常没有 CA 包;显式指向 certifi。"""
    if os.environ.get("SSL_CERT_FILE"):
        return
    try:
        import certifi
    except ImportError:
        LOGGER.warning("没有 certifi,HTTPS 可能因证书失败;可装 certifi 或手设 SSL_CERT_FILE")
        return
    os.environ["SSL_CERT_FILE"] = certifi.where()
    os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())


def _download(url: str, target: pathlib.Path, chunk_bytes: int = 8388608) -> pathlib.Path:
    """带 Range 续传的下载;已有部分文件就接着下。"""
    import urllib.request

    target.parent.mkdir(parents=True, exist_ok=True)
    have = target.stat().st_size if target.exists() else 0
    request = urllib.request.Request(url)
    if have:
        request.add_header("Range", "bytes=%d-" % have)
        LOGGER.info("续传:%s 已有 %.1f MB", target.name, have / 1048576)
    with urllib.request.urlopen(request, timeout=60) as response:
        total = int(response.headers.get("Content-Length") or 0)
        mode = "ab" if have and response.status == 206 else "wb"
        if mode == "wb":
            have = 0
        written = have
        with open(target, mode) as handle:
            while True:
                block = response.read(chunk_bytes)
                if not block:
                    break
                handle.write(block)
                written += len(block)
                if total:
                    LOGGER.info("  %.1f / %.1f MB (%.0f%%)", written / 1048576,
                                (have + total) / 1048576, 100.0 * written / (have + total))
    return target


def _extract(tar_path: pathlib.Path, destination: pathlib.Path) -> list[pathlib.Path]:
    """只解出想要的两个成员,其余丢弃(包里 3 GB 是 SMPL+H,用不到)。"""
    destination.mkdir(parents=True, exist_ok=True)
    written: list[pathlib.Path] = []
    with tarfile.open(tar_path, "r:gz") as archive:
        for member in archive:
            wanted = WANTED_MEMBERS.get(member.name.lstrip("./"))
            if wanted is None:
                continue
            LOGGER.info("解出 %s -> %s", member.name, wanted)
            source = archive.extractfile(member)
            if source is None:
                continue
            out = destination / wanted
            with open(out, "wb") as handle:
                while True:
                    block = source.read(1048576)
                    if not block:
                        break
                    handle.write(block)
            written.append(out)
    return written


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", stream=sys.stdout)
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import motion2mixamo_config as config

    parser = argparse.ArgumentParser(description="抓 HaMeR 手部权重")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--workdir", default=None, help="下载缓存放哪,默认引用库 tmp/")
    parser.add_argument("--keep-archive", action="store_true", help="解完不删 6GB 包")
    arguments = parser.parse_args()

    home = config.motion2mixamo_home()
    destination = home / "weights" / "hamer"
    if all((destination / name).is_file() for name in WANTED_MEMBERS.values()):
        LOGGER.info("权重已就绪:%s", destination)
        return 0

    _configure_ssl()
    workdir = pathlib.Path(arguments.workdir) if arguments.workdir else config.module_tmp()
    archive = workdir / "hamer_demo_data.tar.gz"
    LOGGER.info("下载 %s -> %s", arguments.url, archive)
    _download(arguments.url, archive)
    written = _extract(archive, destination)
    LOGGER.info("完成:%s", ", ".join(str(item) for item in written))
    if not arguments.keep_archive:
        archive.unlink(missing_ok=True)
        LOGGER.info("已删除下载包 %s", archive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
