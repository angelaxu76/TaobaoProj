# -*- coding: utf-8 -*-
"""
SCARPA 商品图下载 → publication/image_download/{货号}_{序号}.jpg

图片地址直接用全店 products.json（官网展示顺序），webp 统一转成白底 JPG。
货号 → 商品用 TXT 里的 Source URL 对应，TXT 没有再查库存表。

    python -m brands.scarpa.download_product_images
"""
from __future__ import annotations

import io
from pathlib import Path

import psycopg2
from PIL import Image

from brands.scarpa.collect_product_links import fetch_all_products, get
from common.product.shoe_style import txt_field
from config import SCARPA

IMAGE_DIR = Path(SCARPA["IMAGE_DOWNLOAD"])
IMAGE_WIDTH = 1600
MAX_IMAGES = 8
MIN_BACKGROUND = 230   # 四角都比这个亮才当作浅色底


def load_handles(codes: list[str]) -> dict[str, str]:
    urls = {}
    for code in codes:
        txt = Path(SCARPA["TXT_DIR"]) / f"{code}.txt"
        if txt.exists():
            urls[code] = txt_field(txt.read_text(encoding="utf-8"), "Source URL")
    missing = [c for c in codes if not urls.get(c)]
    if missing:
        with psycopg2.connect(**SCARPA["PGSQL_CONFIG"]) as conn, conn.cursor() as cur:
            cur.execute(f"SELECT DISTINCT product_code, product_url FROM {SCARPA['TABLE_NAME']} "
                        "WHERE product_code = ANY(%s)", (missing,))
            urls.update(cur.fetchall())
    return {c: u.split("?")[0].rstrip("/").rsplit("/", 1)[-1] for c, u in urls.items() if u}


def whiten_background(im: Image.Image) -> Image.Image:
    """官网图多是浅灰底，直接补成方图会有灰白接缝：按四角底色把整图提亮，让底色变成纯白。"""
    w, h = im.size
    corners = [im.getpixel(xy) for xy in ((2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3))]
    base = [min(c[i] for c in corners) for i in range(3)]
    if min(base) < MIN_BACKGROUND:   # 场景图 / 深色底不处理
        return im
    lut = [min(255, round(v * 255 / (b - 1))) for b in base for v in range(256)]
    return im.point(lut)


def to_white_jpg(content: bytes) -> bytes:
    with Image.open(io.BytesIO(content)) as im:
        rgba = im.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        rgb = whiten_background(Image.alpha_composite(white, rgba).convert("RGB"))
        buf = io.BytesIO()
        rgb.save(buf, "JPEG", quality=95)
        return buf.getvalue()


def download_images_by_code_file(code_file: str | Path) -> None:
    codes = list(dict.fromkeys(c.strip() for c in Path(code_file).read_text(encoding="utf-8").splitlines() if c.strip()))
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    handles = load_handles(codes)
    products = {p["handle"]: p for p in fetch_all_products()}
    for i, code in enumerate(codes, 1):
        p = products.get(handles.get(code, ""))
        if not p:
            print(f"⚠️ [{i}/{len(codes)}] {code}: 找不到商品（已下架或没有链接）")
            continue
        ok = 0
        for n, image in enumerate(p["images"][:MAX_IMAGES], 1):
            try:
                r = get(image["src"], {"width": IMAGE_WIDTH})
                r.raise_for_status()
                (IMAGE_DIR / f"{code}_{n}.jpg").write_bytes(to_white_jpg(r.content))
                ok += 1
            except Exception as e:
                print(f"❌ {code} 第 {n} 张: {e}")
        print(f"✅ [{i}/{len(codes)}] {code}: {ok} 张", flush=True)
    print("🎯 图片下载完成")


if __name__ == "__main__":
    download_images_by_code_file(Path(SCARPA["OUTPUT_DIR"]) / "publication_codes.txt")
