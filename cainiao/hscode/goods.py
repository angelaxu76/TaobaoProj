# -*- coding: utf-8 -*-
"""品牌层和类目层之间传递的数据结构 + 共用工具（数据库连接、性别归一化等）。"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy import create_engine


@dataclass
class GoodsInfo:
    """品牌层输出、类目层输入：一个货品ID 对应的商品信息（与品牌无关的统一字段）"""
    goods_id: str
    brand: str                 # 品牌 key（小写），写入 "*品牌" 列
    code: str                  # 货号
    title_en: str = ""         # 货品英文名称
    style_name: str = ""       # 英文款式名（跳过清单里显示用）
    gender: str = ""           # "女" / "男" / ""（判断不出）
    goods_type: str = ""       # 品牌分类器给出的商品大类：服装 / 帽子 / 包 / 围巾 / 鞋 …
    style_zh: str = ""         # 中文品类：长裤 / 毛线帽 / 托特包 …
    composition: str = ""      # 从商品描述提取的成分，如 "棉98%、氨纶2%"；提取不到为 ""
    gtin: str = ""             # EAN 条码
    sku_fallback: str = ""     # 没有 GTIN 时的替代值（skuid / 订单货品编码），帽子/包用
    # 以下由 runner 按类目填写
    category: str = ""         # 类目层的类目 key：服装 / 裤子 / 帽子 / 包 / 围巾 / 鞋
    origin: str = ""           # 原产国
    brand_decl: str = ""       # 申报要素里的品牌名


class SkipGoods(Exception):
    """该货品暂不生成备案行（如商品类型未配置海关编码），进跳过清单"""

    def __init__(self, reason: str, info: GoodsInfo):
        super().__init__(reason)
        self.reason = reason
        self.info = info


def normalize_gender(val) -> str:
    """'women' / '女款' / "Women's ..." → '女'；men 类 → '男'；判断不出 → ''"""
    if not val:
        return ""
    s = str(val).strip().lower()
    # 先判女（避免 women 包含 men 的误判）
    if "女" in s or re.search(r"\b(women|woman|women's|womens|ladies|lady|female|girl|girls)\b", s):
        return "女"
    if "男" in s or re.search(r"\b(men|man|men's|mens|male|boy|boys)\b", s):
        return "男"
    return ""


def first_existing_val(row: dict, candidates) -> str | None:
    """在 row 中按候选列名优先级返回第一个非空值。"""
    cand_list = candidates if isinstance(candidates, (list, tuple)) else [candidates]
    for c in cand_list or []:
        if c in row and row[c] is not None and str(row[c]).strip():
            return str(row[c]).strip()
    return None


def read_title_from_txt(base_dir: str | None, product_code: str) -> str:
    """数据库没有英文标题时，用 TXT 的 Product Title 兜底（文件名 {货号}.txt）"""
    if not base_dir or not product_code:
        return ""
    path = Path(base_dir) / f"{product_code}.txt"
    if not path.exists():
        return ""
    try:
        content = path.read_text("utf-8", errors="ignore")
    except Exception:
        content = path.read_text("gbk", errors="ignore")
    m = re.search(r'Product Title:\s*(.*)', content)
    return m.group(1).strip() if m else ""


def _pg_url(cfg: dict) -> str:
    host = cfg.get("host") or cfg.get("HOST")
    port = cfg.get("port") or cfg.get("PORT", 5432)
    user = cfg.get("user") or cfg.get("USER")
    pwd = cfg.get("password") or cfg.get("PASSWORD")
    db = cfg.get("database") or cfg.get("dbname") or cfg.get("DB") or cfg.get("DATABASE")
    if not all([host, port, user, pwd, db]):
        raise ValueError("PGSQL_CONFIG 缺少 host/port/user/password/dbname")
    return f"postgresql+psycopg2://{user}:{pwd}@{host}:{port}/{db}"


@lru_cache(maxsize=1)
def get_engine():
    from config import PGSQL_CONFIG
    return create_engine(_pg_url(PGSQL_CONFIG), future=True)


def fetch_one(sql, params: dict) -> dict:
    with get_engine().begin() as conn:
        row = conn.execute(sql, params).mappings().first()
    return dict(row) if row else {}
