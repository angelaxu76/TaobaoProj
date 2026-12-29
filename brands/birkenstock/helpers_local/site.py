# -*- coding: utf-8 -*-
"""
birkenstock.com/gb 访问工具：全局节流 + 重试 + URL 规则（collect / fetch / 图片下载共用）。

- 普通 requests + 浏览器 UA 即可访问，不需要 Selenium。
- robots.txt 禁止 *demandware.store*（含 Product-Variation / Search-ShowAjax 等 Ajax 接口），这里只访问
  公开的类目页和商品页：类目翻页用 ?start=N&sz=24，指定宽度用商品页自己的 ?dwvar_<pid>_width= 参数。
"""
from __future__ import annotations

import re
import threading
import time
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.birkenstock.com"
PRODUCT_LINK_RE = re.compile(r"/gb/.+_\w+\.html")

MIN_REQUEST_INTERVAL = 0.8   # 所有线程合计，两次请求的最小间隔（秒）
TIMEOUT = 60
MAX_ATTEMPTS = 4

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
}
_local = threading.local()
_lock = threading.Lock()
_next_at = 0.0


class ProductGone(Exception):
    """商品页已下架（404/410，或跳转到非商品页）"""


def _session() -> requests.Session:
    if not hasattr(_local, "session"):
        _local.session = requests.Session()
        _local.session.headers.update(_HEADERS)
    return _local.session


def _throttle() -> None:
    global _next_at
    with _lock:
        now = time.monotonic()
        wait = max(0.0, _next_at - now)
        _next_at = now + wait + MIN_REQUEST_INTERVAL
    time.sleep(wait)


def get(url: str, params: dict | None = None) -> requests.Response:
    """GET；429/5xx/网络错误退避重试，404/410 抛 ProductGone。"""
    error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        _throttle()
        wait = 5.0 * attempt
        try:
            r = _session().get(url, params=params, timeout=TIMEOUT)
            if r.status_code in (404, 410):
                raise ProductGone(f"HTTP {r.status_code}")
            if r.status_code == 429 or r.status_code >= 500:
                error = RuntimeError(f"HTTP {r.status_code}")
                retry_after = r.headers.get("Retry-After") or ""
                wait = max(wait * 2, float(retry_after) if retry_after.isdigit() else 0)
            else:
                r.raise_for_status()
                return r
        except (requests.ConnectionError, requests.Timeout) as e:
            error = e
        if attempt < MAX_ATTEMPTS:
            print(f"  ⏳ {error}，{wait:.0f}s 后重试（{attempt}/{MAX_ATTEMPTS}）: {url}", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"请求失败: {error}")


def get_soup(url: str, params: dict | None = None) -> BeautifulSoup:
    return BeautifulSoup(get(url, params).text, "html.parser")


def clean_url(url: str) -> str:
    """去掉参数的绝对地址；一个地址 = 一个颜色（含该颜色的全部宽度）"""
    return urljoin(BASE_URL, url.strip()).split("?")[0].split("#")[0]


def width_params(url: str, width: str) -> dict:
    """商品页预选某个宽度的参数。pid 里的下划线在参数名里要写成两个。"""
    pid = urlsplit(clean_url(url)).path.rsplit("/", 1)[-1].removesuffix(".html")
    key = f"dwvar_{pid.replace('_', '__')}"
    return {f"{key}_color": pid.rsplit("_", 1)[-1], f"{key}_width": width}


def width_url(url: str, width: str) -> str:
    return requests.Request("GET", clean_url(url), params=width_params(url, width)).prepare().url
