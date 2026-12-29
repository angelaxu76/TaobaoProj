from helper.image.image_antifingerprint import batch_process_images
from brands.ecco.helpers_local.image_max_cutter import process_images_in_folder
from helper.image.merge_product_images import batch_merge_images
from common.publication.generate_html import generate_html_from_codes_files
from common.publication.generate_html_FristPage import generate_first_page_from_codes_files
from helper.html.html_to_png_multithread import convert_html_to_images
from ops.image_rename.rename_by_shot_priority import rename_by_shot_priority
from common.media.pending import prepare_pending
from common.media.pages import export_page_images, trim_pages_to_media
from ops.creative.run_generate_video import export_1x1_images, generate_3x4_for_codes_file, generate_videos_for_codes_file
from ops.creative.run_collect_media import collect_media
from brands.birkenstock.download_product_images import download_images_by_code_file
from config import BIRKENSTOCK


def main():
    all_codes_file = str(BIRKENSTOCK["OUTPUT_DIR"] / "publication_codes.txt")

    print("检查共享盘 media\\birkenstock：图片、视频（1:1 + 3:4）和首页/详情页/合并图都已存在的商品跳过")
    pending_file = prepare_pending("birkenstock", all_codes_file)
    if pending_file:
        process_images(pending_file)
    else:
        print("✅ 本批商品的图片和视频都已存在，不用下载和处理")

    print("把本批全部商品（含跳过的）的图片和视频汇总 → 共享盘 media\\_upload\\{时间}_birkenstock")
    collect_media(all_codes_file, brand="birkenstock", batch_name="birkenstock")


def process_images(code_file_path):
    """下载并处理 code_file_path 里的商品（只含 media 里缺成品的）。"""
    print("下载指定商品编码的的图片")
    download_images_by_code_file(code_file_path)

    print("最大化裁剪，转JPG")
    process_images_in_folder(BIRKENSTOCK["IMAGE_DOWNLOAD"], BIRKENSTOCK["IMAGE_CUTTER"])

    print("图片抖动，水平翻转")
    batch_process_images(BIRKENSTOCK["IMAGE_CUTTER"], BIRKENSTOCK["IMAGE_PROCESS"], flip=True)


    print("将图片merge到一张图片中")
    batch_merge_images(BIRKENSTOCK["IMAGE_PROCESS"],BIRKENSTOCK["MERGED_DIR"], width=750)

    print("按优先级把 IMAGE_PROCESS 里的图片改名为 __1/__2/...")
    rename_by_shot_priority(BIRKENSTOCK["IMAGE_PROCESS"], brand="birkenstock")

    print("导出上传用的 1:1 图片（文件名带 _1x1，下面的 HTML 从这里取图）→ 共享盘 media\\birkenstock\\image_1x1")
    export_1x1_images("birkenstock")

    print("生成产品详情卡HTML（用 media 的 1:1 图）")
    generate_html_from_codes_files("birkenstock",code_file_path,media_aspect="1x1")
    generate_first_page_from_codes_files("birkenstock",code_file_path,media_aspect="1x1")

    print("生成产品详情卡图片，裁边后直接存 → 共享盘 media\\birkenstock\\description")
    convert_html_to_images(BIRKENSTOCK["HTML_DIR_DES"], BIRKENSTOCK["HTML_IMAGE_DES"],"",6)
    trim_pages_to_media("birkenstock", "description")

    print("生成产品首页图片，裁边后直接存 → 共享盘 media\\birkenstock\\first_page")
    convert_html_to_images(BIRKENSTOCK["HTML_DIR_FIRST_PAGE"], BIRKENSTOCK["HTML_IMAGE_FIRST_PAGE"],"",6)
    trim_pages_to_media("birkenstock", "first_page")

    print("导出合并图 → 共享盘 media\\birkenstock\\merged")
    export_page_images("birkenstock")

    print("生成主图视频（1:1，字幕用商品文案）→ 共享盘 media\\birkenstock\\video_1x1")
    generate_videos_for_codes_file("birkenstock", code_file_path)

    print("生成 3:4 图片（裁掉空边）→ 共享盘 media\\birkenstock\\image_3x4，以及 3:4 视频 → media\\birkenstock\\video_3x4")
    generate_3x4_for_codes_file("birkenstock", code_file_path)


if __name__ == "__main__":
    main()
