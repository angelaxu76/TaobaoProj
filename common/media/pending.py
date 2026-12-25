# -*- coding: utf-8 -*-
r"""
图片流水线用：先查共享盘 media\{品牌}\，成品已齐的商品跳过，只处理缺的。

    pending_file = prepare_pending("clarks", code_file)    # None = 全部已有，不用下载/处理
    if pending_file:
        ...下载、裁剪、HTML、视频都用 pending_file...
    collect_media(code_file, brand="clarks", ...)          # 用完整编码列表汇总（含跳过的商品）
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from common.media.media_paths import scan_set
from common.media.pages import export_page_images
from config import BRAND_CONFIG

MEDIA_SETS = ("image_1x1", "image_3x4", "video_1x1", "video_3x4",
              "first_page", "description", "merged")   # 全部都有才算"已存在"


def read_codes(path) -> list[str]:
    """一行一个商品编码，空行和 # 开头的行忽略，去重保序。"""
    lines = (s.strip() for s in Path(path).read_text(encoding="utf-8-sig").splitlines())
    return list(dict.fromkeys(s for s in lines if s and not s.startswith("#")))


def split_by_media(brand: str, codes: list[str], sets=MEDIA_SETS) -> tuple[list[str], list[str]]:
    """(已齐全的编码, 需要处理的编码)。每个 media 目录只列一次。"""
    index = [scan_set(brand, s) for s in sets]
    done, pending = [], []
    for c in codes:
        (done if all(i.get(c.upper()) for i in index) else pending).append(c)
    return done, pending


def _set_aside_leftovers(cfg: dict, pending: list[str]) -> None:
    r"""裁剪/抖动/导出按整个目录处理，不看编码列表；残留的旧图会被重做并覆盖 media 里的成品。
    所以先把残留文件移到 publication\_image_leftover\{时间}\（只移动不删除）：
      下载图、HTML 只移走不在本次处理范围的；裁剪/抖动的中间图全部移走（会重新生成，且重复改名会产生重复图）。"""
    keep = {c.upper() for c in pending}
    root = Path(cfg["BASE"]) / "publication" / "_image_leftover" / f"{datetime.now():%Y%m%d_%H%M%S}"
    moved = 0
    for key, keep_pending in (("IMAGE_DOWNLOAD", True), ("HTML_DIR_DES", True), ("HTML_DIR_FIRST_PAGE", True),
                              ("IMAGE_CUTTER", False), ("IMAGE_CUTTER_WHITE", False), ("IMAGE_PROCESS", False)):
        folder = Path(cfg[key]) if key in cfg else None      # IMAGE_CUTTER_WHITE 只有服装品牌有
        if folder is None or not folder.is_dir():
            continue
        for f in list(folder.iterdir()):
            if not f.is_file() or (keep_pending and f.stem.partition("_")[0].upper() in keep):
                continue
            dst = root / key.lower()
            dst.mkdir(parents=True, exist_ok=True)
            f.rename(dst / f.name)
            moved += 1
    if moved:
        print(f"📦 上次残留的 {moved} 个中间文件已移到：{root}")


def _pending_file(brand: str) -> Path:
    return Path(BRAND_CONFIG[brand.lower()]["OUTPUT_DIR"]) / "publication_codes_pending.txt"


def last_pending(brand: str, code_file) -> Path | None:
    """上次 prepare_pending 写的待处理编码文件；没有、或比 code_file 旧（已换批次）返回 None。"""
    f = _pending_file(brand)
    return f if f.is_file() and f.stat().st_mtime >= Path(code_file).stat().st_mtime else None


def prepare_pending(brand: str, code_file) -> Path | None:
    """查 media，把缺成品的编码写到 publication_codes_pending.txt 并返回路径；没有要处理的返回 None。"""
    brand = brand.lower()
    cfg = BRAND_CONFIG[brand]
    codes = read_codes(code_file)
    export_page_images(brand)       # 先把本地已生成、还没进 media 的页面图补过去，避免为此重做
    done, pending = split_by_media(brand, codes)
    print(f"🔎 [{brand}] 共 {len(codes)} 个商品：media 已齐全、跳过 {len(done)} 个，需要处理 {len(pending)} 个")
    out = _pending_file(brand)
    if not pending:
        out.unlink(missing_ok=True)
        return None
    _set_aside_leftovers(cfg, pending)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(pending) + "\n", encoding="utf-8")
    print(f"📝 待处理编码：{out}")
    return out
