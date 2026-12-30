from brands.clarks.helpers_local.category_links import collect_all

DOMAIN = "https://www.clarks.com"
_BASE = f"{DOMAIN}/en-gb"

# 2026-12-30 逐个入口比对过商品编码：以下 14 个已覆盖原 37 个入口的全部成人商品。
# 去掉的入口（黑色 / 平底 / 乐福 / 布洛克 / 踝靴 / 切尔西靴 / trainers / 防水 / 宽版 / walking / pace /
# 男女 originals 等）都没有独有商品。
# 没有加的官网入口：sale / boots / trainers / gifts 等总页（多出来的基本是童鞋和首饰）、
# accessories / clothing / brands（首饰、鞋油、第三方品牌）。
CATEGORY_URLS = {
    # ── 女鞋 ──
    "womens_shoes": f"{_BASE}/womens/womens-shoes/w_shoes_uk-c",
    "womens_boots": f"{_BASE}/womens/womens-boots/w_boots_uk-c",
    "womens_sandals": f"{_BASE}/womens/womens-sandals/w_sandals_uk-c",
    "womens_slippers": f"{_BASE}/womens/womens-slippers/w_slippers_uk-c",
    "womens_new": f"{_BASE}/womens/womens-new-in-shoes/w_new_uk-c",
    "womens_sale": f"{_BASE}/womens/womens-sale/w_sale_uk-c",
    # ── 男鞋 ──
    "mens_shoes": f"{_BASE}/mens/mens-shoes/m_shoes_uk-c",
    "mens_boots": f"{_BASE}/mens/mens-boots/m_boots_uk-c",
    "mens_sandals": f"{_BASE}/mens/mens-sandals/m_sandals_uk-c",
    "mens_slippers": f"{_BASE}/mens/mens-slippers/m_slippers_uk-c",
    "mens_new": f"{_BASE}/mens/mens-new-in-shoes/m_new_uk-c",
    "mens_sale": f"{_BASE}/mens/mens-sale/m_sale_uk-c",
    # ── 系列（不分男女）──
    "originals": f"{_BASE}/originals/o_allstyles_uk-c",
    "cloudsteppers": f"{_BASE}/cloudsteppers/cloudsteppers_uk-c",
}


def get_regular_product_links():
    return collect_all(CATEGORY_URLS, DOMAIN, "官网")
