r"""
按商品编码列表，把共享盘 media\{品牌}\ 下的图片和视频汇总复制到一个目录，供上传淘宝图片空间 / 视频。

编码列表 CODES_FILE：
  .txt   一行一个编码；也可写「品牌,编码」或「品牌<Tab>编码」；空行和 # 开头的行忽略
  .xlsx  列「商品编码」（或 product_code），可选列「品牌」
没写品牌的编码：有 BRAND 就用 BRAND，否则在各品牌目录里找（找到多个品牌会提示，全部复制）。

输出（OUTPUT_DIR 为 None 时）：media\_upload\{日期时间}_{BATCH_NAME}\
  images\  image_1x1\  image_3x4\  first_page\  description\  merged\   图片，整个目录复制到本机上传
  videos\  video_1x1\  video_3x4\                                       视频，在虚拟机里用程序上传
  （按 SETS，文件名不变）
  汇总清单.xlsx    每个编码：品牌、各类文件数、缺什么

运行：python -m ops.creative.run_collect_media
"""
import re
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd

from common.media.media_paths import UPLOAD_DIR, list_media_brands, scan_set
from config import BRAND_CONFIG

# ==== 参数 ====
CODES_FILE = Path(r"D:\TB\Products\camper\repulibcation\publication_codes.txt")
BRAND: str | None = None             # 整批同一品牌就填（如 "camper"），不填 = 自动在各品牌里找
BATCH_NAME = ""                      # 输出目录名后缀，如 "camper新品"
SETS = ["image_1x1", "image_3x4", "video_1x1", "video_3x4",
        "first_page", "description", "merged"]   # 要汇总哪些
OUTPUT_DIR: Path | None = None       # None = media\_upload\{日期时间}_{BATCH_NAME}
# ==============


def read_entries(path: Path) -> list[tuple[str | None, str]]:
    """[(品牌或 None, 编码)]，去重保序。"""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xls"):
        df = pd.read_excel(path, dtype=str)
        cols = {str(c).strip().lower(): c for c in df.columns}
        code_col = cols.get("商品编码") or cols.get("product_code")
        if code_col is None:
            raise ValueError(f"❌ {path} 需要有「商品编码」或「product_code」列")
        brand_col = cols.get("品牌") or cols.get("brand")
        rows = [((r[brand_col] if brand_col else None), r[code_col]) for _, r in df.iterrows()]
    else:
        rows = []
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = [p.strip() for p in re.split(r"[,\t，]", s) if p.strip()]
            if len(parts) >= 2 and parts[0].lower() in BRAND_CONFIG:     # 「品牌,编码」
                rows.append((parts[0], parts[1]))
            else:                                                        # 只取第一列当编码
                rows.append((None, parts[0]))
    out, seen = [], set()
    for b, c in rows:
        if c is None or pd.isna(c) or not str(c).strip():
            continue
        b = str(b).strip().lower() if b is not None and not pd.isna(b) and str(b).strip() else None
        key = (b, str(c).strip().upper())
        if key not in seen:
            seen.add(key)
            out.append((b, str(c).strip()))
    return out


def upload_subdir(set_name: str) -> str:
    r"""上传包里的一级目录：视频在虚拟机里用程序上传，图片（含页面图）复制到本机上传，两者分开放。"""
    return "videos" if set_name.startswith("video") else "images"


class MediaIndex:
    """每个 品牌/类型_画幅 目录只列一次。"""

    def __init__(self, sets: list[str]):
        self.sets = sets
        self._cache: dict[tuple[str, str], dict[str, list[Path]]] = {}

    def get(self, brand: str, set_name: str) -> dict[str, list[Path]]:
        key = (brand, set_name)
        if key not in self._cache:
            self._cache[key] = scan_set(brand, set_name)
        return self._cache[key]

    def files(self, brand: str, code: str) -> dict[str, list[Path]]:
        return {s: self.get(brand, s).get(code.upper(), []) for s in self.sets}

    def locate(self, code: str, brands: list[str]) -> list[str]:
        return [b for b in brands if any(self.files(b, code).values())]


def collect_media(codes_file, brand: str | None = None, batch_name: str = "",
                  sets: list[str] | None = None, output_dir: Path | None = None) -> Path | None:
    """按编码列表汇总图片/视频，返回输出目录（编码列表为空返回 None）。品牌图片流水线最后一步也调用这里。"""
    sets = sets or SETS
    default_brand = brand.lower() if brand else None
    entries = read_entries(codes_file)
    if not entries:
        print(f"⚠️ 编码列表为空：{codes_file}")
        return None
    out_dir = Path(output_dir) if output_dir else UPLOAD_DIR / f"{datetime.now():%Y%m%d_%H%M}{'_' + batch_name if batch_name else ''}"
    all_brands = list_media_brands()
    index = MediaIndex(sets)
    print(f"📋 {len(entries)} 个编码 → {out_dir}")

    rows, copied = [], {s: 0 for s in sets}
    for brand, code in entries:
        brand = brand or default_brand
        brands = [brand] if brand else index.locate(code, all_brands)
        if not brands:
            rows.append({"品牌": "", "商品编码": code, **{s: 0 for s in sets}, "状态": "找不到任何图片/视频"})
            continue
        if len(brands) > 1:
            print(f"⚠️ {code} 在多个品牌下都有：{', '.join(brands)}（全部复制）")
        for b in brands:
            files = index.files(b, code)
            for s, fs in files.items():
                dst = out_dir / upload_subdir(s) / s
                if fs:
                    dst.mkdir(parents=True, exist_ok=True)
                for f in fs:
                    shutil.copy2(f, dst / f.name)
                copied[s] += len(fs)
            missing = [s for s, fs in files.items() if not fs]
            rows.append({"品牌": b, "商品编码": code, **{s: len(fs) for s, fs in files.items()},
                         "状态": "缺 " + "、".join(missing) if missing else "齐全"})

    out_dir.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    report = out_dir / "汇总清单.xlsx"
    df.to_excel(report, index=False)
    print("✅ 已复制：" + "，".join(f"{s} {n} 个" for s, n in copied.items()))
    n_bad = (df["状态"] != "齐全").sum()
    if n_bad:
        print(f"⚠️ {n_bad} 个编码不齐全，详见：{report}")
    print(f"📁 {out_dir}")
    return out_dir


def main():
    collect_media(CODES_FILE, brand=BRAND, batch_name=BATCH_NAME, sets=SETS, output_dir=OUTPUT_DIR)


if __name__ == "__main__":
    main()
