# -*- coding: utf-8 -*-
"""
鞋类品牌层（camper / clarks / geox / ecco / birkenstock / scarpa）：{brand}_inventory 按货品ID 取货号/英文名/性别。
这些品牌目前只卖鞋，商品类型固定为 "鞋"。
"""

import re

from sqlalchemy import text

from cainiao.extract_goods_brand_from_order_excels import parse_code_from_goods_name
from cainiao.hscode.brands.base import BrandAdapter
from cainiao.hscode.goods import GoodsInfo, fetch_one, first_existing_val, read_title_from_txt

_DEFAULT_FIELDS = {
    "product_code": ["product_code", "product_name", "code"],
    "size": ["size", "product_size"],
    "title_en": ["product_title", "title_en", "title"],
    "goods_name": ["goods_name", "product_name_cn", "name_cn"],
    "gender": ["gender", "sex"],
}

BRAND_MAP = {
    "camper": {"table": "camper_inventory", "fields": _DEFAULT_FIELDS,
               "name_like_cols": ["goods_name", "product_name"],
               "txt_dir": r"D:\TB\Products\camper\publication\TXT"},
    "clarks": {"table": "clarks_inventory", "fields": _DEFAULT_FIELDS,
               "name_like_cols": ["goods_name", "product_name"],
               "txt_dir": r"D:\TB\Products\clarks\publication\TXT"},
    "geox": {"table": "geox_inventory", "fields": _DEFAULT_FIELDS,
             "name_like_cols": ["goods_name", "product_name"],
             "txt_dir": r"D:\TB\Products\geox\publication\TXT"},
    "ecco": {"table": "ecco_inventory",
             # ECCO 表里没有 goods_name，用描述做兜底
             "fields": {**_DEFAULT_FIELDS, "goods_name": ["product_description", "product_title"]},
             "name_like_cols": ["product_description", "product_title"],
             "txt_dir": r"D:\TB\Products\ecco\publication\TXT"},
    "birkenstock": {"table": "birkenstock_inventory", "fields": _DEFAULT_FIELDS,
                    "name_like_cols": ["product_title"],
                    "txt_dir": r"D:\TB\Products\birkenstock\publication\TXT"},
    "scarpa": {"table": "scarpa_inventory", "fields": _DEFAULT_FIELDS,
               "name_like_cols": ["product_title"],
               "txt_dir": r"D:\TB\Products\scarpa\publication\TXT"},
}


def _parse_code_size_from_name(name) -> tuple[str | None, str | None]:
    if not name:
        return None, None
    s = str(name)
    m_code = re.search(r'颜色分类\s*:\s*([^;]+)', s)
    m_size = re.search(r'尺码\s*:\s*([^;]+)', s)
    return (m_code.group(1).strip() if m_code else None,
            m_size.group(1).strip() if m_size else None)


def _detect_gender(db_row: dict, gender_fields, title_en: str, goods_name: str) -> str:
    """'男' / '女' / ''：库字段优先，其次标题/中文名关键词"""
    g = (first_existing_val(db_row, gender_fields) or "").lower()
    if g in ("男", "男款", "male", "men", "m"):
        return "男"
    if g in ("女", "女款", "female", "women", "w"):
        return "女"
    # 先匹配 women 再匹配 men，避免 "women" 里包含 "men" 的误判
    s = f"{title_en or ''} {goods_name or ''}".lower()
    if any(x in s for x in ["women ", "women's", "womens", " 女", "女款", "女鞋"]):
        return "女"
    if any(x in s for x in ["men ", "men's", "mens", " 男", "男款", "男鞋"]):
        return "男"
    return ""


class ShoesAdapter(BrandAdapter):
    key = "shoe"
    label = "鞋类"
    brands = set(BRAND_MAP)
    star_header = False     # 鞋类沿用旧导入模板，表头不带 *

    def load_goods(self, brand, goods_id, order_name="", order_sku=""):
        b = BRAND_MAP[brand]
        db = fetch_one(text(f"SELECT * FROM {b['table']} WHERE channel_item_id = :cid LIMIT 1"), {"cid": goods_id})
        order_code = ""
        if not db:
            # 同一货号可能有多个货品ID，库存表只存了其中一个；此时用订单信息生成
            order_code = parse_code_from_goods_name(order_name)
            if not order_code:
                raise ValueError("库存表查不到该货品ID，订单名称也解析不出货号")
            print(f"ℹ 货品ID={goods_id} 库存表查不到，按订单货号 {order_code} 生成")
            # 按货号补标题/性别，优先取有标题的记录
            db = fetch_one(text(f"""
                SELECT * FROM {b['table']} WHERE product_code = :code
                ORDER BY (product_title IS NULL OR product_title = '') LIMIT 1
            """), {"code": order_code})

        fields = b["fields"]
        code = first_existing_val(db, fields["product_code"]) or order_code
        title_en = first_existing_val(db, fields["title_en"])
        goods_name = first_existing_val(db, fields["goods_name"]) or order_name
        if not code:
            for col in b["name_like_cols"]:
                code = _parse_code_size_from_name(db.get(col))[0]
                if code:
                    break
        if not code:
            raise ValueError("缺少货号")
        if not title_en:
            title_en = read_title_from_txt(b["txt_dir"], code)

        return GoodsInfo(
            goods_id=goods_id, brand=brand, code=code,
            title_en=title_en or "", style_name=title_en or "",
            gender=_detect_gender(db, fields["gender"], title_en or "", goods_name or ""),
            goods_type="鞋", style_zh="鞋",
        )
