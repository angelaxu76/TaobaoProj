import os

from config import BIRKENSTOCK
from common.maintenance.backup_and_clear import backup_and_clear_brand_dirs
from common.utils.step_checkpoint import StepCheckpoint

# ====== 抓取阶段======
from brands.birkenstock.collect_product_links import birkenstock_get_links
from brands.birkenstock.fetch_product_info import birkenstock_fetch_info

# ====== 数据入库 & 绑定阶段（照 Camper 逻辑）======
from channels.jingya.ingest.import_txt_to_db import import_txt_to_db_supplier
from channels.jingya.ingest.import_channel_info import (
    insert_jingyaid_to_db,
    insert_missing_products_with_zero_stock,
)


# ====== 导出 Excel（价格/库存/店铺价/新品发布）======
from channels.jingya.export.export_listing_excels import export_listing_excels
from channels.jingya.export.generate_publication_excel_shoes import generate_publication_excels

# ====== 补抓链接 ======
from channels.jingya.maintenance.generate_missing_links_for_brand import generate_missing_links_for_brand
from channels.jingya.maintenance.generate_empty_product_links_for_brand import generate_empty_product_links_for_brand

def main():
    # 抓取阶段按步骤记断点：runner 判定卡死重试时，跳过本轮已完成的步骤
    ck = StepCheckpoint("birkenstock")

    ck.run("clear", "1️⃣ 清空 TXT + 发布目录 (BIRKENSTOCK)", backup_and_clear_brand_dirs, BIRKENSTOCK)

    ck.run("links", "2️⃣ 抓取 BIRKENSTOCK 商品链接", birkenstock_get_links)

    ck.run("fetch", "3️⃣ 抓取 BIRKENSTOCK 商品信息 & 生成 TXT", birkenstock_fetch_info)

    def fetch_missing():
        missing_product_link = str(BIRKENSTOCK["BASE"] / "publication" / "missing_product_links.txt")
        generate_missing_links_for_brand("birkenstock", missing_product_link)
        if os.path.exists(missing_product_link):
            birkenstock_fetch_info(missing_product_link)
    ck.run("fetch_missing", "3️⃣ 将鲸牙存在但TXT中不存在的商品抓一遍", fetch_missing)

    def fetch_empty():
        empty_product_link = generate_empty_product_links_for_brand("birkenstock")
        if empty_product_link.exists() and empty_product_link.stat().st_size > 0:
            birkenstock_fetch_info(str(empty_product_link))
        else:
            print("  - 无空数据商品，跳过")
    ck.run("fetch_empty", "3️⃣ 找出TXT中价格/库存全空的商品（网络原因导致抓取失败），重新抓一遍", fetch_empty)

    # ── 以下步骤（导入 → 绑定 → 导出）都很快且前后依赖，重试时总是从这里整体重跑 ──
    print("\n🟡 Step: 4️⃣ TXT 导入数据库（鲸芽专用结构）")
    import_txt_to_db_supplier("birkenstock")
    print("─" * 60)

    print("\n🟡 Step: 5️⃣ 导入鲸芽渠道Excel，写入渠道商品ID/SKUID 绑定关系")
    insert_jingyaid_to_db("birkenstock")
    print("─" * 60)

    print("\n🟡 Step: 5️⃣ 处理已下架商品：补库存=0，防止违规超卖")
    insert_missing_products_with_zero_stock("birkenstock")
    print("─" * 60)

    # 价格 → 等待导入 → 库存 → 淘宝店铺价格 → 新品发布，顺序说明见 export_listing_excels.py
    export_listing_excels("birkenstock", lambda: generate_publication_excels("birkenstock"))

    print("\n✅ BIRKENSTOCK 鲸芽 pipeline 完成")


if __name__ == "__main__":
    main()
