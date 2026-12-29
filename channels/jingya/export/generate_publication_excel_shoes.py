import os
import re
import shutil
import pandas as pd
from sqlalchemy import create_engine
from config import BRAND_CONFIG, BRAND_STRATEGY, SETTINGS, EXCHANGE_RATE
from channels.jingya.pricing.brand_price_rules import compute_brand_base_price
from common.pricing.price_utils import calculate_jingya_prices
from common.text.generate_taobao_title_v1 import generate_taobao_title
from common.product.category_utils import infer_shoe_publish_category
from common.product.shoe_style import real_upper_material, site_shoe_style, txt_field
from common.publication.publish_blocklist import load_publish_blocklist, filter_blocked_codes
from common.publication.publication_output import prepare_publication_excel_dir
from common.publication.season_utils import get_next_season_label
from common.publication.excel_columns import (
    TITLE_EN_COLUMN, CODE_COLUMN, SIZES_COLUMN, COLOR_COLUMN, LAUNCH_SEASON_COLUMN,
    SHOE_TITLE_COLUMN, SHOE_PRICE_COLUMN,
    SHOE_LINING_MATERIAL_COLUMN, SHOE_UPPER_MATERIAL_COLUMN,
)

# ==== 固定参数 ====
上市年份季节 = get_next_season_label()   # 当前季节的下一季，如 2026-11 → "2026年冬季"
季节 = "春秋"
款式 = "休闲"
闭合方式 = ""
跟底款式 = "平底"
开口深度 = "浅口"
鞋头款式 = "圆头"
地区国家 = "英国"
发货时间 = "7"
运费模版 = "parcelforce"
第一计量单位 = "1"
第二计量单位 = "1"
销售单位 = "双"
品名 = "鞋"
海关款式 = "休闲鞋"
外底材料 = "EVA"
内底长度 = "27"

# ==== 靴子专用发布属性（参考 D:\TB\发布商品EXCEL模版\男靴.xlsx / 女靴.xlsx）====
# 男靴、女靴在淘宝是不同类目，属性列名和可选值都不一样，分开维护。
# 商品 TXT 里取不到的属性，直接用模板里的值写死。
BOOT_PUBLISH_ATTRS = {
    "男款": {
        "upper_leather": "牛皮革",       # 鞋面/靴筒材质：含 leather 时
        "鞋面内里材质": "混合材质",
        "靴筒内里材质": "混合材质",
        "靴筒高度": "短筒(筒高10-20CM)",
        "季节列名": "季节",
        "季节": "四季通用",
        "款式": "户外靴",
        "闭合方式": "系带",
        "跟底款式": "平底",
        "开口深度": "浅口",
        "后跟高": "",
        "鞋头款式": "圆头",
        "发货时间": "10",
    },
    "女款": {
        "upper_leather": "头层牛皮",     # 靴筒面材质/帮面材质：含 leather 时
        "鞋面内里材质": "混合材质",
        "靴筒内里材质": "织物",
        "筒高": "短筒",
        "季节列名": "适合季节",
        "季节": "四季通用",
        "款式": "时装靴",
        "闭合方式": "",
        "跟底款式": "方跟",
        "开口深度": "浅口",
        "后跟高": "中跟(3-5cm)",
        "鞋头款式": "圆头",
        "发货时间": "10",
    },
}

# 条件参数（可调）
MIN_SIZES = 2         # 最少尺码数量


def build_boot_attrs(gender: str, upper_material: str, heel_height: str) -> dict:
    """男靴/女靴的类目属性列（按模板列顺序）。童款等其他性别返回 None，沿用普通鞋属性。"""
    a = BOOT_PUBLISH_ATTRS.get(gender)
    if a is None:
        return None
    # 鞋面材质：TXT 识别出织物用织物，其他（含皮革/识别不到）用模板值
    upper = "织物" if upper_material == "织物" else a["upper_leather"]

    if gender == "男款":
        material_cols = {
            "鞋面内里材质": a["鞋面内里材质"],
            "鞋面材质": upper,
            "靴筒内里材质": a["靴筒内里材质"],
            "靴筒材质": upper,
            "靴筒高度": a["靴筒高度"],
        }
    else:
        material_cols = {
            "鞋面内里材质": a["鞋面内里材质"],
            "靴筒面材质": upper,
            "靴筒内里材质": a["靴筒内里材质"],
            "帮面材质": upper,
            "筒高": a["筒高"],
        }

    return {
        **material_cols,
        LAUNCH_SEASON_COLUMN: 上市年份季节,
        a["季节列名"]: a["季节"],
        "款式": a["款式"],
        "闭合方式": a["闭合方式"],
        "跟底款式": a["跟底款式"],
        "开口深度": a["开口深度"],
        "后跟高": heel_height or a["后跟高"],
        "鞋头款式": a["鞋头款式"],
        "地区国家": 地区国家,
        "发货时间": a["发货时间"],
    }



def extract_field(name, content):
    pattern = re.compile(rf"{name}\s*[:：]\s*(.+)", re.IGNORECASE)
    match = pattern.search(content)
    return match.group(1).strip() if match else ""

_LEATHER_RE = re.compile(r"leather|suede|nubuck", re.IGNORECASE)
_TEXTILE_RE = re.compile(r"textile|fabric|mesh|knit|canvas|felt|wool|polyester|nylon", re.IGNORECASE)


def site_materials(content: str) -> tuple[str, str, str]:
    """(鞋面材质, 内里材质, HSCODE)。识别不出（如 Birko-Flor 合成革、EVA）材质留空，由运营填写。"""
    def kind(text: str) -> str:
        return "皮" if _LEATHER_RE.search(text) else "织物" if _TEXTILE_RE.search(text) else ""

    upper = kind(real_upper_material(content))
    lining = kind(" ".join(p for p in txt_field(content, "Feature").split("|") if "lining" in p.lower()))
    return (
        {"皮": "牛皮革", "织物": "织物"}.get(upper, ""),
        {"皮": "头层牛皮", "织物": "织物"}.get(lining, ""),
        "6403990090" if upper == "皮" else "6405200090",
    )

def get_category_v2(title: str, content: str, heel_height: str) -> str:
    return infer_shoe_publish_category(title, content)

def generate_publication_excels(brand: str):
    brand = brand.lower()
    if brand not in BRAND_CONFIG:
        raise ValueError(f"❌ 不支持的品牌: {brand}")

    if brand == "clarks":
        MIN_TOTAL_STOCK = 11
    elif brand == "camper":
        MIN_TOTAL_STOCK = 11
    elif brand == "geox":
        MIN_TOTAL_STOCK = 11
    else:
        MIN_TOTAL_STOCK = 11  # 兜底默认值

    config = BRAND_CONFIG[brand]
    txt_folder = config["TXT_DIR"]
    output_base = config["OUTPUT_DIR"] / "publication_excels"  # 只放图片；Excel 统一输出到 PUBLICATION_EXCEL_DIR
    image_src_dir = config["IMAGE_DIR"]
    image_dst_dir = output_base / "images"
    pg_cfg = config["PGSQL_CONFIG"]
    品牌 = brand

    # ==== 连接数据库 ====
    print(f"\n🔌 正在连接数据库，品牌：{brand.upper()}...")
    engine = create_engine(
        f"postgresql+psycopg2://{pg_cfg['user']}:{pg_cfg['password']}@{pg_cfg['host']}:{pg_cfg['port']}/{pg_cfg['dbname']}"
    )

    print("\n📊 正在查询符合条件的商品...")
    query = f"""
    WITH size_counts AS (
        SELECT product_code,
               COUNT(*) AS available_sizes,
               SUM(stock_count) AS total_stock
        FROM {config['TABLE_NAME']}
        WHERE stock_count > 1
        GROUP BY product_code
    ),
    publish_status AS (
        SELECT product_code,
               BOOL_OR(is_published) AS any_published
        FROM {config['TABLE_NAME']}
        GROUP BY product_code
    )
    SELECT DISTINCT ci.product_code,
           ci.original_price_gbp,
           ci.discount_price_gbp
    FROM {config['TABLE_NAME']} ci
    JOIN size_counts sc ON ci.product_code = sc.product_code
    JOIN publish_status ps ON ci.product_code = ps.product_code
    WHERE ps.any_published = FALSE
      AND sc.available_sizes >= {MIN_SIZES}
      AND sc.total_stock > {MIN_TOTAL_STOCK}
    """
    df_codes = pd.read_sql(query, engine)

    # === 发布黑名单过滤（跨品牌共享）===
    blocklist = load_publish_blocklist()
    if blocklist:
        filter_blocked_codes(df_codes["product_code"].unique(), blocklist)
        df_codes = df_codes[~df_codes["product_code"].str.strip().str.upper().isin(blocklist)]

    product_codes = df_codes["product_code"].tolist()
    print(f"✅ 获取到商品数: {len(product_codes)}")

    # 统一输出目录：先归档该品牌上一批 Excel（没有新品时也归档，避免误用旧文件）
    excel_dir = prepare_publication_excel_dir(brand)

    if not product_codes:
        print("⚠️ 没有符合条件的商品，任务结束")
        return

    # === 新增：检测重复 product_code 并打印出来 ===
    dup_codes = df_codes[df_codes.duplicated(subset="product_code", keep=False)]

    if not dup_codes.empty:
        print("\n❗❗ 检测到重复的商品编码（导致 set_index 失败）:")
        for c in sorted(dup_codes["product_code"].unique()):
            print(f"   ⚠ 重复编码: {c}")
            print(dup_codes[dup_codes["product_code"] == c])
        print("❗ 请检查以上编码的 TXT 或数据库记录。")

    # === 修复：自动去重，保留每个编码一行 ===
    df_codes_unique = (
        df_codes
        .sort_values(["product_code", "discount_price_gbp", "original_price_gbp"])
        .drop_duplicates(subset="product_code", keep="last")
    )

    # === 原来的代码 ===
    price_map = df_codes_unique.set_index("product_code")[["original_price_gbp", "discount_price_gbp"]].to_dict("index")




    gender_map = {
        k.strip().upper(): v for k, v in
        pd.read_sql(f"SELECT DISTINCT product_code, gender FROM {config['TABLE_NAME']}", engine)
        .dropna()
        .values
    }

    # 颜色：导入 TXT 时已翻译成中文写入 color 字段
    color_map = {
        k.strip().upper(): v for k, v in
        pd.read_sql(f"SELECT DISTINCT product_code, color FROM {config['TABLE_NAME']} WHERE color IS NOT NULL", engine)
        .values
    }

    # === 新增：每个商品编码「有库存的尺码」列表 ===
    df_sizes = pd.read_sql(
        f"""
        SELECT product_code, size, stock_count
        FROM {config['TABLE_NAME']}
        WHERE stock_count > 1 AND size IS NOT NULL AND TRIM(size::text) <> ''
        """,
        engine,
    )

    def _size_sort_key(s: str):
        m = re.search(r"\d+\.?\d*", str(s))
        return (0, float(m.group())) if m else (1, str(s))

    size_stock_map = {}
    for code_key, grp in df_sizes.groupby("product_code"):
        sizes_sorted = sorted(
            {str(s).strip() for s in grp["size"].tolist() if str(s).strip()},
            key=_size_sort_key,
        )
        size_stock_map[str(code_key).strip().upper()] = "、".join(sizes_sorted)

    rows = []
    col_order = {}
    print("\n📦 正在读取 TXT 并生成商品行数据...")
    for idx, code in enumerate(product_codes, 1):
        code_clean = code.strip().upper()
        txt_path = txt_folder / f"{code_clean}.txt"
        if not txt_path.exists():
            print(f"❌ 缺少 TXT 文件: {txt_path}")
            continue

        with open(txt_path, 'r', encoding='utf-8') as f:
            content = f.read()

        title_en = extract_field("Product Name", content)
        title_cn = generate_taobao_title(code, content, brand)["taobao_title"]

        print(f"[{code_clean}] EN: {title_en} → CN: {title_cn}")

        price_info = price_map.get(code, {"original_price_gbp": 0, "discount_price_gbp": 0})
        original = price_info.get("original_price_gbp", 0) or 0
        discount = price_info.get("discount_price_gbp", 0) or 0

        # 过滤掉为0的价格
        valid_prices = [p for p in [original, discount] if p > 0]

        # 如果有有效价格，取最小的那个，否则为0
        final_price = min(valid_prices) if valid_prices else 0
        if BRAND_STRATEGY.get(brand) == "original_price":   # 不跟随官网折扣的品牌，和价格 Excel 保持一致
            final_price = compute_brand_base_price(brand, original, discount)

        try:
            _, rmb_price = calculate_jingya_prices(final_price, delivery_cost=7, exchange_rate=EXCHANGE_RATE)
        except:
            rmb_price = ""

        lining_info = content.lower()
        upper_info = content.lower()

        lining_material = "头层牛皮" if "leather" in lining_info else ("织物" if "recycled polyester" in lining_info else "")
        upper_material = "牛皮革" if "leather" in upper_info else ("织物" if "recycled polyester" in upper_info else "")

        hscode = "6403990090" if 'upper' in content.lower() and 'leather' in upper_info else "6405200090"

        # birkenstock / scarpa：类目用官网类目，鞋面材质和税号只看 Product Material，内里只认写明 lining 的那一条
        site_style = site_shoe_style(brand, content)
        if site_style:
            upper_material, lining_material, hscode = site_materials(content)

        match = re.search(r'Height[:：]?\s*(\d+\.?\d*)', content)
        if match:
            height = float(match.group(1))
            heel_height = "高跟(5-8cm)" if height > 5 else "中跟(3-5cm)" if height >= 3 else "低跟(1-3cm)"
        else:
            heel_height = ""

        gender = gender_map.get(code_clean, "男款")
        category = site_style.publish_category if site_style else get_category_v2(title_en, content, heel_height)

        boot_attrs = build_boot_attrs(gender, upper_material, heel_height) if category == "靴子" else None
        if boot_attrs is not None:
            category_attrs = boot_attrs
        else:
            category_attrs = {
                SHOE_LINING_MATERIAL_COLUMN: lining_material,
                SHOE_UPPER_MATERIAL_COLUMN: upper_material,
                LAUNCH_SEASON_COLUMN: 上市年份季节,
                "季节": 季节,
                "款式": 款式,
                "闭合方式": 闭合方式,
                "跟底款式": 跟底款式,
                "开口深度": 开口深度,
                "后跟高": heel_height,
                "鞋头款式": 鞋头款式,
                "地区国家": 地区国家,
                "发货时间": 发货时间,
            }

        row = {
            TITLE_EN_COLUMN: title_en,
            SHOE_TITLE_COLUMN: title_cn,
            CODE_COLUMN: code,
            COLOR_COLUMN: color_map.get(code_clean, ""),
            SIZES_COLUMN: size_stock_map.get(code_clean, ""),
            SHOE_PRICE_COLUMN: rmb_price,
            **category_attrs,
            "运费模版": 运费模版,
            "HSCODE": hscode,
            "第一计量单位": 第一计量单位,
            "第二计量单位": 第二计量单位,
            "销售单位": 销售单位,
            "品名": 品名,
            "海关款式": 海关款式,
            "外底材料": 外底材料,
            "内底长度": 内底长度,
            "品牌": 品牌,
            "性别": gender,
            "类目": category,
        }
        rows.append(row)
        # 不同类目列不同：记录每个 (性别, 类目) 的列顺序，导出时只保留本类目的列
        col_order.setdefault((gender, category), list(row.keys()))

    df_all = pd.DataFrame(rows)
    if df_all.empty:
        print("⚠️ 没有可生成的数据")
        return

    print("\n📊 分类统计：")
    print(df_all.groupby(["性别", "类目"]).size())

    print("\n📤 正在导出 Excel 文件...")
    for (gender, category), sub_df in df_all.groupby(["性别", "类目"]):
        out_file = excel_dir / f"{brand}_{gender}_{category}.xlsx"
        if out_file.exists():
            out_file.unlink()
        cols = [c for c in col_order[(gender, category)] if c not in ("性别", "类目")]
        sub_df[cols].to_excel(out_file, index=False)
        print(f"✅ 导出：{out_file}")

    # 拷贝图片
    # 拷贝图片
    image_dst_dir.mkdir(parents=True, exist_ok=True)
    print("\n🖼️ 正在复制商品图片...")
    missing_codes = []  # <== 新增：收集缺图编码
    for code in product_codes:
        code_clean = code.strip().upper()
        matched_images = list(image_src_dir.glob(f"{code_clean}*.jpg"))
        if not matched_images:
            print(f"⚠️ 未找到图片: {code_clean}")
            missing_codes.append(code_clean)   # <== 记录缺图编码
            continue
        for img_path in matched_images:
            shutil.copy(img_path, image_dst_dir / img_path.name)

    # === 新增：写出 publication_codes.txt 与 missing_codes.txt ===
        # === 新增：写出 publication_codes.txt 与 missing_codes.txt ===
    pub_codes_file = config["OUTPUT_DIR"] / "publication_codes.txt"
    miss_codes_file = config["OUTPUT_DIR"] / "missing_codes.txt"

    # 所有符合条件的商品编码
    with open(pub_codes_file, "w", encoding="utf-8") as f:
        for code in sorted(set(product_codes)):
            f.write(f"{code}\n")
    print(f"📝 已写出商品编码列表: {pub_codes_file} ({len(product_codes)} 个)")

    # 缺图的编码
    with open(miss_codes_file, "w", encoding="utf-8") as f:
        for code in sorted(set(missing_codes)):
            f.write(f"{code}\n")
    print(f"📝 已写出缺图编码列表: {miss_codes_file} ({len(missing_codes)} 个)")



    print("\n✅ 所有操作完成。")

