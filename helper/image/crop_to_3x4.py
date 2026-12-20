# -*- coding: utf-8 -*-
"""
商品图 → 3:4 竖图：先把四周空边全部裁掉，再让商品尽量撑满 3:4 画面，保证不切到商品。

- 白底/浅灰底图：按商品外框裁剪，只留 MARGIN 的边；比例不足的方向用同色底补齐
  （横向的鞋左右撑满，上下必然还有底色，否则就要切掉鞋头/鞋跟）。
- 场景图/深色背景图（找不到浅色底）：居中裁成 3:4，不补边。

调用方式：
    from helper.image.crop_to_3x4 import batch_crop_to_3x4
    batch_crop_to_3x4(src_dir, dst_dir)      # 文件名加 _3x4 后缀，扩展名统一 .jpg
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

NAME_SUFFIX = "_3x4"         # 输出文件名后缀，图片空间里搜索时和 1:1 图区分
OUT_SIZE = (1200, 1600)      # 输出 宽 x 高
MARGIN = 0.025               # 商品到画面边缘的最小留白（占画面宽/高的比例）
FEATHER = 0.01               # 外框外与补边底色的过渡带宽度（占画面宽）
LIGHT_MIN = 225              # 三个通道都 ≥ 此值才算浅色底
TOLERANCE = 10               # 比底色暗多少、或偏色多少算商品
QUALITY = 92
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def _background(arr: np.ndarray) -> int | None:
    """外圈 6% 里的浅色底亮度；外圈大部分不是浅色（场景图）时返回 None。
    抖动处理会在灰底外再加一圈白边，所以取"占比够大的最暗一档"，白边和灰底都会算作底。"""
    h, w = arr.shape[:2]
    b = max(4, round(min(h, w) * 0.06))
    band = np.concatenate([x.reshape(-1, 3) for x in (arr[:b], arr[-b:], arr[b:-b, :b], arr[b:-b, -b:])])
    light = band[(band.min(axis=1) >= LIGHT_MIN) & (np.ptp(band, axis=1) <= TOLERANCE)]
    if len(light) < len(band) * 0.35:
        return None
    hist = np.bincount(light.min(axis=1), minlength=256)
    near = np.convolve(hist, np.ones(5), mode="same")       # ±2 级以内合计
    return int(np.flatnonzero(near >= len(light) * 0.15)[0]) + 2


def _subject_box(arr: np.ndarray, bg: int) -> tuple[int, int, int, int] | None:
    """商品外框 (左, 上, 右, 下)；忽略噪点和小杂点。"""
    soft = cv2.medianBlur(arr, 5).astype(np.int16)
    mask = ((soft.min(axis=2) < bg - TOLERANCE) | (np.ptp(soft, axis=2) > TOLERANCE + 4)).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    keep = stats[1:][stats[1:, cv2.CC_STAT_AREA] >= mask.size * 0.0002]
    if not len(keep):
        return None
    x, y, w, h = keep[:, 0], keep[:, 1], keep[:, 2], keep[:, 3]
    return int(x.min()), int(y.min()), int((x + w).max()), int((y + h).max())


def _fill_color(arr: np.ndarray, box: tuple[int, int, int, int], default: int) -> int:
    """补边用的底色：取商品外框四角的主要亮度。
    geox/clarks 的方图是在原图外再补 240 灰，比原图底色暗，用最外圈的颜色补会看出一个浅色方块。"""
    x0, y0, x1, y1 = box
    cw, ch = max(4, (x1 - x0) // 8), max(4, (y1 - y0) // 8)
    px = np.concatenate([arr[ys, xs].reshape(-1, 3)
                         for ys in (slice(y0, y0 + ch), slice(y1 - ch, y1))
                         for xs in (slice(x0, x0 + cw), slice(x1 - cw, x1))])
    light = px[(px.min(axis=1) >= LIGHT_MIN) & (np.ptp(px, axis=1) <= TOLERANCE)]
    if len(light) < len(px) * 0.1:
        return default
    hist = np.bincount(light.min(axis=1), minlength=256)
    return int(np.median(light[np.abs(light.min(axis=1).astype(int) - np.convolve(hist, np.ones(5), mode="same").argmax()) <= 2]))


def _flatten_bright_edges(patch: np.ndarray, bg: int) -> np.ndarray:
    """与外缘连通、比底色更亮的中性色背景（抖动补的白边、旋转楔形）压到底色，否则边上会留白线。"""
    bright = ((patch.min(axis=2) > bg) & (np.ptp(patch, axis=2) <= TOLERANCE)).astype(np.uint8)
    _, labels = cv2.connectedComponents(bright, connectivity=4)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    out = patch.copy()
    out[np.isin(labels, edge[edge > 0])] = bg
    return out


def crop_to_3x4(img: Image.Image, out_size: tuple[int, int] = OUT_SIZE) -> Image.Image:
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):                     # 透明底 → 白底
        rgba = img.convert("RGBA")
        img = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba)
    img = img.convert("RGB")
    out_w, out_h = out_size
    arr = np.asarray(img)
    bg = _background(arr)
    box = _subject_box(arr, bg) if bg is not None else None
    if box is None:
        return ImageOps.fit(img, out_size, Image.LANCZOS)

    x0, y0, x1, y1 = box
    inner = 1 - 2 * MARGIN
    scale = min(out_w * inner / (x1 - x0), out_h * inner / (y1 - y0))
    pad = max(2, int(out_w * FEATHER / scale))              # 外框外保留的原图像素（阴影），用来和底色过渡
    bg = _fill_color(arr, box, bg)
    cx0, cy0 = max(0, x0 - pad), max(0, y0 - pad)
    cx1, cy1 = min(img.width, x1 + pad), min(img.height, y1 + pad)
    size = (max(1, min(out_w, round((cx1 - cx0) * scale))), max(1, min(out_h, round((cy1 - cy0) * scale))))
    patch = np.asarray(img.resize(size, Image.LANCZOS, box=(cx0, cy0, cx1, cy1)))
    patch = _flatten_bright_edges(patch, bg).astype(np.float32)

    # 商品外框居中，外框以外的部分渐变到底色，避免接缝
    left = round((out_w - (x1 - x0) * scale) / 2 - (x0 - cx0) * scale)
    top = round((out_h - (y1 - y0) * scale) / 2 - (y0 - cy0) * scale)
    left, top = min(max(left, 0), out_w - size[0]), min(max(top, 0), out_h - size[1])

    def ramp(n: int, before: float, after: float) -> np.ndarray:
        i = np.arange(n) + 0.5
        a = np.ones(n)
        if before >= 1:
            a = np.minimum(a, i / before)
        if after >= 1:
            a = np.minimum(a, (n - i) / after)
        return a

    alpha = np.outer(ramp(size[1], (y0 - cy0) * scale, (cy1 - y1) * scale),
                     ramp(size[0], (x0 - cx0) * scale, (cx1 - x1) * scale))[..., None].astype(np.float32)
    canvas = np.full((out_h, out_w, 3), bg, np.float32)
    region = canvas[top:top + size[1], left:left + size[0]]
    region[:] = region * (1 - alpha) + patch * alpha
    return Image.fromarray(np.clip(canvas + 0.5, 0, 255).astype(np.uint8))


def _convert_one(args: tuple[Path, Path]) -> str | None:
    """成功返回 None，失败返回原因。"""
    src, dst = args
    try:
        with Image.open(src) as im:
            crop_to_3x4(im).save(dst, quality=QUALITY)
        return None
    except Exception as e:
        return f"{src.name}: {e}"


def batch_crop_to_3x4(input_dir, output_dir, max_workers: int = 8) -> int:
    """整个目录转 3:4，输出 {原名}_3x4.jpg（已存在则覆盖）；返回成功张数。"""
    src, dst = Path(input_dir), Path(output_dir)
    if not src.is_dir():
        print(f"⚠️ 图片目录不存在，跳过 3:4：{src}")
        return 0
    dst.mkdir(parents=True, exist_ok=True)
    jobs = [(f, dst / f"{f.stem}{NAME_SUFFIX}.jpg") for f in sorted(src.iterdir()) if f.suffix.lower() in IMAGE_EXTS]
    if not jobs:
        print(f"⚠️ 没有图片可转 3:4：{src}")
        return 0
    if dst.resolve() != src.resolve():                      # 清掉旧版本生成的、不带后缀的同一张图
        for f, _ in jobs:
            (dst / f"{f.stem}.jpg").unlink(missing_ok=True)
    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        errors = [e for e in pool.map(_convert_one, jobs, chunksize=4) if e]
    for e in errors:
        print(f"❌ {e}")
    print(f"✅ 3:4 图片 {len(jobs) - len(errors)}/{len(jobs)} 张 → {dst}")
    return len(jobs) - len(errors)
