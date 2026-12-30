# -*- coding: utf-8 -*-
"""
服装品牌 prepare_jingya_listing 顺序执行总入口

用法：
  python ops/run_all_jingya_listing_apparel.py

三个入口互不包含，各跑各的：
  - 鞋类：ops/run_all_jingya_listing.py（clarks / camper / ecco / geox）
  - 服装：本文件（toast / arket / cos / marksandspencer）
  - Barbour：ops/barbour/run_barbour_jingya_listing.py（耗时远超其他品牌，独立虚拟机运行）

ARKET / COS 抓取会弹出真实 Chrome（官网有 Akamai，见 brands/arket/arket_api.py），不能无头运行。

配置：
  修改下方 CONFIG 区域来启用/禁用品牌、调整超时时间、设置重试次数。
  执行引擎（子进程管理 + 看门狗 + 日志）见 ops/_jingya_runner.py。
"""

import sys

from ops._jingya_runner import run_pipeline

# ══════════════════════════════════════════════════════════════════
#  CONFIG — 修改这里来启用/禁用品牌，或调整执行顺序
# ══════════════════════════════════════════════════════════════════

BRANDS_TO_RUN = [
    "toast",
    # "arket",   # 先在数据库执行 brands/arket/database/db_create_sql.sql 建表后再打开
    # "cos",     # 先在数据库执行 brands/cos/database/db_create_sql.sql 建表后再打开
    # "marksandspencer",   # 首次运行前要先清空旧表 marksandspencer_inventory（编码格式已改，否则导入会被编码重叠检查拦下）
]

# 某个品牌失败后是否继续跑后续品牌（True=继续，False=中止）
CONTINUE_ON_FAILURE = True

# 输出静默超过此秒数视为卡死，自动 kill（10 分钟）
SILENCE_TIMEOUT_SEC = 600

# 卡死后自动重试次数（0 = 不重试，直接标记失败）
MAX_RETRIES = 1

# 是否循环执行（True=跑完一轮后等待 LOOP_INTERVAL_SEC 再重新开始，False=只跑一次）
LOOP_ENABLED = False

# 每轮结束后等待多少秒再开始下一轮（默认 2 小时）
LOOP_INTERVAL_SEC = 7200


if __name__ == "__main__":
    sys.exit(run_pipeline(
        title="服装品牌 Jingya Listing 流水线",
        brands_to_run=BRANDS_TO_RUN,
        log_name_prefix="run_all_jingya_apparel",
        continue_on_failure=CONTINUE_ON_FAILURE,
        silence_timeout_sec=SILENCE_TIMEOUT_SEC,
        max_retries=MAX_RETRIES,
        loop_enabled=LOOP_ENABLED,
        loop_interval_sec=LOOP_INTERVAL_SEC,
    ))
