# -*- coding: utf-8 -*-
r"""
首页图、详情页图、合并图 → 共享盘 media\{品牌}\first_page | description | merged。

    trim_pages_to_media("clarks", "description")   # HTML 截图裁掉左右空边，直接写进 media（本地不留裁边图）
    export_page_images("clarks")                   # 合并图（以及旧版本留在本地 html_cutter 的裁边图）复制到 media
HTML 和未裁边的截图只是本地临时文件，不进 media。
"""
from __future__ import annotations

import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from common.media.media_paths import IMAGE_EXTS, PAGE_SETS, page_dir
from config import BRAND_CONFIG
from helper.image.trim_sides_batch import trim_sides

# media 目录名 → 品牌配置里的来源目录（页面图取裁边后的）
PAGE_SOURCES = {
    "first_page": "HTML_CUTTER_FIRST_PAGE",
    "description": "HTML_CUTTER_DES",
    "merged": "MERGED_DIR",
}
# 需要裁边的页面图 → 未裁边截图目录
SCREENSHOT_SOURCES = {
    "first_page": "HTML_IMAGE_FIRST_PAGE",
    "description": "HTML_IMAGE_DES",
}
TRIM_TOLERANCE = 5
TRIM_WORKERS = 8


def _is_newer(src: Path, dst: Path) -> bool:
    return not dst.is_file() or src.stat().st_mtime > dst.stat().st_mtime + 2   # 2 秒：共享盘时间精度


def _trim_one(src: Path, dst: Path) -> str | None:
    """成功返回 None，失败返回原因。"""
    tmp = dst.with_name(dst.name + ".tmp")
    try:
        with Image.open(src) as im:
            trim_sides(im, TRIM_TOLERANCE).save(tmp, format=im.format)
        shutil.copystat(src, tmp)          # 沿用截图时间，下次按它判断新旧
        os.replace(tmp, dst)
        return None
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return f"{src.name}: {e}"


def trim_pages_to_media(brand: str, page: str) -> int:
    """HTML 截图 → 裁左右空边 → 直接写进 media\\{品牌}\\{page}，返回写入张数。media 里已是最新的跳过。"""
    brand = brand.lower()
    src, dst = Path(BRAND_CONFIG[brand][SCREENSHOT_SOURCES[page]]), page_dir(brand, page)
    tail = f"_{PAGE_SETS[page]}".lower()
    files = [f for f in sorted(src.iterdir())
             if f.suffix.lower() in IMAGE_EXTS and f.stem.lower().endswith(tail)] if src.is_dir() else []
    if not files:
        print(f"⚠️ [{brand}] 没有截图可裁边：{src}")
        return 0
    dst.mkdir(parents=True, exist_ok=True)
    todo = [f for f in files if _is_newer(f, dst / f.name)]
    with ThreadPoolExecutor(max_workers=TRIM_WORKERS) as pool:
        errors = [e for e in pool.map(lambda f: _trim_one(f, dst / f.name), todo) if e]
    for e in errors:
        print(f"❌ 裁边失败 {e}")
    n = len(todo) - len(errors)
    print(f"✅ {page}：截图 {len(files)} 张，裁边写入 {n} 张 → {dst}")
    return n


def _copy_if_newer(src: Path, dst: Path) -> bool:
    """media 里没有、或本地的更新才复制。先写临时文件再改名，中断不会留下半张图。"""
    if not _is_newer(src, dst):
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
