# -*- coding: utf-8 -*-
"""品牌层注册表：key → BrandAdapter（key 同时是输出文件名里的品牌段）"""

from cainiao.hscode.brands.barbour import BarbourAdapter
from cainiao.hscode.brands.shoes import ShoesAdapter
from cainiao.hscode.brands.toast import ToastAdapter

ADAPTERS = {a.key: a for a in (ShoesAdapter(), BarbourAdapter(), ToastAdapter())}
