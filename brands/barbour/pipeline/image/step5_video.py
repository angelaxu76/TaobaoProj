# -*- coding: utf-8 -*-
"""
Barbour 图片流水线 step5：用 step4 改名后的图片生成淘宝主图视频。

图源：linkfox_processed/{code}__1, __2, ...（按序号排，__1 = details，之后是换脸图）
字幕：短标题 → 卖点1 → 卖点2 → 推荐理由（同 ops/creative 文案脚本）
产出：共享盘 media\\barbour\\video_1x1\\{code}_video_1x1.mp4（目录/后缀 = 画幅）
      + media\\barbour\\manifest\\视频清单_barbour_1x1_日期.xlsx（路径见 common/media/media_paths.py）

参数都在 image_session.py 的 step5 段（VIDEO_*）。
需要：pip install imageio-ffmpeg

运行：python brands/barbour/pipeline/image/step5_video.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))  # project root

from brands.barbour.pipeline.image import image_session as S
from brands.barbour.pipeline.image._common import banner, list_images


def main() -> None:
    from creative.copywriting.copy_excel import read_copy_excel
    from creative.video.service import make_videos, style_with
    from ops.creative.run_generate_copy_excel import read_codes

    if not list_images(S.IMAGE_PROCESS):
        sys.exit(f"[停止] linkfox_processed 为空，先跑 step4：{S.IMAGE_PROCESS}")
    if not any("__" in p.stem for p in list_images(S.IMAGE_PROCESS)):
        print("[提示] linkfox_processed 还没改名为 {code}__N，视频图片顺序可能不对（先跑 step4 的 RUN_RENAME）")

    codes = None
    if S.VIDEO_ONLY_CODES_EXCEL:
        codes = read_codes(S.CODES_EXCEL)
        print(f"本批编码：{len(codes)} 个（{S.CODES_EXCEL.name}）")

    banner("生成主图视频")
    make_videos(
        ["barbour"],
        codes=codes,
        style=style_with(duration=S.VIDEO_DURATION, music=S.VIDEO_MUSIC, aspect=S.VIDEO_ASPECT),
        copy_mode=S.VIDEO_COPY_MODE,
        reuse=read_copy_excel(S.VIDEO_REUSE_EXCEL) if S.VIDEO_REUSE_EXCEL else None,
        limit=S.VIDEO_LIMIT,
        workers=S.VIDEO_WORKERS,
        overwrite=S.VIDEO_OVERWRITE,
        tag_aspect=True,                 # 文件名带 _1x1 等画幅后缀，和其它品牌一致（汇总上传脚本按此查找）
    )


if __name__ == "__main__":
    main()
