# -*- coding: utf-8 -*-
"""品牌层基类：每个品牌实现 load_goods（取数据 + 判断商品类型），并声明品牌属性。"""

from cainiao.hscode.goods import GoodsInfo
from cainiao.hscode_config import origin_for


class BrandAdapter:
    key: str = ""                 # 输出文件名 / 日志名：备案导入_{key}_时间.xlsx
    label: str = ""               # 打印 / 异常清单里的环节名："生成 {label} 备案"
    brands: set[str] = set()      # 清单 brand 列接受的值（小写）
    star_header: bool = True      # 表头是否带 * 前缀（鞋类沿用旧导入模板，不带 *）

    def load_goods(self, brand: str, goods_id: str, order_name: str = "", order_sku: str = "") -> GoodsInfo:
        """按货品ID取商品信息。取不到货号等致命问题 raise ValueError。"""
        raise NotImplementedError

    def origin(self, brand: str, category: str) -> str:
        """原产国，配置见 cainiao/hscode_config.py 的 ORIGIN_BY_BRAND"""
        return origin_for(brand, category)

    def brand_decl(self, brand: str, category: str) -> str:
        """申报要素里的品牌名"""
        return brand
