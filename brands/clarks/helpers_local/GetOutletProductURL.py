from brands.clarks.helpers_local.category_links import collect_all

DOMAIN = "https://www.clarksoutlet.co.uk"

# 2026-12-30 逐个入口比对过商品编码：以下 9 个已覆盖原 33 个入口的全部成人商品。
# 去掉的入口（平底 / 高跟 / 乐福 / 靴子 / 黑色 / 宽版 / sport / walking / cloudsteppers / originals /
# last-chance / seasonal-deals 等）都没有独有商品；clearance 独有的只有幼童鞋。
# 没有加的官网入口：sale / boots / gifts 总页（多出来的是童鞋）、accessories（首饰、鞋油）。
CATEGORY_URLS = {
    # ── 女鞋 ──
    "womens_shoes": f"{DOMAIN}/womens/womens-shoes/w_shoes_uko-c",
    "womens_casual": f"{DOMAIN}/womens/womens-casual/w_casual_uko-c",
    "womens_sandals": f"{DOMAIN}/womens/womens-sandals/w_sandals_uko-c",
    "womens_new": f"{DOMAIN}/womens/womens-new-in/w_new_uko-c",
    "womens_sale": f"{DOMAIN}/womens/womens-sale/w_sale_uko-c",
    # ── 男鞋 ──
    "mens_shoes": f"{DOMAIN}/mens/mens-shoes/m_shoes_uko-c",
    "mens_casual": f"{DOMAIN}/mens/mens-casual/m_casual_uko-c",
    "mens_new": f"{DOMAIN}/mens/mens-new-in/m_new_uko-c",
    "mens_sale": f"{DOMAIN}/mens/mens-sale/m_sale_uko-c",
}


def get_outlet_product_links():
    # 普通请求即可拿到完整列表；被 Cloudflare 拒绝（403）时 http_fetch 会自动切换到真实 Chrome
    return collect_all(CATEGORY_URLS, DOMAIN, "Outlet")
