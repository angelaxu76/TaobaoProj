# -*- coding: utf-8 -*-
"""
定位淘宝店铺导出的价格 Excel（每个文件 = 一个店铺 × 一个品牌）。

所有品牌、所有店铺统一放在 STORE_PRICES_DIR 一个目录里，文件名 "<店铺>_<品牌>.xlsx"：
    英国伦敦代购_camper.xlsx / 五小剑_camper.xlsx / fireman_clarks.xlsx ...
按文件名末尾的 "_<品牌>" 识别品牌。

兼容旧方式：统一目录里没有该品牌文件时，回退到旧的 GEI_EXPORT_BASE/<品牌>/store_prices/，并打印警告。
"""
from __future__ import annotations

from pathlib import Path

from config import GEI_EXPORT_BASE, STORE_PRICES_DIR, PRICE_EXCLUDE_DIR


def _xlsx_files(d: Path) -> list[Path]:
    if not d.is_dir():
        return []
    return sorted(p for p in d.glob("*.xlsx") if p.is_file() and not p.name.startswith("~$"))


def _brand_files(d: Path, brand: str) -> list[Path]:
    tail = f"_{brand}"
    return [p for p in _xlsx_files(d) if p.stem.lower().endswith(tail)]


def store_name_of(file_path: Path, brand: str) -> str:
    """英国伦敦代购_camper.xlsx -> 英国伦敦代购"""
    stem = Path(file_path).stem
    tail = f"_{brand.lower()}"
    return stem[: -len(tail)] if stem.lower().endswith(tail) else stem


def _same_dir(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return str(a).lower() == str(b).lower()


def list_store_price_files(brand: str, input_dir: str | Path | None = None) -> list[Path]:
    """
    返回该品牌的店铺价格 Excel 列表。
    - input_dir 为空或等于 STORE_PRICES_DIR：在统一目录按 "_<品牌>" 筛选，找不到回退旧品牌子目录。
    - input_dir 为其它目录（手动指定）：优先按 "_<品牌>" 筛选；没有符合命名的文件时，取目录下全部 xlsx（旧行为）。
    """
    brand = brand.lower().strip()
    shared = Path(STORE_PRICES_DIR)

    if input_dir is None or _same_dir(Path(input_dir), shared):
        files = _brand_files(shared, brand)
        if files:
            print(f"📂 [{brand}] 店铺价格文件（{shared}）: {', '.join(f.name for f in files)}")
            return files
        legacy = Path(GEI_EXPORT_BASE) / brand / "store_prices"
        files = _xlsx_files(legacy)
        if files:
            print(f"⚠️ [{brand}] 统一目录 {shared} 没有 *_{brand}.xlsx，回退旧目录 {legacy}: "
                  f"{', '.join(f.name for f in files)}")
            return files
        print(f"❌ [{brand}] 未找到店铺价格文件，请放到 {shared}\\<店铺>_{brand}.xlsx")
        return []

    d = Path(input_dir)
    files = _brand_files(d, brand) or _xlsx_files(d)
    print(f"📂 [{brand}] 店铺价格文件（{d}）: {', '.join(f.name for f in files) or '无'}")
    return files


def price_exclude_file(brand: str) -> str | None:
    """
    店铺改价黑名单：优先 PRICE_EXCLUDE_DIR/<品牌>_exclude.xlsx，
    没有时回退旧的 GEI_EXPORT_BASE/<品牌>/exclude.xlsx；都没有返回 None（= 不启用黑名单）。
    """
    brand = brand.lower().strip()
    new_path = Path(PRICE_EXCLUDE_DIR) / f"{brand}_exclude.xlsx"
    if new_path.is_file():
        print(f"🚫 [{brand}] 改价黑名单: {new_path}")
        return str(new_path)
    legacy = Path(GEI_EXPORT_BASE) / brand / "exclude.xlsx"
    if legacy.is_file():
        print(f"⚠️ [{brand}] 未找到 {new_path}，回退旧黑名单: {legacy}")
        return str(legacy)
    print(f"ℹ️ [{brand}] 没有改价黑名单（{new_path}），不启用黑名单")
    return None
