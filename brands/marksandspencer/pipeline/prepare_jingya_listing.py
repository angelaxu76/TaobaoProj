from pathlib import Path
import pandas as pd
from config import MARKSANDSPENCER, JINGYA_PRICE_EXPORT_DIR, STORE_PRICES_DIR, PRICE_EXCLUDE_DIR, resolve_shared_path
from channels.jingya.ingest.import_channel_info import insert_jingyaid_to_db,insert_missing_products_with_zero_stock
from common.maintenance.backup_and_clear import backup_and_clear_brand_dirs
from channels.jingya.ingest.import_txt_to_db import import_txt_to_db_supplier
# from channels.jingya.export.export_gender_split_excel import export_gender_split_excel
from channels.jingya.export.export_listing_excels import export_listing_excels
from channels.jingya.export.generate_publication_excel_outerwear import generate_publication_excels_clothing
from brands.marksandspencer.collect_product_links import ms_get_links
from brands.marksandspencer.fetch_product_info import ms_fetch_all
# from channels.jingya.maintenance.export_low_stock_products import export_low_stock_for_brand
from channels.jingya.maintenance.generate_missing_links_for_brand import generate_missing_links_for_brand
from channels.jingya.maintenance.generate_empty_product_links_for_brand import generate_empty_product_links_for_brand


STORE_PRICE_INPUT_DIR = str(STORE_PRICES_DIR)  # 所有品牌统一目录，文件名 <店铺>_marksandspencer.xlsx
STORE_PRICE_OUTPUT_DIR = resolve_shared_path(r"\\vmware-host\Shared Folders\VMShared\marksandspencer\store_prices")
BLACKLIST_EXCEL_FILE = str(PRICE_EXCLUDE_DIR / "marksandspencer_exclude.xlsx")  # 所有品牌统一黑名单目录


def ensure_default_inputs():
    """
    新品牌尚未在鲸芽发布商品：按其他品牌的目录结构建好默认目录和空 Excel。
    - GEI_DIR：鲸芽导出 GEI@sales_catalogue_export@*.xlsx 放这里；为空时相关步骤自动跳过
    - store_prices：各淘宝店铺导出的价格 Excel；为空时改价步骤自动跳过
    - marksandspencer_exclude.xlsx：黑名单（仅表头 商品编码），等同于不启用黑名单
    """
    for d in (MARKSANDSPENCER["GEI_DIR"], STORE_PRICE_INPUT_DIR, STORE_PRICE_OUTPUT_DIR, JINGYA_PRICE_EXPORT_DIR, PRICE_EXCLUDE_DIR):
        Path(d).mkdir(parents=True, exist_ok=True)

    blacklist = Path(BLACKLIST_EXCEL_FILE)
    if not blacklist.exists():
        pd.DataFrame(columns=["商品编码"]).to_excel(blacklist, index=False)
        print(f"  - 已创建空黑名单：{blacklist}")


def main():
    print("\n🟡 Step: 0️⃣ 准备默认目录和空 Excel（GEI / 店铺价格 / 黑名单）")
    ensure_default_inputs()

    print("\n🟡 Step: 1️⃣ 清空 TXT + 发布目录")
    backup_and_clear_brand_dirs(MARKSANDSPENCER)

    print("\n🟡 Step: 2️⃣ 抓取商品链接")
    ms_get_links()

    print("\n🟡 Step: 3️⃣ 抓取商品信息")
    ms_fetch_all()

    print("\n🟡 Step: 3️⃣ 将鲸牙存在但TXT中不存在的商品抓一遍")
    # 与 LINKS_FILE 同目录，ms_fetch_all 会读同目录下的 links_meta.json 补性别
    missing_product_link = MARKSANDSPENCER["BASE"] / "publication" / "missing_product_links.txt"
    generate_missing_links_for_brand("marksandspencer", str(missing_product_link))
    if missing_product_link.exists() and missing_product_link.stat().st_size > 0:
        ms_fetch_all(urls_file=missing_product_link)
    else:
        print("  - 无缺失商品，跳过")

    print("\n🟡 Step: 3️⃣ 找出TXT中价格/库存全空的商品（网络原因导致抓取失败），重新抓一遍")
    empty_product_link = generate_empty_product_links_for_brand("marksandspencer")
    if empty_product_link.exists() and empty_product_link.stat().st_size > 0:
        ms_fetch_all(urls_file=empty_product_link)
    else:
        print("  - 无空数据商品，跳过")

    print("\n🟡 Step: 4️⃣ TXT导入数据库 -----将各个商品的TXT中信息导入到数据库中")
    import_txt_to_db_supplier("marksandspencer")

    print("\n🟡 Step: 5️⃣ 通过解析鲸芽导出的Excel，将鲸芽侧相关的商品ID和SKU信息导入数据库")
    insert_jingyaid_to_db("marksandspencer")

    print("\n🟡 Step: 5️⃣ 将最新TXT中没有的产品，说明刚商品已经下架，但鲸芽这边没办法删除，全部补库存为0")
    insert_missing_products_with_zero_stock("marksandspencer")

    # 价格 → 等待导入 → 库存 → 淘宝店铺价格 → 新品发布，顺序说明见 export_listing_excels.py
    export_listing_excels("marksandspencer", lambda: generate_publication_excels_clothing("marksandspencer", all_categories=True, infer_attributes=True))

    # 🔒 旧导出已屏蔽，如需恢复取消注释（连同顶部 import）
    # export_gender_split_excel("marksandspencer")
    # export_low_stock_for_brand("marksandspencer", threshold=5)

    print("\n✅ Marks & Spencer pipeline 完成")

if __name__ == "__main__":
    main()
