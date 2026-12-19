# -*- coding: utf-8 -*-
"""
一次性清理：barbour_products 中的 12 位变体编码（LHA0656SG511）→ 标准 11 位（LHA0656SG51）

多出来的末位是商家/官网 SKU 的尺码位，不属于商品编码。处理规则（逐行）：
  - 删除：11 位编码下已有相同尺码；或本行无尺码/均码，而 11 位编码已有其他尺码记录
          （同尺码时，11 位记录的空字段先用被删行补全）
  - 改码：其余情况，把 product_code 改成 11 位（均码类别的 "No Data" 尺码同时改为 ONESIZE）

用法：
    python -m brands.barbour.database.migrate_fix_variant_codes            # 只预览，导出 CSV，不改库
    python -m brands.barbour.database.migrate_fix_variant_codes --apply    # 先建备份表，再执行
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import datetime
from pathlib import Path

import psycopg2

from brands.barbour.core.text_utils import ONE_SIZE, is_no_size_value, normalize_barbour_code
from brands.barbour.pipeline.session_config import ONE_SIZE_PREFIXES
from config import BARBOUR, PGSQL_CONFIG

CODE12_SQL = "product_code ~ '^[A-Z]{3}[0-9]{4}[A-Z]{2}[0-9]{3}$'"
FILL_FIELDS = ["title", "product_description", "gender", "category", "product_material", "feature"]


def build_plan(cur) -> list[dict]:
    cur.execute("SELECT id, product_code, size FROM barbour_products")
    sizes_by_code: dict[str, dict[str, int]] = {}
    for row_id, code, size in cur.fetchall():
        sizes_by_code.setdefault(code, {})[size] = row_id

    cur.execute(f"""
        SELECT id, product_code, size, style_name, color, source_site
        FROM barbour_products WHERE {CODE12_SQL}
        ORDER BY source_rank, product_code, (size = '{ONE_SIZE}') DESC, size
    """)
    plan = []
    for row_id, old_code, size, name, color, site in cur.fetchall():
        new_code = normalize_barbour_code(old_code)
        no_size = is_no_size_value(size)
        new_size = ONE_SIZE if no_size and new_code[:3] in ONE_SIZE_PREFIXES else size
        target = sizes_by_code.setdefault(new_code, {})

        keep_id = target.get(new_size)
        if keep_id is not None:
            action = "删除"
        elif target and (no_size or new_size == ONE_SIZE):
            action = "删除"
        else:
            action = "改码"
            target[new_size] = row_id
        plan.append({
            "action": action, "id": row_id, "old_code": old_code, "new_code": new_code,
            "old_size": size, "new_size": new_size, "keep_id": keep_id,
            "style_name": name, "color": color, "source_site": site,
        })
    return plan


def apply_plan(cur, plan: list[dict]) -> str:
    backup = f"barbour_products_bak_{datetime.now():%Y%m%d_%H%M%S}"
    cur.execute(f"CREATE TABLE {backup} AS TABLE barbour_products")
    fill = ", ".join(f"{f} = COALESCE(k.{f}, d.{f})" for f in FILL_FIELDS)
    for r in plan:
        if r["action"] == "删除":
            if r["keep_id"] is not None:
                cur.execute(
                    f"UPDATE barbour_products k SET {fill} FROM barbour_products d "
                    "WHERE k.id = %s AND d.id = %s", (r["keep_id"], r["id"]))
            cur.execute("DELETE FROM barbour_products WHERE id = %s", (r["id"],))
        else:
            cur.execute(
                "UPDATE barbour_products SET product_code = %s, size = %s, updated_at = NOW() WHERE id = %s",
                (r["new_code"], r["new_size"], r["id"]))
    cur.execute(f"SELECT COUNT(*) FROM barbour_products WHERE {CODE12_SQL}")
    left = cur.fetchone()[0]
    if left:
        raise RuntimeError(f"仍有 {left} 行 12 位编码，已回滚")
    return backup


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="执行修改（默认只预览）")
    ap.add_argument("--out", help="预览 CSV 路径")
    args = ap.parse_args()

    conn = psycopg2.connect(**PGSQL_CONFIG)
    try:
        conn.set_session(readonly=not args.apply)
        with conn, conn.cursor() as cur:
            if args.apply:
                # 防止预览计划生成后、执行前有其他程序写入
                cur.execute("LOCK TABLE barbour_products IN SHARE ROW EXCLUSIVE MODE")
            plan = build_plan(cur)
            for action, rows in Counter(r["action"] for r in plan).items():
                codes = len({r["old_code"] for r in plan if r["action"] == action})
                print(f"{action}: {rows} 行 / {codes} 个编码")

            if plan:
                out = Path(args.out) if args.out else (
                    Path(BARBOUR["PUBLICATION_DIR"]) / "barbour_12位编码清理预览.csv")
                out.parent.mkdir(parents=True, exist_ok=True)
                with out.open("w", newline="", encoding="utf-8-sig") as f:
                    w = csv.DictWriter(f, fieldnames=list(plan[0]))
                    w.writeheader()
                    w.writerows(plan)
                print(f"清单: {out}")

            if args.apply and plan:
                print(f"✅ 已执行，备份表: {apply_plan(cur, plan)}")
            elif not args.apply:
                print("（仅预览，未修改数据库；确认后加 --apply 执行）")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
