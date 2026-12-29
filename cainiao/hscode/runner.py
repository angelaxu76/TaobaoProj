# -*- coding: utf-8 -*-
"""
读清单（brand + 货品ID）→ 品牌层取商品信息 → 类目层生成备案行 → 写备案导入 Excel / 跳过清单。

    from cainiao.hscode.runner import generate_hscode
    result = generate_hscode("barbour", input_list, output_dir)   # key 见 brands/__init__.py 的 ADAPTERS
    # result = {"generated_ids": {...}, "issues": [...]}，交给 hscode_audit.report_hscode_audit 核对
"""

from datetime import datetime
from pathlib import Path

import pandas as pd

from cainiao.hscode.brands import ADAPTERS
from cainiao.hscode.categories import COLUMNS, build_row, resolve_category
from cainiao.hscode.goods import SkipGoods
from cainiao.hscode_audit import hscode_issue
from common.utils.logger_utils import setup_logger


def _cell(r, col: str) -> str:
    v = r.get(col)
    return "" if v is None or pd.isna(v) else str(v)


def generate_hscode(adapter_key: str, input_list: Path | str, output_dir: Path | str,
                    sheet_name: str = "sheet1") -> dict:
    adapter = ADAPTERS[adapter_key]
    input_list, output_dir = Path(input_list), Path(output_dir)
    stage = f"生成 {adapter.label} 备案"

    df = pd.read_excel(input_list, dtype=str)
    if "brand" not in df.columns:
        raise KeyError("输入清单必须包含列：brand")
    lower_cols = {c.lower(): c for c in df.columns}
    gid_col = next((lower_cols[n] for n in ("货品id", "goods_id") if n in lower_cols), None)
    if gid_col is None:
        raise KeyError("输入清单必须包含列：货品ID（或 goods_id），大小写不敏感。")
    df["brand"] = df["brand"].str.lower().str.strip()

    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_name = f"{adapter.key}_hscode"
    logger = setup_logger(name=log_name, log_dir=str(output_dir / "logs"), filename=f"{log_name}.log")

    rows, skipped, issues = [], [], []
    for i, r in df.iterrows():
        brand = r["brand"]
        goods_id = _cell(r, gid_col).strip()
        if brand not in adapter.brands:
            print(f"⚠ 跳过第{i+1}行：{adapter.label} 不支持 brand={brand}")
            issues.append(hscode_issue(goods_id, str(brand), stage, f"品牌不是 {'/'.join(sorted(adapter.brands))}"))
            continue
        if not goods_id:
            print(f"⚠ 跳过第{i+1}行：空 货品ID")
            issues.append(hscode_issue("", brand, stage, f"清单第{i+1}行货品ID为空"))
            continue
        try:
            info = adapter.load_goods(brand, goods_id, _cell(r, "货品名称"), _cell(r, "货品编码"))
            info.category = resolve_category(info.goods_type, info.style_zh)
            if not info.category:
                raise SkipGoods(f"商品类型[{info.goods_type}/{info.style_zh}]未配置海关编码", info)
            info.origin = adapter.origin(brand, info.category)
            info.brand_decl = adapter.brand_decl(brand, info.category)
            rows.append(build_row(info))
        except SkipGoods as e:
            g = e.info
            msg = f"跳过 货品ID={goods_id} 货号={g.code} ({g.style_name})：{e.reason}"
            print(f"⏭ {msg}")
            logger.info(msg)
            skipped.append({"货品ID": goods_id, "货号": g.code, "英文名": g.style_name,
                            "商品类型": g.goods_type, "品类": g.style_zh, "跳过原因": e.reason})
            issues.append(hscode_issue(goods_id, brand, stage, f"{e.reason}（货号={g.code}）"))
        except Exception as e:
            print(f"❌ 第{i+1}行失败（brand={brand}, 货品ID={goods_id}）：{e}")
            issues.append(hscode_issue(goods_id, brand, stage, str(e)))

    header = [f"*{c}" for c in COLUMNS] if adapter.star_header else COLUMNS
    out_path = output_dir / f"备案导入_{adapter.key}_{ts}.xlsx"
    with pd.ExcelWriter(out_path, engine="openpyxl") as w:
        pd.DataFrame([list(row.values()) for row in rows], columns=header).to_excel(w, sheet_name=sheet_name, index=False)
    print(f"✅ 生成完成：{out_path}（{len(rows)} 行）")
    logger.info(f"生成完成：{out_path}（{len(rows)} 行，跳过 {len(skipped)} 行）")

    if skipped:
        skip_path = output_dir / f"备案跳过清单_{adapter.key}_{ts}.xlsx"
        pd.DataFrame(skipped).to_excel(skip_path, index=False)
        print(f"⚠ 跳过 {len(skipped)} 个未配置海关编码的货品，清单：{skip_path}")

    return {"generated_ids": {row[COLUMNS[0]] for row in rows}, "issues": issues}
