import os
import re
import pandas as pd
import psycopg2
from pathlib import Path
from config import BRAND_CONFIG
from cainiao.barbour_goods_type import clean_barbour_size
from cainiao.barbour_goods_type import build_barbour_goods_name, get_package_spec
from cainiao.generate_binding_goods_excel import _parse_code_size_from_goods_name, _fetch_maps
from cainiao import toast_goods_type

# ======================= ✅【参数配置区】=======================
BRAND = "barbour"                     # 这里默认做 Barbour 服装
GOODS_DIR = Path("D:/TB/taofenxiao/goods")
GROUP_SIZE = 500
# =============================================================

BRAND_MAP = {
    "barbour": "Barbour",
    "clarks": "clarks其乐",
    "camper": "camper看步",
    "clarks": "clarks其乐",
    "ecco": "ecco爱步",
    "geox": "geox健乐士",
    "birkenstock": "birkenstock勃肯",
    "scarpa": "scarpa思卡帕",
    "toast": "TOAST",
}

# 服装类关键字 → 中文款式（简单映射，可随时补充）
STYLE_MAP_CLOTHING = {
    "wax": "蜡棉夹克", "jacket": "夹克", "jackets": "夹克",
    "quilt": "菱格夹克", "gilet": "马甲", "vest": "马甲",
    "coat": "大衣", "parka": "派克大衣", "anorak": "防风外套",
    "shirt": "衬衫", "t-shirt": "T恤", "polo": "POLO衫",
    "sweater": "毛衣", "knit": "针织衫", "jumper": "套头衫",
    "hoodie": "连帽卫衣", "sweat": "卫衣", "cardigan": "开衫",
    "trousers": "长裤", "jeans": "牛仔裤", "shorts": "短裤",
    "skirt": "半身裙", "dress": "连衣裙",
    "scarf": "围巾", "hat": "帽", "cap": "帽",
}

def guess_style_zh(text: str) -> str:
    t = (text or "").lower()
    for k, v in STYLE_MAP_CLOTHING.items():
        if k in t:
            return v
    return "外套"

def normalize_gender(g: str, title: str = "") -> str:
    """将 gender 标准化为：男装 / 女装 / ''"""
    src = f"{g} {title}".lower()
    # 英文优先识别（先判 women：'women' 里包含 'men'）
    if any(x in src for x in ["women", "women's", "womens", "female"]): return "女装"
    if any(x in src for x in ["men", "men's", "mens", "male"]): return "男装"
    # 中文兜底
    if "男" in g: return "男装"
    if "女" in g: return "女装"
    return ""  # 不确定则留空（需要的话可返回“中性/童装”）

def is_all_zeros(s: str) -> bool:
    return bool(s) and all(ch == "0" for ch in s.strip())

def export_goods_excel_from_db(brand: str, goods_dir: Path, group_size: int = 500):
    cfg = BRAND_CONFIG[brand]
    pg = cfg["PGSQL_CONFIG"]
    table_inventory = cfg["TABLE_NAME"]  # 各品牌自己的 inventory 表名（来自 config）

    # 找最新一份“货品导出*.xlsx”
    candidates = [f for f in os.listdir(goods_dir) if f.startswith("货品导出") and f.endswith(".xlsx")]
    if not candidates:
        raise FileNotFoundError("❌ 未找到以 '货品导出' 开头的 Excel 文件")
    candidates.sort(reverse=True)
    infile = goods_dir / candidates[0]

    # === 品牌差异化：准备产品基础信息（code+size -> {gender,title,category}） ===
    prod = {}
    with psycopg2.connect(**pg) as conn, conn.cursor() as cur:
        if brand.lower() == "barbour":
            # 服装/帽子等：从 barbour_products 取（写死仅对 barbour 生效）
            cur.execute("""
                SELECT product_code, size, COALESCE(gender,''), COALESCE(title,''), COALESCE(category,''),
                       COALESCE(style_name,'')
                FROM barbour_products
            """)
            for code, sz, gender, title, cat, style_name in cur.fetchall():
                key = (str(code), clean_barbour_size(str(sz)))
                prod[key] = {"gender": gender, "title": title, "category": cat, "style_name": style_name}
        elif brand.lower() == "toast":
            pass   # 见下方 toast_map（按编码取，不按尺码）
        else:
            # 其他品牌：从各自的 inventory 表取（字段名以你现有结构为准）
            # 这里尽量做了字段兜底：product_name 为编码（你数据库里用它存 code），
            # product_code 也尝试取一下，title/类别字段也做了 COALESCE。
            cur.execute(f"""
                SELECT
                    COALESCE(NULLIF(product_code, ''), product_name) AS code,
                    size,
                    COALESCE(gender, '') AS gender,
                    COALESCE(product_title, COALESCE(product_name, '')) AS title,
                    COALESCE(style_category, '') AS category
                FROM {table_inventory}
            """)
            for code, sz, gender, title, cat in cur.fetchall():
                key = (str(code), str(sz))  # 非 barbour 不做 barbour 尺码清洗
                prod[key] = {"gender": gender, "title": title, "category": cat}

    # —— 下面沿用你原有逻辑（保持不变），仅在取 key 时按品牌差异化 —— 
    brand_label = BRAND_MAP.get(brand, brand)

    # 单尺码商品货品名称里没有尺码：按 货品ID → inventory 取尺码（与绑定脚本一致）
    id_to_channel_item, item_to_code_size, _ = _fetch_maps(table_inventory, pg)
    toast_map = toast_goods_type.fetch_toast_products(pg, table_inventory) if brand.lower() == "toast" else {}

    df = pd.read_excel(infile, dtype=str)
    out_rows = []
    skipped = []

    for _, row in df.iterrows():
        raw = str(row.get("货品名称", ""))
        code_field = str(row.get("货品编码", ""))
        barcode = str(row.get("条形码", ""))
        if barcode == "nan":
            barcode = ""

        # 支持 “颜色分类:CODE;尺码:S” / “颜色:CODE;尺码:S” / “尺码:S;颜色分类:CODE” / 仅 “颜色分类:CODE”
        color_code, size_raw = _parse_code_size_from_goods_name(raw)
        if not color_code:
            skipped.append(raw)
            continue
        if not size_raw:
            goods_id = str(row.get("货品ID", ""))
            ch_item = id_to_channel_item.get(goods_id, goods_id)
            size_raw = item_to_code_size.get(ch_item, ("", ""))[1] or "ONESIZE"

        if brand.lower() == "barbour":
            size_norm = clean_barbour_size(size_raw)
            info = prod.get((color_code, size_norm))
            if info is None:
                # fallback：同编码取第一条
                any_keys = [k for k in prod.keys() if k[0] == color_code]
                if any_keys:
                    info = prod[any_keys[0]]
                else:
                    skipped.append(raw)
                    continue
        elif brand.lower() == "toast":
            info = toast_map.get(color_code)
            if info is None:
                skipped.append(raw)
                continue
        else:
            # 其他品牌：key 使用原始尺码
            info = prod.get((color_code, size_raw))
            if info is None:
                any_keys = [k for k in prod.keys() if k[0] == color_code]
                if any_keys:
                    info = prod[any_keys[0]]
                else:
                    skipped.append(raw)
                    continue

        if brand.lower() == "barbour":
            # 按编码前缀 → 英文名 → category 逐步匹配商品类型（服装/帽子/…）
            new_name, goods_type = build_barbour_goods_name(
                color_code, size_raw,
                style_name=info.get("style_name", "") or info.get("title", ""),
                gender=info.get("gender", ""),
                category=info.get("category", ""),
                brand_label=brand_label,
            )
            package = get_package_spec(goods_type)
        elif brand.lower() == "toast":
            new_name, goods_type = toast_goods_type.build_toast_goods_name(
                color_code, size_raw,
                style_category=info.get("category", ""),
                title=info.get("title", ""),
                gender=info.get("gender", ""),
                brand_label=brand_label,
            )
            package = toast_goods_type.get_package_spec(goods_type)
        else:
            gender_std = normalize_gender(info.get("gender",""), info.get("title",""))
            style_zh = guess_style_zh(info.get("category","") or info.get("title",""))
            new_name = f"{brand_label}{gender_std}{style_zh}{color_code}尺码{size_raw}"
            package = get_package_spec("")

        row_out = {
            "货品编码": code_field,
            "货品名称": new_name,
            "货品名称（英文）": info.get("title","") or info.get("style_name",""),
            "条形码": barcode,
            "吊牌价": "", "零售价": "", "成本价": "",
            "易碎品": "", "危险品": "", "温控要求": "",
            "效期管理": "", "有效期（天）": "", "临期预警（天）": "",
            "禁售天数（天）": "", "禁收天数（天）": "",
            **package,
            "长-运输单元": "", "宽-运输单元": "", "高-运输单元": "", "重量-运输单元": "",
            "包含电池": ""
        }
        out_rows.append(row_out)

    if skipped:
        print(f"⚠️ 跳过 {len(skipped)} 条（货品名称解析不到编码，或 DB 中无该编码），样例：{skipped[:5]}")
    if not out_rows:
        print("⚠️ 没有可导出的记录")
        return

    cols = [
        "货品编码", "货品名称", "货品名称（英文）", "条形码", "吊牌价", "零售价", "成本价",
        "易碎品", "危险品", "温控要求", "效期管理", "有效期（天）", "临期预警（天）",
        "禁售天数（天）", "禁收天数（天）",
        "长", "宽", "高", "毛重", "净重",
        "长-运输单元", "宽-运输单元", "高-运输单元", "重量-运输单元",
        "包含电池"
    ]

    for i in range(0, len(out_rows), group_size):
        part = out_rows[i:i+group_size]
        out_df = pd.DataFrame(part, columns=cols)
        out_path = goods_dir / f"更新后的货品导入_第{i//group_size+1}组.xlsx"
        out_df.to_excel(out_path, sheet_name="商品信息", index=False)
        print(f"✅ 已生成：{out_path}")


if __name__ == "__main__":
    export_goods_excel_from_db(BRAND, GOODS_DIR, GROUP_SIZE)
