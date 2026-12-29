# -*- coding: utf-8 -*-
# 一键为多个品牌生成"淘宝店铺价格导入表"（宝贝id | skuid | 调整后价格）。
# 输入：统一目录 STORE_PRICES_DIR 下的 <店铺>_<品牌>.xlsx（没有时回退旧的 GEI_SHARED/{品牌}/store_prices/）
# 黑名单：统一目录 PRICE_EXCLUDE_DIR 下的 <品牌>_exclude.xlsx（存在则启用，不存在则忽略）
# 输出：OUTPUT_BASE/{品牌}/ 下，文件名 = 原文件名 + "_price.xlsx"
#
# 各品牌原本分散在 brands/{brand}/pipeline/prepare_jingya_listing.py 里单独调用，
# 这里集中到一个脚本，方便一次性跑完所有品牌。
#
# 修改下面 [运行参数] 部分后直接运行即可。

from pathlib import Path

# ========== 运行参数（按需修改）==========

# 输出根目录：桌面下新建一个目录，每个品牌单独一个子目录
OUTPUT_BASE = Path.home() / "Desktop" / "店铺价格导出"

# 输出文件名后缀
SUFFIX = "_价格"

# 缺价的行是否丢弃：False = 保留该行，价格留空
DROP_ROWS_WITHOUT_PRICE = False

# 要处理的品牌（店铺价格文件从 STORE_PRICES_DIR、黑名单从 PRICE_EXCLUDE_DIR 按文件名自动取）
BRANDS = ["clarks", "camper", "ecco", "geox"]   # 建表后可加 "birkenstock", "scarpa"

# ========== 执行 ==========

from channels.jingya.pricing.generate_taobao_store_price_for_import_excel import (
    generate_price_excels_bulk,
)
from channels.jingya.pricing.store_price_files import list_store_price_files, price_exclude_file


def run_all():
    print("=" * 60)
    print("  批量生成淘宝店铺价格导入表")
    print("=" * 60)

    OUTPUT_BASE.mkdir(parents=True, exist_ok=True)

    results = []
    for brand in BRANDS:
        output_dir = OUTPUT_BASE / brand

        print(f"\n{'─'*50}")
        print(f"  品牌: {brand.upper()}")
        blacklist = price_exclude_file(brand)
        print(f"  输出: {output_dir}")
        print(f"{'─'*50}")

        if not list_store_price_files(brand):
            results.append((brand, "skipped", "没有店铺价格文件"))
            continue

        try:
            generate_price_excels_bulk(
                brand=brand,
                input_dir=None,
                output_dir=str(output_dir),
                suffix=SUFFIX,
                drop_rows_without_price=DROP_ROWS_WITHOUT_PRICE,
                blacklist_excel_file=blacklist,
            )
            results.append((brand, "ok", None))
        except Exception as e:
            import traceback
            traceback.print_exc()
            results.append((brand, "error", str(e)))

    # 汇总
    print(f"\n{'=' * 60}")
    print("  完成汇总")
    print(f"{'=' * 60}")
    for brand, status, msg in results:
        if status == "ok":
            print(f"  ✅ {brand:<12}  已输出到 {OUTPUT_BASE / brand}")
        elif status == "skipped":
            print(f"  ⚠  {brand:<12}  {msg}")
        else:
            print(f"  ❌ {brand:<12}  {msg}")
    print()


if __name__ == "__main__":
    run_all()
