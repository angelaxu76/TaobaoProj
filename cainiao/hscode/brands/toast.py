# -*- coding: utf-8 -*-
"""
TOAST 品牌层：toast_inventory（货品ID → 货号，再按货号取 类目/英文名/性别/材质）。
商品类型见 cainiao/toast_goods_type.py。原产国统一越南。
"""

from sqlalchemy import text

from cainiao.barbour_material import extract_outer_composition
from cainiao.extract_goods_brand_from_order_excels import parse_code_from_goods_name
from cainiao.hscode.brands.base import BrandAdapter
from cainiao.hscode.goods import GoodsInfo, fetch_one, normalize_gender
from cainiao.toast_goods_type import classify_toast_goods

TABLE = "toast_inventory"


def _is_valid_gtin(v) -> bool:
    s = str(v or "").strip()
    return bool(s) and set(s) != {"0"}      # toast 部分 ean 为 0000000000000 占位


class ToastAdapter(BrandAdapter):
    key = "toast"
    label = "TOAST"
    brands = {"toast"}

    def load_goods(self, brand, goods_id, order_name="", order_sku=""):
        inv = fetch_one(text(f"SELECT * FROM {TABLE} WHERE channel_item_id = :cid LIMIT 1"), {"cid": goods_id})

        code = (inv.get("product_code") or "").strip()
        if not code:
            # 同一货号可能有多个货品ID，库存表只存了其中一个；此时用订单信息生成
            code = parse_code_from_goods_name(order_name)
            if not code:
                raise ValueError("缺少货号" if inv else "库存表查不到该货品ID，订单名称也解析不出货号")
            print(f"ℹ 货品ID={goods_id} 库存表查不到货号，按订单货号 {code} 生成")

        # 同货号任取一条（类目/英文名/性别/材质同货号一致），优先有有效 ean 的
        prod = inv if inv.get("product_code") else fetch_one(text(f"""
            SELECT * FROM {TABLE} WHERE product_code = :code
            ORDER BY (ean IS NULL OR ean = '' OR ean ~ '^0+$'), id LIMIT 1
        """), {"code": code})
        if not prod:
            print(f"⚠ {TABLE} 未找到 product_code={code} (goods_id={goods_id})，gender按订单名称判断，判断不出默认男")

        title_en = prod.get("product_title") or ""
        goods_type, _, style_zh = classify_toast_goods(prod.get("style_category") or "", title_en,
                                                       prod.get("gender") or "")
        return GoodsInfo(
            goods_id=goods_id, brand=brand, code=code,
            title_en=title_en, style_name=title_en,
            gender=normalize_gender(prod.get("gender") or order_name),
            goods_type=goods_type, style_zh=style_zh,
            composition=extract_outer_composition([prod.get("product_material"), prod.get("product_description")]),
            gtin=next((g for g in (inv.get("ean"), prod.get("ean")) if _is_valid_gtin(g)), ""),
            sku_fallback=inv.get("skuid") or order_sku,
        )

    def origin(self, category):
        return "越南"

    def brand_decl(self, brand, category):
        return "TOAST"
