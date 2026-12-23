# -*- coding: utf-8 -*-
"""
COS 抓取流水线：链接 → TXT（+ product_meta.json）→ 图片 → 尺码表 → 尺码表图片
"""
from brands.cos.cos_api import close_browser
from brands.cos.collect_product_links import cos_get_links
from brands.cos.fetch_product_info import cos_fetch_all
from brands.cos.download_product_images import download_cos_images
from brands.cos.fetch_size_charts import cos_fetch_size_charts
from brands.cos.pipeline.tool_sizechart_to_image import cos_sizechart_to_image

RUN_COLLECT_LINKS = True
RUN_FETCH_INFO = True
RUN_DOWNLOAD_IMAGES = True
RUN_SIZE_CHARTS = True
RUN_SIZE_CHART_IMAGES = True


def main():
    if RUN_COLLECT_LINKS:
        print("\n🟡 Step 1️⃣ 抓取商品链接")
        cos_get_links()

    if RUN_FETCH_INFO:
        print("\n🟡 Step 2️⃣ 抓取商品信息写入 TXT")
        cos_fetch_all()

    if RUN_SIZE_CHARTS:
        # 尺码数据已在抓商品信息时存进 product_meta.json，这里不访问网站（meta 缺的编码才会开浏览器补抓）
        print("\n🟡 Step 3️⃣ 生成尺码表 → json + html")
        cos_fetch_size_charts()

    close_browser()

    if RUN_DOWNLOAD_IMAGES:
        print("\n🟡 Step 4️⃣ 下载商品图片")
        download_cos_images()

    if RUN_SIZE_CHART_IMAGES:
        print("\n🟡 Step 5️⃣ 尺码表 html → 图片")
        cos_sizechart_to_image()


if __name__ == "__main__":
    main()
