import os

from config import BIRKENSTOCK, JINGYA_PRICE_EXPORT_DIR, resolve_shared_path, stock_exclude_path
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


# ====== 导出给鲸芽的库存&价格 ======
from channels.jingya.export.export_stock_to_excel import export_stock_excel
from channels.jingya.export.export_channel_price_excel_jingya import export_jiangya_channel_prices

# ====== 新品上架模板（鲸芽）======
from channels.jingya.export.generate_publication_excel_shoes import generate_publication_excels

# ====== 给淘宝店铺同步价格（沿用 Camper 通用逻辑，可选保留）======
from channels.jingya.pricing.generate_taobao_store_price_for_import_excel import generate_price_excels_bulk
from channels.jingya.pricing.store_price_files import price_exclude_file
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

    print("\n🟡 Step: 6️⃣ 生成鲸芽【库存更新】Excel")
    stock_dest_excel_folder = resolve_shared_path(r"\\vmware-host\Shared Folders\VMShared\input")
    export_stock_excel("birkenstock", stock_dest_excel_folder, exclude_excel_file=stock_exclude_path("birkenstock"))

    print("\n🟡 Step: 6️⃣ 生成鲸芽【价格更新】Excel")
    price_dest_excel = JINGYA_PRICE_EXPORT_DIR
    export_jiangya_channel_prices("birkenstock", price_dest_excel, chunk_size=100)

    print("\n🟡 Step: 7️⃣ 为新品生成【鲸芽上新模板】Excel")
    generate_publication_excels("birkenstock")

    print("\n🟡 Step: 9️⃣ 生成淘宝店铺价格导入文件（可选，沿用 Camper 的店铺价逻辑）")
    generate_price_excels_bulk(
        brand="birkenstock",
        input_dir=None,  # 统一目录 STORE_PRICES_DIR 下的 <店铺>_birkenstock.xlsx
        output_dir=resolve_shared_path(r"\\vmware-host\Shared Folders\VMShared\birkenstock\store_prices"),
        suffix="_价格",
        drop_rows_without_price=False,
        blacklist_excel_file=price_exclude_file("birkenstock"),  # 统一目录 PRICE_EXCLUDE_DIR\birkenstock_exclude.xlsx
        allow_blacklist_price_increase=True,  # 黑名单商品仅允许涨价（降价/持平不动）
    )

    print("\n✅ BIRKENSTOCK 鲸芽 pipeline 完成")


if __name__ == "__main__":
    main()
