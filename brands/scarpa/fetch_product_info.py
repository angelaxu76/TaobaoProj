# -*- coding: utf-8 -*-
"""
SCARPA UK 商品信息抓取 → publication/TXT/{货号}.txt

- 尺码 / 价格 / 有货 / EAN（variant sku）：全店 products.json，一次拉完。
- 官网货号（如 32708-350-19）和颜色名只在详情页 "Product code" / "Colour" 里，逐个打开详情页取，
  结果缓存在 CODE_CACHE_FILE（CACHE_DAYS 天有效），之后每轮只请求新商品。
- 少数商品一个页面有多个颜色选项，但只给出当前颜色的货号：只写能确认货号的那个颜色，其余打印提示。
- 库存官网只有有货 / 无货，有货写 DEFAULT_STOCK_COUNT。

    python -m brands.scarpa.fetch_product_info
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from bs4 import BeautifulSoup

from brands.scarpa.collect_product_links import fetch_all_products, get, product_url, shoe_style
from common.ingest.txt_writer import format_txt
from config import DEFAULT_STOCK_COUNT, SCARPA

TXT_DIR = Path(SCARPA["TXT_DIR"])
CACHE_FILE = Path(SCARPA["CODE_CACHE_FILE"])
CACHE_DAYS = 30

CODE_RE = re.compile(r"(?<!\d)(\d{5}-\d{3}-\d{1,3})(?!\d)")
# 顺序 = 输出顺序；真皮类在前
_MATERIAL_WORDS = [
    ("Nubuck", r"nubuck"), ("Suede", r"suede"), ("Leather", r"leather"), ("Microfibre", r"micro-?fib(?:re|er)|microsuede"),
    ("Knit", r"knit(?:ted)?"), ("Mesh", r"mesh"), ("Fabric", r"fabric|textile|canvas|nylon|polyester"),
    ("Synthetic", r"synthetic"),
]
_FAKE_LEATHER_RE = re.compile(r"(?:vegan|synthetic|faux|imitation)[\s-]+(?:leather|suede|nubuck)|microsuede", re.IGNORECASE)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def load_cache() -> dict:
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_cache(cache: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def fetch_code_and_color(p: dict, cache: dict) -> tuple[str, str]:
    handle = p["handle"]
    hit = cache.get(handle)
    if hit and time.time() - hit["at"] < CACHE_DAYS * 86400:
        return hit["code"], hit["color"]

    r = get(product_url(handle))
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    code = ""
    for title in soup.select(".square-blocks-block__content__title"):
        value = title.find_previous_sibling()
        if "product code" in title.get_text().lower() and value and (m := CODE_RE.search(value.get_text())):
            code = m.group(1)
            break
    if not code:   # 页面没填时，用图片文件名里的货号（必须唯一）
        in_images = {m for i in p.get("images") or [] for m in CODE_RE.findall(i["src"].split("/")[-1])}
        code = in_images.pop() if len(in_images) == 1 else ""
    if not code:
        raise ValueError("详情页和图片名都没有官网货号")

    color = ""
    for legend in soup.select("legend"):
        if re.match(r"colou?r", legend.get_text(strip=True), re.IGNORECASE):
            name = legend.find_next_sibling()
            color = _clean(name.get_text(" ")) if name else ""
            break
    cache[handle] = {"code": code, "color": color, "at": int(time.time())}
    return code, color


def parse_gender(p: dict) -> str:
    title = (p.get("title") or "").lower()
    if (p.get("product_type") or "").lower() == "kids" or re.search(r"\bkids?\b|\bjunior\b", title):
        return "童款"
    if re.search(r"\b(?:woman|women|wmn|womens|women's)\b", title):
        return "女款"
    tags = {t.lower().replace("'", "") for t in p.get("tags") or []}
    if "womens" in tags and "mens" not in tags:
        return "女款"
    return SCARPA["UNISEX_GENDER"]


def parse_description(body_html: str) -> tuple[str, list[str]]:
    """(正文, 卖点列表)"""
    soup = BeautifulSoup(body_html or "", "html.parser")
    bullets = [t for li in soup.find_all("li") if (t := _clean(li.get_text(" ")))]
    for tag in soup.find_all(["ul", "ol", "h1", "h2", "h3", "h4"]):
        tag.decompose()
    return _clean(soup.get_text(" ")), bullets


def parse_upper_material(description: str, bullets: list[str]) -> str:
    """只在提到 upper 的那一句里找材质；"synthetic leather" 不算真皮"""
    sentences = bullets + re.split(r"(?<=[.!?])\s+", description)
    text = " ".join(s for s in sentences if re.search(r"\buppers?\b", s, re.IGNORECASE))
    fake = bool(_FAKE_LEATHER_RE.search(text))
    text = _FAKE_LEATHER_RE.sub(" ", text)
    found = [name for name, rx in _MATERIAL_WORDS if re.search(rf"\b(?:{rx})\b", text, re.IGNORECASE)]
    if fake and "Synthetic" not in found:
        found.append("Synthetic")
    return " / ".join(found) or "No Data"


def build_info(p: dict, code: str, page_color: str) -> dict:
    names = [(o.get("name") or "").lower() for o in p["options"]]
    size_key = next(f"option{i}" for i, n in enumerate(names, 1) if "size" in n)
    color_key = next((f"option{i}" for i, n in enumerate(names, 1) if "colo" in n), None)

    variants = p["variants"]
    color = page_color
    if color_key:
        colors = list(dict.fromkeys(v[color_key] for v in variants))
        if len(colors) > 1:
            slug = lambda s: re.sub(r"[^a-z0-9]+", "", (s or "").lower())
            files = [slug(i["src"].split("/")[-1]) for i in p.get("images") or [] if code in i["src"]]
            match = [c for c in colors if slug(c) == slug(page_color) or any(slug(c) in f for f in files)]
            if len(match) != 1:
                raise ValueError(f"多颜色商品无法确认货号 {code} 对应哪个颜色: {colors}")
            color = match[0]
            print(f"⚠️ {p['title']} 有 {len(colors)} 个颜色，只有 {color} 能确认货号，其余跳过: "
                  f"{[c for c in colors if c != color]}")
            variants = [v for v in variants if v[color_key] == color]
        else:
            color = color or colors[0]

    sizes = {}
    for v in variants:
        size = _clean(v[size_key]).upper().replace("EU", "").strip()
        ean = v.get("sku") or ""
        sizes[size] = {"stock_count": DEFAULT_STOCK_COUNT if v.get("available") else 0,
                       "ean": ean if re.fullmatch(r"\d{12,14}", ean) else ""}

    # 个别商品不同尺码价格不同：按有货尺码里最高的算，避免亏本
    priced = [v for v in variants if v.get("available")] or variants
    current = max(float(v["price"]) for v in priced)
    original = max([current] + [float(v["compare_at_price"] or 0) for v in priced])
    if current <= 0:
        raise ValueError("取不到价格")

    description, bullets = parse_description(p.get("body_html") or "")
    return {
        "Product Code": code,
        "Product Name": _clean(p["title"]),
        "Product Description": description or _clean(p["title"]),
        "Product Gender": parse_gender(p),
        "Product Color": _clean(re.sub(r"\s+-\s+|(?<=\w)-(?=\w)", "/", color)) or "No Data",
        "Product Price": f"{original:.2f}",
        "Adjusted Price": f"{current:.2f}",
        "Product Material": parse_upper_material(description, bullets),
        "Style Category": shoe_style(p),
        "Feature": " | ".join(bullets) or "No Data",
        "SizeMap": {s: "有货" if d["stock_count"] else "无货" for s, d in sizes.items()},
        "SizeDetail": sizes,
        "Source URL": product_url(p["handle"]),
    }


def scarpa_fetch_info(links_file: str | Path | None = None) -> None:
    lines = Path(links_file or SCARPA["LINKS_FILE"]).read_text(encoding="utf-8").splitlines()
    handles = list(dict.fromkeys(line.split("?")[0].rstrip("/").rsplit("/", 1)[-1] for line in lines if line.strip()))
    products = {p["handle"]: p for p in fetch_all_products()}
    cache = load_cache()
    TXT_DIR.mkdir(parents=True, exist_ok=True)

    written: dict[str, str] = {}
    gone, failed = [], []
    try:
        for i, handle in enumerate(handles, 1):
            p = products.get(handle)
            if not p or not shoe_style(p):
                print(f"⏭️ 已下架或不是鞋款，跳过: {handle}")
                gone.append(handle)
                continue
            try:
                info = build_info(p, *fetch_code_and_color(p, cache))
                code = info["Product Code"]
                if code in written:
                    raise ValueError(f"货号 {code} 与 {written[code]} 重复")
                format_txt(info, TXT_DIR / f"{code}.txt", brand="scarpa")
                written[code] = handle
            except Exception as e:
                print(f"❌ 失败: {handle} | {type(e).__name__}: {e}")
                failed.append(product_url(handle))
            if i % 25 == 0 or i == len(handles):
                print(f"📊 进度 {i}/{len(handles)}，成功 {len(written)}，失败 {len(failed)}", flush=True)
    finally:
        save_cache(cache)

    fail_file = TXT_DIR.parent / "failed_urls.txt"
    fail_file.write_text("\n".join(failed), encoding="utf-8")
    print(f"\n✅ 完成：{len(written)} 个货号，下架 {len(gone)}，失败 {len(failed)}" + (f" → {fail_file}" if failed else ""))


if __name__ == "__main__":
    scarpa_fetch_info()
