# -*- coding: utf-8 -*-
"""
定位鲸芽后台导出的商品目录 Excel（原名 GEI@sales_catalogue_export@*.xlsx）。

所有品牌的导出文件统一放在 JINGYA_EXPORT_DIR 一个目录里，按文件名前缀区分品牌：
    camper_jingya_export.xlsx
    clarks_jingya_export_1213.xlsx      # 后缀随意，同品牌多个文件取修改时间最新的
    barbour_jingya_export.xlsx

兼容旧方式：统一目录里找不到该品牌文件时，回退到旧的按品牌子目录
（BRAND_CONFIG[brand]["GEI_DIR"]、GEI_EXPORT_BASE/<brand>）里找 GEI*.xlsx，并打印警告。
"""
from __future__ import annotations

import datetime
from pathlib import Path

from config import BRAND_CONFIG, GEI_EXPORT_BASE, JINGYA_EXPORT_DIR

LEGACY_PATTERN = "GEI*.xlsx"


def _latest(files: list[Path]) -> Path | None:
    files = [f for f in files if f.is_file() and not f.name.startswith("~$")]
    return max(files, key=lambda f: f.stat().st_mtime) if files else None


def _describe(p: Path) -> str:
    mtime = datetime.datetime.fromtimestamp(p.stat().st_mtime)
    return f"{p}（修改时间 {mtime:%Y-%m-%d %H:%M}）"


def find_jingya_export_file(brand: str, allow_legacy: bool = True) -> Path | None:
    """返回该品牌最新的鲸芽导出 Excel；找不到返回 None。"""
    brand = brand.lower().strip()
    pattern = f"{brand}_jingya_export*.xlsx"

    export_dir = Path(JINGYA_EXPORT_DIR)
    if export_dir.is_dir():
        hit = _latest(list(export_dir.glob(pattern)))
        if hit:
            print(f"📄 [{brand}] 使用鲸芽导出文件: {_describe(hit)}")
            return hit

    if allow_legacy:
        legacy_dirs = []
        cfg = BRAND_CONFIG.get(brand, {})
        if cfg.get("GEI_DIR"):
            legacy_dirs.append(Path(cfg["GEI_DIR"]))
        legacy_dirs.append(Path(GEI_EXPORT_BASE) / brand)
        for d in dict.fromkeys(legacy_dirs):  # 去重保序
            if d.is_dir():
                hit = _latest(list(d.glob(LEGACY_PATTERN)))
                if hit:
                    print(f"⚠️ [{brand}] 统一目录未找到 {pattern}，回退旧目录文件: {_describe(hit)}")
                    print(f"   建议改放到 {export_dir}\\{brand}_jingya_export.xlsx")
                    return hit

    print(f"❌ [{brand}] 未找到鲸芽导出文件，请放到 {export_dir}\\{brand}_jingya_export.xlsx")
    return None
