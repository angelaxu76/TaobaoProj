from config import CAMPER
from pathlib import Path
from brands.camper.download_product_images import download_images_from_codes
from brands.camper.helpers_local.image_defender_with_flip import batch_process_images
from brands.camper.helpers_local.ResizeImage import expand_images_in_folder
from common.publication.generate_html import generate_html_from_codes_files
from common.publication.generate_html_FristPage import generate_first_page_from_codes_files
from helper.image.merge_product_images import batch_merge_images
from helper.html.html_to_png_multithread import convert_html_to_images
from ops.image_rename.rename_by_shot_priority import rename_by_shot_priority
from common.media.pending import prepare_pending
from common.media.pages import export_page_images, trim_pages_to_media
from ops.creative.run_generate_video import export_1x1_images, generate_3x4_for_codes_file, generate_videos_for_codes_file
from ops.creative.run_collect_media import collect_media


def main():
    all_codes_file = r"D:\TB\Products\camper\repulibcation\publication_codes.txt"

    print("检查共享盘 media\\camper：图片、视频（1:1 + 3:4）和首页/详情页/合并图都已存在的商品跳过")
    pending_file = prepare_pending("camper", all_codes_file)
    if pending_file:
        process_images(pending_file)
    else:
        print("✅ 本批商品的图片和视频都已存在，不用下载和处理")

    print("把本批全部商品（含跳过的）的图片和视频汇总 → 共享盘 media\\_upload\\{时间}_camper")
    collect_media(all_codes_file, brand="camper", batch_name="camper")


def process_images(code_file_path):
    """下载并处理 code_file_path 里的商品（只含 media 里缺成品的）。"""
    print("下载product_link中包含商品编码URL的图片")
    # download_camper_images()

    print("检查哪些图片缺少，TXT中编码但图片文件夹中没有图片")
    # check_missing_images("camper")


    print("下载指定商品编码的的图片")
    download_images_from_codes(code_file_path)

    # 顺序与 ECCO 一致：先方形化（DOWNLOAD → CUTTER），再抖动+翻转（CUTTER → PROCESS），
    # 这样 IMAGE_PROCESS 就是最终可用的方图（详情页 HTML、主图视频都读这个目录）。
    print("将图片变成正方形（白底补边）")
    expand_images_in_folder(CAMPER["IMAGE_DOWNLOAD"], CAMPER["IMAGE_CUTTER"])

    print("图抖动加上水平翻转")
    OUTPUT_DIR = Path(CAMPER["IMAGE_PROCESS"])
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    batch_process_images(Path(CAMPER["IMAGE_CUTTER"]), OUTPUT_DIR)

    print("将图片merge到一张图片中")
    batch_merge_images(CAMPER["IMAGE_CUTTER"],CAMPER["MERGED_DIR"], width=750)

    print("按优先级把 IMAGE_PROCESS 里的图片改名为 __1/__2/...")
    rename_by_shot_priority(CAMPER["IMAGE_PROCESS"], brand="camper")

    print("导出上传用的 1:1 图片（文件名带 _1x1，下面的 HTML 从这里取图）→ 共享盘 media\\camper\\image_1x1")
    export_1x1_images("camper")

    print("生成产品详情卡HTML（用 media 的 1:1 图）")
    generate_html_from_codes_files("camper",code_file_path,max_workers=2,media_aspect="1x1")
    generate_first_page_from_codes_files("camper",code_file_path,media_aspect="1x1")

    print("生成产品详情卡图片，裁边后直接存 → 共享盘 media\\camper\\description")
    convert_html_to_images(CAMPER["HTML_DIR_DES"], CAMPER["HTML_IMAGE_DES"],"",6)
    trim_pages_to_media("camper", "description")

    print("生成产品首页图片，裁边后直接存 → 共享盘 media\\camper\\first_page")
    convert_html_to_images(CAMPER["HTML_DIR_FIRST_PAGE"], CAMPER["HTML_IMAGE_FIRST_PAGE"],"",6)
    trim_pages_to_media("camper", "first_page")

    # print("导出发布商品的价格")
    code_missing_path = r"D:\TB\Products\camper\repulibcation\publication_codes_missing.txt"


    # export_channel_price_excel_from_txt("camper",code_file_path)
    # code_missing_path = r"D:\TB\Products\camper\repulibcation\publication_codes_missing.txt"
    # export_channel_price_excel_from_channel_ids("camper",code_missing_path)

    print("导出合并图 → 共享盘 media\\camper\\merged")
    export_page_images("camper")

    print("生成主图视频（1:1，字幕用商品文案）→ 共享盘 media\\camper\\video_1x1")
    generate_videos_for_codes_file("camper", code_file_path)

    print("生成 3:4 图片（裁掉空边）→ 共享盘 media\\camper\\image_3x4，以及 3:4 视频 → media\\camper\\video_3x4")
    generate_3x4_for_codes_file("camper", code_file_path)


if __name__ == "__main__":
    main()
