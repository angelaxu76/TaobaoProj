# -*- coding: utf-8 -*-
"""
Marks & Spencer 商品链接抓取（列表页 __NEXT_DATA__，无需浏览器）

- 类目来自 MARKSANDSPENCER["COLLECTIONS"]
- 按官网返回的商品总数翻页：页码超出时官网会跳回第 1 页并去掉品牌筛选，不能靠“抓到空页”判断结束
- 链接里带了官网的品牌筛选，但类目改地址等情况下会失效，所以再按商品自带的品牌过滤一次（BRAND_FILTER）
- 输出：
    LINKS_FILE           全部商品链接（去重、排序）
    links_{类目}.txt     每个类目的链接
    links_meta.json      url -> 所属类目/性别，fetch 时用于补性别
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from config import MARKSANDSPENCER
from brands.marksandspencer.ms_api import SITE_ROOT, color_from_url, fetch_page

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

PAGE_SIZE = 48
MNS_FILTER = "filter=Brand%253DM%2526S"   # 官网的 Brand = M&S 筛选


def _write_lines(path: Path, lines: Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for line in lines:
            f.write(line + "\n")


def _fetch_list_page(coll: str, page: int) -> Tuple[dict, str]:
    """返回 (搜索结果, 最终类目路径)"""
    url = f"{SITE_ROOT}/l/{coll}?{MNS_FILTER}" + (f"&page={page}" if page > 1 else "")
    _, props, final_url = fetch_page(url)
    final_coll = urlparse(final_url).path.partition("/l/")[2].strip("/")
    if page > 1 and f"page={page}" not in final_url:
        return {"totalItems": 0, "products": []}, final_coll      # 被跳回第 1 页 = 已经没有更多
    return props["serverSideGqlResponseFed"]["productPageData"]["search"]["results"], final_coll


def iter_collection_products(coll: str) -> List[dict]:
    result, final_coll = _fetch_list_page(coll, 1)
    if final_coll and final_coll != coll:
        # 类目改了地址：跳转时筛选和页码都会丢，必须换成新地址重新请求，否则只能拿到第 1 页
        print(f"   ↪️ 类目地址已变为 {final_coll}，请更新 cfg/brands/marksandspencer.py 的 COLLECTIONS")
        coll = final_coll
        result, _ = _fetch_list_page(coll, 1)

    products = list(result["products"])
    total, page = result.get("totalItems") or 0, 1
    # 各页是官网不同时间的缓存，总数会有出入，按见过的最大值翻页
    while page * PAGE_SIZE < total:
        page += 1
        result, _ = _fetch_list_page(coll, page)
        if not result["products"]:
            break
        products += result["products"]
        total = max(total, result.get("totalItems") or 0)
    return products


def _product_url(product: dict) -> str:
    """seoPath 里还带 image= 参数，只保留颜色。"""
    path = product["seoPath"]
    color = color_from_url(path)
    base = urljoin(SITE_ROOT, path.split("?")[0])
    return f"{base}?color={color}" if color else base


def ms_get_links(
    collections: Optional[Dict[str, str]] = None,
    output_file: Optional[Path] = None,
) -> Path:
    collections = collections or MARKSANDSPENCER["COLLECTIONS"]
    out_path = Path(output_file) if output_file else Path(MARKSANDSPENCER["LINKS_FILE"])
    brands = MARKSANDSPENCER.get("BRAND_FILTER")

    meta: Dict[str, dict] = {}
    failed: List[str] = []

    for idx, (coll, gender) in enumerate(collections.items(), 1):
        print(f"\n▶ 类目 [{idx}/{len(collections)}]: {coll} ({gender})", flush=True)
        try:
            products = iter_collection_products(coll)
            if not products:
                raise RuntimeError("一个商品都没有（类目地址可能已变）")
        except Exception as e:
            print(f"💥 类目抓取失败：{e}")
            failed.append(coll)
            continue

        cat_links: List[str] = []
        other_brand = sets = 0
        for p in products:
            if brands and p.get("brand") not in brands:
                other_brand += 1
                continue
            url = _product_url(p)
            if "/p/clp" not in url:      # /p/ds...：上下装分开选码的套装页，没有自己的尺码库存
                sets += 1
                continue
            cat_links.append(url)
            m = meta.setdefault(url, {"collections": [], "genders": []})
            if coll not in m["collections"]:
                m["collections"].append(coll)
            if gender and gender not in m["genders"]:
                m["genders"].append(gender)

        _write_lines(out_path.with_name(f"links_{coll.replace('/', '_')}.txt"), sorted(set(cat_links)))
        print(f"   ✅ 共 {len(products)} 个商品，保留 {len(set(cat_links))}，过滤其他品牌 {other_brand}、套装页 {sets}")

    # 有类目失败时不写总链接文件：残缺的链接列表会导致后续 TXT / 入库缺商品
    if failed:
        raise RuntimeError(f"以下类目抓取失败，已中止（未写入 {out_path.name}）：{failed}")

    all_links = sorted(meta)
    _write_lines(out_path, all_links)
    with open(out_path.with_name("links_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)

    print(f"\n📝 已保存 {len(all_links)} 条链接 → {out_path}")
    return out_path


if __name__ == "__main__":
    ms_get_links()
