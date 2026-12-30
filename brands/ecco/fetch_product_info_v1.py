# -*- coding: utf-8 -*-
"""
ECCO UK (Next.js) 抓取 — 提速实验版 v1（基于 fetch_product_info.py 的 v2 逻辑）

不修改 brands/ecco/fetch_product_info.py，独立文件验证两项提速改动：
  1. fetch_html_selenium()：用 WebDriverWait 等价格元素出现就立即返回，
     替代原来固定 time.sleep(1.5)（快页面更快，慢页面不会因为等太短而抓空）。
  2. get_driver()：通过 CDP Network.setBlockedURLs 屏蔽图片/字体/视频等
     不影响价格与 DOM 文本解析的资源请求，减少每次 page load 的网络等待。

其余逻辑（SELENIUM_FIRST=True 全量走浏览器、DOM 优先的 extract_prices、
headless=False）与 fetch_product_info.py 完全一致，不变——先只验证这两项
提速手段本身有没有问题，价格准确性不动。验证通过后再考虑合入正式版本。
"""
import time
import hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape
from config import ECCO, SIZE_RANGE_CONFIG, DEFAULT_STOCK_COUNT
from brands.ecco.collect_product_links import INCLUDE_KIDS
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup
import json
import re
import demjson3
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException

from common.ingest.txt_writer import format_txt

# ===== 路径配置（与正式版共用同一批 TXT 输出目录，方便直接比对结果）=====
LINKS_FILE = ECCO["LINKS_FILE"]
TXT_DIR    = ECCO["TXT_DIR"]
DEBUG_DIR  = ECCO["BASE"] / "publication" / "debug_pages"

DEBUG_SAVE_HTML  = True
REQUEST_TIMEOUT  = 20
HDRS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/123.0.0.0 Safari/537.36",
    "Accept-Language": "en-GB,en;q=0.9"
}

ENABLE_SELENIUM    = True
SELENIUM_FIRST     = True   # 与正式版一致：全程用浏览器（价格最准）
MAX_WORKERS        = 1
PAGE_LOAD_TIMEOUT  = 30  # seconds — prevents hanging on crashed tab
PRICE_WAIT_TIMEOUT = 6   # seconds — 等待价格元素出现的上限，早出现早返回（替代固定 sleep）

# 页面里不影响 DOM 文本/价格解析的资源，屏蔽掉以加快每次 page load
BLOCKED_RESOURCE_URLS = [
    "*.jpg", "*.jpeg", "*.png", "*.gif", "*.webp", "*.svg", "*.avif",
    "*.woff", "*.woff2", "*.ttf", "*.otf", "*.eot",
    "*.mp4", "*.webm",
]


# ============ 工具函数（与正式版相同）============

def supplement_ecco_sizes(size_map, size_detail, gender):
    brand_cfg = SIZE_RANGE_CONFIG.get("ecco", {})
    key = {"men": "男款", "women": "女款", "kids": "童款"}.get(gender)
    if not key:
        return size_map, size_detail
    for eu in brand_cfg.get(key, []):
        if eu not in size_detail:
            size_map[eu] = "无货"
            size_detail[eu] = {"stock_count": 0, "ean": "0000000000000"}
    return size_map, size_detail


def parse_ecco_sizes_and_stock(html):
    def _unescape(s):
        return s.replace('\\"', '"').replace('\\\\', '\\')

    rows = []

    # A) variants 主渠道
    m_variants_plain = re.search(r'"variants"\s*:\s*(\[[\s\S]*?\])', html)
    m_variants_esc   = re.search(r'\\"variants\\":\s*(\[[\s\S]*?\])', html)
    block_variants = None
    if m_variants_plain:
        block_variants = m_variants_plain.group(1)
    elif m_variants_esc:
        block_variants = _unescape(m_variants_esc.group(1))

    if block_variants:
        try:
            variants = demjson3.decode(_unescape(block_variants))
            for v in variants if isinstance(variants, list) else []:
                sku = str(v.get("sku") or "")
                size_eu = size_uk = None
                for a in v.get("attributesRaw", []) or []:
                    if a.get("name") == "Size":    size_eu = a.get("value")
                    if a.get("name") == "Size_UK": size_uk = a.get("value")
                qty, on = 0, False
                for c in (v.get("availability", {}) or {}).get("channels", {}).get("results", []) or []:
                    if (c.get("channel", {}) or {}).get("key") == "GB-web":
                        av = c.get("availability", {}) or {}
                        try:
                            qty = int(av.get("availableQuantity") or 0)
                        except Exception:
                            qty = 0
                        on = bool(av.get("isOnStock"))
                        break
                if size_eu:
                    rows.append({
                        "sku": sku, "size_eu": str(size_eu),
                        "size_uk": str(size_uk) if size_uk is not None else "",
                        "available_qty": qty, "has_stock": on
                    })
        except Exception:
            pass

    # B) relatedProduct.variants 兜底回填
    #    2026-12 官网改版：数组移到 relatedVariants（relatedProduct.variants 只剩引用字符串），
    #    同时 variants[].availability 由 {channels:{results:[]}} 变成列表，A) 解析不到，库存以这里为准
    m_rel_plain = re.search(r'(?:"relatedProduct"\s*:\s*\{\s*"variants"|"relatedVariants")\s*:\s*(\[[\s\S]*?\])', html)
    m_rel_esc   = re.search(r'(?:\\"relatedProduct\\":\s*\{\s*\\"variants\\"|\\"relatedVariants\\"):\s*(\[[\s\S]*?\])', html)
    block_rel = None
    if m_rel_plain:
        block_rel = m_rel_plain.group(1)
    elif m_rel_esc:
        block_rel = _unescape(m_rel_esc.group(1))

    if block_rel:
        try:
            rel = demjson3.decode(_unescape(block_rel))
            by_key = {(r["sku"], r["size_eu"]): r for r in rows if r.get("sku") and r.get("size_eu")}
            for v in rel if isinstance(rel, list) else []:
                sku = str(v.get("sku") or "")
                eu  = str(v.get("size") or v.get("eu") or v.get("label") or "")
                if not sku or not eu:
                    continue
                uk  = str(v.get("sizeUK") or v.get("uk") or "")
                try:
                    qty = int(v.get("availableQuantity") or 0)
                except Exception:
                    qty = 0
                has = v.get("hasStock")
                key = (sku, eu)
                if key in by_key:
                    r = by_key[key]
                    if not r.get("size_uk") and uk: r["size_uk"] = uk
                    if (r.get("available_qty") is None) or (r.get("available_qty") == 0):
                        r["available_qty"] = qty
                        r["has_stock"] = bool(has) if has is not None else (qty > 0)
                else:
                    rows.append({
                        "sku": sku, "size_eu": eu, "size_uk": uk,
                        "available_qty": qty,
                        "has_stock": bool(has) if has is not None else (qty > 0)
                    })
        except Exception:
            pass

    # C) 清洗 & 排序
    def _eu_key(s):
        try: return int(str(s).split("-")[0])
        except Exception: return 999

    cleaned, seen = [], set()
    for r in rows:
        eu, sku = r.get("size_eu"), r.get("sku")
        if not eu or not sku:
            continue
        key = (sku, eu)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(r)
    cleaned.sort(key=lambda x: _eu_key(x.get("size_eu", "")))
    return cleaned


def build_size_maps_jingya(rows):
    def in_stock(r):
        q = r.get("available_qty")
        has = r.get("has_stock")
        if has is True: return True
        try: return int(q) > 0
        except Exception: return False

    def eu_key(s):
        try: return int(str(s).split("-")[0])
        except Exception: return 999

    size_map, size_detail, seen = {}, {}, set()
    for r in sorted(rows, key=lambda x: eu_key(x.get("size_eu", ""))):
        eu = str(r.get("size_eu") or "").strip()
        if not eu or eu in seen:
            continue
        seen.add(eu)
        ok = in_stock(r)
        sku = str(r.get("sku") or "").strip()
        ean = sku if (len(sku) == 13 and sku.isdigit()) else "0000000000000"
        size_map[eu]    = "有货" if ok else "无货"
        size_detail[eu] = {"stock_count": DEFAULT_STOCK_COUNT if ok else 0, "ean": ean}
    return size_map, size_detail


def extract_sizes(html, soup):
    results = []
    size_div = soup.find("div", class_="size-picker__rows")
    if size_div:
        for btn in size_div.find_all("button"):
            label = re.sub(r"\s+", " ", (btn.get_text(" ", strip=True) or "")).strip()
            if not label:
                continue
            eu_m = re.search(r"\b(\d{2})\b", label)
            eu_size = eu_m.group(1) if eu_m else label
            classes = " ".join(btn.get("class", []))
            soldout = any(k in classes.lower() for k in ("soldout", "disabled", "unavailable"))
            results.append(f"{eu_size}:{'无货' if soldout else '有货'}")
        if results:
            return results
    for s in soup.find_all("script"):
        txt = s.string or ""
        if not txt:
            continue
        if ("size" in txt.lower() or "variant" in txt.lower()) and \
           ("stock" in txt.lower() or "availability" in txt.lower()):
            pairs = re.findall(
                r'("?(?:eu|size|label)"?\s*:\s*"?(\d{2})"?).*?'
                r'("?(?:inStock|available|availability)"?\s*:\s*'
                r'(?:true|false|"?(?:InStock|OutOfStock)"?))',
                txt, flags=re.I | re.S
            )
            added = set()
            for p in pairs:
                eu = p[1]
                avail_part = p[2].lower()
                soldout = ("false" in avail_part) or ("outofstock" in avail_part)
                key = f"{eu}:{'无货' if soldout else '有货'}"
                if key not in added:
                    results.append(key)
                    added.add(key)
            if results:
                return results
    return results


# ============ 价格提取（与正式版 v2 完全一致，不改）============

def extract_prices(html: str, soup: BeautifulSoup):
    """
    返回 (Price, AdjustedPrice)
      - 无折扣 → (full_price, 0.0)
      - 有折扣 → (orig_price, sale_price)

    优先级：
      1. 老站 onProductPageInit（不变）
      2. DOM 双价格元素（必须同时存在「原价 + 折后价」才认定打折）
      3. DOM 单价格元素（只有一个价格 = 正价，AdjustedPrice = 0）
      4. JSON-LD 最后兜底（仅在 DOM 完全失败时）
    """

    def _money(text: str) -> float:
        if not text:
            return 0.0
        m = re.search(r'(\d+(?:\.\d+)?)', (text or "").replace(",", ""))
        return float(m.group(1)) if m else 0.0

    # ── 1) 老站 onProductPageInit ──────────────────────────────────────────
    try:
        m = re.search(r'productdetailctrl\.onProductPageInit\((\{.*?\})\)', html, re.DOTALL)
        if m:
            data = json.loads(m.group(1).replace("&quot;", '"'))
            p  = float(data.get("Price", 0) or 0)
            ap = float(data.get("AdjustedPrice", 0) or 0)
            return p, ap
    except Exception:
        pass

    # ── 2) DOM（ECCO 实际元素名）──────────────────────────────────────────────
    # SelectedVariantPrice = 当前售价（无论是否打折）
    # OmnibusPrice         = 参考原价（EU Omnibus 指令要求，只在打折时出现）
    current_price_elem = soup.find(attrs={"data-testid": "SelectedVariantPrice"})
    omnibus_elem       = soup.find(attrs={"data-testid": "OmnibusPrice"})

    current_val = _money(current_price_elem.get_text(" ", strip=True)) if current_price_elem else 0.0
    omnibus_val = _money(omnibus_elem.get_text(" ", strip=True))        if omnibus_elem       else 0.0

    if current_val > 0:
        if omnibus_val > current_val:
            return omnibus_val, current_val   # 打折：原价, 折后价
        else:
            return current_val, 0.0           # 正价

    # ── 2.5) JSON 自定义字段（ECCO 不用 Commercetools 标准 discounted 字段，
    #         原价存在 price_CF_RecommendedRetailPrice，主 centAmount 是售价）──
    try:
        m_rrp = re.search(
            r'"price_CF_RecommendedRetailPrice"[^}]*"centAmount"\s*:\s*(\d+)',
            html
        )
        m_sale = re.search(r'"centAmount"\s*:\s*(\d+)', html)
        if m_rrp and m_sale:
            rrp_cents  = int(m_rrp.group(1))
            sale_cents = int(m_sale.group(1))
            if rrp_cents > sale_cents > 0:
                return rrp_cents / 100.0, sale_cents / 100.0
            if sale_cents > 0:
                return sale_cents / 100.0, 0.0
    except Exception:
        pass

    # ── 3) JSON-LD 最后兜底（DOM 完全取不到时才用）────────────────────────────
    # 注意：JSON-LD 价格可能有缓存，只返回 (price, 0.0)，不推断折扣。
    try:
        for s in soup.find_all("script", {"type": "application/ld+json"}):
            data = json.loads(s.string or "{}")
            items = data if isinstance(data, list) else [data]
            for item in items:
                offers = item.get("offers")
                if isinstance(offers, dict) and "price" in offers:
                    p = float(str(offers.get("price", "0")).replace(",", "") or 0)
                    if p > 0:
                        return p, 0.0
    except Exception:
        pass

    return 0.0, 0.0


# ============ 其他解析函数（与正式版相同）============

def extract_code(soup, url=""):
    for s in soup.find_all("script", {"type": "application/ld+json"}):
        try:
            data = json.loads(s.string or "{}")
            items = data if isinstance(data, list) else [data]
            for item in items:
                for k in ("sku", "mpn", "productID", "productId"):
                    v = str(item.get(k, "")).strip()
                    if not v:
                        continue
                    # EAN-13 条形码（纯13位数字）会被 regex 误截为11位编码，跳过
                    if re.fullmatch(r"\d{13}", v):
                        continue
                    # \D+ 要求6位与5位之间必须有分隔符，防止在纯数字串内乱匹配
                    m = re.search(r"(\d{6})\D+(\d{5})", v)
                    if m: return f"{m.group(1)}{m.group(2)}"
                    m2 = re.search(r"\b(\d{10,12})\b", v)
                    if m2: return m2.group(1)
        except Exception:
            pass
    node = soup.find("div", class_="product_info__product-number")
    if node:
        t = re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()
        m = re.search(r"(\d{6})\D+(\d{5})", t)
        if m: return f"{m.group(1)}{m.group(2)}"
        m2 = re.search(r"\b(\d{10,12})\b", t)
        if m2: return m2.group(1)
    href = ""
    for meta_args in [{"property": "og:url"}, {"name": "twitter:url"}]:
        tag = soup.find("meta", attrs=meta_args)
        if tag and tag.get("content"):
            href = tag["content"]
            break
    if not href: href = url or ""
    m = re.search(r"/(\d{6})/(\d{5})(?:[/?#]|$)", href)
    if m: return f"{m.group(1)}{m.group(2)}"
    m2 = re.search(r"/product/(\d{10,12})(?:[/?#]|$)", href)
    if m2: return m2.group(1)
    text = soup.get_text(" ", strip=True)
    m3 = re.search(r"\b(\d{6})\D{0,3}(\d{5})\b", text)
    if m3: return f"{m3.group(1)}{m3.group(2)}"
    m4 = re.search(r"\b(\d{10,12})\b", text)
    if m4: return m4.group(1)
    raise RuntimeError("Product Code not found")


def extract_names(soup):
    h1 = soup.select_one('[data-testid="product-card-titleandprice"] h1')
    marketing = model = ""
    if h1:
        p = h1.find("p")
        marketing = re.sub(r"\s+", " ", (p.get_text(" ", strip=True) if p else "")).strip()
        tails = h1.find_all(string=True, recursive=False)
        model = re.sub(r"\s+", " ", tails[0]).strip() if tails else ""
    og_title = ""
    tag = soup.find("meta", attrs={"property": "og:title"})
    if tag and tag.get("content"):
        og_title = re.sub(r"\s+", " ", tag["content"]).strip()
    if not (marketing or model) and og_title:
        left = og_title.split(" | ", 1)[0]
        left = re.sub(r"\bECCO\b|\bECCO®\b", "", left, flags=re.I)
        marketing = re.sub(r"\s+", " ", left).strip()
    merged = " | ".join([x for x in [marketing, model] if x]) or og_title
    return marketing, model, merged


def extract_description(soup):
    # meta description 最干净：只包含营销段落，不混入 features
    tag = soup.find("meta", attrs={"name": "description"})
    if tag and tag.get("content"):
        return re.sub(r"\s+", " ", unescape(tag["content"])).strip()
    # JSON-LD 兜底（ECCO 的 description 会把 features 也混进来，仅作最后手段）
    for s in soup.find_all("script", {"type": "application/ld+json"}):
        try:
            data = json.loads(s.string or "{}")
            items = data if isinstance(data, list) else [data]
            for item in items:
                desc = item.get("description", "")
                if desc:
                    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", desc))).strip()
        except Exception:
            pass
    return ""


def extract_color(soup):
    node = soup.select_one("span.product_info__color--selected")
    if node:
        return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()
    tag = soup.find("meta", attrs={"property": "og:title"})
    og_title = tag["content"] if (tag and tag.get("content")) else ""
    if " | " in og_title:
        return re.sub(r"\s+", " ", og_title.split(" | ", 1)[1]).strip()
    return "No Data"


MATERIAL_WORDS = [
    "Leather", "Nubuck", "Suede", "Textile", "Mesh", "Canvas",
    "Rubber", "GORE-TEX", "Gore-Tex", "GORETEX", "Synthetic", "PU", "TPU", "EVA", "Wool", "Neoprene"
]

def parse_gender(*texts):
    t = " ".join([x or "" for x in texts]).lower()
    if "women" in t or "ladies" in t: return "women"
    if "men" in t: return "men"
    if any(k in t for k in ("kid", "junior", "youth")): return "kids"
    return ""

def parse_materials(*texts):
    joined = " | ".join([x or "" for x in texts])
    hits, seen, out = [], set(), []
    for w in MATERIAL_WORDS:
        if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", joined, re.I):
            hits.append(w if w.isupper() else w.title())
    for x in hits:
        xl = x.lower()
        if xl in seen: continue
        seen.add(xl); out.append(x)
    return ", ".join(out) if out else "No Data"


# ============ HTML 抓取 ============

def ensure_dirs(*paths):
    for p in paths: p.mkdir(parents=True, exist_ok=True)

def is_url(s): return str(s).startswith("http://") or str(s).startswith("https://")

def guess_code_from_url(url):
    m = re.search(r"/(\d{6})/(\d{5})(?:[/?#]|$)", url or "")
    if m: return f"{m.group(1)}{m.group(2)}"
    m2 = re.search(r"/product/(\d{10,12})(?:[/?#]|$)", url or "")
    if m2: return m2.group(1)
    return hashlib.md5((url or "").encode("utf-8")).hexdigest()[:10]

def save_debug_html(url, html, tag="loaded"):
    if not DEBUG_SAVE_HTML: return
    ensure_dirs(DEBUG_DIR)
    code_hint = guess_code_from_url(url)
    ts = time.strftime("%Y%m%d-%H%M%S")
    (DEBUG_DIR / f"{ts}_{tag}_{code_hint}.html").write_text(html or "", encoding="utf-8", errors="ignore")

def _make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=4, backoff_factor=1.5,
                  status_forcelist=(429, 500, 502, 503, 504))
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://",  HTTPAdapter(max_retries=retry))
    s.headers.update(HDRS)
    return s

_session: requests.Session | None = None

def _get_session() -> requests.Session:
    global _session
    if _session is None:
        _session = _make_session()
    return _session

def fetch_html(url_or_file: str) -> str:
    if not is_url(url_or_file):
        return Path(url_or_file).read_text(encoding="utf-8", errors="ignore")
    r = _get_session().get(url_or_file, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.text


_selenium_driver = None

def get_driver():
    global _selenium_driver
    if _selenium_driver is not None:
        return _selenium_driver
    from common.browser.driver_auto import build_uc_driver
    _selenium_driver = build_uc_driver(headless=False)
    _selenium_driver.set_page_load_timeout(PAGE_LOAD_TIMEOUT)
    # ★ 提速改动 1：屏蔽图片/字体/视频等不影响价格与 DOM 文本解析的资源请求
    try:
        _selenium_driver.execute_cdp_cmd("Network.enable", {})
        _selenium_driver.execute_cdp_cmd("Network.setBlockedURLs", {"urls": BLOCKED_RESOURCE_URLS})
    except Exception as e:
        print(f"⚠️ 资源屏蔽设置失败（不影响抓取，继续加载全部资源）: {e}")
    return _selenium_driver

def _reset_driver():
    global _selenium_driver
    if _selenium_driver is not None:
        try:
            _selenium_driver.quit()
        except Exception:
            pass
        _selenium_driver = None

def fetch_html_selenium(url):
    try:
        d = get_driver()
        d.get(url)
        # ★ 提速改动 2：价格元素一出现就立刻返回，替代固定 sleep(1.5)；
        #   等不到（配件类无价格元素等特殊页）就等满超时后照常兜底继续解析。
        try:
            WebDriverWait(d, PRICE_WAIT_TIMEOUT, poll_frequency=0.2).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, '[data-testid="SelectedVariantPrice"]'))
            )
        except TimeoutException:
            pass
        return d.page_source
    except Exception as e:
        print(f"⚠️  Selenium 异常，重置 driver: {e}")
        _reset_driver()
        raise


# ============ 主流程 ============

def process_one(url: str, idx: int, total: int):
    try:
        print(f"🔍 ({idx}/{total}) {url}")

        # ── HTML 获取 ─────────────────────────────────────────────────────────
        if not is_url(url):
            html = fetch_html(url)
            tag = "local"
        elif ENABLE_SELENIUM and SELENIUM_FIRST:
            # ★ SELENIUM_FIRST = True：直接用浏览器渲染，价格最准
            html = fetch_html_selenium(url)
            tag  = "sel"
        else:
            # requests 优先，按需回退
            html = fetch_html(url)
            tag  = "req"

        if DEBUG_SAVE_HTML:
            save_debug_html(url, html, f"loaded_{tag}")
        soup = BeautifulSoup(html, "html.parser")

        # requests 模式：JSON-LD / og:title 都没有时才 Selenium 回退
        if tag == "req" and ENABLE_SELENIUM:
            no_jsonld  = not soup.find("script", {"type": "application/ld+json"})
            no_ogtitle = not soup.find("meta", attrs={"property": "og:title"})
            if no_jsonld and no_ogtitle:
                html = fetch_html_selenium(url)
                if DEBUG_SAVE_HTML:
                    save_debug_html(url, html, "loaded_sel_fb")
                soup = BeautifulSoup(html, "html.parser")

        # ── 编码 / 名称 / 描述 / 颜色 ─────────────────────────────────────────
        product_code = extract_code(soup, url=url)
        marketing, model, merged_name = extract_names(soup)
        product_name = merged_name or "No Data"
        description  = extract_description(soup)
        color_name   = extract_color(soup)

        # ── 性别 / 材质 ───────────────────────────────────────────────────────
        gender_from_title = parse_gender(marketing, model, product_name)
        material          = parse_materials(marketing, model, product_name, description) or "No Data"

        # ── 尺码 + 库存 ───────────────────────────────────────────────────────
        rows = parse_ecco_sizes_and_stock(html)
        size_map, size_detail = build_size_maps_jingya(rows)
        if not size_map:
            for token in extract_sizes(html, soup):
                if ":" not in token: continue
                eu, flag = token.split(":", 1)
                eu = eu.strip()
                has = "无货" not in flag
                size_map[eu]    = "有货" if has else "无货"
                size_detail[eu] = {"stock_count": DEFAULT_STOCK_COUNT if has else 0, "ean": "0000000000000"}

        # 尺码辅助判断性别
        eu_sizes_arr = [k for k in size_map if k.isdigit()]
        gender_by_size = ""
        if any(int(x) < 35 for x in eu_sizes_arr if x.isdigit()):
            gender_by_size = "kids"
        elif any(x in ("45", "46") for x in eu_sizes_arr):
            gender_by_size = "men"
        elif any(x in ("35", "36") for x in eu_sizes_arr):
            gender_by_size = "women"

        gender = gender_from_title or gender_by_size or "unisex"

        # 童鞋暂不做：缺失补抓的链接来自数据库，里面还有以前的童鞋，不跳过会一直被抓回来
        if gender == "kids" and not INCLUDE_KIDS:
            print(f"⏭️ 童鞋，跳过: {url}")
            return

        size_map, size_detail = supplement_ecco_sizes(size_map, size_detail, gender)

        # ── 价格 ─────────────────────────────────────────────────────────────
        price, adjusted = extract_prices(html, soup)

        # 正价商品：Adjusted Price = Price（数据库约定两者相同）
        if price > 0 and adjusted == 0.0:
            adjusted = price

        # 日志：方便确认价格来源
        if adjusted != price:
            print(f"   💰 {price} → 折后 {adjusted}")
        else:
            print(f"   💰 正价 {price}")

        # ── 要点（Features）──────────────────────────────────────────────────
        # 找 button 含 "Features" 的 accordion item，取其 panel 下的 li
        feature = ""
        for acc_item in soup.find_all(class_=re.compile(r"chakra-accordion__item", re.I)):
            btn = acc_item.find("button")
            if btn and "feature" in btn.get_text(strip=True).lower():
                panel = acc_item.find(class_=re.compile(r"accordion__panel", re.I))
                if panel:
                    li_texts = [
                        re.sub(r"\s+", " ", li.get_text(" ", strip=True)).strip()
                        for li in panel.find_all("li")
                        if li.get_text(strip=True)
                    ]
                    feature = " | ".join(li_texts)
                break

        # ── 写文件 ────────────────────────────────────────────────────────────
        ensure_dirs(TXT_DIR)
        out_path = TXT_DIR / f"{product_code}.txt"
        info = {
            "Product Code":        product_code,
            "Product Name":        product_name,
            "Product Description": description,
            "Product Gender":      gender,
            "Product Color":       color_name,
            "Product Price":       price,
            "Adjusted Price":      adjusted,
            "Product Material":    material,
            "SizeMap":             size_map,
            "SizeDetail":          size_detail,
            "Feature":             feature,
            "Source URL":          url
        }
        format_txt(info, out_path, brand="clarks")
        print(f"✅ 写入: {out_path.name}")

    except Exception as e:
        print(f"❌ 失败: {url} -> {e}")
        try:
            err_html = html if "html" in locals() else ""
        except Exception:
            err_html = ""
        if DEBUG_SAVE_HTML and err_html:
            save_debug_html(url, err_html, "error")
        try:
            ensure_dirs(TXT_DIR)
            code_hint = guess_code_from_url(url)
            out_path  = TXT_DIR / f"{code_hint}.txt"
            info = {
                "Product Code":        code_hint,
                "Product Name":        "No Data",
                "Product Description": "",
                "Product Gender":      "unisex",
                "Product Color":       "No Data",
                "Product Price":       0.0,
                "Adjusted Price":      0.0,
                "Product Material":    "No Data",
                "SizeMap":             {},
                "SizeDetail":          {},
                "Feature":             "",
                "Source URL":          url
            }
            format_txt(info, out_path, brand="clarks")
            print(f"⚠️ 已写占位: {out_path.name}")
        except Exception:
            pass


def ecco_fetch_info(links_file=None, max_workers: int = MAX_WORKERS):
    links_path = Path(links_file) if links_file else LINKS_FILE
    ensure_dirs(TXT_DIR, DEBUG_DIR)
    if not links_path.exists():
        raise FileNotFoundError(f"链接文件不存在: {links_path}")

    urls = [u.strip() for u in links_path.read_text(encoding="utf-8").splitlines() if u.strip()]
    total = len(urls)
    print(f"📦 共 {total} 条，线程 {max_workers}，Selenium: {ENABLE_SELENIUM}，SELENIUM_FIRST: {SELENIUM_FIRST}")
    if total == 0:
        print("⚠️ 链接文件为空，直接退出。")
        return

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = [ex.submit(process_one, url, i + 1, total) for i, url in enumerate(urls)]
        for _ in as_completed(futures):
            pass

    if ENABLE_SELENIUM:
        try:
            get_driver().quit()
        except Exception:
            pass

    print("✅ 完成")


if __name__ == "__main__":
    ecco_fetch_info()
