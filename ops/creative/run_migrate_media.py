r"""
一次性迁移：把旧位置的上传图片/视频搬到共享盘 media\{品牌}\（结构见 common/media/media_paths.py）。

旧位置（各品牌本机目录）                               → 新位置
  D:\TB\Products\{品牌}\publication\image_1x1\*_1x1.jpg    → media\{品牌}\image_1x1\
  D:\TB\Products\{品牌}\publication\image_3x4\*_3x4.jpg    → media\{品牌}\image_3x4\
  D:\TB\Products\{品牌}\document\video\*_video_1x1.mp4     → media\{品牌}\video_1x1\
      （更早的无后缀 {编码}_video.mp4 顺便改名为 {编码}_video_1x1.mp4）
  D:\TB\Products\{品牌}\document\video_3x4\*_video_3x4.mp4 → media\{品牌}\video_3x4\
  上面两个视频目录里的 视频清单_*.xlsx                      → media\{品牌}\manifest\
  品牌配置 HTML_CUTTER_FIRST_PAGE\*_First.png               → media\{品牌}\first_page\
  品牌配置 HTML_CUTTER_DES\*_Details.png                    → media\{品牌}\description\
  品牌配置 MERGED_DIR\*_merged.jpg                          → media\{品牌}\merged\
新位置已有同名同大小的文件跳过；首页/详情页/合并图在新位置的版本更新时也跳过。默认先 DRY_RUN 只打印统计，确认后改 False 再跑。

运行：python -m ops.creative.run_migrate_media
"""
import re
import shutil
from collections import Counter
from pathlib import Path

from common.media.media_paths import PAGE_SETS, manifest_dir, media_dir, page_dir
from common.media.pages import PAGE_SOURCES
from config import BRAND_CONFIG

# ==== 参数 ====
BRANDS: list[str] | None = None      # None = 全部品牌
DRY_RUN = True                       # True = 只统计不动文件
MOVE = False                         # True = 移动（旧目录清空）；False = 复制（旧文件保留，确认无误后自己删）
# ==============

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
_IMG_RE = re.compile(r"__\d{1,2}_(1x1|3x4|16x9)$", re.I)
_VID_RE = re.compile(r"_video_(1x1|3x4|16x9)$", re.I)


def old_dirs(brand: str) -> list[tuple[Path, str]]:
    """(旧目录, 无后缀视频默认画幅)"""
    cfg = BRAND_CONFIG[brand]
    dirs = []
    if cfg.get("IMAGE_PROCESS"):
        pub = Path(cfg["IMAGE_PROCESS"]).parent
        dirs += [(pub / "image_1x1", "1x1"), (pub / "image_3x4", "3x4")]
    if cfg.get("BASE"):
        doc = Path(cfg["BASE"]) / "document"
        dirs += [(doc / "video", "1x1"), (doc / "video_3x4", "3x4"), (doc / "video_16x9", "16x9")]
    return dirs


def target(brand: str, f: Path, default_aspect: str) -> Path | None:
    ext = f.suffix.lower()
    if ext in IMAGE_EXTS and (m := _IMG_RE.search(f.stem)):
        return media_dir(brand, "image", m.group(1).lower()) / f.name
    if ext == ".mp4":
        if m := _VID_RE.search(f.stem):
            return media_dir(brand, "video", m.group(1).lower()) / f.name
        if f.stem.endswith("_video"):                           # 旧名，按所在目录补画幅后缀
            return media_dir(brand, "video", default_aspect) / f"{f.stem}_{default_aspect}.mp4"
    if ext == ".xlsx" and f.name.startswith("视频清单"):
        return manifest_dir(brand) / f.name
    return None


def _transfer(f: Path, dst: Path) -> None:
    if DRY_RUN:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    (shutil.move if MOVE else shutil.copy2)(str(f), str(dst))


def migrate_pages(brand: str, stat: Counter) -> None:
    """首页图 / 详情页图 / 合并图。"""
    for page, key in PAGE_SOURCES.items():
        folder = BRAND_CONFIG[brand].get(key)
        if not folder or not Path(folder).is_dir():
            continue
        tail = f"_{PAGE_SETS[page]}".lower()
        for f in sorted(Path(folder).iterdir()):
            if not f.is_file():
                continue
            if f.suffix.lower() not in IMAGE_EXTS or not f.stem.lower().endswith(tail):
                stat["跳过(不认识)"] += 1
                continue
            dst = page_dir(brand, page) / f.name
            if dst.exists() and (dst.stat().st_size == f.stat().st_size
                                 or dst.stat().st_mtime >= f.stat().st_mtime):
                stat["已存在"] += 1
                continue
            stat[page] += 1
            _transfer(f, dst)


def migrate_brand(brand: str) -> Counter:
    stat = Counter()
    migrate_pages(brand, stat)
    for folder, aspect in old_dirs(brand):
        if not folder.is_dir():
            continue
        for f in sorted(folder.iterdir()):
            if not f.is_file():
                continue
            dst = target(brand, f, aspect)
            if dst is None:
                stat["跳过(不认识)"] += 1
                continue
            if dst.exists() and dst.stat().st_size == f.stat().st_size:
                stat["已存在"] += 1
                continue
            stat[dst.parent.name] += 1
            _transfer(f, dst)
    return stat


def main():
    print(f"{'【试运行，不动文件】' if DRY_RUN else ('【移动】' if MOVE else '【复制】')}")
    for brand in BRANDS or sorted(BRAND_CONFIG):
        stat = migrate_brand(brand.lower())
        if stat:
            print(f"[{brand}] " + "，".join(f"{k} {v}" for k, v in stat.items()))
    print(f"新位置：{media_dir('x', 'image').parents[1]}")
    if DRY_RUN:
        print("确认无误后把 DRY_RUN 改成 False 再运行。")


if __name__ == "__main__":
    main()
