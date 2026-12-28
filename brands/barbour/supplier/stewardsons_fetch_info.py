# -*- coding: utf-8 -*-
"""
Stewardsons (stewardsons.co.uk) 采集器

站点特点 (Shopify):
- 用普通 requests + 浏览器 UA 即可访问, 无需 Selenium
- 全店 products.json 每页 250 条且字段齐全 (标题/描述/variants/价格/available),
  启动时整体拉一遍作为主数据源; 未命中的商品才回退单品 .js 接口
- variant sku / gtin 都是 EAN 条码, 不是 Barbour 官方编码 (数据库也没存 EAN, 不能反查)
- 约 57% 的商品描述 (body_html) 末尾带官方编码, 如 "<p>SKU: LSH1799IN53</p>", 直接摘取;
  其余商品用 "标题 + 颜色" 去 barbour_products 匹配 (同 williampowell):
    1) 描述里的官方编码
    2) 人工映射 (find_code_by_site_url)
    3) 精确匹配: 标题按 " - " 拆成名称/颜色, 两项都与 DB 一致且编码唯一
    4) hybrid_barbour_matcher.resolve_product_code() 模糊匹配, 结果须通过 _is_fuzzy_match_safe()
       校验 (完整编码 + 颜色一致 + 款名重合), 否则输出 No Data 留给人工匹配。
       2026-12 用描述自带编码的商品反测: 不校验时误配约 26%, 校验后约 8%
- 标题大多为 "Corbridge Wax Jacket - Black", 少数写成 "Jacket- Mid Blue" 或没有分隔符
  ("Mabel Fleece Olive"), 先统一成 " - " 再匹配
- 少数商品 (约 4 个) 同一页面有多个颜色 (Colour 选项): 按颜色拆成多条记录分别写 TXT,
  每个颜色的 Source URL 用 "?variant=<该颜色第一个 variant id>" 区分
  (barbour_offers 按 site_name+offer_url+size 唯一, 同一 URL 会互相覆盖);
  这类页面描述里的编码只对应其中一个颜色, 不使用
- compare_at_price 偶尔比售价还低 (站点数据错误), 原价取两者较大值
- 均码商品的 variant 名是 Shopify 默认值 "Default Title", 输出为 ONESIZE

使用方式:
    python -m brands.barbour.supplier.stewardsons_fetch_info
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

from brands.barbour.common.manage_unmatched_candidates import find_code_by_site_url
from brands.barbour.core.base_fetcher import BaseFetcher, setup_logging
from brands.barbour.core.hybrid_barbour_matcher import resolve_product_code
from brands.barbour.core.text_utils import ONE_SIZE, normalize_barbour_code, safe_filename
from brands.barbour.supplier.stewardsons_get_links import fetch_all_barbour_products
from brands.barbour.supplier.williampowell_fetch_info import (
    _FULL_CODE_RE,
    _MEN_WORDS,
    _WOMEN_WORDS,
    _exact_key,
    _extract_color_from_title,
    _split_title,
    _words,
)
from common.ingest.txt_writer import format_txt

from config import BARBOUR, BRAND_CONFIG, SETTINGS

SITE_NAME = "stewardsons"
LINKS_FILE = BARBOUR["LINKS_FILES"][SITE_NAME]
OUTPUT_DIR = BARBOUR["TXT_DIRS"][SITE_NAME]
DEFAULT_STOCK_COUNT = SETTINGS.get("DEFAULT_STOCK_COUNT", 3)

PRODUCTS_TABLE = BRAND_CONFIG.get("barbour", {}).get("PRODUCTS_TABLE", "barbour_products")
OFFERS_TABLE = BRAND_CONFIG.get("barbour", {}).get("OFFERS_TABLE")
PG = BRAND_CONFIG["barbour"]["PGSQL_CONFIG"]

# Lexicon 匹配参数（与 williampowell / houseoffraser 保持一致）
LEX_MIN_L1_HITS = 1
LEX_MIN_SCORE = 0.70
LEX_MIN_LEAD = 0.05
LEX_REQUIRE_COLOR_EXACT = False

# 模糊匹配结果校验: 站点款名的单词至少有这个比例出现在 DB 款名里
FUZZY_MIN_NAME_OVERLAP = 0.6

# 描述里的官方编码, 如 "SKU: LSH1799IN53"
_CODE_IN_TEXT_RE = re.compile(r"(?<![A-Z0-9])([A-Z]{3}\d{4}[A-Z]{2}\d{2})(?![A-Z0-9])")
# "Jacket- Mid Blue" → "Jacket - Mid Blue" (不动 "Quarter-Zip" 这种词内连字符)
_LOOSE_DASH_RE = re.compile(r"\s*-\s+")
_ONE_SIZE_LABELS = {"default title", "one size", "onesize", "o/s", "os"}


def _price(value: Any, pence: bool) -> Optional[float]:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    return round(v / 100.0, 2) if pence else round(v, 2)


def _normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", _LOOSE_DASH_RE.sub(" - ", (title or "").strip()))


def _from_products_json(p: Dict[str, Any]) -> Dict[str, Any]:
    """products.json 的商品对象 (价格为英镑字符串, option1/2/3) → 统一结构"""
    options = [o.get("name") or "" for o in p.get("options") or []]
    return {
        "title": p.get("title") or "",
        "body_html": p.get("body_html") or "",
        "tags": p.get("tags") or [],
        "options": options,
        "variants": [
            {
                "id": v.get("id"),
                "options": [v.get(f"option{i}") for i in range(1, len(options) + 1)],
                "title": v.get("title"),
                "available": bool(v.get("available")),
                "price": _price(v.get("price"), pence=False),
                "compare_at_price": _price(v.get("compare_at_price"), pence=False),
            }
            for v in p.get("variants") or []
        ],
    }


def _from_product_js(d: Dict[str, Any]) -> Dict[str, Any]:
    """单品 .js 接口 (价格为便士, variant.options 为列表) → 统一结构"""
    tags = d.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    return {
        "title": d.get("title") or "",
        "body_html": d.get("description") or "",
        "tags": tags,
        "options": [(o.get("name") if isinstance(o, dict) else str(o)) or "" for o in d.get("options") or []],
        "variants": [
            {
                "id": v.get("id"),
                "options": list(v.get("options") or []),
                "title": v.get("title"),
                "available": bool(v.get("available")),
                "price": _price(v.get("price"), pence=True),
                "compare_at_price": _price(v.get("compare_at_price"), pence=True),
            }
            for v in d.get("variants") or []
        ],
    }


def _option_index(options: List[str], *keywords: str) -> Optional[int]:
    return next((i for i, n in enumerate(options) if any(k in n.lower() for k in keywords)), None)


class StewardsonsFetcher(BaseFetcher):
    """Stewardsons 采集器 - 全店 products.json 缓存 + 描述编码 / hybrid_barbour_matcher 匹配编码"""

    _REQ_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json,text/html,*/*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.9",
    }

    # 单品 .js 回退请求的全局节流 (多线程共用)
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

        self._cache = self._load_cache()
        self._code_titles: Dict[str, List[Tuple[Set[str], Set[str]]]] = {}
        self._exact_index = self._load_exact_index()

    # ---------- 数据源 ----------

    def _load_cache(self) -> Dict[str, Dict[str, Any]]:
        cache: Dict[str, Dict[str, Any]] = {}
        try:
            for p in fetch_all_barbour_products():
                handle = (p.get("handle") or "").strip()
                if handle:
                    cache[handle] = _from_products_json(p)
        except Exception as e:
            self.logger.warning(f"⚠️ products.json 拉取中断: {e}, 未命中的商品将回退单品接口")
        self.logger.info(f"📦 products.json 缓存: {len(cache)} 个商品")
        return cache

    def _throttle(self) -> None:
        cls = StewardsonsFetcher
        with cls._rate_lock:
            now = time.monotonic()
            wait = cls._last_request_at + cls._MIN_REQUEST_INTERVAL - now
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
            cls._last_request_at = now

    def _fetch_html(self, url: str) -> str:
        """返回统一结构的 JSON 字符串: 优先用缓存, 未命中才请求单品 .js 接口"""
        handle = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1].removesuffix(".js")
        cached = self._cache.get(handle)
        if cached is not None:
            return json.dumps(cached)

        js_url = f"{url.split('?')[0].rstrip('/')}.js"
        for attempt in range(1, 4):
            self._throttle()
            # Shopify 对带 _shopify_essential cookie 的后续请求直接 429，每次请求前清空 cookie
            self._session.cookies.clear()
            resp = self._session.get(js_url, timeout=20)
            if resp.status_code != 429:
                break
            try:
                wait = float(resp.headers.get("Retry-After") or 0)
            except ValueError:
                wait = 0.0
            wait = max(wait, 10.0 * attempt)
            self.logger.warning(f"  ⏳ 429 限流, 等待 {wait:.0f}s 后重试 ({attempt}/3): {url}")
            time.sleep(wait)
            with StewardsonsFetcher._rate_lock:
                StewardsonsFetcher._last_request_at = time.monotonic()

        resp.raise_for_status()
        return json.dumps(_from_product_js(resp.json()))

    # ---------- 编码匹配 ----------

    def _load_exact_index(self) -> Dict[Tuple, Set[str]]:
        """barbour_products → {(名称, 颜色): {11 位编码}} (同 williampowell); 同时填充 _code_titles"""
        index: Dict[Tuple, Set[str]] = {}
        with self._engine.connect() as conn:
            rows = conn.execute(text(
                f"SELECT DISTINCT product_code, style_name, color FROM {PRODUCTS_TABLE}"
            )).fetchall()
        for raw_code, style_name, color in rows:
            code = normalize_barbour_code(raw_code) or ""
            if not _FULL_CODE_RE.match(code):
                continue
            self._code_titles.setdefault(code, []).append((set(_words(style_name)), set(_words(color))))
            base, suffix = _split_title(style_name)
            name = base if suffix and _words(suffix) == _words(color) else style_name
            key = _exact_key(name, color)
            if key:
                index.setdefault(key, set()).add(code)
        return index

    def _match_exact(self, name: str, color: str) -> Optional[str]:
        key = _exact_key(name, color)
        codes = self._exact_index.get(key, set()) if key else set()
        title_words = set(_words(name))
        if title_words & _WOMEN_WORDS:
            codes = {c for c in codes if not c.startswith("M")}
        elif title_words & _MEN_WORDS:
            codes = {c for c in codes if not c.startswith("L")}
        return next(iter(codes)) if len(codes) == 1 else None

    def _is_fuzzy_match_safe(self, code: str, name: str, color: str) -> bool:
        """模糊匹配结果校验: 必须是完整编码, 颜色与 DB 一致, 且款名大部分单词重合"""
        color_words = set(_words(color))
        name_words = set(_words(name)) - color_words
        if not color_words or not name_words:
            return False
        return any(
            db_color == color_words
            and len(name_words & db_name) >= FUZZY_MIN_NAME_OVERLAP * len(name_words)
            for db_name, db_color in self._code_titles.get(normalize_barbour_code(code) or "", [])
        )

    @staticmethod
    def _get_dbapi_connection(conn: Connection):
        try:
            return conn.connection
        except Exception:
            return conn.connection.connection

    def _resolve_code(self, offer_url: str, name: str, color: str, desc_code: str) -> str:
        if desc_code:
            return desc_code
        with self._engine.begin() as conn:
            raw_conn = self._get_dbapi_connection(conn)
            code = find_code_by_site_url(raw_conn, SITE_NAME, offer_url)
            if not code:
                code = self._match_exact(name, color)
            if not code:
                code, _trace = resolve_product_code(
                    raw_conn,
                    site_name=SITE_NAME,
                    url=offer_url,
                    scraped_title=f"{name} - {color}" if color and color != "No Data" else name,
                    scraped_color=color,
                    sku_guess=None,
                    products_table=PRODUCTS_TABLE,
                    offers_table=OFFERS_TABLE,
                    brand="barbour",
                    lex_min_l1_hits=LEX_MIN_L1_HITS,
                    lex_min_score=LEX_MIN_SCORE,
                    lex_min_lead=LEX_MIN_LEAD,
                    lex_require_color_exact=LEX_REQUIRE_COLOR_EXACT,
                )
                if code and code != "No Data" and not self._is_fuzzy_match_safe(code, name, color):
                    self.logger.info(f"  ⚠️ 模糊匹配未通过校验, 丢弃 {code}: {name} - {color}")
                    code = None
        return code or "No Data"

    # ---------- 解析 ----------

    def parse_detail_page(self, html: str, url: str) -> Dict[str, Any]:
        data = json.loads(html)

        title = _normalize_title(data.get("title") or "")
        if not title:
            raise ValueError(f"商品标题为空: {url}")
        body_html = data.get("body_html") or ""
        description = self.clean_description(BeautifulSoup(body_html, "html.parser").get_text(" ", strip=True))
        tags_text = " ".join(data.get("tags") or [])

        options: List[str] = data.get("options") or []
        color_idx = _option_index(options, "colour", "color")
        size_idx = _option_index(options, "size")
        title_name, title_color = _split_title(title)

        # 按颜色分组 (绝大多数商品只有一组)
        groups: Dict[str, Dict[str, Any]] = {}
        for v in data.get("variants") or []:
            v_opts = v.get("options") or []
            color = (v_opts[color_idx] if color_idx is not None and color_idx < len(v_opts) else None) or ""
            color = color.strip()
            if size_idx is not None and size_idx < len(v_opts) and v_opts[size_idx]:
                size_label = str(v_opts[size_idx]).strip()
            elif color_idx is None and v.get("title"):
                size_label = str(v["title"]).strip()
            else:
                size_label = ONE_SIZE
            if size_label.lower() in _ONE_SIZE_LABELS:
                size_label = ONE_SIZE

            g = groups.setdefault(color.lower(), {
                "color": color, "variant_id": v.get("id"), "sizes": {}, "prices": [], "compares": [],
            })
            in_stock = bool(v.get("available"))
            prev = g["sizes"].get(size_label)  # 多出的 Season 等选项会产生重复尺码: 任一有货即有货
            if not prev or (in_stock and prev["stock_count"] == 0):
                g["sizes"][size_label] = {
                    "stock_count": DEFAULT_STOCK_COUNT if in_stock else 0,
                    "ean": "0000000000000",
                }
            if v.get("price"):
                g["prices"].append(v["price"])
            if v.get("compare_at_price"):
                g["compares"].append(v["compare_at_price"])

        if not groups:
            raise ValueError(f"未解析到任何 variant: {url}")

        multi_color = len(groups) > 1
        desc_codes = set(_CODE_IN_TEXT_RE.findall(body_html.upper()))
        desc_code = next(iter(desc_codes)) if len(desc_codes) == 1 and not multi_color else ""

        records: List[Dict[str, Any]] = []
        for g in groups.values():
            name = title_name if title_color else title
            if multi_color:
                color = g["color"] or "No Data"
                offer_url = f"{url.split('?')[0]}?variant={g['variant_id']}"
            else:
                color = title_color or g["color"] or _extract_color_from_title(title)
                offer_url = url
            if not title_color and color and title.lower().endswith(" " + color.lower()):
                # "Mabel Fleece Olive" → 名称 "Mabel Fleece" + 颜色 "Olive"
                name = title[: -len(color)].strip()
            display_name = f"{name} - {color}" if color and color != "No Data" else name

            code = self._resolve_code(offer_url, name, color, desc_code)

            gender = self.infer_gender(
                text=f"{display_name} {tags_text}",
                url=url,
                product_code=code if code != "No Data" else "",
                output_format="cn",
            )

            if set(g["sizes"]) == {ONE_SIZE}:
                # 公共 build_size_lines 只认识服装尺码, 会丢弃均码
                one = g["sizes"][ONE_SIZE]
                product_size = f"{ONE_SIZE}:{'有货' if one['stock_count'] > 0 else '无货'}"
                product_size_detail = f"{ONE_SIZE}:{one['stock_count']}:{one['ean']}"
            else:
                product_size, product_size_detail = self.build_size_lines(g["sizes"], gender)

            current_price = min(g["prices"]) if g["prices"] else None
            original_price = max([current_price or 0, *g["compares"]]) or None

            records.append({
                "Product Code": code,
                "Product Name": self.clean_text(display_name, maxlen=200),
                "Product Description": description,
                "Product Gender": gender,
                "Product Color": self.clean_text(color, maxlen=100),
                "Product Price": original_price,
                "Adjusted Price": current_price,
                "Product Material": "No Data",
                "Feature": "No Data",
                "Product Size": product_size,
                "Product Size Detail": product_size_detail,
                "Source URL": offer_url,
            })

        primary, *extra = records
        if extra:
            primary["_extra_records"] = extra
        return primary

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

    def _write_output(self, info: Dict[str, Any]) -> None:
        """一个 URL 可能拆分出多条记录 (同页多颜色), 逐条落盘 (同 samturner)"""
        extra = info.pop("_extra_records", None) or []
        for rec in [info] + extra:
            rec.setdefault("Site Name", self.site_name)
            rec.setdefault("Source URL", info.get("Source URL", ""))

            code = (rec.get("Product Code") or "").strip()
            if not code or code in ("Unknown", "No Data", "N/A"):
                key = f"{rec.get('Source URL', '')}|{rec.get('Product Color', '')}"
                safe_code = f"NoCode_{abs(hash(key)) & 0xFFFFFFFF:08x}"
            else:
                safe_code = safe_filename(code)

            txt_path = self.output_dir / f"{safe_code}.txt"
            try:
                format_txt(rec, txt_path, brand="barbour")
            except Exception as e:
                self.logger.error(f"文件写入失败 {txt_path}: {e}")
                raise


def stewardsons_fetch_info(max_workers: int = 4):
    """主函数"""
    setup_logging()

    fetcher = StewardsonsFetcher(
        site_name=SITE_NAME,
        links_file=LINKS_FILE,
        output_dir=OUTPUT_DIR,
        max_workers=max_workers,
        max_retries=3,
        wait_seconds=0,
    )

    success, fail = fetcher.run_batch()
    print(f"\n✅ Stewardsons 抓取完成: 成功 {success}, 失败 {fail}")


if __name__ == "__main__":
    stewardsons_fetch_info(max_workers=4)
