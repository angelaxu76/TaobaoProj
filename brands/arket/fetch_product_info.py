# -*- coding: utf-8 -*-
"""
ARKET 商品信息抓取 → TXT（沿用 common.ingest.txt_writer.format_txt 统一格式）

数据源：/_next/data/{buildId}/en-gb/product/{uri}.json 里的 productDetails.product
- 编码：sku（10 位货号 = 7 位款号 + 3 位颜色，如 1300864013），每个颜色一个商品
- 价格：priceBeforeDiscountAsNumber = 原价，priceAsNumber = 现价（单位英镑）
- 尺码：items[].name，stock 三档 yes / few / no → DEFAULT_STOCK_COUNT / STOCK_FEW_COUNT / 0，items[].ean 作为 EAN
- 性别：pr_gender（Female / Male）优先，否则按 links_meta.json 里的所属类目推断
- 材质：var_material_composition_desc（JSON：Shell / Lining 各成分百分比）

省请求：一个商品的详情里带着同款其他颜色的完整数据（relatedProducts, relation == "variant"），
抓到后先缓存，轮到那些颜色时直接用，不再请求（USE_VARIANT_CACHE = False 可关闭）。

同时把 编码 → 图片 URL / 所属类目 / 尺码 存到 PRODUCT_META_FILE，下载图片和尺码表直接读它。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from bs4 import BeautifulSoup

from config import ARKET, DEFAULT_STOCK_COUNT
from common.ingest.txt_writer import format_txt
from brands.arket.arket_api import (
    ProductGone,
    category_uris,
    code_from_url,
    fetch_product,
    image_urls,
    product_code,
    product_url,
    uri_from_url,
    variant_products,
)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

USE_VARIANT_CACHE = True
STOCK_FEW_COUNT = int(ARKET.get("STOCK_FEW_COUNT", DEFAULT_STOCK_COUNT))
META_FILE = Path(ARKET["PRODUCT_META_FILE"])

_ZERO_WIDTH = re.compile(r"[\u200b\u200c\u200d\ufeff]")


def _clean(s) -> str:
    return re.sub(r"\s+", " ", _ZERO_WIDTH.sub("", str(s or ""))).strip()


def _to_float(v) -> float:
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return 0.0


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
def _html_text(html: str) -> str:
    return _clean(BeautifulSoup(html or "", "html.parser").get_text(" "))


def parse_feature(product: dict) -> str:
    """
    pr_alt_long_description_desc 结构：
        <p>介绍</p><ul><li>Pure cashmere. Soft and warm...</li>...</ul>
        <p><strong>Technical specifications</strong></p><ul><li>Fit: Relaxed fit</li>...</ul>
    卖点取每条 li 的第一句；技术规格整条保留。识别不到时用 pr_fit / 衣长 / 袖长兜底。
    """
    soup = BeautifulSoup(product.get("pr_alt_long_description_desc") or "", "html.parser")
    parts: List[str] = []
    for li in soup.find_all("li"):
        text = _clean(li.get_text(" "))
        if not text:
            continue
        if re.match(r"^[A-Za-z ]{2,25}:\s", text):   # Fit: Relaxed fit
            part = text
        else:
            part = text.split(". ")[0].rstrip(".")
        if part and part not in parts:
            parts.append(part)
    if not parts:
        for key in ("pr_fit", "pr_garment_length", "pr_sleeve_length"):
            v = _clean(product.get(key))
            if v and v not in parts:
                parts.append(v)
    return " | ".join(parts)


def parse_material(product: dict) -> str:
    """Shell: 75% Wool, 25% Polyamide; Lining: 100% Viscose（只有一组时省略 Shell:）"""
    try:
        groups = json.loads(product.get("var_material_composition_desc") or "[]")
    except (TypeError, ValueError):
        groups = []
    out: List[str] = []
    for g in groups or []:
        mats = [
            f"{m.get('percentage')}% {_clean(m.get('material'))}"
            for m in g.get("materials") or []
            if m.get("material") and m.get("percentage") is not None
        ]
        if not mats:
            continue
        label = _clean(g.get("type"))
        out.append((f"{label}: " if label and len(groups) > 1 else "") + ", ".join(mats))
    if out:
        return "; ".join(out)
    fibres = product.get("pr_sub_fibres") or []
    return ", ".join(_clean(f) for f in fibres if f)


def _size_name(raw: str) -> str:
    s = _clean(raw)
    return "One Size" if s.upper() in ("ONESIZE", "ONE SIZE", "OS") else s


def parse_sizes(product: dict) -> Tuple[Dict[str, str], Dict[str, dict]]:
    size_map: Dict[str, str] = {}
    size_detail: Dict[str, dict] = {}
    for it in product.get("items") or []:
        size = _size_name(it.get("name") or "")
        if not size:
            continue
        stock = (it.get("stock") or "").lower()
        count = DEFAULT_STOCK_COUNT if stock == "yes" else STOCK_FEW_COUNT if stock == "few" else 0
        # 同尺码多条时，任一有货即有货
        if size_map.get(size) == "有货":
            continue
        size_map[size] = "有货" if count > 0 else "无货"
        size_detail[size] = {
            "stock_count": count,
            "ean": _clean(it.get("ean") or it.get("sku")) or "0000000000000",
        }
    return size_map, size_detail


def _gender(product: dict, url: str, links_meta: Dict[str, dict]) -> str:
    g = (product.get("pr_gender") or "").lower()
    if g in ("female", "women", "woman"):
        return "Women"
    if g in ("male", "men", "man"):
        return "Men"
    genders = (links_meta.get(url) or {}).get("genders") or []
    if len(genders) == 1:
        return genders[0]
    groups = [x.lower() for x in product.get("pr_customer_group") or []]
    if groups == ["woman"]:
        return "Women"
    if groups == ["man"]:
        return "Men"
    top = (product.get("categoryUri") or "").split("/")[0].lower()
    return {"women": "Women", "men": "Men"}.get(top, "Unisex")


def parse_arket_product(product: dict, url: str, links_meta: Dict[str, dict]) -> dict:
    name = _clean(product.get("name") or product.get("defaultName"))
    colour = _clean(product.get("var_pdp_color_desc") or product.get("variantName")
                    or product.get("var_colour_desc_desc"))

    price = _to_float(product.get("priceAsNumber"))
    before = _to_float(product.get("priceBeforeDiscountAsNumber"))
    original = before if before > price else price

    description = _html_text(product.get("descriptionHtml")) or _clean(
        product.get("pr_long_description_desc") or product.get("description"))
    size_map, size_detail = parse_sizes(product)
    style_category = _clean(product.get("pr_product_type_name")
                            or product.get("pr_presentation_product_type_desc"))
    feature = parse_feature(product)
    if not feature and description:
        # 配件多半没有卖点列表：取描述第一句（与 TOAST 一致）
        feature = description.split(". ")[0].rstrip(".")

    return {
        "Product Code": product_code(product),
        "Product Name": name or "No Name",
        "Product Description": description or "No Data",
        "Product Gender": _gender(product, url, links_meta),
        "Product Color": colour,
        "Product Price": str(original),
        "Adjusted Price": str(price or original),
        "Product Material": parse_material(product) or "No Data",
        "Style Category": style_category,
        "Feature": feature or "No Data",
        "SizeMap": size_map,
        "SizeDetail": size_detail,
        "Site Name": _clean(product.get("brandName")) or "ARKET",
        "Source URL": url,
    }


def product_meta_entry(product: dict, url: str, gender: str) -> dict:
    return {
        "url": url,
        "name": _clean(product.get("name")),
        "gender": gender,
        "brand": _clean(product.get("brandName")),
        "assortment": product.get("pr_assortment_type") or "",
        "product_type": _clean(product.get("pr_product_type_name")
                               or product.get("pr_presentation_product_type_desc")),
        "categories": category_uris(product),
        "sizes": [_size_name(it.get("name") or "") for it in product.get("items") or [] if it.get("name")],
        "images": image_urls(product),
    }


# ================= 主流程 =================
def arket_fetch_all(
    urls_file: Optional[Path] = None,
    save_dir: Optional[Path] = None,
) -> None:
    """
    顺序抓取（浏览器内 fetch 本来就只能一个一个来，全局节流见 arket_api.MIN_INTERVAL）。
    urls_file 默认 LINKS_FILE；补抓缺失 / 空数据商品时传对应的链接文件。
    """
    urls_file = Path(urls_file or ARKET["LINKS_FILE"])
    save_dir = Path(save_dir or ARKET["TXT_DIR"])
    save_dir.mkdir(parents=True, exist_ok=True)

    with open(urls_file, "r", encoding="utf-8") as f:
        urls = list(dict.fromkeys(u.strip() for u in f if u.strip()))
    # 补抓用的链接文件和 LINKS_FILE 在同一目录，links_meta.json 也在那里
    links_meta = _load_links_meta(urls_file) or _load_links_meta(Path(ARKET["LINKS_FILE"]))
    product_meta = load_product_meta()
    brand_filter = ARKET.get("BRAND_FILTER")

    print(f"📦 共 {len(urls)} 个链接，开始抓取 → {save_dir}")
    cache: Dict[str, dict] = {}
    ok = from_cache = skipped = 0
    errs: List[str] = []
    try:
        for i, url in enumerate(urls, 1):
            try:
                code = code_from_url(url)
                product = cache.pop(code, None) if (USE_VARIANT_CACHE and code) else None
                if product is not None:
                    from_cache += 1
                else:
                    product = fetch_product(url)
                    if USE_VARIANT_CACHE:
                        for v in variant_products(product):
                            cache[product_code(v)] = v
                canonical = product_url(product.get("uri") or uri_from_url(url))

                brand = _clean(product.get("brandName"))
                if brand_filter and brand not in brand_filter:
                    skipped += 1
                    print(f"⏭️ {i:04d} 非目标品牌 {brand}：{url}")
                    continue

                info = parse_arket_product(product, canonical, links_meta)
                format_txt(info, save_dir / f"{info['Product Code']}.txt", brand="arket")
                product_meta[info["Product Code"]] = product_meta_entry(
                    product, canonical, info["Product Gender"])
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
                print(f"   进度 {i}/{len(urls)}（成功 {ok}，其中复用同款颜色数据 {from_cache}）")
                _save_product_meta(product_meta)
    finally:
        _save_product_meta(product_meta)

    print(f"🎯 完成：成功 {ok}（复用同款颜色数据 {from_cache}），跳过 {skipped}，失败 {len(errs)}，输出目录：{save_dir}")
    if errs:
        print("⚠️ 失败示例：", errs[:5])


if __name__ == "__main__":
    arket_fetch_all()
