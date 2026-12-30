"""
生成淘宝主图视频（默认 1:1、15 秒），图片来自各品牌 IMAGE_PROCESS 目录（如 D:\\TB\\Products\\ecco\\publication\\image_process）。

画面：每张图缓慢推近/拉远，交叉淡化；字幕依次为 短标题 → 卖点1 → 卖点2 → 推荐理由（同文案脚本）。
输出：共享盘 media\\{品牌}\\（本机 E:\\shared\\GEI_SHARED\\media，VM 内 \\\\vmware-host\\Shared Folders\\shared\\media；
      路径见 common/media/media_paths.py）
        video_1x1\\{商品编码}_video_1x1.mp4（目录和后缀 = 画幅）
        manifest\\视频清单_{品牌}_1x1_日期.xlsx（含渠道产品ID、各店淘宝商品ID，方便上传对应）
      想换位置：在 cfg/brands/{品牌}.py 里加 "VIDEO_DIR": 路径。
运行：python -m ops.creative.run_generate_video
品牌图片流水线（brands/*/pipeline/image_pipeline_runner.py）最后一步会调用 generate_videos_for_codes_file()，
只做本批 publication_codes.txt 里的商品，参数用下面这一份。
图片改名后还会调用 export_1x1_images()，把 image_process 复制一份到
        media\\{品牌}\\image_1x1\\（{商品编码}__1_1x1.jpg，上传图片空间用；
        image_process 本身不改名，详情页/首页 HTML 按 {商品编码}__N 选图）
随后再调用 generate_3x4_for_codes_file()，额外出一套 3:4：
        图片 media\\{品牌}\\image_3x4\\（裁掉空边，{商品编码}__1_3x4.jpg）
        视频 media\\{品牌}\\video_3x4\\（{商品编码}_video_3x4.mp4，清单同样在 manifest\\）
按编码列表把图片和视频汇总到一个目录上传：python -m ops.creative.run_collect_media
旧位置（D:\\TB\\Products\\{品牌}\\publication\\image_1x1 等）的文件用 python -m ops.creative.run_migrate_media 搬过来。
"""
import re
import shutil
from pathlib import Path

from creative.copywriting.copy_excel import read_copy_excel
from creative.video.images import IMAGE_EXTS, image_dir, image_dir_1x1, image_dir_3x4
from creative.video.service import make_videos, style_with
from helper.image.crop_to_3x4 import batch_crop_to_3x4
from ops.creative.run_generate_copy_excel import read_codes

# ==== 参数 ====
BRANDS = ["ecco"]
CODES_EXCEL: Path | None = None        # 只做 Excel 里的商品（列：商品编码 或 渠道产品ID）；None = 图片目录里的全部商品
REUSE_EXCEL: Path | None = None        # 审核修改过的 商品文案_*.xlsx：字幕直接用里面的文案
COPY_MODE = "safe"                     # 没有 REUSE_EXCEL 时现场生成文案：safe = 保守（推荐）；ai = AI 撰写
DURATION = 15                          # 秒，淘宝要求 5~60 秒（超出直接报错）
ASPECT: str | None = None              # 画幅 "16:9" / "1:1" / "3:4"；None = 按品牌配置 VIDEO_ASPECT
                                       # （可在 cfg/brands/{品牌}.py 加 "VIDEO_ASPECT": "3:4" 单独指定；目前都没配 = 全部 1:1）
MUSIC: str | None = r"D:\music"       # 音乐文件太大不进 git，每台机器（含虚拟机）各自放一份到 D:\music
                                       # 背景音乐：文件夹 = 每个视频从里面挑一首（按商品编码固定，重做不变）；
                                       # 单个文件 = 全部用这首；None = 静音。请只放可商用的音乐
LIMIT: int | None = None               # 每个品牌最多做几个，试跑填 3
WORKERS = 8                            # 最多同时渲染几个；内存不够时自动减少（见 creative/video/service.py 的 _fit_workers）
OVERWRITE = False                      # True = 已有视频也重做（改了文案/时长后用）
STORES: list[str] | None = None        # 清单里列哪些店的淘宝商品ID；None = 全部启用的店铺
ZOOM_3X4 = 0.04                        # 3:4 视频推近幅度：图片已裁到只剩 2.5% 边，再大会切到鞋头/鞋跟
# ==============


def read_code_file(path) -> list[str]:
    """publication_codes.txt：一行一个商品编码，空行和 # 开头的行忽略。"""
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    return [s.strip() for s in lines if s.strip() and not s.strip().startswith("#")]


def _media_stem(stem: str) -> str:
    """media 目录要求 {编码}__{序号}：已是双下划线的原样保留，{编码}_{序号} 这种（如 toast 的 IMAGE_CUTTER）补成双下划线。"""
    if "__" in stem:
        return stem
    m = _SINGLE_SEP_RE.match(stem)
    return f"{m.group('code')}__{int(m.group('idx'))}" if m else stem


_SINGLE_SEP_RE = re.compile(r"^(?P<code>.+)_(?P<idx>\d{1,2})$")


def export_1x1_images(brand: str, src: Path | None = None) -> int:
    """给品牌图片流水线用：IMAGE_PROCESS（或 src 指定的方图目录）→ image_1x1，文件名加 _1x1 后缀，上传用。
    需在图片改名之后调用。服装品牌（toast / arket / cos / marksandspencer）的 IMAGE_PROCESS 是长方形图，传 src=IMAGE_CUTTER。"""
    src, dst = image_dir(brand, src), image_dir_1x1(brand)
    files = [f for f in sorted(src.iterdir()) if f.suffix.lower() in IMAGE_EXTS] if src.is_dir() else []
    if not files:
        print(f"⚠️ [{brand}] 没有 1:1 图片可导出：{src}")
        return 0
    dst.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copy2(f, dst / f"{_media_stem(f.stem)}_1x1{f.suffix}")
    print(f"✅ 1:1 图片 {len(files)} 张 → {dst}")
    return len(files)


def generate_videos_for_codes_file(brand: str, code_file, images: Path | None = None) -> list[Path]:
    """给品牌图片流水线用：为 code_file 里的商品生成主图视频（参数同本文件顶部，已存在的视频跳过）。
    images：视频用的图片目录，默认 IMAGE_PROCESS；服装品牌传正方形图目录 IMAGE_CUTTER。"""
    if not Path(code_file).is_file():
        print(f"⚠️ [{brand}] 编码文件不存在，跳过视频：{code_file}")
        return []
    return make_videos(
        [brand],
        codes=read_code_file(code_file),
        style=style_with(duration=DURATION, music=MUSIC, aspect=ASPECT),
        copy_mode=COPY_MODE,
        workers=WORKERS, overwrite=OVERWRITE, stores=STORES, tag_aspect=True,
        image_dirs={brand.lower(): Path(images)} if images else None,
    )


def export_3x4_images(brand: str) -> int:
    """给品牌图片流水线用：IMAGE_PROCESS → 3:4 图片（裁掉空边）→ image_3x4。需在图片改名之后调用。"""
    return batch_crop_to_3x4(image_dir(brand), image_dir_3x4(brand))


def generate_3x4_for_codes_file(brand: str, code_file, export_images: bool = True) -> list[Path]:
    """给品牌图片流水线用：3:4 图片 → 3:4 视频。需在图片改名之后调用。
    export_images=False：前面已调用过 export_3x4_images()（服装品牌，HTML 要用 3:4 图），只做视频。"""
    folder = image_dir_3x4(brand)
    if export_images and not export_3x4_images(brand):
        return []
    if not Path(code_file).is_file():
        print(f"⚠️ [{brand}] 编码文件不存在，跳过 3:4 视频：{code_file}")
        return []
    return make_videos(
        [brand],
        codes=read_code_file(code_file),
        style=style_with(duration=DURATION, music=MUSIC, aspect="3:4", zoom=ZOOM_3X4),
        copy_mode=COPY_MODE,
        workers=WORKERS, overwrite=OVERWRITE, stores=STORES,
        image_dirs={brand.lower(): folder}, tag_aspect=True,
    )


if __name__ == "__main__":
    make_videos(
        BRANDS,
        codes=read_codes(CODES_EXCEL) if CODES_EXCEL else None,
        style=style_with(duration=DURATION, music=MUSIC, aspect=ASPECT),
        copy_mode=COPY_MODE,
        reuse=read_copy_excel(REUSE_EXCEL) if REUSE_EXCEL else None,
        limit=LIMIT, workers=WORKERS, overwrite=OVERWRITE, stores=STORES, tag_aspect=True,
    )
