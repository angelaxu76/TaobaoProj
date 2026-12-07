# -*- coding: utf-8 -*-
"""
Barbour 品牌层：barbour_inventory（货品ID → 货号）+ barbour_products（英文名/性别/描述）。
商品类型按 编码前缀 → 英文名 → category 逐步匹配（见 cainiao/barbour_goods_type.py）。
"""

from sqlalchemy import text

from cainiao.barbour_goods_type import classify_barbour_goods
from cainiao.barbour_material import extract_outer_composition
from cainiao.extract_goods_brand_from_order_excels import parse_code_from_goods_name
from cainiao.hscode.brands.base import BrandAdapter
from cainiao.hscode.goods import (GoodsInfo, fetch_one, first_existing_val, get_engine,
                                  normalize_gender, read_title_from_txt)

INVENTORY_TABLE = "barbour_inventory"
PRODUCTS_TABLE = "barbour_products"
TXT_DIR = r"D:\TB\Products\barbour\publication\TXT"   # 数据库没英文名时按货号找 TXT 的 Product Title

CODE_FIELDS = ["product_code", "color_code", "product_name", "code"]
GTIN_FIELDS = ["gtin", "ean", "barcode", "bar_code"]

ORIGIN_BY_CATEGORY = {"服装": "摩尔多瓦", "裤子": "摩尔多瓦"}   # 其余（帽子/包/围巾）越南
DEFAULT_ORIGIN = "越南"


def _fetch_descriptions(code: str) -> list[str]:
    """同一货号在 barbour_products 可能有多条来源记录，取全部描述"""
    sql = text(f"""
        SELECT product_description FROM {PRODUCTS_TABLE}
        WHERE product_code = :code AND product_description IS NOT NULL
        ORDER BY id
    """)
    with get_engine().begin() as conn:
        return [r[0] for r in conn.execute(sql, {"code": code})]


class BarbourAdapter(BrandAdapter):
    key = "barbour"
    label = "Barbour"
    brands = {"barbour"}

    def load_goods(self, brand, goods_id, order_name="", order_sku=""):
        inv = fetch_one(text(f"SELECT * FROM {INVENTORY_TABLE} WHERE channel_item_id = :cid LIMIT 1"),
                        {"cid": goods_id})

        code = first_existing_val(inv, CODE_FIELDS)
        if not code:
            # 同一货号可能有多个货品ID，库存表只存了其中一个；此时用订单信息生成
            code = parse_code_from_goods_name(order_name)
            if not code:
                raise ValueError("缺少货号" if inv else "库存表查不到该货品ID，订单名称也解析不出货号")
            print(f"ℹ 货品ID={goods_id} 库存表查不到货号，按订单货号 {code} 生成")

        prod = fetch_one(text(f"SELECT * FROM {PRODUCTS_TABLE} WHERE product_code = :code LIMIT 1"),
                         {"code": code})
        if not prod:
            print(f"⚠ {PRODUCTS_TABLE} 未找到 product_code={code} (goods_id={goods_id})，"
                  f"gender按订单名称判断，判断不出默认男")

        gender_raw = prod.get("gender") or order_name
        style_name = prod.get("style_name") or ""
        goods_type, _, style_zh = classify_barbour_goods(code, style_name, gender_raw, prod.get("category") or "")

        title_en = (prod.get("product_title") or prod.get("title_en") or prod.get("title")
                    or style_name or read_title_from_txt(TXT_DIR, code))

        return GoodsInfo(
            goods_id=goods_id, brand=brand, code=code,
            title_en=title_en, style_name=style_name or title_en,
            gender=normalize_gender(gender_raw),
            goods_type=goods_type, style_zh=style_zh,
            composition=extract_outer_composition(_fetch_descriptions(code) + [inv.get("product_description")]),
            gtin=first_existing_val(inv, GTIN_FIELDS) or "",
            sku_fallback=inv.get("skuid") or order_sku,
        )

    def origin(self, category):
        return ORIGIN_BY_CATEGORY.get(category, DEFAULT_ORIGIN)

    def brand_decl(self, brand, category):
        # 沿用已备案成功的写法：服装/裤子大写 BARBOUR，配件小写 barbour
        return "BARBOUR" if category in ("服装", "裤子") else brand
