"""
ARKET 图片 + 详情页流水线（与 toast / camper / clarks 一致）

输入：publication_codes_outerwear.txt（prepare_jingya_listing 里 generate_publication_excels_clothing 生成的待发布编码）

步骤（各步骤可独立开关）：
  1. 按编码下载商品图片（官网原图约 2250x3000）→ IMAGE_DOWNLOAD
  2. 防指纹扰动（微旋转/裁剪/噪点）       → IMAGE_PROCESS（长方形，供 HTML 使用）
  3. 做成正方形                           → IMAGE_CUTTER（正方形，供上架主图使用）
       LaMa 按背景自然扩展（默认）/ 精确抠图 + 白底（AUTO_CUTOUT）/ 补纯色（LAMA_EXTEND=False）
       LaMa 模式同时生成同名白底备选图     → IMAGE_CUTTER_WHITE（WHITE_BACKUP）
  4. 正方形图复制到 document 长期图库     → IMAGE_DIR（发布 Excel 从这里取图）
  5. 抖动后的长方形图合并（不用等人工筛选）→ MERGED_DIR
  6. 按优先级把 IMAGE_PROCESS 改名为 __1/__2/...（供选图用）
  7. 先把长方形图导出成 3:4 → media\\arket\\image_3x4，再用它生成详情卡 + 首页 HTML → HTML_DIR_DES / HTML_DIR_FIRST_PAGE
  8. 详情 HTML → 图片 → 裁边              → HTML_IMAGE_DES（本地临时）→ media\\arket\\description
  9. 首页 HTML → 图片 → 裁边              → HTML_IMAGE_FIRST_PAGE（本地临时）→ media\\arket\\first_page
 10. 生成尺码表（json + html，已有的跳过）→ SIZE_CHART_DIR（publication/size）
 11. 尺码表 html → 图片（已有图片的跳过） → SIZE_CHART_IMAGE_DIR（publication/size_image）
 12. 上传用 1:1 图片：IMAGE_CUTTER 正方形图  → 共享盘 media\\arket\\image_1x1（{编码}__N_1x1.jpg）
 13. 1:1 主图视频（字幕用商品文案）：IMAGE_CUTTER → media\\arket\\video_1x1
 14. 3:4 图片 + 3:4 视频：IMAGE_PROCESS 长方形图 → media\\arket\\image_3x4 / video_3x4
     （与 camper 等鞋类一致；区别是鞋类的 IMAGE_PROCESS 本身就是方图，服装的方图在 IMAGE_CUTTER）
 15. 合并图                               → media\\arket\\merged
     12~14 放在最后：在 IMAGE_CUTTER 里手动替换 LaMa 错图后，只开 12~14 重跑即可

ARKET 商品没有视频。
替换 LaMa 补错的图：在 IMAGE_CUTTER 里手动删掉错图，运行 tool_fill_white_squares.py 补上同名白底图
（之后不要再开 RUN_3_SQUARE，否则替换的图会被重新生成覆盖）。
"""
from PIL import Image

from config import ARKET
from brands.arket.arket_api import close_browser
from brands.arket.download_product_images import download_images_from_codes
from brands.arket.fetch_size_charts import arket_fetch_size_charts
from brands.arket.pipeline.tool_sizechart_to_image import arket_sizechart_to_image
from common.publication.generate_html import generate_html_from_codes_files
from common.publication.generate_html_FristPage import generate_first_page_from_codes_files
from helper.image.image_antifingerprint import batch_process_images, perturb_without_border
from helper.image.expand_square_lama import batch_expand_square
from helper.image.expand_to_square import process_folder as expand_images_to_square
import helper.image.cut_square_white_watermark as cutout
from helper.image.copy_images import copy_images
from helper.image.merge_product_images import batch_merge_images
from helper.html.html_to_png_multithread import convert_html_to_images
from ops.image_rename.rename_by_shot_priority import rename_by_shot_priority
from common.media.pages import export_page_images, trim_pages_to_media
from ops.creative.run_generate_video import export_1x1_images, export_3x4_images, generate_3x4_for_codes_file, generate_videos_for_codes_file

# ── 步骤开关 ──────────────────────────────────────────────────────
RUN_1_DOWNLOAD     = True
RUN_2_PROCESS      = True
RUN_3_SQUARE       = True
RUN_4_COPY_DOC     = True
RUN_5_MERGE        = True
RUN_6_RENAME       = True
RUN_7_HTML         = True
RUN_8_RENDER_DES   = True
RUN_9_RENDER_FIRST = True
RUN_10_SIZE_CHART  = True
RUN_11_SIZE_IMAGE  = True
RUN_12_MEDIA_1X1   = True
RUN_13_VIDEO_1X1   = True
RUN_14_MEDIA_3X4   = True
RUN_15_MEDIA_PAGES = True

# ── 参数 ──────────────────────────────────────────────────────────
CODE_FILE = ARKET["OUTPUT_DIR"] / "publication_codes_outerwear.txt"
FLIP = False          # 服装图有文字/印花，默认不水平翻转
AUTO_CUTOUT = False   # True = rembg 精确抠图后放白底正方形；False = 不抠图，保留原背景（方式见 LAMA_EXTEND）
LAMA_EXTEND = True    # AUTO_CUTOUT=False 时：True = LaMa 按背景自然补成正方形；False = 两侧补纯色
WHITE_BACKUP = True   # LaMa 模式下同时生成白底备选图到 IMAGE_CUTTER_WHITE，用来替换 LaMa 补错的图
LAMA_WORK_SIZE = 768  # LaMa 推理边长：越小越快，主体贴边处越糊（512 明显发糊，不建议更低）
LAMA_WORKERS = 3      # LaMa 同时处理的图片数，每多一张约多占 2.5GB 内存
SQUARE_SIZE = 1500    # 抠图 / LaMa 输出边长（px），与 toast / barbour 一致
CUTOUT_WORKERS = 2    # birefnet 推理 CPU 密集，建议 ≤ 4
SQUARE_FILL = (255, 255, 255)   # 补纯色时的填充色（白底备选图也用它）
SQUARE_QUALITY = 90
HTML_WORKERS = 6      # HTML → 图片渲染并发线程数


def _finish_lama_square(img: Image.Image) -> Image.Image:
    return perturb_without_border(img).resize((SQUARE_SIZE, SQUARE_SIZE), Image.LANCZOS)


def main():
    code_file_path = str(CODE_FILE)

    if RUN_1_DOWNLOAD:
        print("下载指定商品编码的图片")
        download_images_from_codes(code_file_path)

    if RUN_2_PROCESS:
        print("图片防指纹扰动")
        batch_process_images(ARKET["IMAGE_DOWNLOAD"], ARKET["IMAGE_PROCESS"], flip=FLIP)

    if RUN_3_SQUARE:
        if AUTO_CUTOUT:
            print("精确抠图 + 白底正方形")
            # 防指纹步骤加了白边，白底检测会误判成已是白底而跳过抠图，必须关闭
            cutout.WHITE_BG_SKIP = False
            cutout.TARGET_SIZE = SQUARE_SIZE
            # 模块里的水印文字是 M&S 的，arket 不能加
            cutout.batch_process(ARKET["IMAGE_PROCESS"], ARKET["IMAGE_CUTTER"],
                                 max_workers=CUTOUT_WORKERS, add_watermark=False)
        elif LAMA_EXTEND:
            print("LaMa 按背景自然扩展成正方形")
            # 输入用下载原图：IMAGE_PROCESS 带防指纹加的白边，白边会被延伸出去；防指纹放到扩展之后
            batch_expand_square(ARKET["IMAGE_DOWNLOAD"], ARKET["IMAGE_CUTTER"],
                                work_size=LAMA_WORK_SIZE, quality=SQUARE_QUALITY,
                                post_process=_finish_lama_square, max_workers=LAMA_WORKERS)
            if WHITE_BACKUP:
                print("生成白底备选图（与 LaMa 图同名）")
                # 同样从下载原图生成：IMAGE_PROCESS 第 6 步会改名，文件名就对不上了；防指纹放在补边前，白边才是纯白
                expand_images_to_square(ARKET["IMAGE_DOWNLOAD"], ARKET["IMAGE_CUTTER_WHITE"],
                                        fill_color=SQUARE_FILL, quality=SQUARE_QUALITY,
                                        pre_process=perturb_without_border, target_size=SQUARE_SIZE)
        else:
            print("将图片扩展成正方形（纯色填充，不裁切）")
            expand_images_to_square(ARKET["IMAGE_PROCESS"], ARKET["IMAGE_CUTTER"],
                                    fill_color=SQUARE_FILL, quality=SQUARE_QUALITY)

    if RUN_4_COPY_DOC:
        print("将正方形图片copy到document目录")
        copy_images(ARKET["IMAGE_CUTTER"], ARKET["IMAGE_DIR"])

    if RUN_5_MERGE:
        print("将图片merge到一张图片中")
        batch_merge_images(ARKET["IMAGE_PROCESS"], ARKET["MERGED_DIR"], width=750, keep_aspect=True)

    if RUN_6_RENAME:
        print("按优先级把 IMAGE_PROCESS 里的图片改名为 __1/__2/...")
        rename_by_shot_priority(ARKET["IMAGE_PROCESS"], brand="arket")

    if RUN_7_HTML or RUN_14_MEDIA_3X4:
        print("导出 3:4 图片（IMAGE_PROCESS 长方形图）→ 共享盘 media\\arket\\image_3x4，HTML 和 3:4 视频从这里取图")
        export_3x4_images("arket")

    if RUN_7_HTML:
        print("生成产品详情卡HTML（用 media 的 3:4 图）")
        generate_html_from_codes_files("arket", code_file_path, max_workers=2, media_aspect="3x4")
        generate_first_page_from_codes_files("arket", code_file_path, media_aspect="3x4")

    if RUN_8_RENDER_DES:
        print("生成产品详情卡图片，裁边后直接存 → 共享盘 media\\arket\\description")
        convert_html_to_images(ARKET["HTML_DIR_DES"], ARKET["HTML_IMAGE_DES"], "", HTML_WORKERS)
        trim_pages_to_media("arket", "description")

    if RUN_9_RENDER_FIRST:
        print("生成产品首页图片，裁边后直接存 → 共享盘 media\\arket\\first_page")
        convert_html_to_images(ARKET["HTML_DIR_FIRST_PAGE"], ARKET["HTML_IMAGE_FIRST_PAGE"], "", HTML_WORKERS)
        trim_pages_to_media("arket", "first_page")

    if RUN_10_SIZE_CHART:
        print("生成尺码表 → json + html（已有的跳过）")
        arket_fetch_size_charts(codes_file=CODE_FILE)
        close_browser()

    if RUN_11_SIZE_IMAGE:
        print("尺码表 html → 图片（已有图片的跳过）")
        arket_sizechart_to_image(codes_file=CODE_FILE)

    if RUN_12_MEDIA_1X1:
        print("导出上传用的 1:1 图片（IMAGE_CUTTER 正方形图）→ 共享盘 media\\arket\\image_1x1")
        export_1x1_images("arket", src=ARKET["IMAGE_CUTTER"])

    if RUN_13_VIDEO_1X1:
        print("生成主图视频（1:1，字幕用商品文案）→ 共享盘 media\\arket\\video_1x1")
        generate_videos_for_codes_file("arket", code_file_path, images=ARKET["IMAGE_CUTTER"])

    if RUN_14_MEDIA_3X4:
        print("生成 3:4 视频 → 共享盘 media\\arket\\video_3x4")
        generate_3x4_for_codes_file("arket", code_file_path, export_images=False)

    if RUN_15_MEDIA_PAGES:
        print("导出合并图 → 共享盘 media\\arket\\merged")
        export_page_images("arket")


if __name__ == "__main__":
    main()
