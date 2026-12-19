# channels/jingya/pricing/discount_ladder_config.py

from typing import Dict, List, Tuple

# 阶梯：[(实际折扣阈值, 回收比例)]
# 含义：actual_discount >= threshold → 回收 clawback_ratio
DEFAULT_DISCOUNT_LADDER: List[Tuple[float, float]] = [
    (0.80, 0.60),  # >=80% off → 抬到 60% off（价格=0.40o）
    (0.70, 0.52),  # >=70% off → 抬到 52% off（价格=0.48o）
    (0.60, 0.47),  # >=60% off → 抬到 47% off（价格=0.53o）
    (0.50, 0.40),  # >=50% off → 抬到 40% off（价格=0.60o）
    (0.40, 0.30),  # >=40% off → 抬到 30% off（价格=0.70o）
    (0.30, 0.25),  # >=30% off → 抬到 25% off（价格=0.75o）
]


# 实际折扣低于该值，不做回收
DEFAULT_MIN_APPLY_DISCOUNT: float = 0.30

# 防极端 bug 价（可选）
DEFAULT_MAX_REASONABLE_DISCOUNT: float = 0.90

# 品牌级覆盖（保持不变）
BRAND_DISCOUNT_LADDER: Dict[str, List[Tuple[float, float]]] = {
    # Clarks（策略 ladder_wrap_discount_priority，第二个值 = 目标折扣，价格 = o × (1 - 目标折扣)）
    # 阈值留 1% 余量，避免官网 49.9% off 这类四舍五入误差漏掉
    "clarks": [
        (0.49, 0.47),  # 官网 >=50% off → 按 47% off 卖（0.53o）
        (0.39, 0.37),  # 官网 >=40% off → 按 37% off 卖（0.63o）
        (0.29, 0.27),  # 官网 >=30% off → 按 27% off 卖（0.73o）
        (0.19, 0.17),  # 官网 >=20% off → 按 17% off 卖（0.83o）
        # < 20% off → 直接用官网折扣价
    ],
    # ECCO（策略 ladder_wrap_discount_priority）
    # 无折扣 → 原价 × BRAND_DISCOUNT["ecco"]（0.85）；<= 25% off → 直接用官网折扣价
    "ecco": [
        (0.49, 0.37),  # 官网 >=50% off → 按 37% off 卖（0.63o）
        (0.39, 0.30),  # 官网 >=40% off → 按 30% off 卖（0.70o）
        (0.25, 0.25),  # 官网 25%~40% off → 按 25% off 卖（0.75o）；从 25% 起封顶，避免 28% off 比 30% off 卖得更便宜
    ],
    # GEOX（策略 ladder_wrap_discount_priority），阶梯与 ECCO 相同，单独列出方便各自调整
    # 无折扣 → 原价（BRAND_DISCOUNT["geox"]=1.00）；<= 25% off → 直接用官网折扣价
    "geox": [
        (0.49, 0.37),  # 官网 >=50% off → 按 37% off 卖（0.63o）
        (0.39, 0.30),  # 官网 >=40% off → 按 30% off 卖（0.70o）
        (0.25, 0.25),  # 官网 25%~40% off → 按 25% off 卖（0.75o）
    ],
}
# 注意：低于 min_apply 的折扣不会查阶梯，所以要 <= 阶梯最低阈值
BRAND_MIN_APPLY_DISCOUNT: Dict[str, float] = {
    "clarks": 0.19,
    "ecco": 0.25,
    "geox": 0.25,
}
BRAND_MAX_REASONABLE_DISCOUNT: Dict[str, float] = {}

