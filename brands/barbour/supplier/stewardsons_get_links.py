# -*- coding: utf-8 -*-
"""
Stewardsons (stewardsons.co.uk) | Barbour 商品链接抓取脚本

站点特点 (Shopify, Cloudflare):
- 全店 products.json 接口按 vendor 过滤即可拿到全部 Barbour 商品:
    https://www.stewardsons.co.uk/products.json?limit=250&page=N
  实测全店约 1600 个商品, 其中 vendor="Barbour" 约 1000 个;
  站内 /collections/mens-barbour + /collections/womens-barbour-1 合起来只有约 800 个
  (漏了童装/狗用品/部分配件), 所以不用 collection, 直接拉全店再过滤
- 普通 requests + 浏览器 UA 可访问; PowerShell Invoke-WebRequest 会被 429,
  每次请求前清空 cookie (同 samturner)
- 一个链接一般是"一个颜色"; 少数商品 (约 4 个) 把多个颜色放在同一个商品页里,
  详情抓取阶段 (stewardsons_fetch_info.py) 会按颜色拆分

使用方式:
    python -m brands.barbour.supplier.stewardsons_get_links
"""

from __future__ import annotations

import time

import requests

from config import BARBOUR

BASE_URL = "https://www.stewardsons.co.uk"
PAGE_LIMIT = 250
MAX_PAGES = 40          # 防止接口异常时无限翻页 (全店 1600 个商品 ≈ 7 页)
PAGE_INTERVAL = 3.0
MAX_RETRIES = 5

OUTPUT_PATH = BARBOUR["LINKS_FILES"]["stewardsons"]
OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Accept-Language": "en-GB,en;q=0.9",
}


def _fetch_page(session: requests.Session, page: int) -> list[dict]:
    url = f"{BASE_URL}/products.json"
    for attempt in range(1, MAX_RETRIES + 1):
        # Shopify 对带 _shopify_essential cookie 的后续请求直接 429，每次请求前清空 cookie
        session.cookies.clear()
        resp = session.get(url, params={"limit": PAGE_LIMIT, "page": page}, headers=_HEADERS, timeout=30)
        if resp.status_code != 429:
            resp.raise_for_status()
            return resp.json().get("products", [])
        try:
            wait = float(resp.headers.get("Retry-After") or 0)
        except ValueError:
            wait = 0
        wait = max(wait, 30.0 * 2 ** (attempt - 1))   # 指数退避 30/60/120/240/480s
        print(f"⏳ page={page} 429 限流, 等待 {wait:.0f}s 后重试 ({attempt}/{MAX_RETRIES})")
        time.sleep(wait)
    resp.raise_for_status()
    return []


def is_barbour(p: dict) -> bool:
    return (p.get("vendor") or "").strip().lower() == "barbour"


def fetch_all_barbour_products() -> list[dict]:
    """拉取全店 products.json, 只返回 vendor=Barbour 的商品对象 (get_links / fetch_info 共用)"""
    session = requests.Session()
    products: list[dict] = []
    total = 0
    for page in range(1, MAX_PAGES + 1):
        batch = _fetch_page(session, page)
        if not batch:
            break
        total += len(batch)
        products.extend(p for p in batch if is_barbour(p))
        print(f"✅ page={page}: 返回 {len(batch)} 条, Barbour 累计 {len(products)} / 全店累计 {total}")
        time.sleep(PAGE_INTERVAL)
    return products


def product_url(handle: str) -> str:
    return f"{BASE_URL}/products/{handle}"


def stewardsons_get_links():
    print("🚀 开始抓取 Stewardsons | Barbour 商品链接 (全店 products.json, vendor=Barbour)")

    all_links = {
        product_url(handle)
        for p in fetch_all_barbour_products()
        if (handle := (p.get("handle") or "").strip())
    }
    if not all_links:
        raise RuntimeError("Stewardsons 未获取到任何 Barbour 商品链接")

    sorted_links = sorted(all_links)
    OUTPUT_PATH.write_text("\n".join(sorted_links), encoding="utf-8")

    print("\n🎯 抓取完成")
    print(f"📦 共提取 {len(sorted_links)} 条商品链接")
    print(f"💾 已保存至：{OUTPUT_PATH}")


if __name__ == "__main__":
    stewardsons_get_links()
