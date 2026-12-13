import os
from config import CAMPER, JINGYA_PRICE_EXPORT_DIR, resolve_shared_path, gei_shared_path, stock_exclude_path
from channels.jingya.ingest.import_channel_info import insert_jingyaid_to_db,insert_missing_products_with_zero_stock
from channels.jingya.export.export_stock_to_excel import export_stock_excel
from channels.jingya.export.export_channel_price_excel_jingya import export_jiangya_channel_prices
from common.maintenance.backup_and_clear import backup_and_clear_brand_dirs
from common.utils.step_checkpoint import StepCheckpoint
from channels.jingya.ingest.import_txt_to_db import import_txt_to_db_supplier
from channels.jingya.maintenance.disable_low_stock_products import disable_low_stock_products
from channels.jingya.export.export_gender_split_excel import export_gender_split_excel
from channels.jingya.export.generate_publication_excel_shoes import generate_publication_excels
from channels.jingya.pricing.generate_taobao_store_price_for_import_excel import generate_price_excels_bulk
from channels.jingya.pricing.store_price_files import price_exclude_file
from brands.camper.fetch_product_info import camper_fetch_product_info
from brands.camper.collect_product_links import camper_get_links
from channels.jingya.maintenance.export_low_stock_products import export_low_stock_for_brand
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

    print("\n🟡 Step: 5️⃣ 找出尺码很少的商品ID，将它所有的尺码都设置成0，并将状态变成未发布，为下一步该库存做准备")
    # disable_low_stock_products("camper", min_sizes=1)

    print("\\n🟡 Step: 6️⃣ 导出男鞋商品列表，女鞋商品列表，用于更新尺码库存数据库版")
    export_gender_split_excel("camper")



    print("\\n🟡 Step: 6️⃣ 鲸芽侧更新价格和库存------")
    stock_dest_excel_folder = resolve_shared_path(r"\\vmware-host\Shared Folders\VMShared\input")
    export_stock_excel("camper", stock_dest_excel_folder, exclude_excel_file=stock_exclude_path("camper"))

    print("\\n🟡 Step: 6️⃣ 导出价格用于更新")
    price_dest_excel = JINGYA_PRICE_EXPORT_DIR
    export_jiangya_channel_prices("camper",price_dest_excel,chunk_size=100)


    print("\\n🟡 Step: 6️⃣为新品创建excel用于鲸芽侧发布")
    generate_publication_excels("camper")

    print("\n🟡 Step: 6️⃣ 输出低库存的商品，准备下架")
    export_low_stock_for_brand("camper", threshold=5)



    print("\n🟡 Step: 6️⃣ 获取excel文件，用来更新各个淘宝店铺价格，输入文件夹可以是多个店铺的导出文件")
    generate_price_excels_bulk(
        brand="camper",
        input_dir=None,  # 统一目录 STORE_PRICES_DIR 下的 <店铺>_camper.xlsx
        output_dir=resolve_shared_path(r"\\vmware-host\Shared Folders\VMShared\camper\store_prices"),
        suffix="_价格",                # 输出文件后缀，可改成 _for_import 等
        drop_rows_without_price=False,
        blacklist_excel_file=price_exclude_file("camper"),  # 统一目录 PRICE_EXCLUDE_DIR\camper_exclude.xlsx
        allow_blacklist_price_increase=True,  # 开关：True=黑名单商品仅涨价可调、降价不动；False=涨降价都不动
    )

    print("\n✅ CAMPER pipeline 完成")

if __name__ == "__main__":
    main()
