import os
from config import CAMPER
from channels.jingya.ingest.import_channel_info import insert_jingyaid_to_db,insert_missing_products_with_zero_stock
from common.maintenance.backup_and_clear import backup_and_clear_brand_dirs
from common.utils.step_checkpoint import StepCheckpoint
from channels.jingya.ingest.import_txt_to_db import import_txt_to_db_supplier
# from channels.jingya.export.export_gender_split_excel import export_gender_split_excel
from channels.jingya.export.export_listing_excels import export_listing_excels
from channels.jingya.export.generate_publication_excel_shoes import generate_publication_excels
from brands.camper.fetch_product_info import camper_fetch_product_info
from brands.camper.collect_product_links import camper_get_links
# from channels.jingya.maintenance.export_low_stock_products import export_low_stock_for_brand
from channels.jingya.maintenance.generate_missing_links_for_brand import generate_missing_links_for_brand
from channels.jingya.maintenance.generate_empty_product_links_for_brand import generate_empty_product_links_for_brand

def main():
    # 抓取阶段按步骤记断点：runner 判定卡死重试时，跳过本轮已完成的步骤
    ck = StepCheckpoint("camper")

    ck.run("clear", "1️⃣ 清空 TXT + 发布目录", backup_and_clear_brand_dirs, CAMPER)

    ck.run("links", "2️⃣ 抓取商品链接", camper_get_links)

    ck.run("fetch", "3️⃣ 抓取商品信息", camper_fetch_product_info, max_workers=1)

    def fetch_missing():
        missing_product_link = r"D:\TB\Products\camper\publication\missing_product_links.txt"
        generate_missing_links_for_brand("camper", missing_product_link)
        if os.path.exists(missing_product_link):
            camper_fetch_product_info(links_file=missing_product_link)
        else:
            print("  - 无缺失商品，跳过")
    ck.run("fetch_missing", "3️⃣ 将鲸牙存在但TXT中不存在的商品抓一遍", fetch_missing)

    def fetch_empty():
        empty_product_link = generate_empty_product_links_for_brand("camper")
        if empty_product_link.exists() and empty_product_link.stat().st_size > 0:
            camper_fetch_product_info(links_file=str(empty_product_link))
        else:
            print("  - 无空数据商品，跳过")
    ck.run("fetch_empty", "3️⃣ 找出TXT中价格/库存全空的商品（网络原因导致抓取失败），重新抓一遍", fetch_empty)

    # ── 以下步骤（导入 → 绑定 → 导出）都很快且前后依赖，重试时总是从这里整体重跑 ──
    print("\n🟡 Step: 4️⃣ TXT导入数据库 -----将各个商品的TXT中信息导入到数据库中")
    import_txt_to_db_supplier("camper")

    print("\n🟡 Step: 5️⃣ 通过解析鲸芽导出的Excel，将鲸芽侧相关的商品ID和SKU信息导入数据库")
    insert_jingyaid_to_db("camper")

    print("\n🟡 Step: 5️⃣ 将最新TXT中没有的产品，说明刚商品已经下架，但鲸芽这边没办法删除，全部补库存为0")
    insert_missing_products_with_zero_stock("camper")

    # 价格 → 等待导入 → 库存 → 淘宝店铺价格 → 新品发布，顺序说明见 export_listing_excels.py
    export_listing_excels("camper", lambda: generate_publication_excels("camper"))

    # 🔒 旧导出已屏蔽，如需恢复取消注释（连同顶部 import）
    # export_gender_split_excel("camper")
    # export_low_stock_for_brand("camper", threshold=5)

    print("\n✅ CAMPER pipeline 完成")

if __name__ == "__main__":
    main()
