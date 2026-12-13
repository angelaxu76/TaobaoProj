# -*- coding: utf-8 -*-
"""
淘宝店铺一口价 → 分销商到手价 → 对比鲸芽未税价，算利润率，按品牌输出一个 Excel（三个 sheet）。

到手价（分销商价）= 一口价 × (1 - 店铺折扣) × (1 - 优惠券) × (1 - 关税)
利润率           = (到手价 - 鲸芽未税价) / 鲸芽未税价        （≤ 倒挂阈值 即倒挂，客户无法下单）
保本一口价       = 鲸芽未税价 × (1 + 倒挂阈值) / 系数，向上取整到 price_round

输入：店铺导出 Excel（列：宝贝ID / 宝贝标题 / 一口价 / 商家编码 / sku规格），一个店铺一个文件，
      SKU 价与一口价相同，按宝贝维度（一款一行）计算。
数据库：{brand}_inventory 的 jingya_untaxed_price（同款各尺码取 MAX，保守）、taobao_store_price、库存；
        供应商折扣统一用 common.pricing.discount_status.fetch_discount_status()。

Sheet：
  1. 利润率   —— 全部商品，按利润率升序
  2. 倒挂     —— 利润率 ≤ 倒挂阈值（需调价）
  3. 高利润   —— 利润率 > 高利润阈值
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
import psycopg2

from cfg.db_config import BRAND_TABLE, PGSQL_CONFIG
from common.pricing.discount_status import fetch_discount_status


@dataclass
class ProfitParams:
    store_discount: float = 0.14     # 店铺折扣（打 86 折 → 0.14）
    coupon_rate: float = 0.02        # 优惠券（1%~2%）
    tax_rate: float = 0.10           # 关税
    inverted_threshold: float = 0.0  # 利润率 ≤ 此值算倒挂
    high_profit_threshold: float = 0.10  # 利润率 > 此值算高利润
    price_round: int = 10            # 保本一口价向上取整单位

    @property
    def factor(self) -> float:
        return (1 - self.store_discount) * (1 - self.coupon_rate) * (1 - self.tax_rate)


OUTPUT_COLUMNS = [
    "店铺", "宝贝ID", "宝贝标题", "商品编码",
    "一口价", "到手价", "鲸芽未税价", "利润率",
    "保本一口价", "系统店铺价", "一口价vs系统价",
    "供应商原价£", "供应商现价£", "供应商折扣", "库存",
]


# ---------------- 读店铺 Excel ----------------
def _find_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def _code_from_spec(v) -> str | None:
    """sku规格 'CODE,SIZE,' 或 'ONESIZE,CODE,' → CODE"""
    if not isinstance(v, str):
        return None
    parts = [p.strip() for p in v.replace("，", ",").split(",") if p.strip()]
    if not parts:
        return None
    if parts[0].upper() in {"ONESIZE", "NOSIZE", "ONE SIZE", "OS", "均码"}:
        return parts[1].upper() if len(parts) > 1 else None
    return parts[0].upper()


def read_store_excel(path: Path) -> pd.DataFrame:
    """一款一行：宝贝ID / 宝贝标题 / 商品编码 / 一口价"""
    df = pd.read_excel(path, dtype=object)
    c_id = _find_col(df, ["宝贝ID", "宝贝id", "商品ID", "item_id"])
    c_title = _find_col(df, ["宝贝标题", "标题", "商品标题"])
    c_price = _find_col(df, ["一口价", "售价", "price"])
    c_code = _find_col(df, ["商家编码", "商品编码"])
    c_spec = _find_col(df, ["sku规格", "SKU规格", "规格"])
    missing = [n for n, c in [("宝贝ID", c_id), ("一口价", c_price)] if c is None]
    if c_code is None and c_spec is None:
        missing.append("商家编码/sku规格")
    if missing:
        raise ValueError(f"{path.name} 缺少列: {missing}，当前列: {list(df.columns)}")

    df[c_id] = df[c_id].ffill()
    df["_code"] = df[c_code].map(lambda v: str(v).strip().upper() if pd.notna(v) and str(v).strip() else None) \
        if c_code else None
    if c_spec:
        df["_code"] = df["_code"].fillna(df[c_spec].map(_code_from_spec)) if c_code else df[c_spec].map(_code_from_spec)

    rows = []
    for item_id, g in df.groupby(c_id, sort=False):
        codes = g["_code"].dropna()
        prices = pd.to_numeric(g[c_price], errors="coerce").dropna()
        if codes.empty or prices.empty:
            continue
        title = g[c_title].dropna().iloc[0] if c_title and not g[c_title].dropna().empty else None
        rows.append({
            "宝贝ID": str(item_id).split(".")[0].strip(),
            "宝贝标题": title,
            "商品编码": codes.iloc[0],
            "一口价": float(prices.iloc[0]),
        })
    return pd.DataFrame(rows, columns=["宝贝ID", "宝贝标题", "商品编码", "一口价"])


# ---------------- 数据库 ----------------
def fetch_db_prices(brand: str, codes: list[str]) -> pd.DataFrame:
    table = BRAND_TABLE[brand]
    keys = sorted({str(c).strip().upper() for c in codes if c})
    sql = f"""
        SELECT UPPER(TRIM(product_code))   AS code_key,
               MAX(jingya_untaxed_price)   AS jingya_untaxed_price,
               MAX(taobao_store_price)     AS taobao_store_price,
               SUM(COALESCE(stock_count,0)) AS stock
        FROM {table}
        WHERE UPPER(TRIM(product_code)) = ANY(%s)
        GROUP BY UPPER(TRIM(product_code))
    """
    conn = psycopg2.connect(**PGSQL_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (keys,))
            data = cur.fetchall()
    finally:
        conn.close()
    df = pd.DataFrame(data, columns=["code_key", "jingya_untaxed_price", "taobao_store_price", "stock"])
    for c in ["jingya_untaxed_price", "taobao_store_price", "stock"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def _fmt_discount(rate) -> str:
    """0.7 → '7折'；无折扣 → '无'"""
    if rate is None or pd.isna(rate) or rate >= 1:
        return "无"
    return f"{round(rate * 10, 1):g}折"


# ---------------- 计算 ----------------
def build_profit_table(brand: str, store_files: list[Path], params: ProfitParams) -> pd.DataFrame:
    frames = []
    for f in store_files:
        df = read_store_excel(f)
        store = f.stem.replace(f"_{brand}", "")
        df.insert(0, "店铺", store)
        print(f"  [{store}] 商品数: {len(df)}")
        frames.append(df)
    if not frames:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    df = pd.concat(frames, ignore_index=True)

    codes = df["商品编码"].unique().tolist()
    db = fetch_db_prices(brand, codes)
    disc = fetch_discount_status({brand: codes})[["code_key", "original_price_gbp", "discount_price_gbp", "discount_rate"]]

    df = (df.merge(db, left_on="商品编码", right_on="code_key", how="left").drop(columns="code_key")
            .merge(disc, left_on="商品编码", right_on="code_key", how="left").drop(columns="code_key"))

    untaxed = df["jingya_untaxed_price"]
    has_untaxed = untaxed.notna() & (untaxed > 0)
    df["到手价"] = (df["一口价"] * params.factor).round(2)
    df["利润率"] = ((df["到手价"] - untaxed) / untaxed).where(has_untaxed).round(4)
    breakeven = untaxed * (1 + params.inverted_threshold) / params.factor
    df["保本一口价"] = breakeven.where(has_untaxed).map(
        lambda v: math.ceil(v / params.price_round) * params.price_round if pd.notna(v) else None)
    store_p = df["taobao_store_price"]
    df["一口价vs系统价"] = ((df["一口价"] - store_p) / store_p).where(store_p > 0).round(4)
    df["供应商折扣"] = df["discount_rate"].map(_fmt_discount)

    df = df.rename(columns={
        "jingya_untaxed_price": "鲸芽未税价",
        "taobao_store_price": "系统店铺价",
        "original_price_gbp": "供应商原价£",
        "discount_price_gbp": "供应商现价£",
        "stock": "库存",
    })
    df = df.sort_values(["利润率", "店铺"], na_position="first").reset_index(drop=True)
    return df[OUTPUT_COLUMNS]


# ---------------- 输出 ----------------
_PCT_COLS = {"利润率", "一口价vs系统价"}
_WIDTHS = {"宝贝标题": 46, "宝贝ID": 16, "商品编码": 20, "店铺": 14}


def _style_sheet(ws, red_rows: bool = False):
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    headers = [c.value for c in ws[1]]
    for i, h in enumerate(headers, start=1):
        col = get_column_letter(i)
        ws.column_dimensions[col].width = _WIDTHS.get(h, 12)
        ws.cell(row=1, column=i).font = Font(bold=True)
        if h in _PCT_COLS:
            for r in range(2, ws.max_row + 1):
                ws.cell(row=r, column=i).number_format = "0.00%"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    if red_rows and "利润率" in headers:
        idx = headers.index("利润率") + 1
        red = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
        for r in range(2, ws.max_row + 1):
            v = ws.cell(row=r, column=idx).value
            if isinstance(v, (int, float)) and v <= 0:
                for c in range(1, ws.max_column + 1):
                    ws.cell(row=r, column=c).fill = red


def export_profit_report(df: pd.DataFrame, out_path: Path, params: ProfitParams) -> dict:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    inverted = df[df["利润率"].notna() & (df["利润率"] <= params.inverted_threshold)]
    high = df[df["利润率"] > params.high_profit_threshold].sort_values("利润率", ascending=False)
    no_db = df[df["利润率"].isna()]

    with pd.ExcelWriter(out_path, engine="openpyxl") as w:
        df.to_excel(w, sheet_name="利润率", index=False)
        inverted.to_excel(w, sheet_name="倒挂需调价", index=False)
        high.to_excel(w, sheet_name=f"利润率高于{params.high_profit_threshold:.0%}", index=False)
        _style_sheet(w.sheets["利润率"], red_rows=True)
        _style_sheet(w.sheets["倒挂需调价"], red_rows=True)
        _style_sheet(w.sheets[f"利润率高于{params.high_profit_threshold:.0%}"])

    return {"total": len(df), "inverted": len(inverted), "high": len(high), "no_db": len(no_db)}


def run_brand(brand: str, input_dir: Path | None, output_dir: Path, params: ProfitParams) -> dict | None:
    """input_dir 为 None 时从统一目录 STORE_PRICES_DIR 取 <店铺>_<品牌>.xlsx（见 store_price_files.py）。"""
    from channels.jingya.pricing.store_price_files import list_store_price_files
    brand = brand.lower().strip()
    files = list_store_price_files(brand, input_dir)
    if not files:
        print(f"  [SKIP] 没有 {brand} 店铺价格文件")
        return None
    df = build_profit_table(brand, files, params)
    out = Path(output_dir) / f"{brand}_淘宝利润率_{datetime.now():%Y%m%d_%H%M}.xlsx"
    stats = export_profit_report(df, out, params)
    stats["path"] = str(out)
    return stats
