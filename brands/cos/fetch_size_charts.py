# -*- coding: utf-8 -*-
"""
COS 尺码表 → SIZE_CHART_DIR/{编码}_size.json + {编码}_size.html

COS 的尺码数据直接在每个商品详情里，不用像 ARKET 那样去匹配尺码指南：
- 成衣实测（individual）：product.sizeChart.measurementDetails（胸围 / 肩宽 / 衣长 / 袖长 / 下摆 ...，cm）
  不少上衣 / 裤子 / 连衣裙有，配件和部分商品没有
- 参考身体尺寸（group）：product-details-block.sizeGuide（尺码换算 + 胸围 / 腰围 / 臀围 / 臂长 ...）
  "One size" / "Generic no size guide message" 这类只有一句 "Sorry..." 的直接跳过
两份数据在 fetch_product_info 抓取时已经存进 PRODUCT_META_FILE，这里只读 meta，不请求网站
（meta 里没有的编码才会按 TXT 的 Source URL 打开浏览器补抓）。

只保留商品自己有的尺码行（女装 32~44 这类对应的是表里 EU 列，自动找最匹配的那一列）。
页面样式沿用 TOAST（brands/toast/size_chart_html.build_size_chart_html），HTML 转图片见
brands/cos/pipeline/tool_sizechart_to_image.py。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from config import COS
from brands.cos.cos_api import code_from_url, fetch_product
from brands.toast.size_chart_html import build_size_chart_html

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

SIZE_DIR = Path(COS["SIZE_CHART_DIR"])
TXT_DIR = Path(COS["TXT_DIR"])

# 成衣实测部位（measurementDetails.type）→ 中文表头；没列到的按英文原样显示（再由 HEADER_MAP 尝试翻译）
GARMENT_HEADER = {
    "chest-circumference": "胸围",
    "bust-circumference": "胸围",
    "waist-circumference": "腰围",
    "hip-circumference": "臀围",
    "thigh-circumference": "大腿围",
    "knee-circumference": "膝围",
    "shoulder-width": "肩宽",
    "shoulder-length": "肩线长",
    "front-width": "前胸宽",
    "back-width": "后背宽",
    "front-length": "前衣长",
    "back-length": "后衣长",
    "sleeve-length": "袖长",
    "neckline (neck)-width": "领宽",
    "neckline (neck)": "领围",
    "hem (bottom, bottom leg)": "下摆",   # 裤装显示为 裤口（见 build_individual）
    "inside leg-length": "内长",
    "outside leg-length": "外长",
    "front rise-length": "前裆",
    "back rise-length": "后裆",
    "shaft-length": "筒高",
    "length": "长度",
    "width": "宽度",
    "height": "高度",
}
# 成衣实测列的显示顺序（越靠前越常看）
GARMENT_ORDER = [
    "胸围", "肩宽", "前衣长", "后衣长", "袖长", "腰围", "臀围", "大腿围", "膝围", "内长", "外长",
    "前裆", "后裆", "下摆", "裤口", "前胸宽", "后背宽", "肩线长", "领宽", "领围", "长度", "宽度", "高度", "筒高",
]


def _norm_size(s: str) -> str:
    s = re.sub(r"\s+", "", str(s or "")).upper()
    return "ONESIZE" if s in ("ONESIZE", "NOSIZE", "OS") else s


def _size_sort_key(sizes: List[str]):
    order = {_norm_size(s): i for i, s in enumerate(sizes)}
    std = ["XXXS", "XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL"]

    def key(size: str):
        n = _norm_size(size)
        if n in order:
            return (0, order[n], 0.0)
        if n in std:
            return (1, std.index(n), 0.0)
        m = re.match(r"^(\d+(?:\.\d+)?)", n)
        return (2, 0, float(m.group(1))) if m else (3, 0, 0.0)
    return key


def build_individual(entry: dict) -> Optional[dict]:
    """成衣实测 → {"header": ["Size", "胸围(CM)", ...], "rows": [[...]]}"""
    garment = entry.get("garment") or []
    if not garment:
        return None
    product_sizes = entry.get("sizes") or []
    wanted = {_norm_size(s) for s in product_sizes}

    is_bottom = bool(re.search(r"trouser|jean|short|legging|pant|jogger", entry.get("product_type") or "", re.I))
    cols: List[tuple] = []   # (中文名, unit, values)
    for m in garment:
        t = (m.get("type") or "").strip()
        zh = GARMENT_HEADER.get(t.lower()) or re.sub(r"\s*-\s*", " ", t)
        if zh == "下摆" and is_bottom:
            zh = "裤口"
        cols.append((zh, (m.get("unit") or "cm").upper(), m.get("values") or {}))
    cols.sort(key=lambda c: GARMENT_ORDER.index(c[0]) if c[0] in GARMENT_ORDER else len(GARMENT_ORDER))

    sizes: List[str] = []
    for _, _, values in cols:
        for s in values:
            if s not in sizes:
                sizes.append(s)
    # 只保留商品自己有的尺码（实测表常多出 XXL 等官网没卖的码）；对不上时全留
    kept = [s for s in sizes if _norm_size(s) in wanted]
    sizes = kept or sizes
    sizes.sort(key=_size_sort_key(product_sizes))

    header = ["Size"] + [f"{zh}({unit})" for zh, unit, _ in cols]
    rows = [[s] + [values.get(s, "-") for _, _, values in cols] for s in sizes]
    return {"header": header, "rows": rows} if rows else None


def _filter_rows(header: List[str], rows: List[List[str]], sizes: List[str]) -> List[List[str]]:
    """找和商品尺码最匹配的一列（Size / EU / Jean size ...），只保留这些行；对不上时全留"""
    wanted = {_norm_size(s) for s in sizes}
    if not wanted or not rows:
        return rows
    best_col, best_hits = -1, 0
    for col in range(min(len(header), 6)):
        hits = sum(1 for r in rows if col < len(r) and _norm_size(r[col]) in wanted)
        if hits > best_hits:
            best_col, best_hits = col, hits
    if best_col < 0:
        return rows
    return [r for r in rows if best_col < len(r) and _norm_size(r[best_col]) in wanted]


def build_size_chart_data(code: str, entry: dict) -> dict:
    groups = []
    for t in entry.get("size_guide") or []:
        rows = [[c.replace("\n", " ") for c in r] for r in t["rows"]]
        groups.append({
            "title": f"参考身体尺寸 · {t['title']}" if t.get("title") else "参考身体尺寸",
            "header": t["header"],
            "rows": _filter_rows(t["header"], rows, entry.get("sizes") or []),
            "note": "",
        })
    return {
        "code": code,
        "name": entry.get("name") or "",
        "gender": entry.get("gender") or "",
        "style_category": entry.get("product_type") or "",
        "size_guide": entry.get("size_guide_name") or "",
        "model_note": entry.get("model_note") or "",
        "source_url": entry.get("url") or "",
        "individual": build_individual(entry),
        "group": groups,
    }


# ================= 写文件 =================
def write_size_chart(data: dict, out_dir: Path = SIZE_DIR) -> Optional[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    code = data["code"]
    with open(out_dir / f"{code}_size.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    page = build_size_chart_html(data, brand_label="COS")
    if not page:
        return None
    html_path = out_dir / f"{code}_size.html"
    html_path.write_text(page, encoding="utf-8")
    return html_path


def rebuild_size_chart_html(out_dir: Path = SIZE_DIR) -> int:
    """只改了页面样式/翻译时用：从已有 json 重新生成全部 html，不再请求网站"""
    n = 0
    for p in sorted(Path(out_dir).glob("*_size.json")):
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        page = build_size_chart_html(data, brand_label="COS")
        if page:
            (p.parent / f"{data['code']}_size.html").write_text(page, encoding="utf-8")
            n += 1
    print(f"🔁 重新生成 {n} 个尺码表页面 → {out_dir}")
    return n


# ================= 入口 =================
def _url_from_txt(code: str) -> Optional[str]:
    txt = TXT_DIR / f"{code}.txt"
    if not txt.exists():
        return None
    for line in txt.read_text(encoding="utf-8").splitlines():
        if line.startswith("Source URL:"):
            return line.split(":", 1)[1].strip()
    return None


def _entry_from_web(code: str) -> Optional[dict]:
    """meta 里没有的编码：按 TXT 的 Source URL 请求商品详情（会打开浏览器）"""
    from brands.cos.fetch_product_info import _gender, product_meta_entry
    url = _url_from_txt(code)
    if not url:
        return None
    res = fetch_product(url)
    product = res["product"]
    return product_meta_entry(product, res["url"], _gender(product, res["url"], {}), res.get("sizeGuide"))


def cos_fetch_size_charts(
    codes_file: Optional[Path] = None,
    links_file: Optional[Path] = None,
    overwrite: bool = False,
    out_dir: Optional[Path] = None,
) -> None:
    """
    - 传 codes_file 时只做这些编码；否则做 links_file（默认 LINKS_FILE）里的全部商品
    - 已生成过的（json 已存在）默认跳过
    """
    from brands.cos.fetch_product_info import load_product_meta

    out_dir = Path(out_dir or SIZE_DIR)
    meta = load_product_meta()

    if codes_file:
        with open(codes_file, "r", encoding="utf-8") as f:
            codes = [re.sub(r"\s+", "", c).upper() for c in f if c.strip()]
    else:
        with open(Path(links_file or COS["LINKS_FILE"]), "r", encoding="utf-8") as f:
            codes = [code_from_url(u) for u in f if u.strip()]
    codes = [c for c in dict.fromkeys(codes) if c]

    if not overwrite:
        done = {p.name[: -len("_size.json")] for p in out_dir.glob("*_size.json")}
        skipped = sum(1 for c in codes if c in done)
        codes = [c for c in codes if c not in done]
        if skipped:
            print(f"⏭️ 已生成过 {skipped} 个，跳过")
    if not codes:
        print("⏭️ 没有需要生成的尺码表")
        return

    print(f"📦 待生成尺码表 {len(codes)} 个 → {out_dir}")
    n_html = n_empty = n_fail = 0
    for i, code in enumerate(codes, 1):
        try:
            entry = meta.get(code) or _entry_from_web(code)
            if not entry:
                n_fail += 1
                print(f"⚠️ {i:04d} {code}: 找不到 meta / TXT，跳过")
                continue
            data = build_size_chart_data(code, entry)
            if write_size_chart(data, out_dir):
                n_html += 1
                kinds = (["实测"] if data["individual"] else []) + (["身体尺寸"] if data["group"] else [])
                print(f"✅ {i:04d} {code}: {'+'.join(kinds)}")
            else:
                n_empty += 1
                print(f"➖ {i:04d} {code}: 无尺码表（{entry.get('product_type')}）")
        except Exception as e:
            n_fail += 1
            print(f"💥 {i:04d} {code}: {e}")
            if "持续拦截" in str(e):
                break

    print(f"🎯 完成：生成页面 {n_html}，无尺码表 {n_empty}，失败 {n_fail}，目录：{out_dir}")


if __name__ == "__main__":
    cos_fetch_size_charts()
