import math
import psycopg2
from pathlib import Path
from psycopg2.extras import execute_batch
from config import (
    BRAND_CONFIG,
    EXCHANGE_RATE, DEFAULT_DELIVERY, DEFAULT_UNTAXED_MARGIN, DEFAULT_RETAIL_MARGIN,
    BRAND_PRICE_OVERRIDES,
)
from common.ingest.txt_parser import jingya_parse_txt_file
from common.product.color_utils import to_color_cn
from channels.jingya.pricing.brand_price_rules import compute_brand_base_price
try:
    from common.pricing.price_utils import calculate_jingya_prices
except Exception:
    from common.pricing.price_utils import calculate_jingya_prices  # type: ignore


# --- debug ladder ---
try:
    from channels.jingya.pricing.discount_strategies_v2 import get_ladder_discount_price
except Exception:
    get_ladder_discount_price = None


MIN_STOCK_THRESHOLD = 2  # 小于该值的库存将置为0

# 进度日志：数据量大时持续有输出，避免被 ops/_jingya_runner.py 的看门狗误判卡死
PROGRESS_EVERY_FILES = 200    # 每解析多少个 TXT 打一次进度
PROGRESS_EVERY_ROWS = 5000    # 价格计算每多少条打一次进度
INSERT_CHUNK_ROWS = 5000      # 每写入多少条打一次进度
# 数据库超时：真的卡住时尽快报错，而不是无限等待
DB_CONNECT_TIMEOUT_SEC = 30
DB_LOCK_TIMEOUT_SEC = 120

def _safe_float(x) -> float:
    try:
        v = float(x)
        if math.isnan(v) or math.isinf(v):
            return 0.0
        return v
    except Exception:
        return 0.0

# def _brand_discount(brand: str) -> float:
#     return float(BRAND_DISCOUNT.get(brand.lower().strip(), 1.0))

# def _compute_base_price(original_gbp, discount_gbp, brand: str) -> float:
#     o = _safe_float(original_gbp)
#     d = _safe_float(discount_gbp)
#     if o > 0 and d > 0:
#         base_raw = min(o, d)
#     else:
#         base_raw = d if d > 0 else o
#     return base_raw * _brand_discount(brand)

import tempfile
from datetime import datetime
def import_txt_to_db_supplier(brand_name: str):
    brand_name = brand_name.lower()

    overrides = BRAND_PRICE_OVERRIDES.get(brand_name, {})
    exchange_rate  = EXCHANGE_RATE
    delivery_cost  = overrides.get("delivery",        DEFAULT_DELIVERY)
    untaxed_margin = overrides.get("untaxed_margin",  DEFAULT_UNTAXED_MARGIN)
    retail_margin  = overrides.get("retail_margin",   DEFAULT_RETAIL_MARGIN)

    if brand_name not in BRAND_CONFIG:
        raise ValueError(f"❌ 不支持的品牌: {brand_name}")

    # 🧾 创建 debug log 文件（系统 temp 目录）
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = Path(tempfile.gettempdir()) / f"price_debug_{brand_name}_{ts}.log"
    log_fp = log_path.open("w", encoding="utf-8")

    log_fp.write(
        "brand\tcode\tsize\t"
        "original_gbp\tdiscount_gbp\tladder_price\tbase_price\tjingya_price\ttaobao_price\n"
    )

    config = BRAND_CONFIG[brand_name]
    txt_dir = config["TXT_DIR"]
    pg_config = config["PGSQL_CONFIG"]
    table_name = config["TABLE_NAME"]

    # 1️⃣ 解析 TXT
    txt_files = list(Path(txt_dir).glob("*.txt"))
    total_files = len(txt_files)
    print(f"📂 [{brand_name.upper()}] 开始解析 TXT：{total_files} 个文件（{txt_dir}）", flush=True)
    parsed_records = []
    for i, file in enumerate(txt_files, 1):
        recs = jingya_parse_txt_file(file)
        if recs:
            parsed_records.extend(recs)
        if i % PROGRESS_EVERY_FILES == 0 or i == total_files:
            print(f"   解析进度 {i}/{total_files}，累计 {len(parsed_records)} 条SKU", flush=True)

    if not parsed_records:
        print("⚠️ 没有可导入的数据")
        log_fp.close()
        return

    print(f"📥 共准备导入 {len(parsed_records)} 条记录", flush=True)

    # 2️⃣ 重组插入数据
    enriched = []
    total_records = len(parsed_records)
    for idx, t in enumerate(parsed_records, 1):
        if idx % PROGRESS_EVERY_ROWS == 0:
            print(f"   价格计算进度 {idx}/{total_records}", flush=True)
        (product_code, product_url, size, gender,
         ean, stock_count, original_price_gbp, discount_price_gbp, is_published,
         product_description, product_title, style_category, color_en,
         product_material, feature) = t
        color = to_color_cn(color_en, product_title) or None

        try:
            sc = int(stock_count) if stock_count is not None else 0
        except Exception:
            sc = 0
        if sc < MIN_STOCK_THRESHOLD:
            sc = 0


        o = _safe_float(original_price_gbp)
        d = _safe_float(discount_price_gbp)

        # 阶梯修正后的折扣价 d2（用于检查“阶梯抬价”有没有生效）
        if get_ladder_discount_price is not None:
            try:
                d2 = get_ladder_discount_price(o, d, brand_name)
            except Exception:
                d2 = None
        else:
            d2 = None

        base = compute_brand_base_price(brand_name, o, d)

        if base > 0:
            try:
                untaxed, retail = calculate_jingya_prices(base, delivery_cost=delivery_cost, exchange_rate=exchange_rate, untaxed_margin=untaxed_margin, retail_margin=retail_margin)
            except Exception:
                untaxed, retail = (None, None)
        else:
            untaxed, retail = (None, None)

        # ✅ 打印你要的三个价格 + 关键中间值

        log_fp.write(
            f"{brand_name}\t{product_code}\t{size}\t"
            f"{o:.2f}\t{d:.2f}\t"
            f"{(f'{d2:.2f}' if isinstance(d2, (int, float)) and d2 is not None else 'NA')}\t"
            f"{(f'{base:.2f}' if base else 'NA')}\t"
            f"{untaxed if untaxed is not None else 'NA'}\t"
            f"{retail if retail is not None else 'NA'}\n"
        )
        # print(
        #     f"[{brand_name}] code={product_code} size={size} "
        #     f"o={o:.2f} d={d:.2f} "
        #     f"d2={(f'{d2:.2f}' if isinstance(d2, (int, float)) and d2 is not None else 'NA')} "
        #     f"base={base:.2f} jingya={untaxed} taobao={retail}"
        # )

        enriched.append((
            product_code, product_url, size, gender,
            ean, sc,
            original_price_gbp, discount_price_gbp, is_published,
            product_description, product_title, style_category, color,
            untaxed, retail,
            product_material, feature,
        ))

    # 3️⃣ 安全校验：TRUNCATE 前检查编码重叠率，防止抓取数据错误导致库存清零
    _OVERLAP_THRESHOLD = 0.25  # 低于25%视为异常
    _MIN_DB_CODES = 30         # 数据库编码数量低于此值时跳过检查（首次导入）
    log_fp.close()
    print(f"🧮 价格计算完成 {len(enriched)} 条（明细：{log_path}）", flush=True)

    new_codes = {r[0] for r in enriched if r[0]}
    print(f"🔌 连接数据库做编码重叠检查…", flush=True)
    _conn_check = psycopg2.connect(**pg_config, connect_timeout=DB_CONNECT_TIMEOUT_SEC)
    with _conn_check:
        with _conn_check.cursor() as _cur:
            _cur.execute(f"SELECT DISTINCT product_code FROM {table_name} WHERE product_code IS NOT NULL")
            existing_db_codes = {row[0] for row in _cur.fetchall()}
    _conn_check.close()
    if len(existing_db_codes) >= _MIN_DB_CODES:
        overlap = len(new_codes & existing_db_codes)
        rate = overlap / len(existing_db_codes)
        print(f"📊 编码重叠检查：TXT {len(new_codes)} 个 / DB {len(existing_db_codes)} 个 / 重叠 {overlap} ({rate:.0%})")
        if rate < _OVERLAP_THRESHOLD:
            print(f"🚨 导入中止：编码重叠率 {rate:.0%} 低于安全阈值 {_OVERLAP_THRESHOLD:.0%}，疑似抓取数据异常")
            print(f"   TXT 编码样例: {sorted(new_codes)[:5]}")
            print(f"   DB  编码样例: {sorted(existing_db_codes)[:5]}")
            return

    # 4️⃣ 入库
    conn = psycopg2.connect(**pg_config, connect_timeout=DB_CONNECT_TIMEOUT_SEC)
    with conn:
        with conn.cursor() as cur:
            # 表被其它会话锁住时最多等这么久，超时直接报错退出（由 runner 重试），
            # 而不是无限等待、静默挂住被看门狗判死后整轮重抓
            cur.execute(f"SET LOCAL lock_timeout = '{DB_LOCK_TIMEOUT_SEC}s'")
            print(f"🔒 TRUNCATE {table_name}（锁等待上限 {DB_LOCK_TIMEOUT_SEC}s）…", flush=True)
            cur.execute(f"TRUNCATE TABLE {table_name}")
            print(f"🧹 已清空表 {table_name}", flush=True)

            sql = f"""
                INSERT INTO {table_name} (
                    product_code, product_url, size, gender,
                    ean, stock_count,
                    original_price_gbp, discount_price_gbp, is_published,
                    product_description, product_title, style_category, color,
                    jingya_untaxed_price, taobao_store_price,
                    product_material, feature
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            total = len(enriched)
            for start in range(0, total, INSERT_CHUNK_ROWS):
                chunk = enriched[start:start + INSERT_CHUNK_ROWS]
                execute_batch(cur, sql, chunk, page_size=500)
                print(f"   写入进度 {min(start + INSERT_CHUNK_ROWS, total)}/{total}", flush=True)
            print(f"✅ [{brand_name.upper()}] 数据已写入 {table_name}", flush=True)

            # 4️⃣ 检查缺失 product_code
            cur.execute(f"SELECT DISTINCT product_code FROM {table_name}")
            existing_codes = {r[0] for r in cur.fetchall()}
            all_codes = {r[0] for r in enriched if r[0]}
            missing_codes = sorted(all_codes - existing_codes)

            if missing_codes:
                print(f"⚠️ 数据库中缺少 {len(missing_codes)} 个编码：")
                for c in missing_codes:
                    print("   ", c)
                Path("missing_codes.txt").write_text("\n".join(missing_codes), encoding="utf-8")
            else:
                print("✅ 所有 product_code 均已导入数据库。")

    unique_products = len({r[0] for r in enriched if r[0]})
    print(f"🎯 [{brand_name.upper()}] 导入完成，共 {unique_products} 个商品 / {len(enriched)} 条SKU记录。")
