# -*- coding: utf-8 -*-
"""
Marks & Spencer 商品信息抓取 → TXT（沿用 common.ingest.txt_writer.format_txt 统一格式）
服装和内衣共用这一个脚本（取代 legacy/ 里的 fetch_jacket_info.py + fetch_lingerie_info.py）。

- 编码：{款号}-{颜色}，见 ms_api.py
- 价格：previousPrice > currentPrice 时视为折扣（Product Price=原价，Adjusted Price=现价）
- 库存：官网给的真实数量
- 尺码：Extra Small→XS、2XL→XXL；文胸 32 + C → 32C；
        衣长 Regular 不写，其余写在后面（"8" / "8 Petite" / "8 Tall"），不同衣长是不同的货，不合并库存
- 类目：官网的 productDefinition（Cardigans / Coats / T-shirts ...），认不出时才看商品名
"""
from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from bs4 import BeautifulSoup

from config import MARKSANDSPENCER
from common.ingest.txt_writer import format_txt
from common.product.style_category_normalizer import normalize_style_category
from brands.marksandspencer.ms_api import ProductGone, canonical_url, fetch_product, product_code

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

PLACEHOLDER_EAN = "0000000000000"

SIZE_WORDS = {
    "XXS": "XXS", "EXTRA EXTRA SMALL": "XXS",
    "XS": "XS", "EXTRA SMALL": "XS",
    "S": "S", "SMALL": "S",
    "M": "M", "MEDIUM": "M",
    "L": "L", "LARGE": "L",
    "XL": "XL", "EXTRA LARGE": "XL",
    "XXL": "XXL", "2XL": "XXL", "XX LARGE": "XXL", "EXTRA EXTRA LARGE": "XXL",
    "3XL": "3XL", "XXXL": "3XL", "XXX LARGE": "3XL",
    "4XL": "4XL", "5XL": "5XL",
    "ONE SIZE": "ONE_SIZE", "ONESIZE": "ONE_SIZE",
}

# 缺的尺码补成 0 库存（沿用旧脚本规则），整组尺码都在范围内才补，避免给领围码 / 文胸补出不存在的尺码
STANDARD_SIZES = {
    "Women": [["XS", "S", "M", "L", "XL"], [str(n) for n in range(6, 26, 2)]],
    "Men": [["XS", "S", "M", "L", "XL", "XXL", "3XL", "4XL"]],
}

# productDefinition → 统一类目；没列的交给 normalize_style_category
CATEGORY_MAP = {
    "polo shirts": "Shirts", "overshirts": "Shirts",
    "vests": "Tops", "camisoles": "Tops", "tunics": "Tops",
    "fleeces": "Sweatshirts", "hooded sweatshirts": "Sweatshirts",
}


def _clean(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _text(html: str) -> str:
    return _clean(BeautifulSoup(html or "", "html.parser").get_text(" "))


def _to_float(v) -> float:
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return 0.0


def _load_meta(links_file: Path) -> Dict[str, dict]:
    p = Path(links_file).with_name("links_meta.json")
    if p.exists():
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


# ================= 字段解析 =================
def parse_feature(attrs: dict) -> str:
    """ "Fit and style#Relaxed fit;Zip fastening" → "Relaxed fit | Zip fastening"（洗涤说明不要）"""
    parts: List[str] = []
    for key in ("inlineReferenceBullet1", "inlineReferenceBullet2", "inlineReferenceBullet3"):
        title, sep, body = _text(attrs.get(key)).partition("#")
        if sep and "care" in title.lower():
            continue
        for item in re.split(r"[;；]", body if sep else title):
            item = _clean(item)
            if item and not item.lower().startswith("fabric source") and item not in parts:
                parts.append(item)
    return " | ".join(parts)


def parse_material(attrs: dict) -> str:
    """ "100% polyamide (exclusive of trimmings),lining - 100% polyester" → "100% polyamide; lining: 100% polyester" """
    s = _text(attrs.get("compositionList") or attrs.get("productContains"))
    s = re.sub(r"\s*\(exclusive of trimmings\)", "", s, flags=re.I)
    s = re.sub(r",\s*(?=[A-Za-z][^,%]*\d)", "; ", s)
    return re.sub(r"([A-Za-z)])\s+-\s+(?=\d)", r"\1: ", s).strip(" ,;")


def parse_category(definition: str, name: str, is_lingerie: bool) -> str:
    if is_lingerie:
        return "Lingerie"
    key = _clean(definition).lower().replace("-", " ")
    if key in CATEGORY_MAP:
        return CATEGORY_MAP[key]
    cat = normalize_style_category(key)
    return cat if cat != "Other" else normalize_style_category("", name)


def _size_label(size: dict, is_cup: bool) -> str:
    primary = _clean(size.get("primarySize"))
    secondary = _clean(size.get("secondarySize"))
    base = SIZE_WORDS.get(primary.upper().replace("-", " "), primary)
    if not base or not secondary or secondary.lower() == "regular":
        return base or secondary
    return f"{base}{secondary}" if is_cup else f"{base} {secondary}"


def parse_sizes(product: dict, gender: str, category: str) -> Tuple[Dict[str, str], Dict[str, dict]]:
    attrs = product["details"].get("attributes") or {}
    is_cup = "cup" in (attrs.get("secondarySizeLabel") or "").lower()

    stock: Dict[str, int] = {}
    for sku in product["variant"].get("skus") or []:
        label = _size_label(sku.get("size") or {}, is_cup) or "ONE_SIZE"
        qty = int((sku.get("inventory") or {}).get("quantity") or 0)
        stock[label] = stock.get(label, 0) + max(qty, 0)

    if category != "Lingerie" and stock:
        bases = {s.split(" ")[0] for s in stock}
        for full in STANDARD_SIZES.get(gender, []):
            if bases <= set(full):
                stock = {**{s: 0 for s in full}, **stock}
                break

    size_map = {s: "有货" if q > 0 else "无货" for s, q in stock.items()}
    size_detail = {s: {"stock_count": q, "ean": PLACEHOLDER_EAN} for s, q in stock.items()}
    return size_map, size_detail


def _gender(product: dict, url: str, meta: Dict[str, dict]) -> str:
    """面包屑（/c/men、/c/women、/c/lingerie）→ 所属类目 → 尺码指南编号（SG-MW... / SG-WW...）"""
    for path in product["breadcrumbs"]:
        m = re.search(r"/[cl]/(men|women|lingerie)(?:/|$)", path)
        if m:
            return "Men" if m.group(1) == "men" else "Women"
    genders = (meta.get(url) or {}).get("genders") or []
    if len(genders) == 1:
        return genders[0]
    guide = ((product["details"].get("attributes") or {}).get("linkToSizeGuide") or "")[3:]
    return "Men" if guide.startswith("MW") else "Women" if guide.startswith(("WW", "LNG", "LING")) else "Unisex"


def _is_lingerie(product: dict, url: str, meta: Dict[str, dict]) -> bool:
    colls = (meta.get(url) or {}).get("collections") or []
    paths = product["breadcrumbs"] + [f"/l/{c}" for c in colls]
    return any(re.search(r"/[cl]/lingerie(?:/|$)", p) for p in paths)


def _prices(variant: dict) -> Tuple[float, float]:
    """(原价, 现价)。取第一个有价格的尺码。"""
    for sku in variant.get("skus") or []:
        p = sku.get("price") or {}
        cur, prev = _to_float(p.get("currentPrice")), _to_float(p.get("previousPrice"))
        if cur > 0:
            return max(cur, prev), cur
    return 0.0, 0.0


def parse_ms_product(product: dict, url: str, meta: Dict[str, dict]) -> dict:
    details, variant = product["details"], product["variant"]
    attrs = details.get("attributes") or {}
    name = _text(attrs.get("masterProductDescription") or details.get("name")).rstrip(".")
    description = _text(attrs.get("masterAspirationalText") or attrs.get("furtherDescription"))
    gender = _gender(product, url, meta)
    category = parse_category(attrs.get("productDefinition"), name, _is_lingerie(product, url, meta))
    original, price = _prices(variant)
    size_map, size_detail = parse_sizes(product, gender, category)

    return {
        "Product Code": product_code(product),
        "Product Name": name or "No Name",
        "Product Description": description or "No Data",
        "Product Gender": gender,
        "Product Color": _clean(variant.get("colour")).title(),
        "Product Price": str(original),
        "Adjusted Price": str(price),
        "Product Material": parse_material(attrs) or "No Data",
        "Style Category": category,
        "Feature": parse_feature(attrs) or description.split(". ")[0].rstrip(".") or "No Data",
        "SizeMap": size_map,
        "SizeDetail": size_detail,
        "Site Name": "Marks & Spencer",
        "Source URL": canonical_url(url, product),
    }


# ================= 主流程 =================
def fetch_one_and_write(url: str, save_dir: Path, meta: Dict[str, dict]) -> Tuple[str, str]:
    """返回 ("ok" / "gone" / "fail", 说明)"""
    try:
        info = parse_ms_product(fetch_product(url), url, meta)
        format_txt(info, Path(save_dir) / f"{info['Product Code']}.txt", brand="marksandspencer")
        return "ok", ""
    except ProductGone as e:
        print(f"➖ 已下架：{url}（{e}）")
        return "gone", ""
    except Exception as e:
        print(f"💥 解析失败：{url} -> {e}")
        return "fail", f"{url}: {e}"


def ms_fetch_all(
    urls_file: Optional[Path] = None,
    save_dir: Optional[Path] = None,
    max_workers: int = 5,
) -> None:
    """urls_file 默认 LINKS_FILE；补抓缺失 / 空数据商品时传对应的链接文件。"""
    urls_file = Path(urls_file or MARKSANDSPENCER["LINKS_FILE"])
    save_dir = Path(save_dir or MARKSANDSPENCER["TXT_DIR"])
    save_dir.mkdir(parents=True, exist_ok=True)

    with open(urls_file, "r", encoding="utf-8") as f:
        urls = list(dict.fromkeys(u.strip() for u in f if u.strip()))
    meta = _load_meta(urls_file)

    print(f"📦 共 {len(urls)} 个链接，开始抓取 → {save_dir}")
    count = {"ok": 0, "gone": 0, "fail": 0}
    errs: List[str] = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = [ex.submit(fetch_one_and_write, u, save_dir, meta) for u in urls]
        for fut in as_completed(futs):
            status, msg = fut.result()
            count[status] += 1
            if msg:
                errs.append(msg)

    print(f"🎯 完成：成功 {count['ok']}，已下架 {count['gone']}，失败 {count['fail']}，输出目录：{save_dir}")
    if errs:
        print("⚠️ 失败示例：", errs[:5])


if __name__ == "__main__":
    ms_fetch_all()
