from helper.image.image_antifingerprint import batch_process_images
from brands.ecco.helpers_local.image_max_cutter import batch_convert_webp_to_jpg,process_images_in_folder
from helper.image.merge_product_images import batch_merge_images
from common.publication.generate_html import generate_html_from_codes_files
from common.publication.generate_html_FristPage import generate_first_page_from_codes_files
from helper.html.html_to_png_multithread import convert_html_to_images
from helper.image.trim_sides_batch import trim_sides_batch
from ops.image_rename.rename_by_shot_priority import rename_by_shot_priority
from ops.creative.run_generate_video import export_1x1_images, generate_3x4_for_codes_file, generate_videos_for_codes_file
from brands.ecco.download_product_images_v2 import download_images_by_code_file
from config import ECCO


def main():
    code_file_path = r"D:\TB\Products\ecco\repulibcation\publication_codes.txt"

    print("下载指定商品编码的的图片")
    download_images_by_code_file(code_file_path)

    print("最大化裁剪，转JPG")
    process_images_in_folder(ECCO["IMAGE_DOWNLOAD"], ECCO["IMAGE_CUTTER"])

    batch_convert_webp_to_jpg(ECCO["IMAGE_DOWNLOAD"], ECCO["IMAGE_PROCESS"])

    print("图片抖动，水平翻转")
    batch_process_images(ECCO["IMAGE_CUTTER"], ECCO["IMAGE_PROCESS"], flip=True)


    print("将图片merge到一张图片中")
    batch_merge_images(ECCO["IMAGE_PROCESS"],ECCO["MERGED_DIR"], width=750)

    print("按优先级把 IMAGE_PROCESS 里的图片改名为 __1/__2/...")
    rename_by_shot_priority(ECCO["IMAGE_PROCESS"], brand="ecco")

    print("生成产品详情卡HTML")
    generate_html_from_codes_files("ecco",code_file_path)
    generate_first_page_from_codes_files("ecco",code_file_path)

    print("生成产品详情卡图片")
    convert_html_to_images(ECCO["HTML_DIR_DES"], ECCO["HTML_IMAGE_DES"],"",6)
    trim_sides_batch(ECCO["HTML_IMAGE_DES"],ECCO["HTML_CUTTER_DES"])

    print("生成产品首页图片")
    convert_html_to_images(ECCO["HTML_DIR_FIRST_PAGE"], ECCO["HTML_IMAGE_FIRST_PAGE"],"",6)
    trim_sides_batch(ECCO["HTML_IMAGE_FIRST_PAGE"],ECCO["HTML_CUTTER_FIRST_PAGE"])

    print("导出上传用的 1:1 图片（文件名带 _1x1）→ publication\\image_1x1")
    export_1x1_images("ecco")

    print("生成主图视频（1:1，字幕用商品文案）→ D:\\TB\\Products\\ecco\\document\\video")
    generate_videos_for_codes_file("ecco", code_file_path)

    print("生成 3:4 图片（裁掉空边）→ publication\\image_3x4，以及 3:4 视频 → document\\video_3x4")
    generate_3x4_for_codes_file("ecco", code_file_path)


if __name__ == "__main__":
    main()
