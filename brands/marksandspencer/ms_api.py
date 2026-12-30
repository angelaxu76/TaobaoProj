# -*- coding: utf-8 -*-
"""
Marks & Spencer 官网访问与页面数据解析（列表页 / 商品页共用）。

官网是服务端渲染，数据都在 <script id="__NEXT_DATA__"> 里，requests 直接能拿到，不需要浏览器。

商品编码：{款号}-{颜色}，如 T385940-CHILLI（款号 = strokeId，每个颜色一个商品）
  - 分隔符必须是 "-"：图片改名 / 合并图 / media 检查等公共工具都按第一个 "_" 切出编码，
    用 "_" 会把同款不同颜色的图片混到一起
  - 颜色始终带上（取自页面数据，不看链接里有没有 ?color=），商品由多色变单色时编码不会变
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup

from config import MARKSANDSPENCER

SITE_ROOT = MARKSANDSPENCER["SITE_ROOT"]
MIN_INTERVAL = float(MARKSANDSPENCER["REQUEST_MIN_INTERVAL"])
IMAGE_CDN = "https://asset1.cxnmarksandspencer.com/is/image/mands/{}?fmt=jpg&qlt=90&wid=1500"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-GB,en;q=0.9",
}

_session = requests.Session()
_session.headers.update(HEADERS)
_lock = threading.Lock()
_next_at = 0.0


class ProductGone(RuntimeError):
    """商品（或这个颜色）已下架。"""


# ================= 请求 =================
def _throttle() -> None:
    """所有线程共用的最小请求间隔。"""
    global _next_at
    with _lock:
        now = time.monotonic()
        wait = max(0.0, _next_at - now)
        _next_at = now + wait + MIN_INTERVAL
    if wait:
        time.sleep(wait)


def fetch_page(url: str, max_retries: int = 3) -> Tuple[str, dict, str]:
    """返回 (html, __NEXT_DATA__ 的 pageProps, 跳转后的最终地址)。"""
    last: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        _throttle()
        try:
            r = _session.get(url, timeout=30)
            if r.status_code in (404, 410):
                raise ProductGone(f"HTTP {r.status_code}")
            r.raise_for_status()
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
            if not m:
                raise RuntimeError("页面里没有 __NEXT_DATA__（可能被拦截或页面改版）")
            return r.text, json.loads(m.group(1))["props"]["pageProps"], r.url
        except ProductGone:
            raise
        except Exception as e:
            last = e
            if attempt < max_retries:
                time.sleep(3 * attempt)
    raise RuntimeError(f"请求失败（重试 {max_retries} 次）：{last}")


# ================= 商品页 =================
def normalize_color(color: str) -> str:
    """WINE MIX → WINEMIX；Navy/White → NAVYWHITE"""
    return re.sub(r"[^A-Za-z0-9]+", "", color or "").upper()


def color_from_url(url: str) -> str:
    return normalize_color((parse_qs(urlparse(url).query).get("color") or [""])[0])


def fetch_product(url: str) -> dict:
    """
    返回 {"details": productDetails, "variant": 链接对应颜色的 variant, "breadcrumbs": [路径...]}。
    链接指定的颜色已不在页面里时抛 ProductGone，不拿其他颜色顶替。
    """
    html, props, _ = fetch_page(url)
    details = props.get("productDetails")
    if not isinstance(details, dict):
        raise RuntimeError("没有 productDetails（套装 / 礼品等特殊页面）")
    variants = details.get("variants") or []
    if not variants:
        raise ProductGone("没有任何颜色")

    want = color_from_url(url)
    variant = variants[0]
    if want:
        variant = next((v for v in variants if normalize_color(v.get("colour")) == want), None)
        if variant is None:
            raise ProductGone(f"颜色 {want} 已下架")
    return {"details": details, "variant": variant, "breadcrumbs": _breadcrumb_paths(html)}


def _breadcrumb_paths(html: str) -> List[str]:
    """JSON-LD 面包屑的路径，如 ["/", "/c/men", "/l/men/mens-knitwear"]"""
    for tag in BeautifulSoup(html, "html.parser").find_all("script", {"type": "application/ld+json"}):
        try:
            data = json.loads(tag.string or "")
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "BreadcrumbList":
            return [(it.get("item") or {}).get("@id") or "" for it in data.get("itemListElement") or []]
    return []


def product_code(product: dict) -> str:
    details = product["details"]
    base = (details.get("attributes") or {}).get("strokeId") or details.get("productExternalId")
    if not base:
        raise RuntimeError("页面里没有款号（strokeId / productExternalId）")
    base = re.sub(r"[^A-Za-z0-9]+", "", str(base)).upper()
    color = normalize_color(product["variant"].get("colour"))
    return f"{base}-{color}" if color else base


def canonical_url(url: str, product: dict) -> str:
    """固定带上颜色，补抓 / 下载图片时才能取到同一个颜色。"""
    color = normalize_color(product["variant"].get("colour"))
    base = url.split("?")[0].split("#")[0]
    return f"{base}?color={color}" if color else base


def image_urls(product: dict) -> List[str]:
    """
    按展示顺序：主图 _0 → 模特图 _1/_2/... → 平铺图 _90。
    跳过色卡 _88 和透明底抠图 _94（和 _90 是同一张，转 JPG 后底色会变黑或杂色）。
    """
    def rank(asset_id: str) -> Optional[int]:
        m = re.search(r"_(\d+)$", asset_id)
        n = int(m.group(1)) if m else 50
        return None if n in (88, 94) else n

    ids = dict.fromkeys(a["assetId"] for a in product["variant"].get("assets") or [] if a.get("assetId"))
    keep = sorted((i for i in ids if rank(i) is not None), key=rank)
    return [IMAGE_CDN.format(i) for i in keep]
