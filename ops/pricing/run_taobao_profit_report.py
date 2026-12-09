# -*- coding: utf-8 -*-
# 淘宝店铺一口价利润率 / 倒挂检查，每个品牌输出一个 Excel（三个 sheet）：
#   1. 利润率        全部商品（按利润率升序，倒挂行标红）
#   2. 倒挂需调价    利润率 ≤ INVERTED_THRESHOLD，附"保本一口价"
#   3. 利润率高于X%  利润率 > HIGH_PROFIT_THRESHOLD
# 每行附带供应商原价/现价/折扣（如 "7折"）和库存。
#
# 到手价（分销商价）= 一口价 × (1 - STORE_DISCOUNT) × (1 - COUPON_RATE) × (1 - TAX_RATE)
# 利润率           = (到手价 - 鲸芽未税价) / 鲸芽未税价
#
# 输入：GEI_SHARED/{品牌}/store_prices/*.xlsx（店铺导出，一个店铺一个文件，多店铺合并到同一个 Excel）
# 修改下面 [运行参数] 后直接运行。

from cfg.paths import DESKTOP_DIR, GEI_EXPORT_BASE
from channels.jingya.check.taobao_profit_report import ProfitParams, run_brand

# ========== 运行参数（按需修改）==========

STORE_DISCOUNT        = 0.14   # 店铺折扣：打 86 折
COUPON_RATE           = 0.02   # 优惠券：1%~2%
TAX_RATE              = 0.10   # 关税
INVERTED_THRESHOLD    = 0.0    # 利润率 ≤ 此值 → 倒挂（可设 0.01 留 1% 缓冲）
HIGH_PROFIT_THRESHOLD = 0.10   # 利润率 > 此值 → 高利润
PRICE_ROUND           = 10     # 保本一口价向上取整到 10 元

OUTPUT_DIR = DESKTOP_DIR / "taobao_profit_report"

# 要处理的品牌（注释掉不需要的）
BRANDS = [
    "geox",
    "camper",
    "clarks",
    "ecco",
    "barbour",
]

# ========== 执行 ==========


def main():
    params = ProfitParams(
        store_discount=STORE_DISCOUNT,
        coupon_rate=COUPON_RATE,
        tax_rate=TAX_RATE,
        inverted_threshold=INVERTED_THRESHOLD,
        high_profit_threshold=HIGH_PROFIT_THRESHOLD,
        price_round=PRICE_ROUND,
    )
    print(f"到手价系数 = {1-STORE_DISCOUNT:.2f} × {1-COUPON_RATE:.2f} × {1-TAX_RATE:.2f} = {params.factor:.4f}"
          f"（一口价至少为未税价的 {1/params.factor:.3f} 倍才不倒挂）")

    results = []
    for brand in BRANDS:
        input_dir = GEI_EXPORT_BASE / brand / "store_prices"
        print(f"\n── {brand.upper()} ── {input_dir}")
        if not input_dir.exists():
            print("  [SKIP] 目录不存在")
            results.append((brand, None, "目录不存在"))
            continue
        try:
            stats = run_brand(brand, input_dir, OUTPUT_DIR, params)
            results.append((brand, stats, None if stats else "无输入文件"))
        except Exception as e:
            import traceback
            traceback.print_exc()
            results.append((brand, None, str(e)))

    print("\n" + "=" * 60)
    for brand, stats, err in results:
        if stats:
            print(f"  ✅ {brand:<8} 商品 {stats['total']:>5} | 倒挂 {stats['inverted']:>4} | "
                  f"高利润 {stats['high']:>4} | DB缺未税价 {stats['no_db']:>3}")
            print(f"     {stats['path']}")
        else:
            print(f"  ⚠  {brand:<8} {err}")


if __name__ == "__main__":
    main()
