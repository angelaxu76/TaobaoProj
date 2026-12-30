"""
Clarks 官网 / Outlet 分类页 → 商品链接（两个站页面结构相同，共用这一份）。

分类页 page=N 是累计返回的（包含第 1~N 页全部商品），总页数在 __NEXT_DATA__ 里，
所以每个分类只请求两次：第 1 页读总页数，再直接请求最后一页拿到全部商品。
"""
import json
import re
import time

from bs4 import BeautifulSoup

from brands.clarks.helpers_local import http_fetch

# 童鞋目前没有做：False = 不收集童鞋链接，抓商品信息时识别为童款的也跳过
INCLUDE_KIDS = False

MAX_PAGES = 30  # 读不到总页数时逐页翻的安全上限
DELAY_PER_REQUEST = 1

_PRODUCT_PATH_RE = re.compile(r"^(?:/en-gb)?/[\w\-]+/(\d+)-p$")
_KID_SLUG_RE = re.compile(r"-(?:kids?|toddler|youth|infant|baby|junior)/\d+-p$", re.I)
_ADULT_GENDERS = {"Mens", "Womens", "Unisex"}


def _field(hit: dict, name: str):
    """字段名带地区后缀（官网 brand.en-GB / Outlet brand.en-GB-OUTLET），按前缀取值"""
    for key, value in hit.items():
        if key.split(".")[0] == name:
            return value
    return None


def _is_kid(hit: dict) -> bool:
    brand = str(_field(hit, "brand") or "")
    if "Children" in brand or "School" in brand:
        return True
    gender = _field(hit, "gender") or []
    if isinstance(gender, str):
        gender = [gender]
    return bool(gender) and not _ADULT_GENDERS & set(gender)


def _parse(html: str, domain: str):
    """返回 (商品链接集合, 商品列表数据；读不到时为空 dict)"""
    soup = BeautifulSoup(html, "html.parser")

    products = {}
    nd = soup.find("script", id="__NEXT_DATA__")
    if nd and nd.string:
        try:
            products = json.loads(nd.string)["props"]["pageProps"].get("products") or {}
        except (ValueError, KeyError, AttributeError):
            pass

    kid_codes = {str(h.get("objectID") or h.get("id")) for h in products.get("hits") or [] if _is_kid(h)}

    links = set()
    for a in soup.find_all("a", href=True):
        path = a["href"].removeprefix(domain)
        m = _PRODUCT_PATH_RE.match(path)
        if not m:
            continue
        if not INCLUDE_KIDS and (m.group(1) in kid_codes or _KID_SLUG_RE.search(path)):
            continue
        links.add(domain + path)
    return links, products


def _fetch(url: str, domain: str):
    try:
        return _parse(http_fetch.fetch_html(url, timeout=60), domain)
    except http_fetch.PageNotFound:
        return set(), {}
    except Exception as e:
        print(f"  ❌ 请求失败: {url}，错误: {e}")
        return set(), {}


def get_category_links(url: str, domain: str) -> set:
    """抓取一个分类下的全部商品链接"""
    links, products = _fetch(url, domain)
    if not links:
        time.sleep(DELAY_PER_REQUEST * 3)
        links, products = _fetch(url, domain)   # 偶发失败重试一次
    time.sleep(DELAY_PER_REQUEST)

    total, pages = products.get("nbHits"), products.get("nbPages")

    if pages and pages > 1:
        for _ in range(2):
            more, last = _fetch(f"{url}?page={pages}", domain)
            links |= more
            time.sleep(DELAY_PER_REQUEST)
            if len(last.get("hits") or []) >= (total or 0):
                return links
        print(f"  ⚠️ 最后一页未返回全部商品（应有 {total} 个），改为逐页抓取")

    if pages == 1 or not links:
        return links

    # 兜底：读不到总页数，或最后一页不完整 → 逐页翻，直到不再新增
    for page in range(2, (pages or MAX_PAGES) + 1):
        more, _ = _fetch(f"{url}?page={page}", domain)
        if not pages and more <= links:
            break
        links |= more
        time.sleep(DELAY_PER_REQUEST)
    return links


def collect_all(categories: dict, domain: str, label: str) -> list:
    all_links = set()
    empty = []
    for name, url in categories.items():
        links = get_category_links(url, domain)
        before = len(all_links)
        all_links |= links
        print(f"📦 [{label}] {name}: {len(links)} 条，新增 {len(all_links) - before}（累计 {len(all_links)}）")
        if not links:
            empty.append(name)
    http_fetch.close()

    if empty:
        print(f"⚠️ [{label}] 以下分类没有抓到商品，请检查网址是否已变: {', '.join(empty)}")
    print(f"✅ [{label}] 共抓取链接 {len(all_links)} 条")
    return sorted(all_links)
