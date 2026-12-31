# run_export_low_stock_list.py
#
# 运营入口：导出各品牌无货 / 低库存 / 断码商品清单到桌面 remove_<品牌>.xlsx（只导出，不改数据库）。

from config import DESKTOP_DIR
from channels.jingya.maintenance.export_low_stock_products import export_low_stock_channel_products
from brands.barbour.pipeline.session_config import ONE_SIZE_PREFIXES

# 每个品牌一组参数；某个品牌出错（如 Excel 文件被打开）只跳过该品牌，不影响其他品牌
BRAND_JOBS = [
    {"brand": "geox",    "stock_threshold": 7},
    {"brand": "clarks",  "stock_threshold": 7},
    {"brand": "ecco",    "stock_threshold": 7},
    {"brand": "camper",  "stock_threshold": 8},
    # 建表并导入数据后取消注释
    # {"brand": "birkenstock", "stock_threshold": 7},
    # {"brand": "scarpa",      "stock_threshold": 7},
    # 帽子/围巾/包等均码商品只在无货时导出
    {"brand": "barbour", "stock_threshold": 7, "one_size_prefixes": ONE_SIZE_PREFIXES},
]


def main():
    failed = []
    for job in BRAND_JOBS:
        brand = job["brand"]
        try:
            export_low_stock_channel_products(
                output_excel_path=str(DESKTOP_DIR / f"remove_{brand}.xlsx"),
                max_allowed_size_count=2,
                **job,
            )
        except Exception as e:
            print(f"❌ {brand} 导出失败，已跳过: {e}")
            failed.append(brand)

    if failed:
        print(f"⚠️ 完成，但以下品牌失败: {', '.join(failed)}（检查对应 Excel 是否被打开）")
    else:
        print("✅ 全部品牌导出完成")


if __name__ == "__main__":
    main()
