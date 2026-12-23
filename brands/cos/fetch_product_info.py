# -*- coding: utf-8 -*-
"""
COS 商品信息抓取 → TXT（沿用 common.ingest.txt_writer.format_txt 统一格式）

数据源：/_next/data/{buildId}/en-gb/{categoryUri}/product/{slug}.json 里的 product-details-block
- 编码：product.sku（10 位货号 = 7 位款号 + 3 位颜色，如 1367924001），每个颜色一个商品
- 价格：originalPrice.value = 原价，price.value = 现价（英镑）
- 尺码：sizes[]，stockLevel 四档 yes / low / few / no：
      yes → DEFAULT_STOCK_COUNT；low / few → stockQuantity（实际件数，封顶 DEFAULT_STOCK_COUNT）；no → 0
      sizes[].sku（13 位）作为 EAN 位置的条码
- 性别：details.gender（women / men）优先，否则按 links_meta.json 里的所属类目推断
- 材质：details.materialComposition（Shell / Lining 各成分百分比）
- 卖点：longDescription 里的 <li>（Relaxed fit / Zip closure ...），再补 details.clothing 的版型 / 衣长 / 袖长
  页面是请求时实时渲染的，库存是实时的。

同款其他颜色（otherArticles）不带尺码库存，所以每个颜色都要单独请求（约 0.5 秒一个）。

同时把 编码 → 图片 URL / 所属类目 / 尺码 / 尺码表数据 存到 PRODUCT_META_FILE，
下载图片和生成尺码表直接读它，不用再开浏览器。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from bs4 import BeautifulSoup

from config import COS, DEFAULT_STOCK_COUNT
from common.ingest.txt_writer import format_txt
from brands.cos.cos_api import (
    ProductGone,
    category_uris,
    fetch_product,
    image_urls,
    product_code,
)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

STOCK_FEW_COUNT = int(COS.get("STOCK_FEW_COUNT", DEFAULT_STOCK_COUNT))
META_FILE = Path(COS["PRODUCT_META_FILE"])

_ZERO_WIDTH = re.compile(r"[\u200b\u200c\u200d\ufeff]")


def _clean(s) -> str:
    return re.sub(r"\s+", " ", _ZERO_WIDTH.sub("", str(s or "")).replace("\xa0", " ")).strip()


def _to_float(v) -> float:
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return 0.0


def _price(obj) -> float:
    if isinstance(obj, dict):
        return _to_float(obj.get("value"))
    return _to_float(obj)


def _load_links_meta(links_file: Path) -> Dict[str, dict]:
    p = Path(links_file).with_name("links_meta.json")
    if p.exists():
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def load_product_meta() -> Dict[str, dict]:
    if META_FILE.exists():
        try:
            with open(META_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_product_meta(meta: Dict[str, dict]) -> None:
    META_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = META_FILE.with_suffix(".json.part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    tmp.replace(META_FILE)


# ================= 字段解析 =================
def _soup(product: dict) -> BeautifulSoup:
    details = product.get("details") or {}
    html = details.get("longDescription") or (product.get("description") or {}).get("formatted") or ""
    return BeautifulSoup(html, "html.parser")


def parse_description(product: dict) -> str:
    """longDescription 第一段（介绍），不含卖点列表和 "Back length of size M is ..." """
    soup = _soup(product)
    for p in soup.find_all("p"):
        text = _clean(p.get_text(" "))
        if text and not re.search(r"model wears|length of size", text, re.I):
            return text
    raw = (product.get("description") or {}).get("raw")
    return _clean(BeautifulSoup(raw or "", "html.parser").get_text(" "))


def parse_model_note(product: dict) -> str:
    """'Back length of size M is 65cm / Model wears a size M'"""
    for p in _soup(product).find_all("p"):
        text = _clean(p.get_text(" "))
        if re.search(r"model wears|length of size", text, re.I):
            return text
    return ""


def parse_feature(product: dict) -> str:
    """卖点：<li>（洗涤方式除外）+ 版型 / 衣长 / 袖长 / 领型"""
    parts: List[str] = []
    for li in _soup(product).find_all("li"):
        text = _clean(li.get_text(" ")).rstrip(".")
        if not text or re.search(r"\bwash\b|dry clean|hand wash", text, re.I):
            continue
        if text not in parts:
            parts.append(text)
    clothing = (product.get("details") or {}).get("clothing") or {}
    for key in ("fit", "length", "sleeveLength", "collar", "necklineStyle"):
        v = clothing.get(key)
        for x in (v if isinstance(v, list) else [v]):
            x = _clean(x)
            if x and not any(x.lower() in p.lower() for p in parts):
                parts.append(x)
    return " | ".join(parts)


def parse_material(product: dict) -> str:
    """Shell: 59% Wool, 32% Lyocell; Lining: 100% Viscose（只有一组时省略 Shell:）"""
    groups = (product.get("details") or {}).get("materialComposition") or []
    out: List[str] = []
    for g in groups:
        mats = [
            f"{m.get('percentage')}% {_clean(m.get('material'))}"
            for m in g.get("materials") or []
            if m.get("material") and m.get("percentage") is not None
        ]
        if not mats:
            continue
        label = _clean(g.get("type"))
        out.append((f"{label}: " if label and len(groups) > 1 else "") + ", ".join(mats))
    return "; ".join(out)


def _size_name(raw: str) -> str:
    s = _clean(raw)
    return "One Size" if s.upper() in ("ONESIZE", "ONE SIZE", "OS", "NOSIZE", "NO SIZE") else s


def _stock_count(size: dict) -> int:
    level = (size.get("stockLevel") or "").lower()
    if level == "no":
        return 0
    if level == "yes":
        return DEFAULT_STOCK_COUNT
    qty = size.get("stockQuantity")
    if isinstance(qty, (int, float)):
        return max(0, min(int(qty), DEFAULT_STOCK_COUNT))
    return STOCK_FEW_COUNT


def parse_sizes(product: dict) -> Tuple[Dict[str, str], Dict[str, dict]]:
    size_map: Dict[str, str] = {}
    size_detail: Dict[str, dict] = {}
    for it in product.get("sizes") or []:
        size = _size_name(it.get("name") or "")
        if not size:
            continue
        count = _stock_count(it)
        # 同尺码多条时，任一有货即有货
        if size_map.get(size) == "有货":
            continue
        size_map[size] = "有货" if count > 0 else "无货"
        size_detail[size] = {
            "stock_count": count,
            "ean": _clean(it.get("sku")) or "0000000000000",
        }
    return size_map, size_detail


def _gender(product: dict, url: str, links_meta: Dict[str, dict]) -> str:
    g = ((product.get("details") or {}).get("gender") or "").lower()
    if g in ("women", "woman", "female", "ladies"):
        return "Women"
    if g in ("men", "man", "male"):
        return "Men"
    genders = (links_meta.get(url) or {}).get("genders") or []
    if len(genders) == 1:
        return genders[0]
    top = (category_uris(product) or [""])[0].split("/")[0].lower()
    return {"women": "Women", "men": "Men"}.get(top, "Unisex")


def _product_type(product: dict) -> str:
    return _clean((product.get("details") or {}).get("productType"))


def parse_cos_product(product: dict, url: str, links_meta: Dict[str, dict]) -> dict:
    article = product.get("article") or {}
    name = _clean(product.get("name")).title() if product.get("name") else ""
    colour = _clean(article.get("name") or (article.get("color") or {}).get("name"))

    price = _price(product.get("price"))
    before = _price(product.get("originalPrice"))
    original = before if before > price else price

    description = parse_description(product)
    size_map, size_detail = parse_sizes(product)
    feature = parse_feature(product)
    if not feature and description:
        feature = description.split(". ")[0].rstrip(".")

    return {
        "Product Code": product_code(product),
        "Product Name": name or "No Name",
        "Product Description": description or "No Data",
        "Product Gender": _gender(product, url, links_meta),
        "Product Color": colour.title(),
        "Product Price": str(original),
        "Adjusted Price": str(price or original),
        "Product Material": parse_material(product) or "No Data",
        "Style Category": _product_type(product),
        "Feature": feature or "No Data",
        "SizeMap": size_map,
        "SizeDetail": size_detail,
        "Site Name": _clean((product.get("brand") or {}).get("name")) or "COS",
        "Source URL": url,
    }


# ================= 尺码表原始数据（存进 meta，fetch_size_charts 用） =================
def _table_rows(table: dict) -> Tuple[List[str], List[List[str]]]:
    header = [_clean(h.get("value")) for h in table.get("thead") or []]
    rows = [[_clean(c.get("value")) for c in r.get("body") or []] for r in table.get("tbody") or []]
    return header, [r for r in rows if any(r)]


def size_guide_tables(size_guide: Optional[dict]) -> List[dict]:
    """sizeGuide（参考身体尺寸）→ [{"title", "header", "rows"}]；"Sorry, we don't have a size guide" 这类跳过"""
    if not size_guide:
        return []
    content = size_guide.get("content") or {}
    title = _clean(content.get("displayName") or size_guide.get("name"))
    out: List[dict] = []
    for m in content.get("measurements") or []:
        for b in m.get("bodyMeasurements") or []:
            header, rows = _table_rows(b.get("table") or {})
            if len(header) < 2 or not rows:
                continue
            out.append({"title": title, "header": header, "rows": rows})
    return out


def garment_measurements(product: dict) -> List[dict]:
    """sizeChart.measurementDetails（成衣实测，cm）→ [{"type", "unit", "values": {尺码: 数值}}]"""
    md = (product.get("sizeChart") or {}).get("measurementDetails") or {}
    out: List[dict] = []
    for m in md.get("measurements") or []:
        values = {}
        unit = ""
        for v in m.get("values") or []:
            if v.get("size") and v.get("value") not in (None, ""):
                values[_clean(v["size"])] = _clean(v["value"])
                unit = unit or _clean(v.get("unit"))
        if values:
            out.append({"type": _clean(m.get("type")), "unit": unit or "cm", "values": values})
    return out


def product_meta_entry(product: dict, url: str, gender: str, size_guide: Optional[dict] = None) -> dict:
    return {
        "url": url,
        "name": _clean(product.get("name")).title(),
        "gender": gender,
        "brand": _clean((product.get("brand") or {}).get("name")),
        "product_type": _product_type(product),
        "categories": category_uris(product),
        "sizes": [_size_name(it.get("name") or "") for it in product.get("sizes") or [] if it.get("name")],
        "images": image_urls(product),
        "model_note": parse_model_note(product),
        "size_guide_name": _clean((size_guide or {}).get("name")),
        "size_guide": size_guide_tables(size_guide),
        "garment": garment_measurements(product),
    }


# ================= 主流程 =================
def cos_fetch_all(
    urls_file: Optional[Path] = None,
    save_dir: Optional[Path] = None,
) -> None:
    """
    顺序抓取（浏览器内 fetch 本来就只能一个一个来，全局节流见 cos_api.MIN_INTERVAL）。
    urls_file 默认 LINKS_FILE；补抓缺失 / 空数据商品时传对应的链接文件。
    """
    urls_file = Path(urls_file or COS["LINKS_FILE"])
    save_dir = Path(save_dir or COS["TXT_DIR"])
    save_dir.mkdir(parents=True, exist_ok=True)

    with open(urls_file, "r", encoding="utf-8") as f:
        urls = list(dict.fromkeys(u.strip() for u in f if u.strip()))
    # 补抓用的链接文件和 LINKS_FILE 在同一目录，links_meta.json 也在那里
    links_meta = _load_links_meta(urls_file) or _load_links_meta(Path(COS["LINKS_FILE"]))
    product_meta = load_product_meta()
    brand_filter = COS.get("BRAND_FILTER")

    print(f"📦 共 {len(urls)} 个链接，开始抓取 → {save_dir}")
    ok = skipped = 0
    errs: List[str] = []
    try:
        for i, url in enumerate(urls, 1):
            try:
                res = fetch_product(url)
                product, canonical = res["product"], res["url"]

                brand = _clean((product.get("brand") or {}).get("name"))
                if brand_filter and brand not in brand_filter:
                    skipped += 1
                    print(f"⏭️ {i:04d} 非目标品牌 {brand}：{url}")
                    continue

                # links_meta 按列表页链接记录；商品换了类目时最终链接会不同，两个都查
                lm = links_meta if canonical in links_meta else {canonical: links_meta.get(url) or {}}
                info = parse_cos_product(product, canonical, lm)
                format_txt(info, save_dir / f"{info['Product Code']}.txt", brand="cos")
                product_meta[info["Product Code"]] = product_meta_entry(
                    product, canonical, info["Product Gender"], res.get("sizeGuide"))
                ok += 1
            except ProductGone as e:
                errs.append(f"{url}: 已下架 ({e})")
                print(f"➖ {i:04d} 已下架：{url}")
            except Exception as e:
                errs.append(f"{url}: {e}")
                print(f"💥 {i:04d} 解析失败：{url} -> {e}")
                if "持续拦截" in str(e):
                    print("⛔ 被 Akamai 持续拦截，停止本次抓取")
                    break
            if i % 100 == 0:
                print(f"   进度 {i}/{len(urls)}（成功 {ok}）")
                _save_product_meta(product_meta)
    finally:
        _save_product_meta(product_meta)

    print(f"🎯 完成：成功 {ok}，跳过 {skipped}，失败 {len(errs)}，输出目录：{save_dir}")
    if errs:
        print("⚠️ 失败示例：", errs[:5])


if __name__ == "__main__":
    cos_fetch_all()
