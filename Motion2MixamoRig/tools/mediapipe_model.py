"""MediaPipe 模型文件的下载与校验（face_capture / hand_capture 共用）。"""

from __future__ import annotations

import logging
import os
import ssl
import urllib.request
from pathlib import Path

LOGGER = logging.getLogger("mediapipe_model")


def ensure_model(url: str, path: Path, min_bytes: int = 100_000) -> Path:
    """已有且大小够就直接用；否则下载到 .part 再原子替换，避免留下半个文件。"""
    if path.is_file() and path.stat().st_size >= min_bytes:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    LOGGER.info("下载 %s → %s", url, path)
    context = ssl.create_default_context()
    try:
        import certifi
        context = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    part = path.with_name(path.name + ".part")
    with urllib.request.urlopen(url, context=context, timeout=120) as response:
        data = response.read()
    if len(data) < min_bytes:
        part.unlink(missing_ok=True)
        raise SystemExit(f"下载的模型太小（{len(data)} 字节），请检查网络：{url}")
    part.write_bytes(data)
    os.replace(part, path)
    return path
