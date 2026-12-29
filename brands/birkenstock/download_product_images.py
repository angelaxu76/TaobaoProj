# -*- coding: utf-8 -*-
"""
Birkenstock 商品图下载 → publication/image_download/{货号}_{视角}.jpg

官网图片名是 {标准宽货号}_{视角}.jpg；窄宽和标准宽外观一样，共用同一套图，保存时改成窄宽自己的货号。
上脚图（look / closeup，有真人）不下载。商品链接从 TXT 读，TXT 没有再查库存表。

    python -m brands.birkenstock.download_product_images
"""
from __future__ import annotations

import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import psycopg2

from brands.birkenstock.helpers_local.site import clean_url, get
from common.product.shoe_style import txt_field
from config import BIRKENSTOCK

IMAGE_DIR = Path(BIRKENSTOCK["IMAGE_DOWNLOAD"])
IMAGE_SIZE = 1600
SKIP_VIEWS = re.compile(r"look|closeup|model|foot", re.IGNORECASE)
MAX_WORKERS = 4

_IMAGE_RE = re.compile(r"https://www\.birkenstock\.com/dw/image/[^\"'?\s\\]+?/(\d{4,8})/\1(?:_([A-Za-z0-9_]+))?\.(?:jpg|png)")


def load_urls(codes: list[str]) -> dict[str, str]:
    urls = {}
    for code in codes:
        txt = Path(BIRKENSTOCK["TXT_DIR"]) / f"{code}.txt"
        if txt.exists():
            urls[code] = txt_field(txt.read_text(encoding="utf-8"), "Source URL")
    missing = [c for c in codes if not urls.get(c)]
    if missing:
        with psycopg2.connect(**BIRKENSTOCK["PGSQL_CONFIG"]) as conn, conn.cursor() as cur:
            cur.execute(f"SELECT DISTINCT product_code, product_url FROM {BIRKENSTOCK['TABLE_NAME']} "
                        "WHERE product_code = ANY(%s)", (missing,))
            urls.update(cur.fetchall())
    for code in codes:
        if not urls.get(code):
            print(f"⚠️ 找不到商品链接: {code}")
    return {c: clean_url(u) for c, u in urls.items() if u}


def find_images(html: str) -> dict[str, str]:
    """本颜色的图片 {视角: 地址}；页面里还有其他颜色的缩略图，按 Item no. 过滤"""
    m = re.search(r'data-tau="product_details_id"[^>]*>\s*([\d/]+)', html)
    own = {c.lstrip("0") for c in m.group(1).split("/")} if m else set()
    images: dict[str, str] = {}
    for hit in _IMAGE_RE.finditer(html):
        view = hit.group(2) or "main"
        if hit.group(1).lstrip("0") in own and not SKIP_VIEWS.search(view):
            images.setdefault(view, hit.group(0))
    return images


def download_for_url(url: str, codes: list[str]) -> str:
    images = find_images(get(url).text)
    if not images:
        return f"⚠️ 没有图片: {'/'.join(codes)} {url}"
    for view, src in images.items():
        content = get(src, {"sw": IMAGE_SIZE, "sh": IMAGE_SIZE, "sm": "fit", "q": 90}).content
        for code in codes:
            (IMAGE_DIR / f"{code}_{view}.jpg").write_bytes(content)
    return f"✅ {'/'.join(codes)}: {len(images)} 张（{', '.join(images)}）"


def download_images_by_code_file(code_file: str | Path, max_workers: int = MAX_WORKERS) -> None:
    codes = list(dict.fromkeys(c.strip() for c in Path(code_file).read_text(encoding="utf-8").splitlines() if c.strip()))
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    by_url: dict[str, list[str]] = defaultdict(list)
    for code, url in load_urls(codes).items():
        by_url[url].append(code)
    print(f"📦 {len(codes)} 个货号，{len(by_url)} 个颜色页")
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {ex.submit(download_for_url, u, c): c for u, c in by_url.items()}
        for fut in as_completed(futures):
            try:
                print(fut.result(), flush=True)
            except Exception as e:
                print(f"❌ {'/'.join(futures[fut])}: {e}", flush=True)
    print("🎯 图片下载完成")


if __name__ == "__main__":
    download_images_by_code_file(Path(BIRKENSTOCK["OUTPUT_DIR"]) / "publication_codes.txt")
