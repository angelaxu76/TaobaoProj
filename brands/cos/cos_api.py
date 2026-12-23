# -*- coding: utf-8 -*-
"""
COS (https://www.cos.com/en-gb/) 和 ARKET 同属 H&M 集团，也是 Next.js 站点，但组件是新版：
- /_next/data/{buildId}/en-gb/{类目路径}.json?page=N
      category-page-block.initialResult.items / totalItems（每页 32~48 个）
- /_next/data/{buildId}/en-gb/{categoryUri}/product/{slug}.json
      product-details-block：product（尺码库存 sizes[].stockLevel / 价格 / 材质 / 图片 / 成衣实测 sizeChart）
                             + sizeGuide（参考身体尺寸表）
  页面是请求时实时渲染的（pageGenerationTimestamp = 当前时间），里面的库存就是实时库存。
- /_next/data/{buildId}/en-gb/product/{slug}.json 会返回 __N_REDIRECT 指向完整路径；
  类目路径变了也一样会重定向，所以这里统一跟随重定向。

站点（和 api.cos.com）前面有 Akamai：python requests 直接 403，所以和 ARKET 一样：
弹出真实 Chrome 打开首页拿 cookie，之后所有接口都在页面内用 fetch() 请求。
buildId 每次网站发版都会变，旧的会 404：拿到 404 时自动刷新首页、换新 buildId 再试一次。

图片在 media.cos.com，直接 requests 下载（见 download_product_images.py）。
"""
from __future__ import annotations

import atexit
import json
import random
import re
import threading
import time
from typing import List, Optional
from urllib.parse import urlencode, urlparse

import requests
from requests.structures import CaseInsensitiveDict

from config import COS

SITE_ROOT = COS.get("SITE_ROOT", "https://www.cos.com")
LOCALE = COS.get("LOCALE", "en-gb")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    # 不能带 avif / webp：media.cos.com 会按 Accept 返回 AVIF（文件名仍是 .jpg），PIL 打不开
    "Accept": "image/jpeg,image/png;q=0.9,*/*;q=0.5",
    "Accept-Language": "en-GB,en;q=0.9",
}

MIN_INTERVAL = float(COS.get("REQUEST_MIN_INTERVAL", 0.6))
# 被 Akamai 拦截 / 限流后的退避时间（秒），逐次加长
BLOCK_BACKOFF = [60, 120, 240]
MAX_REDIRECTS = 3

_throttle_lock = threading.Lock()
_last_request_at = 0.0


def _throttle() -> None:
    global _last_request_at
    with _throttle_lock:
        wait = _last_request_at + MIN_INTERVAL + random.uniform(0, 0.3) - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_request_at = time.time()


# ================= 浏览器 =================
_driver = None
_build_id: Optional[str] = None
_driver_lock = threading.RLock()

_FETCH_JS = """
const url = arguments[0], done = arguments[arguments.length - 1];
fetch(url, {credentials: "include", headers: {"Accept": "application/json,text/html;q=0.9,*/*;q=0.8"}})
  .then(r => r.text().then(t => done({
      status: r.status,
      headers: {"Retry-After": r.headers.get("retry-after"), "Content-Type": r.headers.get("content-type")},
      text: t,
  })))
  .catch(e => done({status: 0, headers: {}, text: "", error: String(e)}));
"""


class _BrowserResponse:
    def __init__(self, url: str, data: dict):
        self.url = url
        self.status_code = int(data.get("status") or 0)
        self.headers = CaseInsensitiveDict({k: v for k, v in (data.get("headers") or {}).items() if v})
        self.text = data.get("text") or ""
        self.error = data.get("error")

    def json(self):
        return json.loads(self.text)


class ProductGone(RuntimeError):
    """商品已下架 / 链接失效（data 路由 404 或重定向到非商品页）"""


def _wait_page_ready(driver, max_wait: int = 120) -> None:
    deadline = time.time() + max_wait
    hinted = False
    while time.time() < deadline:
        try:
            title = (driver.title or "").lower()
            ready = driver.execute_script("return document.readyState") == "complete"
            has_data = driver.execute_script("return !!document.getElementById('__NEXT_DATA__')")
        except Exception:
            title, ready, has_data = "", False, False
        if ready and has_data and "access denied" not in title:
            return
        if not hinted:
            print("⏳ 等待 COS 首页加载（如出现验证请在弹出的浏览器里手动完成）...")
            hinted = True
        time.sleep(2)
    print("⚠️ 首页等待超时，继续尝试请求")


def _open_home(driver) -> None:
    global _build_id
    driver.get(f"{SITE_ROOT}/{LOCALE}/")
    _wait_page_ready(driver)
    try:
        _build_id = driver.execute_script(
            "var e=document.getElementById('__NEXT_DATA__');return e?JSON.parse(e.textContent).buildId:null"
        )
    except Exception:
        _build_id = None
    if not _build_id:
        raise RuntimeError("首页没有 __NEXT_DATA__ / buildId（可能被 Akamai 拦截或网站改版）")


def _get_driver():
    global _driver
    with _driver_lock:
        if _driver is None:
            from common.browser.driver_auto import build_uc_driver
            print("🌐 启动浏览器（真实 Chrome 访问 COS）...")
            _driver = build_uc_driver(headless=False, verbose=False)
            _open_home(_driver)
        return _driver


def refresh_browser() -> None:
    """被拦截 / buildId 失效后重新打开首页"""
    with _driver_lock:
        if _driver is not None:
            try:
                _open_home(_driver)
            except Exception:
                close_browser()


def close_browser() -> None:
    global _driver, _build_id
    with _driver_lock:
        if _driver is not None:
            try:
                _driver.quit()
            except Exception:
                pass
            # uc.Chrome.__del__ 在 Windows 上会对已关闭的进程再 quit 一次，报 OSError: 句柄无效（无害），这里屏蔽掉
            type(_driver).__del__ = lambda self: None
            _driver = None
            _build_id = None


atexit.register(close_browser)


def _browser_get(url: str, timeout: int) -> _BrowserResponse:
    with _driver_lock:
        driver = _get_driver()
        try:
            driver.set_script_timeout(timeout)
            data = driver.execute_async_script(_FETCH_JS, url)
        except Exception:
            close_browser()
            raise
    return _BrowserResponse(url, data or {})


def _is_blocked(r: _BrowserResponse) -> bool:
    return r.status_code in (403, 429) or (
        r.status_code == 200 and "Access Denied" in r.text[:500] and "<HTML" in r.text[:50].upper()
    )


def _path_from_redirect(target: str) -> str:
    """'/en-gb/women/.../product/xxx' → 'women/.../product/xxx'"""
    path = urlparse(target).path.strip("/")
    prefix = f"{LOCALE}/"
    return path[len(prefix):] if path.startswith(prefix) else path


def get_next_data(path: str, params: Optional[dict] = None, retry: int = 3, timeout: int = 60) -> dict:
    """
    请求某个页面的 Next.js data JSON，返回 pageProps；自动跟随 __N_REDIRECT。
    返回的 pageProps 里额外放了 "_path"：最终（重定向后）的路径。
    """
    path = path.strip("/")
    query = f"?{urlencode(params)}" if params else ""
    last_err: Optional[Exception] = None
    blocked = 0
    rebuilt = False
    redirects = 0
    attempt = 0
    while attempt < retry:
        attempt += 1
        _throttle()
        try:
            _get_driver()
            url = f"{SITE_ROOT}/_next/data/{_build_id}/{LOCALE}/{path}.json{query}"
            r = _browser_get(url, timeout)
            if _is_blocked(r):
                if blocked >= len(BLOCK_BACKOFF):
                    raise RuntimeError("COS 持续拦截（Akamai 403/429），请稍后再跑或调大 REQUEST_MIN_INTERVAL")
                wait = BLOCK_BACKOFF[blocked]
                blocked += 1
                attempt -= 1  # 拦截不计入普通重试次数
                print(f"🛑 被拦截（{r.status_code}），{wait}s 后重试：{path}")
                time.sleep(wait)
                refresh_browser()
                continue
            if r.status_code == 404:
                if not rebuilt:
                    # 网站发版后旧 buildId 全部 404：刷新首页换新 buildId 再试一次
                    rebuilt = True
                    attempt -= 1
                    refresh_browser()
                    continue
                raise ProductGone(f"404：{path}")
            if r.status_code == 0:
                raise requests.ConnectionError(f"浏览器 fetch 失败: {r.error} ({url})")
            if r.status_code >= 400:
                raise requests.HTTPError(f"{r.status_code} Error for url: {url}")
            page_props = r.json().get("pageProps") or {}
            target = page_props.get("__N_REDIRECT")
            if target:
                redirects += 1
                if redirects > MAX_REDIRECTS:
                    raise ProductGone(f"重定向次数过多：{path}")
                path = _path_from_redirect(target)
                attempt -= 1
                continue
            page_props["_path"] = path
            return page_props
        except (RuntimeError, ProductGone):
            raise
        except Exception as e:
            last_err = e
            time.sleep(1.5 * attempt)
    raise RuntimeError(f"GET {path} 失败: {last_err}")


def find_block(page_props: dict, component: str) -> Optional[dict]:
    for b in page_props.get("blocks") or []:
        if b.get("component") == component:
            return b
    return None


# ================= 类目 =================
def iter_category_products(category_path: str, max_pages: int = 100) -> List[dict]:
    """拉取某个类目的全部商品（按 totalItems 翻页 ?page=N）"""
    block = find_block(get_next_data(category_path), "category-page-block")
    if block is None:
        raise RuntimeError(f"类目页没有 category-page-block：{category_path}")
    result = block.get("initialResult") or {}
    total = int(result.get("totalItems") or 0)
    products: List[dict] = list(result.get("items") or [])
    page = 2
    while len(products) < total and page <= max_pages:
        block = find_block(get_next_data(category_path, params={"page": page}), "category-page-block")
        batch = ((block or {}).get("initialResult") or {}).get("items") or []
        if not batch:
            break
        products.extend(batch)
        page += 1
    if total and len(products) < total:
        print(f"⚠️ {category_path}: 标称 {total} 个，实际拿到 {len(products)} 个")
    return products


# ================= 单品 =================
def product_url(category_uri: str, slug: str) -> str:
    """类目列表里 uri 只是 slug，完整链接 = categoryUri + /product/ + slug"""
    return f"{SITE_ROOT}/{LOCALE}/{category_uri.strip('/')}/product/{slug.strip('/')}"


def url_from_path(path: str) -> str:
    return f"{SITE_ROOT}/{LOCALE}/{path.strip('/')}"


def path_from_url(url: str) -> str:
    path = urlparse(url.strip()).path.strip("/")
    prefix = f"{LOCALE}/"
    path = path[len(prefix):] if path.startswith(prefix) else path
    if "/product/" not in f"/{path}":
        raise ValueError(f"不是 COS 商品链接: {url}")
    return path


def slug_from_url(url: str) -> str:
    return path_from_url(url).rsplit("/product/", 1)[-1].split("/")[0]


def code_from_url(url: str) -> str:
    """链接末尾的 10 位货号（7 位款号 + 3 位颜色），如 ...-brown-mlange-1369734002"""
    m = re.search(r"-(\d{10})/?$", url.strip())
    return m.group(1) if m else ""


def fetch_product(url: str) -> dict:
    """
    返回 {"product": ..., "sizeGuide": ..., "url": 最终链接}
    先按链接里的完整路径请求；失效（404）时改用 product/{slug}，由网站重定向到当前路径。
    """
    try:
        pp = get_next_data(path_from_url(url))
    except ProductGone:
        pp = get_next_data(f"product/{slug_from_url(url)}")
    final_path = pp.get("_path") or ""
    block = find_block(pp, "product-details-block")
    if not block or not block.get("product") or "/product/" not in f"/{final_path}":
        raise ProductGone(f"页面没有商品详情：{url}")
    return {"product": block["product"], "sizeGuide": block.get("sizeGuide"), "url": url_from_path(final_path)}


def product_code(product: dict) -> str:
    code = str(product.get("sku") or "").strip()
    if re.fullmatch(r"\d{10}", code):
        return code
    m = re.search(r"(\d{10})$", product.get("uri") or "")
    return m.group(1) if m else re.sub(r"[^A-Za-z0-9]+", "_", product.get("uri") or "UNKNOWN").upper()


def image_urls(product: dict) -> List[str]:
    """按官网展示顺序返回原图 URL（media.cos.com），跳过色卡（面料小方图）和视频"""
    urls: List[str] = []
    for m in product.get("media") or []:
        if m.get("isSwatch") or "fabricswatch" in (m.get("assetType") or "").lower():
            continue
        if not (m.get("assetType") or "StillMedia").startswith("StillMedia"):
            continue
        url = m.get("url")
        if url and url not in urls:
            urls.append(url)
    return urls


def category_uris(product: dict) -> List[str]:
    """商品所属类目 uri，主类目在前"""
    uris: List[str] = []
    main = (product.get("mainCategory") or {}).get("uri")
    if main:
        uris.append(main)
    for c in product.get("categories") or []:
        u = c.get("uri")
        if u and u not in uris:
            uris.append(u)
    return uris
