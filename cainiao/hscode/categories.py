# -*- coding: utf-8 -*-
"""
类目层：GoodsInfo → 一行备案数据。与品牌无关，同一类目所有品牌共用。

海关编码 / 商品类目见 cainiao/hscode_config.py；这里放每个类目的规格、单位、申报要素格式。
"""

from cainiao import hscode_config as cfg
from cainiao.hscode.goods import GoodsInfo, SkipGoods

# 备案 Excel 列顺序（不带 * 前缀；写文件时由 runner 决定是否加 *）
COLUMNS = [
    '货品ID',
    '原产国/地区(枚举值详见:国别列表)（当原产国为日本时，须标明县市，详见国别列表）',
    '规格型号',
    '主要成分',
    '品牌',
    '主要用途',
    '货品英文名称',
    '销售单位（枚举值详见:销售单位列表，代码及中文均支持）',
    '前端宝贝链接',
    '商品备案价（元）',
    'HSCODE(枚举值详见:hscode列表)（海关十位编码）',
    '商品类目',
    '第一单位(枚举值详见:hscode列表)（第一单位由hscode决定）（填写文字或代码）',
    '第一数量（请严格对应第一单位要求填写）',
    '第二单位(枚举值详见:hscode列表)（第二单位由hscode决定）（填写文字或代码）',
    '第二数量（请严格对应第二单位要求填写）',
    '申报要素(枚举值详见:hscode列表)（要素内容由hscode决定）',
]

# 申报要素共用固定值
PURPOSE = "衣着用品"
PREF_EXPORT = "3"        # 出口享惠情况
BRAND_TYPE = "4"         # 品牌类型
WEAVE_METHOD = "机织"     # 织造方法（服装/裤子/帽子默认）
DEFAULT_COMPOSITION = "100%棉"
WEIGHT_KG = 0.8          # 单件重量（千克），所有类目共用

# 品牌分类器的 style_zh 属于裤子的
TROUSERS_STYLES = {"长裤", "牛仔裤", "短裤", "阔腿裤", "背带裤"}


def resolve_category(goods_type: str, style_zh: str) -> str | None:
    """品牌分类器的 (商品大类, 中文品类) → 类目层 key；未配置返回 None（该货品跳过）"""
    if goods_type == "服装":
        if style_zh == "服装":          # 分类器没识别出具体品类的兜底值
            return None
        return "裤子" if style_zh in TROUSERS_STYLES else "服装"
    if goods_type in ("帽子", "兜帽"):
        return "帽子"
    if goods_type in ("包", "围巾", "鞋"):
        return goods_type
    return None


def fetch_price(info: GoodsInfo) -> str:
    # 暂时不取备案价，留空
    return ""


def _row(info: GoodsInfo, *, spec: str, main_component: str, unit: str, hscode: str, category: str,
         declaration: str, uom1: str = None, qty1=1, uom2: str = "千克", qty2=WEIGHT_KG) -> dict:
    values = [
        info.goods_id, info.origin, spec, main_component, info.brand, PURPOSE, info.title_en,
        unit, "", fetch_price(info), hscode, category,
        uom1 or unit, qty1, uom2, qty2, declaration,
    ]
    return dict(zip(COLUMNS, values))


# ---------------------------------------------------------------- 服装
def build_apparel(info: GoodsInfo) -> dict:
    g = "女" if info.gender == "女" else "男"       # 判断不出按男
    declaration = (
        f"类别（{g}式）:{g}式|"
        f"货号:{info.code}|"
        f"出口享惠情况:{PREF_EXPORT}|"
        f"种类（大衣、短大衣、斗篷等）:大衣|"
        f"GTIN:{info.gtin}|"
        f"面料成分含量:{DEFAULT_COMPOSITION}|"
        f"织造方法（机织等）:{WEAVE_METHOD}|"
        f"品牌类型:{BRAND_TYPE}|"
        f"如有填充物，请注明成分含量:|"
        f"品牌（中文或外文名称）:{info.brand_decl}"
    )
    return _row(info, spec="1件", main_component=DEFAULT_COMPOSITION, unit="件",
                hscode=cfg.APPAREL_HSCODE_BY_GENDER[g], category=cfg.APPAREL_CATEGORY_BY_GENDER[g],
                declaration=declaration)


# ---------------------------------------------------------------- 裤子
TROUSERS_DECL_KIND = {"短裤": "短裤"}   # 申报要素"种类"，未列出的写 长裤


def build_trousers(info: GoodsInfo) -> dict:
    g = "女" if info.gender == "女" else "男"       # 判断不出按男（同服装）
    composition = info.composition or DEFAULT_COMPOSITION
    declaration = (
        f"类别（{g}式）:{g}式|"
        f"货号:{info.code}|"
        f"出口享惠情况:{PREF_EXPORT}|"
        f"种类（长裤、马裤、短裤等）:{TROUSERS_DECL_KIND.get(info.style_zh, '长裤')}|"
        f"GTIN:{info.gtin}|"
        f"面料成分含量:{composition}|"
        f"织造方法（机织等）:{WEAVE_METHOD}|"
        f"品牌类型:{BRAND_TYPE}|"
        f"品牌（中文或外文名称）:{info.brand_decl}"
    )
    return _row(info, spec="1件", main_component=composition, unit="件",
                hscode=cfg.TROUSERS_HSCODE_BY_GENDER[g], category=cfg.TROUSERS_CATEGORY_BY_GENDER[g],
                declaration=declaration)


# ---------------------------------------------------------------- 帽子
HAT_DEFAULT_COMPOSITION = "纯棉100%"
HAT_KNITTED_STYLES = {"毛线帽"}   # 其余按机织申报


def build_hat(info: GoodsInfo) -> dict:
    weave = "针织" if info.style_zh in HAT_KNITTED_STYLES else WEAVE_METHOD
    declaration = (
        f"货号:{info.code}|"
        f"出口享惠情况:{PREF_EXPORT}|"
        f"GTIN:{info.gtin or info.sku_fallback}|"     # 没有 EAN 时取 skuid（已备案样例如此）
        f"品牌类型:{BRAND_TYPE}|"
        f"制作工艺（针织、机织等）:{weave}|"
        f"品牌（中文或外文名称）:{info.brand_decl}"
    )
    return _row(info, spec="一个", main_component=info.composition or HAT_DEFAULT_COMPOSITION, unit="个",
                hscode=cfg.HAT_HSCODE, category=cfg.HAT_CATEGORY, declaration=declaration)


# ---------------------------------------------------------------- 包
BAG_DEFAULT_COMPOSITION = "聚酯纤维100%"
BAG_SURFACE = "纺织材料"     # 申报要素：外表面材质


def build_bag(info: GoodsInfo) -> dict:
    usage = info.style_zh if info.style_zh and info.style_zh != "包" else "手提包"
    declaration = (
        f"货号:{info.code}|"
        f"出口享惠情况:{PREF_EXPORT}|"
        f"GTIN:{info.gtin or info.sku_fallback}|"
        f"品牌类型:{BRAND_TYPE}|"
        f"用途:{usage}|"
        f"外表面材质:{BAG_SURFACE}|"
        f"品牌（中文或外文名称）:{info.brand_decl}"
    )
    return _row(info, spec="一个", main_component=info.composition or BAG_DEFAULT_COMPOSITION, unit="个",
                hscode=cfg.BAG_HSCODE, category=cfg.BAG_CATEGORY, declaration=declaration,
                uom1="千克", qty1=WEIGHT_KG, uom2="个", qty2=1)


# ---------------------------------------------------------------- 围巾
SCARF_WEAVE = "针织"   # 6117 为针织/钩编配件，申报要素织造方法与税号保持一致


def build_scarf(info: GoodsInfo) -> dict:
    if not info.composition:
        raise SkipGoods("围巾提取不到成分，无法填写申报要素", info)
    declaration = (
        f"织造方法（针织或钩编）:{SCARF_WEAVE}|"
        f"成分含量:{info.composition}|"
        f"品牌（中文或外文名称）:{info.brand_decl}|"
        f"货号:{info.code}|"
        f"其他:"
    )
    return _row(info, spec="一条", main_component=info.composition, unit="条",
                hscode=cfg.SCARF_HSCODE, category=cfg.SCARF_CATEGORY, declaration=declaration)


# ---------------------------------------------------------------- 鞋
SHOES_COMPOSITION = "67% Textile 33% Recycled Polyester"


def build_shoes(info: GoodsInfo) -> dict:
    declaration = (
        f'款式：未过踝|'
        f'鞋面材料：织布|'
        f'鞋底材料：EVA|'
        f'品牌（中文或外文名称）：{info.brand_decl}|'
        f'货号：{info.code}'
    )
    gender = info.gender if info.gender in ("女", "男") else ""
    return _row(info, spec="1双", main_component=SHOES_COMPOSITION, unit="双",
                hscode=cfg.SHOES_HSCODE, category=cfg.SHOES_CATEGORY_BY_GENDER[gender],
                declaration=declaration, uom1="千克", qty1=WEIGHT_KG, uom2="双", qty2=1)


BUILDERS = {
    "服装": build_apparel,
    "裤子": build_trousers,
    "帽子": build_hat,
    "包": build_bag,
    "围巾": build_scarf,
    "鞋": build_shoes,
}


def build_row(info: GoodsInfo) -> dict:
    return BUILDERS[info.category](info)
