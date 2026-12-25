# -*- coding: utf-8 -*-
r"""
上传淘宝用的成品图片/视频路径（共享盘，各品牌集中放）。目录按 品牌 / 类型_画幅 平铺：

    MEDIA_BASE\                      本机 E:\shared\GEI_SHARED\media，VM 内 \\vmware-host\Shared Folders\shared\media
    ├── camper\
    │   ├── image_1x1\  {编码}__1_1x1.jpg  {编码}__2_1x1.jpg ...
    │   ├── image_3x4\  {编码}__1_3x4.jpg ...
    │   ├── video_1x1\  {编码}_video_1x1.mp4
    │   ├── video_3x4\  {编码}_video_3x4.mp4
    │   ├── first_page\   {编码}_First.png      首页图
    │   ├── description\  {编码}_Details.png    详情页图
    │   ├── merged\       {编码}_merged.jpg     合并图
    │   └── manifest\   视频清单_camper_1x1_日期.xlsx ...
    ├── clarks\ ecco\ geox\ ...
    └── _upload\        按编码列表汇总出来的上传包（ops/creative/run_collect_media.py）

文件名是固定规则，所以已知 品牌+编码 时直接拼出路径判断是否存在，不用列目录：
    find_video("camper", "K100845-001", "3x4")
    find_images("camper", "K100845-001", "1x1")
    locate_brands("K100845-001")          # 不知道品牌时，逐个品牌判断
批量处理（几百上千个编码）用 scan_media()：每个目录只列一次，再按编码查字典。

    from common.media.media_paths import media_dir, find_images, find_video, scan_media
"""
from __future__ import annotations

import re
from pathlib import Path

from config import MEDIA_BASE

KINDS = ("image", "video")
ASPECTS = ("1x1", "3x4", "16x9")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
# 页面图（没有画幅，每个编码一张）：目录名 → 文件名后缀
PAGE_SETS = {"first_page": "First", "description": "Details", "merged": "merged"}
MAX_IMAGES = 20                 # 单个商品最多找几张图
UPLOAD_DIR = MEDIA_BASE / "_upload"


def norm_aspect(aspect: str) -> str:
    """"3:4" / "_3x4" / "3x4" → "3x4"。"""
    a = str(aspect).strip().lstrip("_").replace(":", "x").lower()
    if a not in ASPECTS:
        raise ValueError(f"❌ 不支持的画幅：{aspect}（可用 {', '.join(ASPECTS)}）")
    return a


def brand_media_dir(brand: str) -> Path:
    return MEDIA_BASE / brand.lower().strip()


def media_dir(brand: str, kind: str, aspect: str = "1x1") -> Path:
    r"""media\{品牌}\{image|video}_{画幅}"""
    if kind not in KINDS:
        raise ValueError(f"❌ kind 只能是 {KINDS}：{kind}")
    return brand_media_dir(brand) / f"{kind}_{norm_aspect(aspect)}"


def page_dir(brand: str, page: str) -> Path:
    r"""media\{品牌}\{first_page|description|merged}"""
    if page not in PAGE_SETS:
        raise ValueError(f"❌ page 只能是 {tuple(PAGE_SETS)}：{page}")
    return brand_media_dir(brand) / page


def manifest_dir(brand: str) -> Path:
    r"""media\{品牌}\manifest：视频清单 Excel 等，不和图片/视频混放。"""
    return brand_media_dir(brand) / "manifest"


def list_media_brands() -> list[str]:
    """MEDIA_BASE 下已有的品牌目录（_ 开头的如 _upload 不算）。"""
    if not MEDIA_BASE.is_dir():
        return []
    return sorted(p.name for p in MEDIA_BASE.iterdir() if p.is_dir() and not p.name.startswith("_"))


# ---------- 单个商品：直接拼路径 ----------

def video_path(brand: str, code: str, aspect: str = "1x1") -> Path:
    a = norm_aspect(aspect)
    return media_dir(brand, "video", a) / f"{code}_video_{a}.mp4"


def find_video(brand: str, code: str, aspect: str = "1x1") -> Path | None:
    p = video_path(brand, code, aspect)
    return p if p.is_file() else None


def find_images(brand: str, code: str, aspect: str = "1x1", max_n: int = MAX_IMAGES) -> list[Path]:
    """按序号 __1、__2 ... 逐个判断，连续 2 个序号都没有就停。"""
    a = norm_aspect(aspect)
    folder = media_dir(brand, "image", a)
    found, misses = [], 0
    for n in range(1, max_n + 1):
        hit = next((p for ext in IMAGE_EXTS if (p := folder / f"{code}__{n}_{a}{ext}").is_file()), None)
        if hit:
            found.append(hit)
            misses = 0
        else:
            misses += 1
            if misses >= 2:
                break
    return found


def pick_image(brand: str, code: str, priority: list, aspect: str = "1x1") -> Path | None:
    """详情页/首页选图：按 priority 里的序号取第一张存在的，都没有取序号最小的，一张都没有返回 None。"""
    a = norm_aspect(aspect)
    folder = media_dir(brand, "image", a)
    for n in [*(i for i in priority if isinstance(i, int)), *range(1, MAX_IMAGES + 1)]:
        for ext in IMAGE_EXTS:
            p = folder / f"{code}__{n}_{a}{ext}"
            if p.is_file():
                return p
    return None


def browser_uri(path: Path) -> str:
    r"""HTML 里引用图片的地址。网络路径（VM 内 \\vmware-host\...）要写成 file://///主机/...，
    Path.as_uri() 的 file://主机/... Firefox 加载不出图。"""
    uri = Path(path).absolute().as_uri()
    return uri if uri.startswith("file:///") else uri.replace("file://", "file://///", 1)


def locate_brands(code: str, brands: list[str] | None = None) -> list[str]:
    """不知道品牌时：看哪些品牌下有这个编码的 1:1 视频或第 1 张 1:1 / 3:4 图。"""
    hits = []
    for b in brands or list_media_brands():
        if (find_video(b, code, "1x1") or find_video(b, code, "3x4")
                or any((media_dir(b, "image", a) / f"{code}__1_{a}{ext}").is_file()
                       for a in ("1x1", "3x4") for ext in IMAGE_EXTS)):
            hits.append(b)
    return hits


# ---------- 批量：每个目录只列一次 ----------

def _pattern(kind: str, aspect: str) -> re.Pattern:
    if kind == "image":
        return re.compile(rf"^(?P<code>.+?)__(?P<idx>\d{{1,2}})_{aspect}$", re.I)
    return re.compile(rf"^(?P<code>.+)_video_{aspect}$", re.I)


def scan_media(brand: str, kind: str, aspect: str = "1x1") -> dict[str, list[Path]]:
    """编码（大写）→ 文件列表（图片按序号排）。目录不存在返回空字典。"""
    a = norm_aspect(aspect)
    folder = media_dir(brand, kind, a)
    if not folder.is_dir():
        return {}
    pat, exts = _pattern(kind, a), (IMAGE_EXTS if kind == "image" else (".mp4",))
    found: dict[str, list[tuple[int, Path]]] = {}
    for f in folder.iterdir():
        if f.suffix.lower() not in exts:
            continue
        m = pat.match(f.stem)
        if m:
            idx = int(m.group("idx")) if kind == "image" else 0
            found.setdefault(m.group("code").upper(), []).append((idx, f))
    return {c: [f for _, f in sorted(v)] for c, v in found.items()}


def scan_pages(brand: str, page: str) -> dict[str, list[Path]]:
    """编码（大写）→ [页面图]。目录不存在返回空字典。"""
    folder, tail = page_dir(brand, page), f"_{PAGE_SETS[page]}".lower()
    if not folder.is_dir():
        return {}
    return {f.stem[:-len(tail)].upper(): [f] for f in folder.iterdir()
            if f.suffix.lower() in IMAGE_EXTS and f.stem.lower().endswith(tail)}


def scan_set(brand: str, set_name: str) -> dict[str, list[Path]]:
    """按目录名扫描："image_1x1" / "video_3x4" / "first_page" / "description" / "merged"。"""
    if set_name in PAGE_SETS:
        return scan_pages(brand, set_name)
    return scan_media(brand, *set_name.split("_", 1))
