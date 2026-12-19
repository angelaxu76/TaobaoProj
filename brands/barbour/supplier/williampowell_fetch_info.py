# -*- coding: utf-8 -*-
"""
William Powell (williampowell.com) 采集器

站点特点 (Shopify):
- 用普通 requests + 浏览器 UA 即可访问, 无需 Selenium
- 每个商品详情页有对应的干净 JSON 接口:
    https://williampowell.com/products/<handle>.js
  直接给出 price / compare_at_price (原价) / variants[].available (真实库存)
  / variants[].title (尺码), 比解析渲染后的 DOM 可靠得多
- 页面上不显示 Barbour 官方编码 (只有站内自己的 SKU, 如 "MJC176-RUS-S"),
  所以 Product Code 用 "标题 + 颜色" 去 barbour_products 表匹配:
    1) 人工映射
    2) 精确匹配: 标题按 " - " 拆成名称/颜色, 两项都与 DB 一致且编码唯一
    3) hybrid_barbour_matcher.resolve_product_code() 模糊匹配
- 均码商品 (帽子/围巾/包) 的 variant 名是 Shopify 默认值 "Default Title", 输出为 ONESIZE

使用方式:
    python -m brands.barbour.supplier.williampowell_fetch_info
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Dict, Optional, Set, Tuple
from urllib.parse import urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

from brands.barbour.common.manage_unmatched_candidates import find_code_by_site_url
from brands.barbour.core.base_fetcher import BaseFetcher, setup_logging
from brands.barbour.core.color_utils import COLOR_MAP, normalize_color
from brands.barbour.core.hybrid_barbour_matcher import resolve_product_code
from brands.barbour.core.text_utils import ONE_SIZE, normalize_barbour_code
from brands.barbour.supplier.williampowell_get_links import fetch_all_collection_products

from config import BARBOUR, BRAND_CONFIG, SETTINGS

SITE_NAME = "williampowell"
LINKS_FILE = BARBOUR["LINKS_FILES"][SITE_NAME]
OUTPUT_DIR = BARBOUR["TXT_DIRS"][SITE_NAME]
DEFAULT_STOCK_COUNT = SETTINGS.get("DEFAULT_STOCK_COUNT", 3)

PRODUCTS_TABLE = BRAND_CONFIG.get("barbour", {}).get("PRODUCTS_TABLE", "barbour_products")
OFFERS_TABLE = BRAND_CONFIG.get("barbour", {}).get("OFFERS_TABLE")
PG = BRAND_CONFIG["barbour"]["PGSQL_CONFIG"]

# Lexicon 匹配参数（与 houseoffraser 保持一致，传给 hybrid_barbour_matcher）
LEX_MIN_L1_HITS = 1
LEX_MIN_SCORE = 0.70
LEX_MIN_LEAD = 0.05
LEX_REQUIRE_COLOR_EXACT = False


def _to_price(pence: Any) -> Optional[float]:
    try:
        v = float(pence)
    except (TypeError, ValueError):
        return None
    return round(v / 100.0, 2)


def _product_js_url(url: str) -> str:
    """把商品详情页 URL 转换成 Shopify 标准 JSON 接口 URL: .../products/<handle>.js"""
    parts = urlsplit(url)
    path = parts.path
    if not path.endswith(".js"):
        path = path.rstrip("/") + ".js"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _gbp_to_pence(value: Any) -> Optional[int]:
    try:
        return int(round(float(value) * 100))
    except (TypeError, ValueError):
        return None


def _collection_product_to_js(p: Dict[str, Any]) -> Dict[str, Any]:
    """collection products.json 的商品对象 (价格为英镑字符串) → 单品 .js 接口结构 (价格为便士)"""
    variants = p.get("variants") or []
    prices = [x for x in (_gbp_to_pence(v.get("price")) for v in variants) if x is not None]
    compares = [x for x in (_gbp_to_pence(v.get("compare_at_price")) for v in variants) if x]
    return {
        "title": p.get("title"),
        "description": p.get("body_html") or "",
        "price": min(prices) if prices else None,
        "compare_at_price": min(compares) if compares else None,
        "available": any(v.get("available") for v in variants),
        "variants": [
            {
                "title": v.get("title"),
                "option1": v.get("option1"),
                "available": v.get("available"),
                "barcode": v.get("barcode"),
            }
            for v in variants
        ],
    }


def _extract_color_from_title(name: str) -> str:
    """标题尾部即颜色 (William Powell 每个颜色是独立商品页), 用已知颜色词表兜底识别多词颜色"""
    words = re.findall(r"[A-Za-z']+", name or "")
    if not words:
        return "No Data"

    lower = [w.lower() for w in words]
    if len(words) >= 2 and (lower[-1] in COLOR_MAP or lower[-2] in COLOR_MAP):
        return normalize_color(" ".join(words[-2:]))
    if lower[-1] in COLOR_MAP:
        return normalize_color(words[-1])
    return words[-1].capitalize()


# 没有尺码选项的 variant 名称 ("Default Title" 是 Shopify 无选项商品的默认值)
_ONE_SIZE_LABELS = {"default title", "one size", "onesize", "o/s", "os"}

_FULL_CODE_RE = re.compile(r"^[A-Z]{3}\d{4}[A-Z]{2}\d{2}$")
_WOMEN_WORDS = {"women", "womens", "ladies", "lady"}
_MEN_WORDS = {"men", "mens"}
_GENERIC_WORDS = _WOMEN_WORDS | _MEN_WORDS | {"barbour"}


def _words(value: str) -> Tuple[str, ...]:
    """小写分词; 先去撇号, 使 Women's 与 Womens 一致"""
    return tuple(re.findall(r"[a-z0-9]+", re.sub(r"['’]", "", (value or "").lower())))


def _split_title(title: str) -> Tuple[str, str]:
    """"Barbour Transport Patchwork Cap - Sage/Beech/Bordeaux" → (名称, 颜色); 无分隔符时颜色为空"""
    name, sep, color = (title or "").rpartition(" - ")
    return (name.strip(), color.strip()) if sep else ((title or "").strip(), "")


def _exact_key(name: str, color: str) -> Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]]:
    """精确匹配键: 去掉品牌/性别词的名称 + 完整颜色; 任一为空返回 None"""
    name_key = tuple(w for w in _words(name) if w not in _GENERIC_WORDS)
    color_key = _words(color)
    return (name_key, color_key) if name_key and color_key else None


class WilliamPowellFetcher(BaseFetcher):
    """William Powell 采集器 - requests 抓取 Shopify .js 接口 + hybrid_barbour_matcher 匹配编码"""

    _REQ_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json,text/html,*/*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.9",
    }

    # 全局节流: 多线程共用同一个时间戳, 保证站点收到请求的最小间隔,
    # 避免像之前 philipmorrisdirect 一样并发打爆导致 429
    _MIN_REQUEST_INTERVAL = 2.0
    _rate_lock = threading.Lock()
    _last_request_at = 0.0

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._session = requests.Session()
        self._session.headers.update(self._REQ_HEADERS)

        engine_url = (
            f"postgresql+psycopg2://{PG['user']}:{PG['password']}"
            f"@{PG['host']}:{PG['port']}/{PG['dbname']}"
        )
        self._engine = create_engine(engine_url, pool_size=self.max_workers + 2)

        # 单品 .js 接口限流极严 (几十次请求后整个 IP 429 60s),
        # 而 collection products.json 每页 250 条且字段齐全, 先整体拉取作为主数据源
        self._collection_cache = self._load_collection_cache()
        self._exact_index = self._load_exact_index()

    def _load_collection_cache(self) -> Dict[str, Dict[str, Any]]:
        """拉取整个 collection, 转换成与单品 .js 接口相同的结构, 按 handle 索引"""
        cache: Dict[str, Dict[str, Any]] = {}
        try:
            for p in fetch_all_collection_products():
                handle = (p.get("handle") or "").strip()
                if handle:
                    cache[handle] = _collection_product_to_js(p)
        except Exception as e:
            self.logger.warning(f"⚠️ collection products.json 拉取中断: {e}, 未命中的商品将回退单品接口")
        self.logger.info(f"📦 collection 缓存: {len(cache)} 个商品")
        return cache

    def _load_exact_index(self) -> Dict[Tuple, Set[str]]:
        """barbour_products → {(名称, 颜色): {11 位编码}}"""
        index: Dict[Tuple, Set[str]] = {}
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                f"SELECT DISTINCT product_code, style_name, color FROM {PRODUCTS_TABLE}"
            )).fetchall()
        for raw_code, style_name, color in rows:
            code = normalize_barbour_code(raw_code) or ""
            if not _FULL_CODE_RE.match(code):
                continue
            # 部分来源的 style_name 自带 " - 颜色" 后缀, 与 color 相同时去掉
            base, suffix = _split_title(style_name)
            name = base if suffix and _words(suffix) == _words(color) else style_name
            key = _exact_key(name, color)
            if key:
                index.setdefault(key, set()).add(code)
        return index

    def _match_exact(self, title: str) -> Optional[str]:
        """名称和颜色都与 DB 完全一致且编码唯一时返回编码; 有歧义时返回 None, 交给后续匹配"""
        name, color = _split_title(title)
        key = _exact_key(name, color)
        codes = self._exact_index.get(key, set()) if key else set()
        # 标题写明性别时, 排除异性款编码 (L=女款, M=男款)
        title_words = set(_words(name))
        if title_words & _WOMEN_WORDS:
            codes = {c for c in codes if not c.startswith("M")}
        elif title_words & _MEN_WORDS:
            codes = {c for c in codes if not c.startswith("L")}
        return next(iter(codes)) if len(codes) == 1 else None

    def _get_dbapi_connection(self, conn: Connection):
        try:
            return conn.connection
        except Exception:
            return conn.connection.connection

    def _throttle(self) -> None:
        """跨线程节流, 保证相邻两次请求之间至少间隔 _MIN_REQUEST_INTERVAL 秒"""
        cls = WilliamPowellFetcher
        with cls._rate_lock:
            now = time.monotonic()
            wait = cls._last_request_at + cls._MIN_REQUEST_INTERVAL - now
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
            cls._last_request_at = now

    def _fetch_html(self, url: str) -> str:
        """实际抓取的是 Shopify 商品 JSON 接口, 不是渲染后的 HTML; 优先使用 collection 缓存"""
        handle = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1].removesuffix(".js")
        cached = self._collection_cache.get(handle)
        if cached is not None:
            return json.dumps(cached)

        for attempt in range(1, 4):
            self._throttle()
            # Shopify 对带 _shopify_essential cookie 的后续请求直接 429，每次请求前清空 cookie
            self._session.cookies.clear()
            resp = self._session.get(_product_js_url(url), timeout=20)
            if resp.status_code != 429:
                break

            retry_after = resp.headers.get("Retry-After")
            try:
                wait = float(retry_after) if retry_after else 0.0
            except ValueError:
                wait = 0.0
            wait = max(wait, 10.0 * attempt)
            self.logger.warning(f"  ⏳ 429 限流, 等待 {wait:.0f}s 后重试 ({attempt}/3): {url}")
            time.sleep(wait)
            # 拉长下一次全局节流的起点, 让其它线程也一起放慢
            with WilliamPowellFetcher._rate_lock:
                WilliamPowellFetcher._last_request_at = time.monotonic()

        resp.raise_for_status()
        return resp.text

    def parse_detail_page(self, html: str, url: str) -> Dict[str, Any]:
        data = json.loads(html)

        # 1. 基础信息
        name = data.get("title") or "No Data"
        desc_html = data.get("description") or ""
        description = self.clean_description(
            BeautifulSoup(desc_html, "html.parser").get_text(" ", strip=True)
        )
        sku_guess = None  # WP 的 sku (如 "MJC176-RUS-S") 是自家编码, 不是 Barbour 编码, 不能当兜底用

        # 2. 颜色: 标题尾部
        color = _extract_color_from_title(name)

        # 3. 价格 (接口单位为便士)
        current_price = _to_price(data.get("price"))
        original_price = _to_price(data.get("compare_at_price")) or current_price

        # 4. 尺码 + 库存: variants[] 自带 available 布尔值, 无需推断
        size_detail: Dict[str, Dict[str, Any]] = {}
        for v in data.get("variants") or []:
            label = (v.get("title") or v.get("public_title") or v.get("option1") or "").strip()
            if not label:
                continue
            if label.lower() in _ONE_SIZE_LABELS:
                label = ONE_SIZE
            in_stock = bool(v.get("available"))
            size_detail[label] = {
                "stock_count": DEFAULT_STOCK_COUNT if in_stock else 0,
                "ean": v.get("barcode") or "0000000000000",
            }
        if not size_detail:
            size_detail[ONE_SIZE] = {
                "stock_count": DEFAULT_STOCK_COUNT if data.get("available") else 0,
                "ean": "0000000000000",
            }

        # 5. 匹配 Product Code (页面本身不显示官方编码): 人工映射 → 精确匹配 → 模糊匹配
        with self._engine.begin() as conn:
            raw_conn = self._get_dbapi_connection(conn)
            final_code = find_code_by_site_url(raw_conn, SITE_NAME, url)
            if not final_code:
                final_code = self._match_exact(name)
                if final_code:
                    color = _split_title(name)[1]  # 精确命中时输出完整颜色
            if not final_code:
                final_code, _debug_trace = resolve_product_code(
                    raw_conn,
                    site_name=SITE_NAME,
                    url=url,
                    scraped_title=name,
                    scraped_color=color,
                    sku_guess=sku_guess,
                    products_table=PRODUCTS_TABLE,
                    offers_table=OFFERS_TABLE,
                    brand="barbour",
                    lex_min_l1_hits=LEX_MIN_L1_HITS,
                    lex_min_score=LEX_MIN_SCORE,
                    lex_min_lead=LEX_MIN_LEAD,
                    lex_require_color_exact=LEX_REQUIRE_COLOR_EXACT,
                )

        # 6. 性别
        gender = self.infer_gender(
            text=name,
            url=url,
            product_code=final_code,
            output_format="cn",
        )

        # 7. 尺码行
        if set(size_detail) == {ONE_SIZE}:
            # 公共 build_size_lines 只认识服装尺码, 会丢弃均码
            one = size_detail[ONE_SIZE]
            product_size = f"{ONE_SIZE}:{'有货' if one['stock_count'] > 0 else '无货'}"
            product_size_detail = f"{ONE_SIZE}:{one['stock_count']}:{one['ean']}"
        else:
            product_size, product_size_detail = self.build_size_lines(size_detail, gender)

        return {
            "Product Code": final_code,
            "Product Name": self.clean_text(name, maxlen=200),
            "Product Description": description,
            "Product Gender": gender,
            "Product Color": self.clean_text(color, maxlen=100),
            "Product Price": original_price,
            "Adjusted Price": current_price,
            "Product Material": "No Data",
            "Feature": "No Data",
            "Product Size": product_size,
            "Product Size Detail": product_size_detail,
        }

    def _validate_info(self, info: Dict[str, Any], url: str) -> None:
        required_fields = [
            "Product Code",
            "Product Name",
            "Product Gender",
            "Product Description",
            "Product Size",
            "Product Size Detail",
        ]
        for field in required_fields:
            if field not in info:
                raise ValueError(f"缺失必填字段: {field} (URL: {url})")


def williampowell_fetch_info(max_workers: int = 2):
    """主函数"""
    setup_logging()

    fetcher = WilliamPowellFetcher(
        site_name=SITE_NAME,
        links_file=LINKS_FILE,
        output_dir=OUTPUT_DIR,
        max_workers=max_workers,
        max_retries=4,
        wait_seconds=0,
    )

    success, fail = fetcher.run_batch()
    print(f"\n✅ William Powell 抓取完成: 成功 {success}, 失败 {fail}")


if __name__ == "__main__":
    williampowell_fetch_info(max_workers=2)
