from pathlib import Path
from brands.clarks.download_product_images import download_all_images_from_product_links
from config import GEOX
from common.publication.generate_html import generate_html_from_codes_files
from brands.camper.helpers_local.image_defender_with_flip import batch_process_images
from common.publication.generate_html_FristPage import generate_first_page_from_codes_files
from helper.image.merge_product_images import batch_merge_images
from helper.html.html_to_png_multithread import convert_html_to_images
from helper.image.crop_to_square import run_crop_and_expand
from helper.image.copy_images import copy_images
from ops.image_rename.rename_by_shot_priority import rename_by_shot_priority
from common.media.pending import prepare_pending
from common.media.pages import export_page_images, trim_pages_to_media
from ops.creative.run_generate_video import export_1x1_images, generate_3x4_for_codes_file, generate_videos_for_codes_file
from ops.creative.run_collect_media import collect_media
from brands.geox.download_product_images import download_geox_images_by_code_file
import helper.image.cut_square_white_watermark as _cutmod


def main():
    all_codes_file = r"D:\TB\Products\geox\repulibcation\publication_codes.txt"

    print("检查共享盘 media\\geox：图片、视频（1:1 + 3:4）和首页/详情页/合并图都已存在的商品跳过")
    pending_file = prepare_pending("geox", all_codes_file)
    if pending_file:
        process_images(pending_file)
    else:
        print("✅ 本批商品的图片和视频都已存在，不用下载和处理")

    print("把本批全部商品（含跳过的）的图片和视频汇总 → 共享盘 media\\_upload\\{时间}_geox")
    collect_media(all_codes_file, brand="geox", batch_name="geox")


def process_images(code_file_path):
    """下载并处理 code_file_path 里的商品（只含 media 里缺成品的）。"""
    print("下载指定商品编码的的图片")
    download_geox_images_by_code_file(code_file_path)


    # 顺序与 ECCO / Camper 一致：先最大化裁剪（DOWNLOAD → CUTTER），再抖动+翻转（CUTTER → PROCESS），
    # 这样 IMAGE_PROCESS 就是最终的裁剪方图（改名、详情页/首页 HTML、主图视频都读这个目录）。
    print("最大化灰度裁剪图片")
    bg_color = (240, 240, 240)
    tolerance = 35
    quality = 85
    run_crop_and_expand(Path(GEOX["IMAGE_DOWNLOAD"]), Path(GEOX["IMAGE_CUTTER"]), bg_color, tolerance, quality)

    print("图抖动加上水平翻转")
    OUTPUT_DIR = Path(GEOX["IMAGE_PROCESS"])
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    batch_process_images(Path(GEOX["IMAGE_CUTTER"]), OUTPUT_DIR)

    # print("抠图并转换为白底图（加水印）")
    # _cutmod.AUTO_CUTOUT   = True
    # _cutmod.WHITE_BG_SKIP = False   # 灰底(240,240,240)会被误判为白底，强制抠图
    # _cutmod.TARGET_SIZE   = 1200
    # _cutmod.batch_process(
    #     str(GEOX["IMAGE_CUTTER"]),
    #     str(GEOX["IMAGE_CUTTER"]),
    #     max_workers=4,
    #     add_watermark=False
    # )

    print("将处理好的图片copy到document目录")
    copy_images(GEOX["IMAGE_CUTTER"],GEOX["IMAGE_DIR"])


    print("将图片merge到一张图片中")
    batch_merge_images(GEOX["IMAGE_CUTTER"],GEOX["MERGED_DIR"], width=750)

    print("按优先级把 IMAGE_PROCESS 里的图片改名为 __1/__2/...")
    rename_by_shot_priority(GEOX["IMAGE_PROCESS"], brand="geox")

    print("导出上传用的 1:1 图片（文件名带 _1x1，下面的 HTML 从这里取图）→ 共享盘 media\\geox\\image_1x1")
    export_1x1_images("geox")

    print("生成产品详情卡HTML（用 media 的 1:1 图）")
    generate_html_from_codes_files("GEOX",code_file_path,media_aspect="1x1")
    generate_first_page_from_codes_files("GEOX",code_file_path,media_aspect="1x1")

    print("生成产品详情卡图片，裁边后直接存 → 共享盘 media\\geox\\description")
    convert_html_to_images(GEOX["HTML_DIR_DES"], GEOX["HTML_IMAGE_DES"],"",6)
    trim_pages_to_media("geox", "description")

    print("生成产品首页图片，裁边后直接存 → 共享盘 media\\geox\\first_page")
    convert_html_to_images(GEOX["HTML_DIR_FIRST_PAGE"], GEOX["HTML_IMAGE_FIRST_PAGE"],"",6)
    trim_pages_to_media("geox", "first_page")

    print("导出合并图 → 共享盘 media\\geox\\merged")
    export_page_images("geox")

    print("生成主图视频（1:1，字幕用商品文案）→ 共享盘 media\\geox\\video_1x1")
    generate_videos_for_codes_file("geox", code_file_path)

    print("生成 3:4 图片（裁掉空边）→ 共享盘 media\\geox\\image_3x4，以及 3:4 视频 → media\\geox\\video_3x4")
    generate_3x4_for_codes_file("geox", code_file_path)


if __name__ == "__main__":
    main()
