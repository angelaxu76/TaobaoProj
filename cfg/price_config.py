# cfg/price_config.py
#
# 唯一价格配置入口 —— 所有价格相关参数只在这里修改
#
# 结构：
#   全局参数         → EXCHANGE_RATE, DEFAULT_DELIVERY, DEFAULT_UNTAXED_MARGIN, DEFAULT_RETAIL_MARGIN
#   品牌定价策略     → BRAND_STRATEGY
#   品牌折扣率       → BRAND_DISCOUNT
#   品牌参数覆盖     → BRAND_PRICE_OVERRIDES（不填则用默认值）
#   低价补偿         → LOW_PRICE_BUMPS


# ── 全局参数 ──────────────────────────────────────────────────────────────────
EXCHANGE_RATE          = 9.3    # 英镑 → 人民币，所有品牌共用
DEFAULT_DELIVERY       = 7      # 默认运费（英镑）
DEFAULT_UNTAXED_MARGIN = 1.13   # 未税加成系数（精雅渠道）
DEFAULT_RETAIL_MARGIN  = 1.35   # 零售价加成（淘宝店铺价 = 未税价 × 此系数）


# ── 品牌定价策略 ───────────────────────────────────────────────────────────────
# 决定"用哪个 GBP 价做 base"，策略实现见 channels/jingya/pricing/discount_strategies_v2.py
#
# 可选值：
#   min_price_times_ratio           取 min(原价, 折扣价) × 折扣率（最激进压价）
#   discount_or_original_ratio      折扣价 vs (原价 × 折扣率) 取低（平衡）
#   discount_priority               有折扣价就直接用，否则原价 × 折扣率（尊重官网折扣）
#   original_price                  不看官网折扣，一律原价 × 折扣率
#   ladder_wrap_min_price_times_ratio       阶梯抬价后再走 min_price 策略
#   ladder_wrap_discount_or_original_ratio  阶梯抬价后再走 discount_or_original 策略
#   ladder_wrap_discount_priority           阶梯抬价后再走 discount_priority 策略
#   ladder_depth_ratio              变比例型：折扣越深，品牌折扣率越宽松（阈值见 discount_ladder_config_v2）
BRAND_STRATEGY = {
    # Camper 两套方案，切换时只保留一行：
    #   内部折扣期（折扣不叠加）：min(官网折扣价, 原价×0.75)
    #   全面打折期（阶梯叠加）  ：ladder_depth_ratio，阶梯见下方 BRAND_DEPTH_RATIO_LADDER["camper"]
    # "camper": "discount_or_original_ratio",   # ← 当前：内部折扣期
    "camper": "ladder_depth_ratio",         # ← 全面打折期，改回时取消注释并注释上一行
    # ECCO 两套方案，切换时只保留一行：
    #   原策略  ：有折扣直接用官网折扣价，无折扣 = 原价×0.85
    #   阶梯折扣：无折扣和 <=25% off 同原策略；30% off→按25%，40% off→按30%，50% off→按37%
    #             阶梯见 discount_ladder_config_v2.BRAND_DISCOUNT_LADDER["ecco"]
    # "ecco":   "discount_priority",              # ← 原策略，改回时取消注释并注释下一行
    "ecco":   "ladder_wrap_discount_priority",  # ← 当前：阶梯折扣
    # GEOX 两套方案，切换时只保留一行：
    #   原策略  ：有折扣直接用官网折扣价，无折扣 = 原价
    #   阶梯折扣：无折扣和 <=25% off 同原策略；30% off→按25%，40% off→按30%，50% off→按37%
    #             阶梯见 discount_ladder_config_v2.BRAND_DISCOUNT_LADDER["geox"]
    "geox":   "discount_priority",              # ← 原策略，改回时取消注释并注释下一行
    # "geox":   "ladder_wrap_discount_priority",  # ← 当前：阶梯折扣
    # "clarks": "ladder_wrap_discount_priority",  # 阶梯见 discount_ladder_config_v2.BRAND_DISCOUNT_LADDER["clarks"]

    "clarks": "discount_priority",  

    # 新品牌先按没有折扣定价（官网打折也用原价）；要跟随官网折扣时改成 "discount_priority"
    "birkenstock": "original_price",
    "scarpa":      "original_price",
}


# ── 品牌折扣率 ─────────────────────────────────────────────────────────────────
# base_price 的最终乘数；不配置的品牌默认 1.0（不打折）
BRAND_DISCOUNT = {
    "camper": 0.75,   # ~75折
    "ecco":   0.85,   # ~85折（部分策略下生效）
    "geox":   1.00,
    "clarks": 1.00,
    "birkenstock": 1.00,
    "scarpa": 1.00,
    "barbour": 1.00,
    "toast":  1.00,   # 暂无品牌折扣，按默认价格
    "arket":  1.00,   # 暂无品牌折扣，按默认价格
    "cos":    1.00,   # 暂无品牌折扣，按默认价格
    "marksandspencer": 1.00,   # 暂无品牌折扣，按默认价格
}


# ── 品牌级参数覆盖 ─────────────────────────────────────────────────────────────
# 不填则使用上方 DEFAULT_* 全局默认值
# 可覆盖字段：delivery（运费）、untaxed_margin、retail_margin
BRAND_PRICE_OVERRIDES: dict = {
    # 示例：
    # "ecco": {"delivery": 8, "untaxed_margin": 1.15},
}


# ── ladder_depth_ratio 阶梯配置 ───────────────────────────────────────────────
# 给"变比例型阶梯策略"使用：官网折扣越深，品牌折扣率越高（越接近 1.0，越少额外砍价）
# 格式：[(折扣深度阈值, 品牌折扣率)]，从大到小匹配，命中即停
# 不命中任何阈值（折扣太浅或无折扣）→ 回退到 BRAND_DISCOUNT 中的默认值
DEFAULT_DEPTH_RATIO_LADDER = [
    (0.50, 0.90),   # >= 50% off → 品牌折扣率 0.90
    (0.35, 0.85),   # >= 35% off → 品牌折扣率 0.85
    (0.20, 0.80),   # >= 20% off → 品牌折扣率 0.80
    # < 20% off 或无折扣 → 用 BRAND_DISCOUNT 默认值（如 camper=0.75）
]

# 按品牌覆盖；不填则使用上方 DEFAULT_DEPTH_RATIO_LADDER
# Camper 是目前唯一使用 ladder_depth_ratio 策略的品牌
BRAND_DEPTH_RATIO_LADDER = {
    # 官网常见档位 10/20/30/40/50% off；阈值比整数档低 0.005，避免浮点误差（1-80/100=0.1999...）掉档
    # 右侧 = 最终 base 占原价比例，折扣越深 base 越低（不倒挂），同时我们额外让利越少
    "camper": [
        (0.495, 1.00),  # 50% off → 折扣价 × 1.00 = 原价 × 0.500
        (0.395, 0.95),  # 40% off → 折扣价 × 0.95 = 原价 × 0.570
        (0.295, 0.893), # 30% off → 折扣价 × 0.893 = 原价 × 0.625
        (0.195, 0.838), # 20% off → 折扣价 × 0.838 = 原价 × 0.670
        (0.095, 0.813), # 10% off → 折扣价 × 0.813 = 原价 × 0.732
        # 无折扣 / < 10% off → 回退到 BRAND_DISCOUNT["camper"] = 0.75 → 原价 × 0.750
    ],
}


# ── 低价补偿 ───────────────────────────────────────────────────────────────────
# 格式：[(上限阈值, 补偿金额)]，按顺序匹配，命中即停止
# 含义：base_price < threshold → base_price += bump
LOW_PRICE_BUMPS = [
    (20, 10),   # base < 30 英镑 → +7
    (30, 10),   # base < 30 英镑 → +7
    (40, 8),   # base < 40 英镑 → +5
    (45, 7),   # base < 45 英镑 → +5
    (50, 5),   # base < 50 英镑 → +5
]
