# -*- coding: utf-8 -*-
"""
ARKET 尺码表 → SIZE_CHART_DIR/{编码}_size.json + {编码}_size.html

ARKET 商品详情里没有成衣实测（measurementChart 全是空的），尺码数据只有官网尺码指南：
    customer-service/size-guide/women | men
每个指南分若干段（Clothing / Jeans / Socks / Bras / Hats and gloves / Belts / Shoes ...），
每段写明适用的类目 uri（selectedCategories）和若干张表（尺码换算 + 身体尺寸 CM/Inches）。

匹配方式：商品所属类目 uri（PRODUCT_META_FILE 里的 categories，主类目在前）
    1) 精确命中某段的 selectedCategories
    2) 逐级去掉末段再找（women/trousers/barrel → women/trousers）
    3) 都没有且是服装（assortment == Clothing）→ 用该性别的 "Clothing" 段
只保留 CM / 尺码换算表（去掉 Inches 表）；商品自己的尺码在表里能找到时只保留这些行。
指南原始数据缓存在 SIZE_CHART_DIR/_guide_{women|men}.json，overwrite_guides=True 重新抓。

页面样式沿用 TOAST（brands/toast/size_chart_html.build_size_chart_html），HTML 转图片见
brands/arket/pipeline/tool_sizechart_to_image.py。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from config import ARKET
from brands.arket.arket_api import code_from_url, fetch_product, get_size_guide
from brands.toast.size_chart_html import build_size_chart_html

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

SIZE_DIR = Path(ARKET["SIZE_CHART_DIR"])
TXT_DIR = Path(ARKET["TXT_DIR"])
GUIDE_SLUGS = {"Women": "women", "Men": "men"}


def _clean(s) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("\u200b", "")).strip()


def _norm_size(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).upper()


# ================= 尺码指南 =================
def _find_components(obj, component: str, out: list) -> list:
    if isinstance(obj, dict):
        if obj.get("component") == component:
            out.append(obj)
        for v in obj.values():
            _find_components(v, component, out)
    elif isinstance(obj, list):
        for v in obj:
            _find_components(v, component, out)
    return out


def _is_inch_table(t: dict) -> bool:
    label = f"{t.get('unit') or ''} {t.get('measureType') or ''}".lower()
    return "inch" in label


def parse_size_guide(page_props: dict) -> List[dict]:
    """→ [{"title": "Clothing", "categories": [...], "tables": [{"type", "header", "rows"}]}]"""
    sections: List[dict] = []
    for c in _find_components(page_props, "sizeGuideContent", []):
        tables = []
        for t in c.get("measureTables") or []:
            if _is_inch_table(t):
                continue
            mt = t.get("measureTable") or {}
            header = [_clean(h.get("value")) for h in mt.get("thead") or []]
            rows = [[_clean(x.get("value")) for x in r.get("body") or []] for r in mt.get("tbody") or []]
            rows = [r for r in rows if any(r)]
            if header and rows:
                tables.append({"type": _clean(t.get("measureType") or t.get("unit")), "header": header, "rows": rows})
        if tables:
            sections.append({
                "title": _clean(c.get("title")),
                "categories": [u.strip("/") for u in (c.get("categories") or {}).get("selectedCategories") or []],
                "tables": tables,
            })
    return sections


def load_size_guides(out_dir: Path = SIZE_DIR, overwrite: bool = False) -> Dict[str, List[dict]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    guides: Dict[str, List[dict]] = {}
    for gender, slug in GUIDE_SLUGS.items():
        cache = out_dir / f"_guide_{slug}.json"
        if cache.exists() and not overwrite:
            with open(cache, "r", encoding="utf-8") as f:
                guides[gender] = json.load(f)
            continue
        sections = parse_size_guide(get_size_guide(slug))
        if not sections:
            raise RuntimeError(f"尺码指南 {slug} 没解析到任何表（可能网站改版）")
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(sections, f, ensure_ascii=False, indent=1)
        guides[gender] = sections
        print(f"📏 尺码指南 {slug}: {[s['title'] for s in sections]}")
    return guides


def match_section(categories: List[str], gender: str, assortment: str,
                  guides: Dict[str, List[dict]]) -> Optional[dict]:
    pools = [guides[gender]] if gender in guides else [guides.get("Women", []), guides.get("Men", [])]
    index: Dict[str, dict] = {}
    for pool in pools:
        for sec in pool:
            for uri in sec["categories"]:
                index.setdefault(uri, sec)

    cats = [c.strip("/") for c in categories if c]
    for uri in cats:
        if uri in index:
            return index[uri]
    for uri in cats:
        parts = uri.split("/")
        # 逐级去掉末段，最短保留两段（women/trousers），不退到单独的 "women"
        for n in range(len(parts) - 1, 1, -1):
            parent = "/".join(parts[:n])
            if parent in index:
                return index[parent]
    if (assortment or "").lower() == "clothing":
        for pool in pools:
            for sec in pool:
                if sec["title"].lower() == "clothing":
                    return sec
    return None


# 一段里按物品分表时（"Body measurements – Hats" / "– Gloves"），按商品类型只留对应的表
_TABLE_ITEM_WORDS = {
    "hat": ("hat", "beanie", "cap", "beret", "hood", "balaclava"),
    "glove": ("glove", "mitten"),
}


def _filter_tables(tables: List[dict], product_type: str) -> List[dict]:
    ptype = (product_type or "").lower()
    common, matched, other = [], [], []
    for t in tables:
        m = re.search(r"[–-]\s*([A-Za-z ]+)$", t.get("type") or "")
        if not m:
            common.append(t)          # 不分物品的表（尺码换算等）一律保留
            continue
        item = m.group(1).strip().lower().rstrip("s")
        words = _TABLE_ITEM_WORDS.get(item, (item,))
        (matched if any(w in ptype for w in words) else other).append(t)
    # 一个都对不上时保留全部分物品的表，宁多勿缺
    return common + (matched or other)


def _filter_rows(rows: List[List[str]], sizes: List[str]) -> List[List[str]]:
    wanted = {_norm_size(s) for s in sizes}
    kept = [r for r in rows if r and _norm_size(r[0]) in wanted]
    return kept or rows


def build_size_chart_data(code: str, entry: dict, guides: Dict[str, List[dict]]) -> dict:
    sec = match_section(entry.get("categories") or [], entry.get("gender") or "",
                        entry.get("assortment") or "", guides)
    groups = []
    if sec:
        for t in _filter_tables(sec["tables"], entry.get("product_type") or ""):
            groups.append({
                "title": f"{sec['title']} · {t['type']}" if t["type"] else sec["title"],
                "header": t["header"],
                "rows": _filter_rows(t["rows"], entry.get("sizes") or []),
                "note": "",
            })
    return {
        "code": code,
        "name": entry.get("name") or "",
        "gender": entry.get("gender") or "",
        "style_category": entry.get("product_type") or "",
        "size_guide": sec["title"] if sec else "",
        "source_url": entry.get("url") or "",
        "individual": None,
        "group": groups,
    }


# ================= 写文件 =================
def write_size_chart(data: dict, out_dir: Path = SIZE_DIR) -> Optional[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    code = data["code"]
    with open(out_dir / f"{code}_size.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    page = build_size_chart_html(data, brand_label="ARKET")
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
        page = build_size_chart_html(data, brand_label="ARKET")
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
    from brands.arket.fetch_product_info import product_meta_entry
    url = _url_from_txt(code)
    if not url:
        return None
    product = fetch_product(url)
    g = (product.get("pr_gender") or "").lower()
    gender = "Women" if g == "female" else "Men" if g == "male" else ""
    return product_meta_entry(product, url, gender)


def arket_fetch_size_charts(
    codes_file: Optional[Path] = None,
    links_file: Optional[Path] = None,
    overwrite: bool = False,
    overwrite_guides: bool = False,
    out_dir: Optional[Path] = None,
) -> None:
    """
    - 传 codes_file 时只做这些编码；否则做 links_file（默认 LINKS_FILE）里的全部商品
    - 已生成过的（json 已存在）默认跳过
    - 商品类目/尺码读 PRODUCT_META_FILE（fetch_product_info 生成），所以基本不用再请求网站
    """
    from brands.arket.fetch_product_info import load_product_meta

    out_dir = Path(out_dir or SIZE_DIR)
    meta = load_product_meta()

    if codes_file:
        with open(codes_file, "r", encoding="utf-8") as f:
            codes = [re.sub(r"\s+", "", c).upper() for c in f if c.strip()]
    else:
        with open(Path(links_file or ARKET["LINKS_FILE"]), "r", encoding="utf-8") as f:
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

    guides = load_size_guides(out_dir, overwrite=overwrite_guides)
    print(f"📦 待生成尺码表 {len(codes)} 个 → {out_dir}")
    n_html = n_empty = n_fail = 0
    for i, code in enumerate(codes, 1):
        try:
            entry = meta.get(code) or _entry_from_web(code)
            if not entry:
                n_fail += 1
                print(f"⚠️ {i:04d} {code}: 找不到 meta / TXT，跳过")
                continue
            data = build_size_chart_data(code, entry, guides)
            if write_size_chart(data, out_dir):
                n_html += 1
                print(f"✅ {i:04d} {code}: {data['size_guide']}")
            else:
                n_empty += 1
                print(f"➖ {i:04d} {code}: 无对应尺码表（{entry.get('product_type')}）")
        except Exception as e:
            n_fail += 1
            print(f"💥 {i:04d} {code}: {e}")
            if "持续拦截" in str(e):
                break

    print(f"🎯 完成：生成页面 {n_html}，无尺码表 {n_empty}，失败 {n_fail}，目录：{out_dir}")


if __name__ == "__main__":
    arket_fetch_size_charts()
