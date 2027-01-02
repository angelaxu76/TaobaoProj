import os
import subprocess
from config import GEOX
from common.maintenance.backup_and_clear import backup_and_clear_brand_dirs
from common.utils.step_checkpoint import StepCheckpoint
from brands.geox.collect_product_links import collect_all_product_links
from channels.jingya.ingest.import_txt_to_db import import_txt_to_db_supplier
from channels.jingya.export.export_listing_excels import export_listing_excels
from channels.jingya.export.generate_publication_excel_shoes import generate_publication_excels
from channels.jingya.ingest.import_channel_info import insert_jingyaid_to_db,insert_missing_products_with_zero_stock
from channels.jingya.maintenance.generate_missing_links_for_brand import generate_missing_links_for_brand
from channels.jingya.maintenance.generate_empty_product_links_for_brand import generate_empty_product_links_for_brand

import sys

# =====================================================================
# 抓取模式选择（默认值，改这一行即可）：
#   False → 快速模式（requests + 多线程，折扣公开时使用，日常推荐）
#   True  → 登录模式（Selenium + Chrome Profile，会员专属折扣时使用）
# 也可以不改文件，运行时加参数临时指定（优先于上面的默认值）：
#   python -m brands.geox.pipeline.prepare_jingya_listing --fast
#   python -m brands.geox.pipeline.prepare_jingya_listing --login
# =====================================================================
MEMBER_DISCOUNT_MODE = False   # 会员专属折扣期间改为 True（登录模式）

if "--fast" in sys.argv:
    MEMBER_DISCOUNT_MODE = False
elif "--login" in sys.argv:
    MEMBER_DISCOUNT_MODE = True

if MEMBER_DISCOUNT_MODE:
    print("🔐 GEOX 抓取模式：登录模式（会员折扣价，单窗口逐个抓取）")
    from brands.geox.fetch_product_info_jingya import fetch_all_product_info
else:
    print("⚡ GEOX 抓取模式：快速模式（公开价格，多线程）")
    from brands.geox.fetch_product_info_fast import fetch_all_product_info

def run_script(filename: str):
    path = os.path.join(os.path.dirname(__file__), filename)
    print(f"⚙️ 执行脚本: {filename}")
    subprocess.run(["python", path], check=True)

def main():
    # 抓取阶段按步骤记断点：runner 判定卡死重试时，跳过本轮已完成的步骤
    ck = StepCheckpoint("geox")

    ck.run("clear", "1️⃣ 清空 TXT + 发布目录", backup_and_clear_brand_dirs, GEOX)

    ck.run("links", "2️⃣ 抓取商品链接", collect_all_product_links)

    # 登录模式（Selenium）限 2 线程；快速模式用 fetch_product_info_fast 默认的 MAX_THREADS（8）
    fetch_kwargs = {"max_workers": 2} if MEMBER_DISCOUNT_MODE else {}
    ck.run("fetch", "3️⃣ 抓取商品信息", fetch_all_product_info, **fetch_kwargs)

    def fetch_missing():
        missing_product_link = r"D:\TB\Products\geox\publication\missing_product_links.txt"
        generate_missing_links_for_brand("geox", missing_product_link)
        if os.path.exists(missing_product_link):
            fetch_all_product_info(missing_product_link)
    ck.run("fetch_missing", "3️⃣ 将鲸牙存在但TXT中不存在的商品抓一遍", fetch_missing)

    def fetch_empty():
        empty_product_link = generate_empty_product_links_for_brand("geox")
        if empty_product_link.exists() and empty_product_link.stat().st_size > 0:
            fetch_all_product_info(str(empty_product_link))
        else:
            print("  - 无空数据商品，跳过")
    ck.run("fetch_empty", "3️⃣ 找出TXT中价格/库存全空的商品（网络原因导致抓取失败），重新抓一遍", fetch_empty)

    # ── 以下步骤（导入 → 绑定 → 导出）都很快且前后依赖，重试时总是从这里整体重跑 ──
    print("\n🟡 Step: 4️⃣ 导入 TXT → 数据库，如果库存低于2的直接设置成0")
    import_txt_to_db_supplier("geox")  # ✅ 新逻辑

    print("\n🟡 Step: 5️⃣ 绑定渠道 SKU 信息（淘经销 Excel）将鲸芽那边的货品ID等输入到数据库")
    insert_jingyaid_to_db("geox")

    print("\n🟡 Step: 5️⃣ 将最新TXT中没有的产品，说明刚商品已经下架，但鲸芽这边没办法删除，全部补库存为0")
    insert_missing_products_with_zero_stock("geox")


    # 价格 → 等待导入 → 库存 → 淘宝店铺价格 → 新品发布，顺序说明见 export_listing_excels.py
    export_listing_excels("geox", lambda: generate_publication_excels("geox"))


if __name__ == "__main__":
    main()
