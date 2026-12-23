# -*- coding: utf-8 -*-
"""
COS 商品链接抓取（Next.js data 路由，浏览器内 fetch）

- 类目来自 COS["COLLECTIONS"]（women/men 的 view-all + 两个 sale 类目）
  view-all 里不含打折商品，打折商品只在 sale 下，所以 sale 必须一起抓
- 每个颜色是一个独立商品（独立链接 / 10 位货号）
- 按 ALLOWED_TOP_CATEGORIES / EXCLUDE_CATEGORY_SEGMENTS / EXCLUDE_PRODUCT_TYPE_KEYWORDS 过滤（不要鞋、香水）
- 输出：
    LINKS_FILE                     全部商品链接（去重、排序）
    links_{类目}.txt               每个类目的链接（类目路径里的 / 换成 _）
    links_meta.json                url -> 所属类目/性别，fetch 时用于补性别
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from config import COS
from brands.cos.cos_api import iter_category_products, product_url

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def _write_lines(path: Path, lines: Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for line in lines:
            f.write(line + "\n")


def _keep(product: dict) -> bool:
    segments = [s for s in (product.get("categoryUri") or "").lower().split("/") if s]
    allowed = [s.lower() for s in COS.get("ALLOWED_TOP_CATEGORIES") or []]
    if allowed and (not segments or segments[0] not in allowed):
        return False
    exclude_seg = {s.lower() for s in COS.get("EXCLUDE_CATEGORY_SEGMENTS") or []}
    if exclude_seg & set(segments):
        return False
    ptype = (product.get("pr_product_type_name") or "").lower()
    return not any(kw.lower() in ptype for kw in COS.get("EXCLUDE_PRODUCT_TYPE_KEYWORDS") or [])


def _gender_of(product: dict, default: str) -> str:
    top = (product.get("categoryUri") or "").split("/")[0].lower()
    return {"women": "Women", "men": "Men"}.get(top, default)


def cos_get_links(
    collections: Optional[Dict[str, str]] = None,
    output_file: Optional[Path] = None,
) -> Path:
    collections = collections or COS["COLLECTIONS"]
    out_path = Path(output_file) if output_file else Path(COS["LINKS_FILE"])

    meta: Dict[str, dict] = {}
    failed: List[str] = []

    for idx, (coll, gender) in enumerate(collections.items(), 1):
        print(f"\n▶ 类目 [{idx}/{len(collections)}]: {coll} ({gender})")
        try:
            products = iter_category_products(coll)
        except Exception as e:
            print(f"💥 类目抓取失败：{e}")
            failed.append(coll)
            if "持续拦截" in str(e):
                # 整站封 IP，后面的类目也抓不到，直接停
                break
            continue

        cat_links: List[str] = []
        skipped = 0
        for p in products:
            if not p.get("uri") or not p.get("categoryUri") or not _keep(p):
                skipped += 1
                continue
            url = product_url(p["categoryUri"], p["uri"])
            cat_links.append(url)
            m = meta.setdefault(url, {"collections": [], "genders": []})
            if coll not in m["collections"]:
                m["collections"].append(coll)
            g = _gender_of(p, gender)  # view-all 里也有少量另一性别的商品，按商品自身类目判断
            if g and g not in m["genders"]:
                m["genders"].append(g)

        _write_lines(out_path.with_name(f"links_{coll.replace('/', '_')}.txt"), sorted(set(cat_links)))
        print(f"   ✅ 共 {len(products)} 个商品，保留 {len(cat_links)}，过滤 {skipped}")

    # 有类目失败时不写总链接文件：残缺的链接列表会导致后续 TXT / 入库缺商品
    if failed:
        raise RuntimeError(f"以下类目抓取失败，已中止（未写入 {out_path.name}）：{failed}")

    all_links = sorted(meta.keys())
    _write_lines(out_path, all_links)
    with open(out_path.with_name("links_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)

    print(f"\n📝 已保存 {len(all_links)} 条链接 → {out_path}")
    return out_path


if __name__ == "__main__":
    cos_get_links()
