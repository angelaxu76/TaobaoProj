# -*- coding: utf-8 -*-
"""
Marks & Spencer 抓取流水线：链接 → TXT → 图片
"""
from brands.marksandspencer.collect_product_links import ms_get_links
from brands.marksandspencer.fetch_product_info import ms_fetch_all
from brands.marksandspencer.download_product_images import download_ms_images

RUN_COLLECT_LINKS = True
RUN_FETCH_INFO = True
RUN_DOWNLOAD_IMAGES = True


def main():
    if RUN_COLLECT_LINKS:
        print("\n🟡 Step 1️⃣ 抓取商品链接")
        ms_get_links()

    if RUN_FETCH_INFO:
        print("\n🟡 Step 2️⃣ 抓取商品信息写入 TXT")
        ms_fetch_all()

    if RUN_DOWNLOAD_IMAGES:
        print("\n🟡 Step 3️⃣ 下载商品图片")
        download_ms_images()


if __name__ == "__main__":
    main()
