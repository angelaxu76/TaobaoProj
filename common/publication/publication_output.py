# -*- coding: utf-8 -*-
r"""
新品发布 Excel 的统一输出目录（所有品牌共用 PUBLICATION_EXCEL_DIR，按文件名前缀 <品牌>_ 区分）。

品牌目录 repulibcation 由 backup_and_clear_brand_dirs() 清空，但它不会碰共享目录，
所以每次导出前在这里把该品牌上一批的 Excel 移到 _backup\<品牌>\<时间>\，避免新旧批次混在一起。
"""
import shutil
from datetime import datetime
from pathlib import Path

from config import PUBLICATION_EXCEL_DIR


def prepare_publication_excel_dir(brand: str) -> Path:
    """建好统一输出目录，归档该品牌上一批发布 Excel（不影响其他品牌），返回输出目录。"""
    brand = brand.lower().strip()
    out_dir = Path(PUBLICATION_EXCEL_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    old_files = [f for f in out_dir.glob(f"{brand}_*.xlsx") if f.is_file()]
    if old_files:
        backup_dir = out_dir / "_backup" / brand / datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_dir.mkdir(parents=True, exist_ok=True)
        moved = 0
        for f in old_files:
            try:
                shutil.move(str(f), str(backup_dir / f.name))
                moved += 1
            except PermissionError:
                print(f"⚠️ 文件被占用（可能正在 Excel 中打开），未能归档旧文件: {f}")
        print(f"📦 [{brand}] 上一批发布 Excel 已归档 {moved} 个 → {backup_dir}")
    return out_dir
