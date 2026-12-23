# -*- coding: utf-8 -*-
"""
ARKET 抓取流水线：链接 → TXT（+ product_meta.json）→ 图片 → 尺码表 → 尺码表图片
"""
from brands.arket.arket_api import close_browser
from brands.arket.collect_product_links import arket_get_links
from brands.arket.fetch_product_info import arket_fetch_all
from brands.arket.download_product_images import download_arket_images
from brands.arket.fetch_size_charts import arket_fetch_size_charts
from brands.arket.pipeline.tool_sizechart_to_image import arket_sizechart_to_image

RUN_COLLECT_LINKS = True
RUN_FETCH_INFO = True
RUN_DOWNLOAD_IMAGES = True
RUN_SIZE_CHARTS = True
RUN_SIZE_CHART_IMAGES = True


def main():
    if RUN_COLLECT_LINKS:
        print("\n🟡 Step 1️⃣ 抓取商品链接")
        arket_get_links()

    if RUN_FETCH_INFO:
        print("\n🟡 Step 2️⃣ 抓取商品信息写入 TXT")
        arket_fetch_all()

    if RUN_SIZE_CHARTS:
        # 只有尺码指南两页要用浏览器，放在关浏览器之前
        print("\n🟡 Step 3️⃣ 生成尺码表 → json + html")
        arket_fetch_size_charts()

    close_browser()

    if RUN_DOWNLOAD_IMAGES:
        print("\n🟡 Step 4️⃣ 下载商品图片")
        download_arket_images()

    if RUN_SIZE_CHART_IMAGES:
        print("\n🟡 Step 5️⃣ 尺码表 html → 图片")
        arket_sizechart_to_image()


if __name__ == "__main__":
    main()
