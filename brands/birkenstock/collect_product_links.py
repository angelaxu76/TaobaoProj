# -*- coding: utf-8 -*-
"""
Birkenstock UK 商品链接采集 → publication/product_links.txt（一行一个颜色，不区分宽度）

逐个类目翻页（?start=N&sz=24，站点固定每页 24 个），男女通用款会同时出现在男、女类目里，按链接去重。
护理用品 / 袜子 / 鞋垫不在这些类目下；职业鞋（professional）默认不抓，需要时在 CATEGORIES 里打开。

    python -m brands.birkenstock.collect_product_links
"""
from __future__ import annotations

import re
from pathlib import Path

from brands.birkenstock.helpers_local.site import BASE_URL, PRODUCT_LINK_RE, clean_url, get_soup
from config import BIRKENSTOCK

CATEGORIES = [
    "women/sandals", "women/shoes", "women/slippers",
    "men/sandals", "men/shoes", "men/slippers",
    "kids/sandals", "kids/shoes", "kids/slippers",
    "last-seasons/women", "last-seasons/men",
    # "professional/all",
]
PAGE_SIZE = 24
MAX_PAGES = 80
# 实际抓到的数量低于类目页标注数量的这个比例，视为站点改版或被拦截，中止
MIN_COMPLETE_RATE = 0.9


def collect_category(category: str) -> set[str]:
    links: set[str] = set()
    tiles_seen = expected = 0
    for page in range(MAX_PAGES):
        soup = get_soup(f"{BASE_URL}/gb/{category}/", {"start": page * PAGE_SIZE, "sz": PAGE_SIZE})
        if not expected:
            m = re.search(r"(\d+)\s+products?\b", soup.get_text(" ", strip=True), re.IGNORECASE)
            expected = int(m.group(1)) if m else 0
        tiles = soup.select(".b-product_tile")
        for tile in tiles:
            a = tile.find("a", href=PRODUCT_LINK_RE)
            if a:
                links.add(clean_url(a["href"]))
        tiles_seen += len(tiles)
        if not tiles or (expected and tiles_seen >= expected):
            break
    print(f"✅ {category}: {len(links)} 个（页面标注 {expected or '未知'}）", flush=True)
    if not links or len(links) < expected * MIN_COMPLETE_RATE:
        raise RuntimeError(f"类目 {category} 只抓到 {len(links)}/{expected} 个，疑似页面改版或被拦截")
    return links


def birkenstock_get_links() -> None:
    all_links: set[str] = set()
    for category in CATEGORIES:
        all_links |= collect_category(category)

    out = Path(BIRKENSTOCK["LINKS_FILE"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(sorted(all_links)), encoding="utf-8")
    print(f"\n🎯 共 {len(all_links)} 条商品链接 → {out}")


if __name__ == "__main__":
    birkenstock_get_links()
