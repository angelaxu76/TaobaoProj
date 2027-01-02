# -*- coding: utf-8 -*-
"""
各品牌 prepare_jingya_listing 的统一导出流程（Barbour 除外，它有自己的导出阶段）。

顺序有业务依赖，不要随意调整：
  1. 鲸芽价格 Excel  —— 鲸芽有了价格，才能导入库存
  2. 等待上传脚本把价格导入完（每个 Excel 约 33 秒，再多留 1 分钟）
  3. 鲸芽库存 Excel
  4. 淘宝店铺价格更新 Excel
  5. 新品发布 Excel
"""
import re
import time
from typing import Callable

from config import JINGYA_PRICE_EXPORT_DIR, resolve_shared_path, stock_exclude_path
from channels.jingya.export.export_channel_price_excel_jingya import export_jiangya_channel_prices
from channels.jingya.export.export_stock_to_excel import export_stock_excel
from channels.jingya.pricing.generate_taobao_store_price_for_import_excel import generate_price_excels_bulk
from channels.jingya.pricing.store_price_files import price_exclude_file

PRICE_IMPORT_SECONDS_PER_EXCEL = 33   # 上传脚本导入一个价格 Excel 的大致耗时
PRICE_IMPORT_EXTRA_SECONDS = 60       # 额外多等的时间

STOCK_EXPORT_DIR = r"\\vmware-host\Shared Folders\VMShared\input"


def _price_excel_count(last_file: str) -> int:
    """
    从 export_jiangya_channel_prices 返回的文件名（..._part3_of_3.xlsx）取本次导出的 Excel 数量。
    没有可导出记录时它只写一个空表（..._part1_of1.xlsx），不匹配，按 0 个处理。
    """
    m = re.search(r"_of_(\d+)\.xlsx$", str(last_file))
    return int(m.group(1)) if m else 0


def wait_for_price_import(excel_count: int) -> None:
    """按价格 Excel 数量等待导入完成；没有价格 Excel 时不等待。"""
    if excel_count <= 0:
        print("  - 没有价格需要导入，不等待")
        return

    total = excel_count * PRICE_IMPORT_SECONDS_PER_EXCEL + PRICE_IMPORT_EXTRA_SECONDS
    print(f"⏳ 等待价格导入：{excel_count} 个 Excel × {PRICE_IMPORT_SECONDS_PER_EXCEL} 秒 "
          f"+ {PRICE_IMPORT_EXTRA_SECONDS} 秒 = {total} 秒（约 {total / 60:.1f} 分钟）", flush=True)

    # 每分钟打印一次剩余时间：ops/_jingya_runner.py 的看门狗会把长时间无输出判定为卡死
    remaining = total
    while remaining > 0:
        step = min(60, remaining)
        time.sleep(step)
        remaining -= step
        if remaining > 0:
            print(f"   … 还需等待 {remaining} 秒", flush=True)
    print("✅ 等待结束，开始导出库存", flush=True)


def export_listing_excels(brand: str, generate_publication: Callable[[], object]) -> None:
    """
    按固定顺序导出一个品牌的全部 Excel。
    generate_publication: 生成新品发布 Excel 的函数（鞋类 / 服装用的函数不同，由品牌脚本传入）
    """
    print("\n🟡 Step: 6️⃣ 导出鲸芽价格 Excel")
    last_file = export_jiangya_channel_prices(brand, JINGYA_PRICE_EXPORT_DIR, chunk_size=100)

    print("\n🟡 Step: 6️⃣ 等待鲸芽价格导入完成（有价格后才能导入库存）")
    wait_for_price_import(_price_excel_count(last_file))

    print("\n🟡 Step: 7️⃣ 导出鲸芽库存 Excel")
    export_stock_excel(brand, resolve_shared_path(STOCK_EXPORT_DIR),
                       exclude_excel_file=stock_exclude_path(brand))

    print("\n🟡 Step: 8️⃣ 导出淘宝店铺价格更新 Excel")
    generate_price_excels_bulk(
        brand=brand,
        input_dir=None,  # 统一目录 STORE_PRICES_DIR 下的 <店铺>_<品牌>.xlsx
        output_dir=resolve_shared_path(rf"\\vmware-host\Shared Folders\VMShared\{brand}\store_prices"),
        suffix="_价格",
        drop_rows_without_price=False,  # 不丢行，查不到的价格留空
        blacklist_excel_file=price_exclude_file(brand),  # PRICE_EXCLUDE_DIR\<品牌>_exclude.xlsx
        allow_blacklist_price_increase=True,  # 黑名单商品仅允许涨价（降价/持平不动）
    )

    print("\n🟡 Step: 9️⃣ 导出新品发布 Excel")
    generate_publication()
