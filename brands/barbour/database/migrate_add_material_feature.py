# -*- coding: utf-8 -*-
"""
barbour_products 增加 product_material / feature 两列，并从现有供应商 TXT 回填。

为什么：鞋类库存表本来就有材质/特征，文案和主图视频的卖点靠它们写「棉质面料」「可拆连帽」这类事实；
Barbour 之前只存了截断的描述，卖点只能写套话。官网 TXT 的 Feature 行有成分（Main: 100% Cotton | ...）。

做什么（可重复运行）：
  1. ALTER TABLE ... ADD COLUMN IF NOT EXISTS（已存在就跳过）
  2. 扫 BARBOUR["TXT_DIRS"] 下所有 TXT，每个编码取 source_rank 最小（官网优先）且有值的一份，
     UPDATE 该编码所有尺码行。OVERWRITE=False 时只补空值，不覆盖已有内容。
之后正常的 B 阶段导入（import_txt_to_products_v2）会自动写这两列，不用再跑本脚本。

运行：python brands/barbour/database/migrate_add_material_feature.py
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # project root

import psycopg2

from config import BARBOUR, PGSQL_CONFIG
from brands.barbour.common.import_txt_to_products_v2 import extract_material_feature
from brands.barbour.core.text_utils import normalize_barbour_code

OVERWRITE = False   # True = 用 TXT 覆盖库里已有的材质/特征
DRY_RUN = False     # True = 只统计不写库（建列仍会执行）


def _code_and_rank(text: str, path: Path) -> tuple[str | None, int]:
    m = re.search(r'(?i)Product\s+(?:Color\s+)?Code:\s*([A-Z0-9]+)', text)
    code = normalize_barbour_code(m.group(1)) if m else None
    site = re.search(r'(?im)^Site\s+Name:\s*(\S+)', text)
    is_official = (site.group(1).lower() == "barbour") if site else path.parent.parent.name == "barbour"
    return code, (0 if is_official else 1)


def collect_from_txt() -> dict[str, dict]:
    """{code: {"product_material", "feature", "rank"}}，同编码保留 rank 最小、字段更全的一份。"""
    best: dict[str, dict] = {}
    for name, d in (BARBOUR.get("TXT_DIRS") or {}).items():
        d = Path(d)
        if not d.is_dir():
            continue
        files = list(d.glob("*.txt"))
        print(f"  扫描 {name}: {len(files)} 个 TXT")
        for f in files:
            text = f.read_text(encoding="utf-8", errors="ignore")
            mf = extract_material_feature(text)
            if not mf:
                continue
            code, rank = _code_and_rank(text, f)
            if not code:
                continue
            cur = best.get(code)
            # 官网优先；同等级取字段更全的
            if cur is None or (rank, -len(mf)) < (cur["rank"], -(len(cur) - 1)):
                best[code] = {**mf, "rank": rank}
    return best


def main() -> None:
    conn = psycopg2.connect(**PGSQL_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE barbour_products ADD COLUMN IF NOT EXISTS product_material TEXT")
            cur.execute("ALTER TABLE barbour_products ADD COLUMN IF NOT EXISTS feature TEXT")
        conn.commit()
        print("✅ barbour_products 已有 product_material / feature 列")

        data = collect_from_txt()
        print(f"🔎 TXT 中有材质/特征的编码：{len(data)} 个")
        if DRY_RUN:
            print("DRY_RUN：不写库")
            return

        fill = "%s" if OVERWRITE else "COALESCE(NULLIF({col}, ''), %s)"
        sql = (f"UPDATE barbour_products SET "
               f"product_material = {fill.format(col='product_material')}, "
               f"feature = {fill.format(col='feature')} "
               f"WHERE product_code = %s")
        updated_codes = 0
        with conn.cursor() as cur:
            for code, v in data.items():
                cur.execute(sql, (v.get("product_material"), v.get("feature"), code))
                updated_codes += cur.rowcount > 0
        conn.commit()
        with conn.cursor() as cur:
            cur.execute("""SELECT COUNT(DISTINCT product_code),
                                  COUNT(DISTINCT product_code) FILTER (WHERE COALESCE(product_material, '') <> ''),
                                  COUNT(DISTINCT product_code) FILTER (WHERE COALESCE(feature, '') <> '')
                           FROM barbour_products""")
            total, n_mat, n_feat = cur.fetchone()
        print(f"✅ 回填完成：库里匹配到 {updated_codes} 个编码")
        print(f"   barbour_products 共 {total} 个编码，有材质 {n_mat}，有特征 {n_feat}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
