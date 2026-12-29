# -*- coding: utf-8 -*-
"""
海关备案统一配置 —— 各品牌原产国、各类目海关编码（HSCODE）和商品类目都只在这里改。

使用方：cainiao/hscode/categories.py（类目层，每个类目一个生成函数）
"""

# ---------- 原产国（按品牌，写法须与菜鸟"国别列表"一致） ----------
DEFAULT_ORIGIN = "越南"      # 没有单独配置的品牌 / 类目都用它
# 值可以是一个国家，也可以按类目区分 {类目: 国家}，未列出的类目用 DEFAULT_ORIGIN
ORIGIN_BY_BRAND: dict[str, str | dict[str, str]] = {
    "barbour": {"服装": "摩尔多瓦", "裤子": "摩尔多瓦"},
    "toast": "越南",
    "camper": "越南",
    "clarks": "越南",
    "geox": "越南",
    "ecco": "越南",
    "birkenstock": "越南",   # 暂按默认；官网商品页写的是 Made in Germany（多数）/ Portugal（少数）
    "scarpa": "越南",        # 暂按默认；官网没有写产地
}


def origin_for(brand: str, category: str) -> str:
    value = ORIGIN_BY_BRAND.get((brand or "").lower(), DEFAULT_ORIGIN)
    return value.get(category, DEFAULT_ORIGIN) if isinstance(value, dict) else value


# ---------- 服装（上衣/外套等，按性别） ----------
APPAREL_HSCODE_BY_GENDER = {
    "女": "6102300000",
    "男": "6101909000",
}
APPAREL_CATEGORY_BY_GENDER = {
    "女": "女装/夹克",
    "男": "男装/夹克",
}

# ---------- 裤子（长裤/短裤/牛仔裤…，按性别） ----------
TROUSERS_HSCODE_BY_GENDER = {
    "女": "6204620000",
    "男": "6203439090",
}
TROUSERS_CATEGORY_BY_GENDER = {
    "女": "女装/女士精品/裤子/休闲裤",
    "男": "男装/休闲裤",
}

# ---------- 帽子/兜帽 ----------
HAT_HSCODE = "6505002000"
HAT_CATEGORY = "服饰配件/皮带/帽子/围巾 / 帽子"

# ---------- 包/箱包 ----------
BAG_HSCODE = "4202119090"
BAG_CATEGORY = "箱包皮具/热销女包/男包 / 包"

# ---------- 围巾（统一一个税号，不按织法 × 成分区分） ----------
SCARF_HSCODE = "6117109000"
SCARF_CATEGORY = "服饰配件/皮带/帽子/围巾 / 围巾"

# ---------- 鞋 ----------
SHOES_HSCODE = "6405200090"
SHOES_CATEGORY_BY_GENDER = {
    "女": "女鞋 / 低帮鞋 / 时尚休闲鞋",
    "男": "男鞋 / 低帮鞋 / 时尚休闲鞋",
    "": "鞋靴 / 低帮鞋 / 时尚休闲鞋",   # 性别判断不出
}
