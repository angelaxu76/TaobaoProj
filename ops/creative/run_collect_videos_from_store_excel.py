r"""
按淘宝店铺导出的商品 Excel，把各品牌 1:1 主图视频集中复制到一个目录，供上传。

输入 EXCEL_FILE（如桌面「英国伦敦代购.xlsx」）：列「商品ID」「商家编码」「宝贝标题」，表头前有空行也可以。
  商家编码 = 视频文件名开头：media\{品牌}\video_1x1\{商家编码}_video_1x1.mp4
  品牌从宝贝标题识别（cfg/brand_strategy.py 的 BRAND_NAME_MAP）；标题里没有品牌的，在所有品牌目录里按编码找。

输出（OUTPUT_DIR 为 None 时）：media\_upload\{日期时间}_{Excel文件名}_video_{画幅}\
  视频平铺在这一层（文件名不变）；总数超过 GROUP_SIZE 时按 Excel 顺序分到子目录 01\ 02\ ...，每个最多 GROUP_SIZE 个
  另有 视频汇总清单.xlsx（每个商品一行，没有视频的排在最前）

运行：python -m ops.creative.run_collect_videos_from_store_excel [Excel路径]
"""
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

from common.media.media_paths import UPLOAD_DIR, list_media_brands, norm_aspect, scan_media
from config import BRAND_NAME_MAP

# ==== 参数 ====
EXCEL_FILE = Path.home() / "Desktop" / "英国伦敦代购.xlsx"
ASPECT = "1x1"                       # "1x1" 或 "3x4"
OUTPUT_DIR: Path | None = None       # None = media\_upload\{日期时间}_{Excel文件名}_video_{画幅}
GROUP_SIZE = 1000                    # 每个子目录最多放几个视频；0 = 不分组，全部放一层
DRY_RUN = False                      # True = 只统计，不复制
# ==============

COL_ID, COL_CODE, COL_TITLE = "商品ID", "商家编码", "宝贝标题"
BRAND_DIR_ALIAS = {"ms": "marksandspencer"}      # BRAND_NAME_MAP 的 key → media 下的品牌目录名


def read_store_excel(path: Path) -> pd.DataFrame:
    """自动找表头行（前 10 行内含「商家编码」的那行）；全部按文本读，保留编码前导 0。"""
    raw = pd.read_excel(path, header=None, dtype=str).fillna("")
    raw = raw.apply(lambda col: col.str.strip())
    for i in range(min(10, len(raw))):
        header = raw.iloc[i].tolist()
        if COL_CODE in header and COL_TITLE in header:
            df = raw.iloc[i + 1:].copy()
            df.columns = header
            if COL_ID not in header:
                df[COL_ID] = ""
            df = df[[COL_ID, COL_CODE, COL_TITLE]]
            return df[(df != "").any(axis=1)].reset_index(drop=True)
    raise ValueError(f"❌ {path} 前 10 行里找不到「{COL_CODE}」「{COL_TITLE}」表头")


def _brand_patterns() -> list[tuple[str, re.Pattern]]:
    out = []
    for key, names in BRAND_NAME_MAP.items():
        for name in {n.replace(" ", "") for n in names if n}:
            # 前后不能紧挨英文字母，避免 COS 命中 COSY 之类
            out.append((BRAND_DIR_ALIAS.get(key, key),
                        re.compile(rf"(?<![a-z]){re.escape(name)}(?![a-z])", re.I)))
    return out


def detect_brand(title: str, patterns: list[tuple[str, re.Pattern]]) -> str | None:
    """标题里最靠前的品牌名；没有返回 None。"""
    hits = [(m.start(), brand) for brand, pat in patterns
            for text in (title, title.replace(" ", "")) if (m := pat.search(text))]
    return min(hits)[1] if hits else None


def collect_videos(excel_file, aspect: str = "1x1", output_dir: Path | None = None,
                   dry_run: bool = False, group_size: int = 0) -> pd.DataFrame:
    if group_size < 0:
        raise ValueError(f"❌ GROUP_SIZE 不能是负数：{group_size}")
    excel_file, aspect = Path(excel_file), norm_aspect(aspect)
    items = read_store_excel(excel_file)
    all_brands = list_media_brands()
    if not all_brands:
        raise FileNotFoundError(f"❌ 访问不到 media 目录：{UPLOAD_DIR.parent}")
    out_dir = Path(output_dir) if output_dir else (
        UPLOAD_DIR / f"{datetime.now():%Y%m%d_%H%M}_{excel_file.stem}_video_{aspect}")
    print(f"📋 {len(items)} 个商品 → {out_dir}")

    videos = {b: scan_media(b, "video", aspect) for b in all_brands}      # 每个品牌目录只列一次
    patterns = _brand_patterns()
    rows, to_copy = [], {}
    for item_id, code, title in items.itertuples(index=False):
        brand = detect_brand(title, patterns)
        hits = [(b, f) for b in ([brand] if brand else all_brands)
                for f in videos.get(b, {}).get(code.upper(), [])] if code else []
        if hits:
            brand, status = hits[0][0], "有视频"
            for _, f in hits:
                to_copy[f.name.lower()] = f
        elif not code:
            status = "没有商家编码"
        else:
            status = "没有视频" if brand else "没有视频（标题未识别出品牌）"
        rows.append({"品牌": brand or "", COL_ID: item_id, COL_CODE: code, COL_TITLE: title,
                     "状态": status, "视频文件": "、".join(f.name for _, f in hits)})

    # 文件名 → 子目录名（"" = 不分组）
    split = bool(group_size) and len(to_copy) > group_size
    n_groups = (len(to_copy) - 1) // group_size + 1 if split else 1
    width = max(2, len(str(n_groups)))
    folder_of = {name: f"{i // group_size + 1:0{width}d}" if split else "" for i, name in enumerate(to_copy)}
    for row in rows:
        names = [n for n in row["视频文件"].split("、") if n]
        row["子目录"] = "、".join(dict.fromkeys(folder_of[n.lower()] for n in names))

    df = pd.DataFrame(rows, columns=["品牌", COL_ID, COL_CODE, COL_TITLE, "状态", "子目录", "视频文件"])
    df = df.sort_values("状态", key=lambda s: s == "有视频", kind="stable")
    print(pd.crosstab(df["品牌"].replace("", "未识别"), df["状态"]).to_string())
    if split:
        print(f"📂 分成 {n_groups} 个子目录，每个最多 {group_size} 个")
    if dry_run:
        print(f"🔎 DRY_RUN：可复制 {len(to_copy)} 个视频，"
              f"共 {sum(f.stat().st_size for f in to_copy.values()) / 1024 ** 2:.0f} MB")
        return df

    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_excel(out_dir / "视频汇总清单.xlsx", index=False)
    for folder in set(folder_of.values()):
        (out_dir / folder).mkdir(exist_ok=True)
    for n, (name, f) in enumerate(to_copy.items(), 1):
        shutil.copy2(f, out_dir / folder_of[name] / f.name)
        if n % 100 == 0:
            print(f"  已复制 {n}/{len(to_copy)}")
    print(f"✅ 已复制 {len(to_copy)} 个视频，{(df['状态'] != '有视频').sum()} 个商品没有视频（见 视频汇总清单.xlsx）")
    print(f"📁 {out_dir}")
    return df


def main():
    excel = Path(sys.argv[1]) if len(sys.argv) > 1 else EXCEL_FILE
    collect_videos(excel, aspect=ASPECT, output_dir=OUTPUT_DIR, dry_run=DRY_RUN,
                   group_size=GROUP_SIZE)


if __name__ == "__main__":
    main()
