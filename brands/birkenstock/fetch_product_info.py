# -*- coding: utf-8 -*-
"""
Birkenstock UK 商品信息抓取 → publication/TXT/{货号}.txt

宽度（重要）：
  一个颜色页通常有 Regular（标准宽）和 Narrow（窄宽）两种宽度，官网是两个独立的 7 位货号，
  如 1031426 / 1031465。页面默认显示的是两种宽度【合并】后的尺码库存：某个尺码只有窄宽有货时也显示
  有货。所以必须带宽度参数打开商品页，分别取该宽度的货号和库存，每个宽度写一个 TXT。
  窄宽的 Product Name 末尾加 "Narrow Fit"，标题里显示为"窄版"。
  只有一种宽度的款式只请求一次。

类目 / 性别：来自页面 data-analytics（item_category4 / item_category5），归一成 common/product/shoe_style.py 的 key。
库存：官网只给有货 / 无货，有货写 DEFAULT_STOCK_COUNT。

    python -m brands.birkenstock.fetch_product_info
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from bs4 import BeautifulSoup

from brands.birkenstock.helpers_local.site import ProductGone, clean_url, get_soup, width_params, width_url
from common.ingest.txt_writer import format_txt
from common.product.shoe_style import DEFAULT_STYLE
from config import BIRKENSTOCK, DEFAULT_STOCK_COUNT

TXT_DIR = Path(BIRKENSTOCK["TXT_DIR"])
WIDTHS = tuple(BIRKENSTOCK["WIDTHS"])
MAX_WORKERS = 4

# item_category4 → Style Category
STYLE_MAP = {
    "one-strap sandals": "slide sandals",
    "two-strap sandals": "slide sandals",
    "multi-strap sandals": "strap sandals",
    "with an ankle strap": "strap sandals",
    "thong sandals": "thong sandals",
    "clogs": "clog mules",
    "mule": "clog mules",
    "mules": "clog mules",
    "clog with backstrap": "clog mules",
    "slippers": "slippers",
    "boots": "boots",
    "loafer / slip on": "loafers",
    "ballet flats": "ballet flats",
    "sneakers": "casual shoes",
    "lace-up shoes": "casual shoes",
}


# 类目页里混有的配件，不上架
NON_SHOE_TYPES = re.compile(r"sock|insole|footbed|care|belt|bag|accessor", re.IGNORECASE)


def _text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip() if node else ""


def _float(value) -> float:
    m = re.search(r"\d+(?:\.\d+)?", str(value or "").replace(",", ""))
    return float(m.group()) if m else 0.0


def parse_gender(info: dict, sizes) -> str:
    if "kids" in (info.get("item_category") or "").lower():
        return "童款"
    gender = {"women": "女款", "men": "男款", "girls": "童款", "boys": "童款"}.get(
        (info.get("item_category5") or "").lower())
    if gender:
        return gender
    # Unisex：女款 35~42、男款 39~46。没有女款小码、只有大码的算男款，其余用默认值
    numbers = [float(s) for s in sizes if re.fullmatch(r"\d+(?:\.\d+)?", s)]
    if numbers and min(numbers) >= 38 and max(numbers) > 43:
        return "男款"
    return BIRKENSTOCK["UNISEX_GENDER"]


def parse_style(info: dict) -> str:
    raw = (info.get("item_category4") or "").strip().lower()
    if raw in STYLE_MAP:
        return STYLE_MAP[raw]
    fallback = "slippers" if "homeshoes" in (info.get("item_category") or "").lower() else (
        "strap sandals" if "sandal" in raw else "boots" if "boot" in raw else DEFAULT_STYLE)
    print(f"⚠️ 未登记的官网类目 {raw!r}（{info.get('item_name')}）→ 按 {fallback}，请补充 STYLE_MAP")
    return fallback


def parse_prices(soup: BeautifulSoup) -> tuple[float, float]:
    """(原价, 现价)"""
    block = soup.select_one(".b-product_details-price [data-price]")
    current = _float(block["data-price"]) if block else 0.0
    old = _float(_text(soup.select_one(".b-product_details-price [data-tau-price=old]")))
    if current <= 0:
        raise ValueError("取不到价格")
    return max(old, current), current


def parse_sizes(soup: BeautifulSoup) -> dict[str, bool]:
    """EU 尺码 → 是否有货"""
    sizes: dict[str, bool] = {}
    for btn in soup.select("#panel-EU [data-tau-size-id]"):
        m = re.match(r"Size\s+(\d+(?:[.,/-]\d+)?)", btn.get("aria-label") or "")
        if m:
            sizes[m.group(1)] = "m-disabled" not in btn.get("class", [])
    if not sizes:
        raise ValueError("取不到 EU 尺码")
    return sizes


def parse_product(soup: BeautifulSoup, url: str, width: str) -> dict:
    """解析已选定宽度的商品页"""
    detail = soup.select_one("[data-widget=productDetail]")
    info = json.loads(detail["data-analytics"])

    code = _text(soup.select_one("[data-tau=product_details_id]"))
    if not re.fullmatch(r"\d{4,7}", code):
        raise ValueError(f"货号未定位到单一宽度: {code!r}")

    bullets = [t for li in soup.select(".product-description-list li") if (t := _text(li))]
    material = next((b.split(":", 1)[1].strip() for b in bullets if b.lower().startswith("upper:")), "")
    if not material:
        m = re.search(r'"material":"([^"]+)"', soup.decode())
        material = m.group(1) if m else "No Data"

    original, current = parse_prices(soup)
    sizes = parse_sizes(soup)
    name = (info.get("item_name") or "").strip()
    return {
        "Product Code": code.zfill(7),
        "Product Name": f"{name} Narrow Fit" if width == "S" else name,
        "Product Description": _text(soup.select_one(".product-description-text")) or name,
        "Product Gender": parse_gender(info, sizes),
        "Product Color": info.get("item_color") or "No Data",
        "Product Price": f"{original:.2f}",
        "Adjusted Price": f"{current:.2f}",
        "Product Material": material,
        "Style Category": parse_style(info),
        "Feature": " | ".join(bullets) or "No Data",
        "SizeMap": {s: "有货" if ok else "无货" for s, ok in sizes.items()},
        "SizeDetail": {s: {"stock_count": DEFAULT_STOCK_COUNT if ok else 0, "ean": ""} for s, ok in sizes.items()},
        "Source URL": width_url(url, width),
    }


def _load(url: str, width: str) -> tuple[BeautifulSoup, str, set[str]]:
    """打开指定宽度的页面 → (soup, 实际选中的宽度, 有货的全部宽度)"""
    soup = get_soup(clean_url(url), width_params(url, width))
    if not soup.select_one("[data-widget=productDetail]"):
        raise ProductGone("不是商品页（已下架）")
    buttons = soup.select("[data-tau-width-id]")
    selected = next((b["data-tau-width-id"] for b in buttons if b.get("aria-checked") == "true"), "")
    available = {b["data-tau-width-id"] for b in buttons if "m-disabled" not in b.get("class", [])}
    return soup, selected, available


def fetch_product(url: str) -> list[dict]:
    """一个颜色 → 每个宽度一条记录；袜子等配件返回空列表"""
    soup, selected, available = _load(url, "N")
    info = json.loads(soup.select_one("[data-widget=productDetail]")["data-analytics"])
    if NON_SHOE_TYPES.search(info.get("item_category4") or ""):
        print(f"⏭️ 不是鞋，跳过: {info.get('item_name')}（{info['item_category4']}）")
        return []
    records = []
    # 没有宽度选项的款式按标准宽处理；只有窄宽的款式，站点会自动选中 S
    if (selected or "N") in WIDTHS and (selected or not available):
        records.append(parse_product(soup, url, selected or "N"))
    for width in sorted(available - {selected}):
        if width not in WIDTHS:
            continue
        other, actual, _ = _load(url, width)
        if actual != width:
            raise ValueError(f"宽度 {width} 未选中（实际 {actual!r}）")
        records.append(parse_product(other, url, width))
    return records


def process_url(url: str) -> list[str]:
    codes = []
    for info in fetch_product(url):
        format_txt(info, TXT_DIR / f"{info['Product Code']}.txt", brand="birkenstock")
        codes.append(info["Product Code"])
    return codes


def birkenstock_fetch_info(links_file: str | Path | None = None, max_workers: int = MAX_WORKERS) -> None:
    lines = Path(links_file or BIRKENSTOCK["LINKS_FILE"]).read_text(encoding="utf-8").splitlines()
    # 数据库里的链接带宽度参数，去参后同一颜色只抓一次
    urls = sorted({clean_url(line) for line in lines if line.strip()})
    print(f"📄 共 {len(urls)} 个颜色页，线程 {max_workers}")
    TXT_DIR.mkdir(parents=True, exist_ok=True)

    written: dict[str, str] = {}
    gone, failed = [], []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {ex.submit(process_url, u): u for u in urls}
        for i, fut in enumerate(as_completed(futures), 1):
            url = futures[fut]
            try:
                for code in fut.result():
                    if code in written:
                        print(f"⚠️ 货号 {code} 重复: {written[code]} / {url}")
                    written[code] = url
            except ProductGone as e:
                print(f"⏭️ 已下架，跳过: {url}（{e}）")
                gone.append(url)
            except Exception as e:
                print(f"❌ 失败: {url} | {type(e).__name__}: {e}")
                failed.append(url)
            if i % 25 == 0 or i == len(urls):
                print(f"📊 进度 {i}/{len(urls)}，货号 {len(written)}，下架 {len(gone)}，失败 {len(failed)}", flush=True)

    fail_file = TXT_DIR.parent / "failed_urls.txt"
    fail_file.write_text("\n".join(failed), encoding="utf-8")
    print(f"\n✅ 完成：{len(written)} 个货号，下架 {len(gone)}，失败 {len(failed)}" + (f" → {fail_file}" if failed else ""))


if __name__ == "__main__":
    birkenstock_fetch_info()
