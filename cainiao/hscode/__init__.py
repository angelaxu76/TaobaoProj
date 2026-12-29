# -*- coding: utf-8 -*-
"""
菜鸟海关备案导入 Excel 生成 —— 品牌层 / 类目层 两层结构。

  品牌层 brands/*.py（每个品牌一个，只负责"取数据 + 判断类目"）
      按 货品ID 连库取商品信息 → 统一的 GoodsInfo（货号/英文名/性别/商品类型/成分/GTIN…）
      + 品牌属性：申报要素里的品牌名；原产国在 cainiao/hscode_config.py 的 ORIGIN_BY_BRAND

  类目层 categories.py（与品牌无关，每个类目一个生成函数）
      服装 / 裤子 / 帽子 / 包 / 围巾 / 鞋
      GoodsInfo + cainiao/hscode_config.py（海关编码、商品类目）→ 一行备案数据

  runner.py：读清单 → 品牌层 → 类目层 → 写备案 Excel / 跳过清单，返回给核对（hscode_audit）

新增品牌：在 brands/ 加一个 BrandAdapter 子类并注册到 brands/__init__.py 的 ADAPTERS。
新增类目：在 categories.py 写 build_xxx 并注册到 BUILDERS，必要时在 resolve_category 里加映射；
         海关编码 / 商品类目写到 cainiao/hscode_config.py。
"""
