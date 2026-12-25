# -*- coding: utf-8 -*-
r"""
首页图、详情页图、合并图：品牌 publication 目录 → 共享盘 media\{品牌}\first_page | description | merged。

    export_page_images("clarks")      # 图片流水线生成页面图之后调用
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from common.media.media_paths import IMAGE_EXTS, PAGE_SETS, page_dir
from config import BRAND_CONFIG

# media 目录名 → 品牌配置里的来源目录（页面图取裁边后的）
PAGE_SOURCES = {
    "first_page": "HTML_CUTTER_FIRST_PAGE",
    "description": "HTML_CUTTER_DES",
    "merged": "MERGED_DIR",
}


def _copy_if_newer(src: Path, dst: Path) -> bool:
    """media 里没有、或本地的更新才复制。先写临时文件再改名，中断不会留下半张图。"""
    if dst.is_file() and src.stat().st_mtime <= dst.stat().st_mtime + 2:   # 2 秒：共享盘时间精度
        return False
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return True


def export_page_images(brand: str) -> int:
    """把品牌目录下现有的三类页面图复制到 media，返回复制张数。本地文件保留。"""
    brand = brand.lower()
    cfg = BRAND_CONFIG[brand]
    total = 0
    for page, key in PAGE_SOURCES.items():
        src, dst = Path(cfg[key]), page_dir(brand, page)
        tail = f"_{PAGE_SETS[page]}".lower()
        files = [f for f in sorted(src.iterdir())
                 if f.suffix.lower() in IMAGE_EXTS and f.stem.lower().endswith(tail)] if src.is_dir() else []
        if not files:
            continue
        dst.mkdir(parents=True, exist_ok=True)
        n = sum(_copy_if_newer(f, dst / f.name) for f in files)
        total += n
        print(f"✅ {page}：本地 {len(files)} 张，新复制 {n} 张 → {dst}")
    return total
