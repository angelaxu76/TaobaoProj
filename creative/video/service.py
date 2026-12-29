# -*- coding: utf-8 -*-
"""批量生成主图视频：图片目录里的商品 → 取文案 → 渲染（多进程）→ 视频清单 Excel。"""
from __future__ import annotations

import ctypes
import hashlib
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pandas as pd

from common.media.media_paths import manifest_dir, media_dir
from config import BRAND_CONFIG

from creative.copywriting.copy_excel import STORE_ID_PREFIX
from creative.copywriting.service import generate_for_brand
from creative.store_items import build_store_items
from creative.video.images import image_dir, scan_images
from creative.video.render import VideoStyle, list_music, media_duration, render_video

CAPTION_FIELDS = ["short_title", "selling_point_1", "selling_point_2", "recommend_reason"]


MEM_PER_JOB_GB = 1.0      # 同时渲染时每个视频预留的内存（Python + ffmpeg，3:4 实测峰值再留余量）
MEM_RESERVE_GB = 1.0      # 留给系统和其它程序


def _available_memory_gb() -> float | None:
    """还能申请多少内存（物理内存 + 页面文件，取可提交量）；非 Windows 或读取失败返回 None。"""
    if sys.platform != "win32":
        return None

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                              "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]
    st = MemoryStatusEx(dwLength=ctypes.sizeof(MemoryStatusEx))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return None
    return min(st.ullAvailPhys, st.ullAvailPageFile) / 1024 ** 3


def _fit_workers(workers: int) -> int:
    """workers 是上限，内存不够时自动减少（至少 1 个）。"""
    free = _available_memory_gb()
    if free is None:
        return max(1, workers)
    n = max(1, min(workers, int((free - MEM_RESERVE_GB) / MEM_PER_JOB_GB)))
    if n < workers:
        print(f"🧠 可用内存 {free:.1f}GB，同时渲染数从 {workers} 降为 {n}")
    return n


def _render_batch(jobs: list, workers: int) -> dict[Path, str]:
    """多进程渲染，返回 {失败的视频: 原因}。"""
    # 子进程继承：numpy 的 OpenBLAS 默认按 CPU 核数预留内存（16 核约 480MB/进程），渲染用不到
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    failed = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_render_one, j): j[2] for j in jobs}
        for i, fut in enumerate(as_completed(futs), 1):
            try:
                fut.result()
            except Exception as e:
                failed[futs[fut]] = str(e) or type(e).__name__
                print(f"❌ {futs[fut].name} 失败：{failed[futs[fut]]}")
            if i % 10 == 0 or i == len(jobs):
                print(f"   … {i}/{len(jobs)}")
    return failed


def _render_one(args):
    images, texts, out, style = args
    render_video(images, texts, out, style)
    return out


class MusicPicker:
    """style.music 为文件夹时，每个商品挑一首、并在前 MAX_START 秒内挑一个起播点。
    按商品编码固定（不是每次运行都变），所以重做同一商品时背景音乐不变；音乐文件夹增删文件后会重新分配。"""
    MAX_START = 20.0

    def __init__(self, spec, duration: float):
        self.files = list_music(spec)
        self.duration = duration
        self._len: dict[Path, float] = {}

    def pick(self, code: str) -> tuple[str | None, float]:
        if not self.files:
            return None, 0.0
        h = int(hashlib.md5(code.upper().encode()).hexdigest(), 16)
        f = self.files[h % len(self.files)]
        if f not in self._len:
            self._len[f] = media_duration(f)
        room = min(self.MAX_START, self._len[f] - self.duration - 1)
        start = (h // len(self.files) % 1000) / 1000 * room if room > 0 else 0.0
        return str(f), round(start, 1)


def video_dir(brand: str, root: Path | None = None, suffix: str = "_1x1") -> Path:
    r"""视频输出目录：默认共享盘 media\{品牌}\video_{画幅}（suffix = 画幅后缀，如 "_3x4" → video_3x4）。
    品牌配置里可用 VIDEO_DIR 单独指定（实际目录 = VIDEO_DIR 名字 + suffix）；root 不为空时改为 {root}\{品牌}{suffix}（测试用）。"""
    if root is not None:
        return Path(root) / f"{brand}{suffix}"
    cfg = BRAND_CONFIG[brand]
    if "VIDEO_DIR" in cfg:
        folder = Path(cfg["VIDEO_DIR"])
        return folder.with_name(folder.name + suffix)
    return media_dir(brand, "video", suffix)


def brand_aspect(brand: str) -> str:
    """品牌默认画幅：品牌配置 VIDEO_ASPECT（cfg/brands/{品牌}.py），没配 = 1:1。"""
    return BRAND_CONFIG[brand].get("VIDEO_ASPECT", "1:1")


def aspect_tag(aspect: str) -> str:
    """"3:4" → "_3x4"，用作文件名后缀。"""
    return "_" + aspect.replace(":", "x")


def make_videos(brands: list[str], out_root: Path | None = None, codes: list[str] | None = None,
                style: VideoStyle | None = None, copy_mode: str = "safe", use_ai: bool = True,
                reuse: dict | None = None, limit: int | None = None, workers: int = 4, overwrite: bool = False,
                image_dirs: dict[str, Path] | None = None, stores: list[str] | None = None,
                dir_suffix: str = "", tag_aspect: bool = False) -> list[Path]:
    """
    视频放 media\\{品牌}\\video_{画幅}（见 video_dir，按画幅自动分目录），清单放 media\\{品牌}\\manifest。
    codes: 只做这些商品编码/渠道产品ID；None = 图片目录里的全部商品。
    reuse: 审核过的文案（copy_excel.read_copy_excel），有则直接用作字幕。
    dir_suffix: 旧参数，已不需要（输出目录按画幅自动选）；保留只为兼容旧调用。
    tag_aspect: 视频和清单文件名带画幅后缀（_1x1 / _3x4 / _16x9）；已有的旧名 1:1 视频直接改名，不重新渲染。
    返回各品牌视频清单 Excel 路径。
    """
    style = style or VideoStyle()
    music = MusicPicker(style.music, style.duration)
    if music.files:
        print(f"🎵 背景音乐 {len(music.files)} 首，按商品编码分配")
    jobs, records = [], []
    for brand in brands:
        brand = brand.lower()
        folder = image_dir(brand, (image_dirs or {}).get(brand))
        if not folder.is_dir():
            print(f"⚠️ [{brand}] 图片目录不存在：{folder}")
            continue
        b_style = replace(style, aspect=style.aspect or brand_aspect(brand))   # 显式指定的画幅优先
        print(f"🎞️ [{brand}] 画幅 {b_style.aspect}（{b_style.frame_size[0]}x{b_style.frame_size[1]}）")
        tag = aspect_tag(b_style.aspect) if tag_aspect else ""
        out_dir = video_dir(brand, out_root, aspect_tag(b_style.aspect))
        imgs = scan_images(folder)
        wanted = sorted(imgs) if codes is None else [str(c).strip().upper() for c in codes]
        if codes is None and limit is not None:
            wanted = [c for c in wanted if len(imgs[c]) >= 2][:limit]   # 试跑时只为这几个生成文案
        items = generate_for_brand(brand, codes=wanted, use_ai=use_ai, reuse=reuse, mode=copy_mode)
        found = {p.product_code.upper() for p, _ in items}
        matched = found | {p.channel_product_id.upper() for p, _ in items}   # codes 里也可能是渠道产品ID
        unmatched = sorted(set(wanted) - matched)
        if unmatched:
            print(f"⚠️ [{brand}] {len(unmatched)} 个编码在数据库里找不到（无法取文案），跳过：{', '.join(unmatched[:8])}"
                  f"{' …' if len(unmatched) > 8 else ''}")
        n_brand = 0
        for p, r in items:
            pics = imgs.get(p.product_code.upper(), [])
            if len(pics) < 2:
                print(f"⚠️ [{brand}] {p.product_code} 图片不足 2 张，跳过")
                continue
            if limit is not None and n_brand >= limit:
                break
            n_brand += 1
            out = out_dir / f"{p.product_code}_video{tag}.mp4"
            old = out.with_name(f"{p.product_code}_video.mp4")
            if tag == "_1x1" and old.exists() and not out.exists():
                old.rename(out)
            texts = [r.get(f, "") for f in CAPTION_FIELDS]
            track, start = music.pick(p.product_code)
            p_style = replace(b_style, music=track, music_start=start)
            records.append((p, r, out, len(pics[:style.max_images]), track, start, b_style.aspect))
            if overwrite or not out.exists():
                jobs.append((pics, texts, out, p_style))

    if not records:
        print("⚠️ 没有可生成的视频")
        return []
    if jobs:
        workers = _fit_workers(workers)
    print(f"🎬 共 {len(records)} 个商品，需渲染 {len(jobs)} 个（已存在的跳过，约 {len(jobs) * 17 / max(workers, 1) / 60:.0f} 分钟）")
    failed = _render_batch(jobs, workers) if jobs else {}
    if failed:
        print(f"🔁 {len(failed)} 个失败，逐个重试一次")
        failed = _render_batch([j for j in jobs if j[2] in failed], 1)

    store_items = build_store_items([rec[0] for rec in records], stores)
    rows = [{
        "品牌": p.brand, "渠道产品ID": p.channel_product_id, "商品编码": p.product_code,
        **{STORE_ID_PREFIX + s.folder: ",".join(s.get(p.product_code)) for s in store_items},
        "视频文件": str(out), "状态": "失败：" + failed[out] if out in failed else ("已生成" if out.exists() else "缺失"),
        "图片数": n, "画幅": aspect, "时长(秒)": style.duration,
        "背景音乐": Path(track).name if track else "（静音）", "音乐起点(秒)": start if track else "",
        **{k: r.get(f, "") for k, f in zip(["短标题", "卖点1", "卖点2", "推荐理由"], CAPTION_FIELDS)},
    } for p, r, out, n, track, start, aspect in records]
    paths = []
    stamp = f"{datetime.now():%Y%m%d_%H%M}"
    for brand, df in pd.DataFrame(rows).groupby("品牌", sort=False):   # 每个品牌一份清单，放 media\{品牌}\manifest
        tag = aspect_tag(df["画幅"].iloc[0]) if tag_aspect else ""
        folder = video_dir(brand, out_root, aspect_tag(df["画幅"].iloc[0])) if out_root is not None else manifest_dir(brand)
        path = folder / f"视频清单_{brand}{tag}_{stamp}.xlsx"
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_excel(path, index=False)
        paths.append(path)
        print(f"✅ [{brand}] 视频 {(df['状态'] == '已生成').sum()}/{len(df)} 个可用，目录：{Path(df['视频文件'].iloc[0]).parent}")
        print(f"   清单：{path}")
    return paths


def style_with(**kw) -> VideoStyle:
    """在默认样式上改几个参数。"""
    return replace(VideoStyle(), **{k: v for k, v in kw.items() if v is not None})
