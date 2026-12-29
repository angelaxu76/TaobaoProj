import re
from functools import lru_cache

import pandas as pd
from pathlib import Path

from config import DOWNLOADS_DIR, BRAND_CONFIG

# 包含 "颜色分类:CODE;尺码:XX" 格式数据的列名
PRODUCT_NAME_COL = "货品名称"

# 输入文件的 sheet 名称（默认 "file"，改成 None 则读第一个 sheet）
INPUT_SHEET_NAME = "file"

# 输入文件名前缀，以及拆分结果的文件名结尾（查找输入文件时要排除）
INPUT_FILE_PREFIX = "货品导出"
SPLIT_OUTPUT_PATTERN = re.compile(r"_(camper|barbour|toast|ecco|clarks|geox|birkenstock|scarpa|other)$")


def _extract_code(product_name: str) -> str | None:
    """
    从以下三种格式中提取编码：
      - '颜色分类:CODE;尺码:XX'  （鞋类：ecco / clarks / camper）
      - '颜色:CODE;尺码:XX'      （服装类：barbour 衣服）
      - '主要颜色:CODE;尺码:XX'  （barbour 另一种格式）
    颜色字段也可能在尺码之后，如 '尺码:L（58-60cm）;颜色分类:CODE'（barbour 帽子）。
    已处理行（货品名称已改成正式名称）：'TOAST女装衬衫LLTWS03BLBE尺码S'，取 "尺码" 前的编码。
    都不匹配时返回 None（归入 other）。
    """
    s = str(product_name).strip()
    m = re.search(r"(?:^|;)\s*(?:主要颜色|颜色分类|颜色):([^;]+)", s)
    if m:
        return m.group(1).strip()
    m = re.search(r"([A-Za-z0-9][A-Za-z0-9\-]*)尺码", s)
    return m.group(1) if m else None


@lru_cache(maxsize=1)
def _toast_codes() -> frozenset[str]:
    """TOAST 全部商品编码 = publication/TXT 目录下的 TXT 文件名（如 LLTWS03BLBE.txt）"""
    txt_dir = Path(BRAND_CONFIG["toast"]["TXT_DIR"])
    if not txt_dir.exists():
        print(f"⚠ TOAST TXT 目录不存在，只按编码格式判断：{txt_dir}")
        return frozenset()
    return frozenset(p.stem.upper() for p in txt_dir.glob("*.txt"))


def _detect_brand(code: str) -> str:
    """
    根据编码判断品牌：
      - 在 TOAST TXT 目录的编码清单里  → toast    （优先，最准确）
      其余按编码格式：
      - 5位-3位-1~3位 纯数字三段式     → scarpa   (如 32708-350-19；Camper 的 16002-281 只有两段)
      - 含 '-'                      → camper   (如 K201636-002, 25WNTSK-002)
      - 3字母+4数字+2字母+2~3数字     → barbour  (如 MOL0726GN87, LBA0433BR71)
      - 5字母+2数字+4字母             → toast    (如 WTRWS14OLLE, LTRWW09CHAR)
        或 1数字+8字母                →          (如 6SWAISILV)
        注意：不能只看"前三位是字母"，TOAST 编码也是字母开头（WTR/LTR/WJK…），会被误判成 barbour
      - 11 位纯数字                  → ecco     (如 06956301378)
      - 7  位纯数字                  → birkenstock (如 1031426)
      - 8  位纯数字                  → clarks   (如 26170510)
      - 16位字母数字、首字母开头        → geox     (如 U56MXB00022C1018, D654JF0TU11C1122)
      - 其他                         → other
    """
    if code.strip().upper() in _toast_codes():
        return "toast"
    if re.fullmatch(r"\d{5}-\d{3}-\d{1,3}", code):
        return "scarpa"
    if "-" in code:
        return "camper"
    if re.fullmatch(r"[A-Za-z]{3}\d{4}[A-Za-z]{2}\d{2,3}", code):
        return "barbour"
    if re.fullmatch(r"[A-Za-z]{5}\d{2}[A-Za-z]{4}|\d[A-Za-z]{8}", code):
        return "toast"
    if re.fullmatch(r"\d{11}", code):
        return "ecco"
    if re.fullmatch(r"\d{7}", code):
        return "birkenstock"
    if re.fullmatch(r"\d{8}", code):
        return "clarks"
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9]{15}", code):
        return "geox"
    return "other"


def split_excel_by_brand(input_path: str | Path, output_dir: str | Path) -> None:
    """
    将货品导出 Excel 按品牌拆分成多个文件。

    品牌判断逻辑（基于 "货品名称" 列）：
      - 含 "颜色分类/颜色/主要颜色:CODE" → 解析编码
      - 已处理行 "TOAST女装衬衫CODE尺码S"   → 取 "尺码" 前的编码
      然后按 TOAST 编码清单 / 编码格式区分 camper / barbour / toast / ecco / clarks / geox / other

    Parameters
    ----------
    input_path : str | Path
        输入 Excel 文件路径。
    output_dir : str | Path
        输出目录；不存在时自动创建。
    """
    input_path = Path(input_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_excel(input_path, sheet_name=INPUT_SHEET_NAME, dtype=str).fillna("")

    if PRODUCT_NAME_COL not in df.columns:
        raise ValueError(
            f"列 '{PRODUCT_NAME_COL}' 不存在于输入文件中，"
            f"实际列名：{list(df.columns)}"
        )

    # 逐行打品牌标签
    def _label(val: str) -> str:
        code = _extract_code(val)
        return "other" if code is None else _detect_brand(code)

    df["__brand__"] = df[PRODUCT_NAME_COL].map(_label)

    # 按品牌分组写出，保持原始行顺序
    stem = input_path.stem
    totals: dict[str, int] = {}
    for brand, group in df.groupby("__brand__", sort=False):
        out_df = group.drop(columns=["__brand__"])
        out_file = output_dir / f"{stem}_{brand}.xlsx"
        out_df.to_excel(out_file, sheet_name=INPUT_SHEET_NAME or "Sheet1", index=False)
        totals[brand] = len(out_df)
        print(f"  {brand:10s}  {len(out_df):5d} 行  →  {out_file.name}")

    print(f"\n✅ 拆分完成，共 {sum(totals.values())} 行，{len(totals)} 个文件")
    print(f"📂 输出目录：{output_dir}")


def find_latest_export(search_dir: str | Path) -> Path:
    """
    在目录中查找最新的 "货品导出*.xlsx"。
    本脚本的输出（*_camper.xlsx 等）也以 "货品导出" 开头，需要排除。
    """
    candidates = [
        f for f in Path(search_dir).glob(f"{INPUT_FILE_PREFIX}*.xlsx")
        if not SPLIT_OUTPUT_PATTERN.search(f.stem)
    ]
    if not candidates:
        raise FileNotFoundError(f"{search_dir} 中没有找到 {INPUT_FILE_PREFIX}*.xlsx")

    latest = max(candidates, key=lambda f: f.stat().st_mtime)
    if len(candidates) > 1:
        print(f"⚠ 找到 {len(candidates)} 个货品导出文件，使用最新的一个")
    print(f"📄 输入文件：{latest.name}")
    return latest


# ======== 直接运行示例 ========
if __name__ == "__main__":
    input_file = find_latest_export(DOWNLOADS_DIR)
    output_directory = DOWNLOADS_DIR  # ← 修改为实际输出目录

    split_excel_by_brand(input_file, output_directory)
