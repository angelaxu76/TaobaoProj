# -*- coding: utf-8 -*-
"""
SCARPA UK（Shopify）商品链接采集 → publication/product_links.txt（一行一个颜色）

全店 products.json（每页 250 条，共约 260 个商品）带标题 / 描述 / 尺码 / 价格 / 是否有货 / EAN，
这里顺便按 product_type 判断鞋款类型，剔除鞋带、护理用品、服装、礼品卡，以及 mondo 尺码的滑雪靴。
注意：Shopify 对带 cookie 的后续请求会直接 429，每次请求前清空 cookie（同 samturner / stewardsons）。

    python -m brands.scarpa.collect_product_links
"""
from __future__ import annotations

import re
import time
from pathlib import Path

import requests

from config import SCARPA

BASE_URL = "https://www.scarpa.co.uk"
PAGE_LIMIT = 250
MAX_PAGES = 10
REQUEST_INTERVAL = 2.0
MAX_ATTEMPTS = 5
MIN_PRODUCTS = 50      # 少于这个数视为接口异常，中止，避免把整店当成下架

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
}
_session = requests.Session()
_session.headers.update(_HEADERS)
_last_at = 0.0

SKI_TYPE_RE = re.compile(r"alpine touring|all mountain|telemark", re.IGNORECASE)
_BOOT_RE = re.compile(r"\bboots?\b", re.IGNORECASE)

# product_type → Style Category（key 见 common/product/shoe_style.py）；"walking" 表示再按 boot / shoe 细分
TYPE_STYLE = {
    "casual shoes": "casual",
    "hiking": "walking",
    "trekking": "walking",
    "kids": "kids",
    "mountain elite": "mountain boots",
    "high altitude": "mountain boots",
    "dry tooling": "mountain boots",
    "relaxed fit": "climbing shoes",
    "precision": "climbing shoes",
    "specialised performance": "climbing shoes",
    "short distance": "trail running shoes",
    "medium distance": "trail running shoes",
    "long distance": "trail running shoes",
    "fast & light orientated": "approach shoes",
    "crossover orientated": "approach shoes",
    "climbing orientated": "approach shoes",
}


def get(url: str, params: dict | None = None) -> requests.Response:
    """单线程节流 GET；429/5xx/网络错误退避重试，其余状态码原样返回"""
    global _last_at
    error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        time.sleep(max(0.0, _last_at + REQUEST_INTERVAL - time.monotonic()))
        _session.cookies.clear()
        wait = 15.0 * attempt
        try:
            r = _session.get(url, params=params, timeout=60)
            if r.status_code != 429 and r.status_code < 500:
                return r
            error = f"HTTP {r.status_code}"
            retry_after = r.headers.get("Retry-After") or ""
            wait = max(wait, float(retry_after) if retry_after.isdigit() else 0)
        except (requests.ConnectionError, requests.Timeout) as e:
            error = str(e)
        finally:
            _last_at = time.monotonic()
        if attempt < MAX_ATTEMPTS:
            print(f"  ⏳ {error}，{wait:.0f}s 后重试（{attempt}/{MAX_ATTEMPTS}）: {url}", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"请求失败 {url}: {error}")


def fetch_all_products() -> list[dict]:
    products: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        r = get(f"{BASE_URL}/products.json", {"limit": PAGE_LIMIT, "page": page})
        r.raise_for_status()
        batch = r.json().get("products", [])
        products += batch
        if len(batch) < PAGE_LIMIT:
            break
    if len(products) < MIN_PRODUCTS:
        raise RuntimeError(f"products.json 只返回 {len(products)} 个商品，疑似接口异常")
    return products


def shoe_style(p: dict) -> str | None:
    """归一后的 Style Category；不是要上架的鞋返回 None"""
    ptype = (p.get("product_type") or "").strip()
    text = f"{p.get('title') or ''} {(p.get('handle') or '').replace('-', ' ')}"
    if SKI_TYPE_RE.search(ptype):
        return "boots" if SCARPA["INCLUDE_SKI_BOOTS"] else None
    if not any("size" in (o.get("name") or "").lower() for o in p.get("options") or []):
        return None
    style = TYPE_STYLE.get(ptype.lower())
    if style is None:
        if ptype:
            print(f"⚠️ 未登记的 product_type {ptype!r}: {p.get('title')} → 跳过，需要的话补充 TYPE_STYLE")
        return None
    is_boot = bool(_BOOT_RE.search(text) or re.search(r"\bmid\b", text, re.IGNORECASE))
    if style == "walking":
        return "hiking boots" if is_boot else "hiking shoes"
    if style == "casual":
        return "boots" if is_boot else "casual shoes"
    if style == "kids":
        return "climbing shoes" if re.search(r"reflex|climb", text, re.IGNORECASE) else (
            "hiking boots" if is_boot else "hiking shoes")
    return style


def product_url(handle: str) -> str:
    return f"{BASE_URL}/products/{handle}"


def scarpa_get_links() -> None:
    products = fetch_all_products()
    links = sorted(product_url(p["handle"]) for p in products if shoe_style(p))
    out = Path(SCARPA["LINKS_FILE"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(links), encoding="utf-8")
    print(f"🎯 全店 {len(products)} 个商品，鞋款 {len(links)} 个 → {out}")


if __name__ == "__main__":
    scarpa_get_links()
