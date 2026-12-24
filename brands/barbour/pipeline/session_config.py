# -*- coding: utf-8 -*-
"""
Barbour 日常流水线（prepare_jingya_listing.py）—— 会话级参数唯一入口。

这里集中了跑一次流水线时最可能临时调整的参数：阶段开关、A/B 阶段供应商
列表、C 阶段供应商组合/定价策略、各类导出路径、日志目录。原来这些参数
分散在 prepare_jingya_listing.py 顶部和
brands/barbour/jingya/allocate_supplier_and_price_config.py 两处，现在
统一改这一个文件即可；后者仍保留同名变量，只是转发导入自这里，用来兼容
其他脚本（allocate_supplier_and_price.py / tool_inspect_supplier.py）已有
的 import 路径，不要在那边改值。

不在这里的参数（有明确架构原因，不要往这里搬）：
  - cfg/brands/barbour.py 里的 BARBOUR["SUPPLIER_DISCOUNT_RULES"]
    —— 各供应商在"落地成本价"计算时的折扣策略/运费。它是 cfg/ 层配置，
       而 cfg/ 不能反过来 import brands/ 下的模块（会导致循环 import），
       所以只能留在原地，跟着 import_supplier_to_db_offers.py 一起改。
  - cfg/settings.py 里的 EXCHANGE_RATE、API_KEYS 等全品牌共用的全局设置。
"""

import os

from config import JINGYA_PRICE_EXPORT_DIR, resolve_shared_path, gei_shared_path

# ══════════════════════════════════════════════════════════════════
#  阶段开关
#
#  多机运行（多台虚拟机共用共享盘上的 publication 目录）：
#    不用再手改下面这些值——在文件末尾的 NODE_PROFILES 里给每台机器配一个
#    节点档案，然后各机器运行对应的入口脚本即可：
#      主机：python -m ops.barbour.run_barbour_jingya_listing_main
#      副机：python -m ops.barbour.run_barbour_jingya_listing_worker
#    （等价于 python -m ops.barbour.run_barbour_jingya_listing --node main / worker）
#    节点档案会覆盖这里的 RUN_* 开关和 A_SUPPLIERS；不指定节点（直接运行
#    run_barbour_jingya_listing.py 或 prepare_jingya_listing.py）时按下面写的值单机全跑。
#    规则：
#    - 第一台：RUN_A_BACKUP=True，先启动，负责备份并清空 publication / repulibcation
#    - 其他机器：RUN_A_BACKUP=False，可同时启动，开抓前自动等第一台清空完成（见 WORKER_WAIT_*）
#    - 只有主机把 RUN_B_IMPORT / RUN_C_INVENTORY / RUN_D_EXPORT 设为 True；
#      主机进入 B 阶段前会先等待 WAIT_SUPPLIERS 里各供货商的 TXT 就绪（见下方 WAIT_*）
# ══════════════════════════════════════════════════════════════════
RUN_A_BACKUP    = True   # 备份并清空 publication / repulibcation（多机时只在第一台设 True；重跑某供货商时设 False）
RUN_A_CRAWL     = True   # A 阶段总开关（False = 跳过整个 A 阶段）
RUN_B_IMPORT    = True   # TXT 导入 products + offers
RUN_C_INVENTORY = True   # 重建 supplier_map + inventory
RUN_D_EXPORT    = True   # 导出库存 / 价格 Excel

# ══════════════════════════════════════════════════════════════════
#  C 阶段：供应商组合策略 / 定价 / 人工干预
#  （原 brands/barbour/jingya/allocate_supplier_and_price_config.py）
# ══════════════════════════════════════════════════════════════════

# 供应商选择 / 定价策略（二选一）：
#   "price_window" —— 策略一（价格窗口）：以最低成本供应商为基准，成本不超过
#                     基准 × (1 + SUPPLIER_PRICE_TOLERANCE_PCT) 的都纳入（最多
#                     SUPPLIER_MAX_SITES 家，受 SUPPLIER_MIN_SIZES_IN_STOCK 门槛约束）。
#   "fill_sizes"   —— 策略二（凑尺码）：从成本最低的供应商开始往上逐家合并库存，
#                     合并后的有货尺码数达到 FILL_SIZES_TARGET 就停止；不能带来
#                     新尺码的供应商直接跳过（避免白白抬高定价）。所有供应商都
#                     合并完仍不够，就用已合并的全部。
#   两种策略都是：库存 = 所选供应商有货尺码的并集，定价 = 所选供应商里成本最高者。
SUPPLIER_STRATEGY = "fill_sizes"

# 策略二参数：合并到多少个有货尺码就停止
FILL_SIZES_TARGET = 4
# 策略二参数：最多合并几家供应商（None = 不限制，直到凑够尺码或供应商用完）
FILL_SIZES_MAX_SITES: int | None = None

# ── 以下三个参数只对策略一 "price_window" 生效 ──
# 价格窗口：以最低有效成本的供应商为基准，成本不超过
# 基准 × (1 + SUPPLIER_PRICE_TOLERANCE_PCT) 的供应商都一并纳入
# （库存取并集，定价取其中成本最高者）。如果窗口内供应商凑出来的
# 有货尺码数仍然很少，也不会为了凑尺码去找窗口外更贵的供应商——
# 价格窗口内选完就停。
SUPPLIER_PRICE_TOLERANCE_PCT = 0.15
# 无论价格窗口内有多少家满足条件，最多合并几家供应商来覆盖库存
SUPPLIER_MAX_SITES = 3
# 初选供应商时，只有"有货尺码数 >= 此值"的供应商才有资格参与价格窗口
# 排序/入选（包括不能作为最低价基准）。例如某商品 A 供应商报价最低但
# 只有 1 个尺码有货，B 供应商价格略高但 5 个尺码有货：设为 2 时 A 会被
# 排除，改以 B（或更多尺码更全的供应商）为基准，避免"价格最低但几乎
# 断货"的供应商单独垄断分配、导致最终库存只剩一两个尺码。
# 设为 1 = 不做尺码数门槛，等价于旧行为（只要有货就有资格）。
# 若价格窗口容忍比例内没有任何供应商达到这个门槛，会自动回退为不设
# 门槛（避免整个商品被强制清零库存），并在运行日志里打印回退计数。
#
# 2026-09-22 基于全量已发布商品（1145 个）模拟对比 1/2/3 三档的结果：
# 门槛=2 用很小的整体成本代价（均价 +1.6%）几乎修复了所有"能修复"的
# 单尺码断货商品（157 -> 80，77 个被修复）；门槛=3 收益递减（80 -> 85，
# 因"筛空则整体回退不设门槛"是全有全无式的，反而对部分商品产生"回退
# 悬崖"副作用，让本来在门槛=2 下已修复的商品又退回单尺码），且成本
# 接近翻倍。因此选定 2 作为默认值。
SUPPLIER_MIN_SIZES_IN_STOCK = 2

# 未税价 -> 淘宝店铺价的折扣系数（1.0 = 不打折）
TAOBAO_STORE_DISCOUNT = 1.0

# 本次运行临时改一下"最低有货尺码数门槛"（不改上面的 SUPPLIER_MIN_SIZES_IN_STOCK
# 默认值）时，在这里填非 None 的整数；留 None 则使用上面的默认值。
C_MIN_SIZES_IN_STOCK: int | None = None

# ══════════════════════════════════════════════════════════════════
#  均码类别（包 / 帽子 / 围巾等）
# ══════════════════════════════════════════════════════════════════
# 均码类别的编码前缀（product_code 前 3 位），同时用于：
#   1) B 阶段导入：这些前缀的 TXT 若尺码为 "No Data"（页面无尺码选择），
#      按 ONESIZE 入库 barbour_products / barbour_offers；
#      其他前缀遇到 "No Data" 仍跳过（多为鞋服断货/抓取失败，不能当均码有货）。
#   2) 发布候选导出：不受 min_sizes（最少有货尺码数）限制，只要有货即可入选。
ONE_SIZE_PREFIXES = [
    "UBA",  # 中性包袋
    "LBA",  # 女士包袋
    "MHA",  # 男士帽子
    "LHA",  # 女士帽子
    "MHO",  # 兜帽
    "USC",  # 中性围巾
    "LSC",  # 女士围巾
    "MAC",  # 男士配饰（围巾、皮带等）
    "UAC",  # 中性配饰（护理套装、蜡油、徽章、圣诞袜等）
    "MGS",  # 男士礼盒（帽子+围巾/手套、袜子礼盒）
    "LGS",  # 女士礼盒（帽子+围巾等）
    "UFA",  # 鞋类配件（靴袋、护理喷雾；绑腿分尺码，只在 TXT 无尺码时才会当均码）
    "DAC",  # 狗狗用品（玩具、牵引绳、狗窝；项圈/胸背带分尺码，同上）
    "MLG",  # 男士钱包、卡包
    "LLG",  # 女士钱包、卡包
    "LAC",  # 女士配饰（雨伞、包挂、发带等；分尺码的同 UFA）
    "UMB",  # 钥匙扣、徽章（不是雨伞）
]

# 发布候选导出沿用同一份名单（兼容旧变量名）
MIN_SIZES_EXEMPT_PREFIXES = ONE_SIZE_PREFIXES

# ══════════════════════════════════════════════════════════════════
#  路径配置
#  共享盘路径统一走 resolve_shared_path()：VM 内用
#  \\vmware-host\Shared Folders\...，本地运行访问不到时自动切到 E:\shared\...
# ══════════════════════════════════════════════════════════════════
# 人工干预清单（两个独立文件，都按"渠道商品ID"整组生效，文件不存在时自动忽略）：
#   手动库存 MANUAL_STOCK_XLSX —— 列：渠道商品ID / 供货商
#     只填 ID       → 导出鲸芽库存时跳过（库存在鲸芽端手动维护）
#     ID + 供货商   → 该 ID 下所有颜色只用这个供货商的库存，正常导出
#   手动价格 MANUAL_PRICE_XLSX —— 列：渠道商品ID / source_price_gbp / discount_price_gbp
#     填了价格      → 按 discount_price_gbp（空则 source_price_gbp）定价，覆盖自动价
#     价格留空      → 导出鲸芽/淘宝价格时跳过（沿用平台上已设好的价格）
MANUAL_STOCK_XLSX    = resolve_shared_path(r"\\vmware-host\Shared Folders\shared\barbour\barbour_manual_stock.xlsx")
MANUAL_PRICE_XLSX    = resolve_shared_path(r"\\vmware-host\Shared Folders\shared\barbour\barbour_manual_price.xlsx")
STOCK_EXPORT_DIR     = resolve_shared_path(r"\\vmware-host\Shared Folders\VMShared\input")
PRICE_EXPORT_DIR     = JINGYA_PRICE_EXPORT_DIR  # 所有品牌共用 VMShared\input_price（见 cfg/paths.py）

# ── D 阶段：淘宝店铺价格导出 ──────────────────────────────────────
# 淘宝店铺导出的 Excel 所在文件夹：所有品牌统一目录，文件名 <店铺>_barbour.xlsx
# （统一目录里没有 barbour 文件时自动回退旧的 barbour\store_prices）
from config import STORE_PRICES_DIR
STORE_PRICE_INPUT_DIR  = str(STORE_PRICES_DIR)
# 生成的店铺价格导入表保存位置
STORE_PRICE_OUTPUT_DIR = resolve_shared_path(r"\\vmware-host\Shared Folders\VMShared\barbour\store_prices")

# ── 日志目录（留空则不写文件日志）────────────────────────────────
LOG_DIR = r"D:\TB\Logs\barbour"

# ══════════════════════════════════════════════════════════════════
#  A 阶段：每个供应商独立控制 get_links / fetch_info
#  get_links：True = 重新爬取链接列表；False = 沿用上次已保存的链接
#  fetch_info：True = 抓取商品详情并写 TXT；False = 跳过（保留上次的 TXT）
# ══════════════════════════════════════════════════════════════════
A_SUPPLIERS = {
    #  supplier             get_links  fetch_info
    "barbour":           (  True,      True  ),
    "outdoorandcountry": (  True,     True ),
    "allweathers":       (  True,     True ),
    "terraces":          (  True,     True ),
    "philipmorris":      (  True,     True ),
    "cho":               (  True,     True ),
    "magrigg":           (  True,     True ),
    "williampowell":     (  True,     True ),
    "samturner":         (  True,     True ),
    "stewardsons":       (  True,     True ),
    # "very":            (  False,     False ),
    # houseoffraser 单次运行需 4-6 小时，太耗时，暂时屏蔽
    # "houseoffraser":   (  True,     True ),
}

# 完整供货商名单（在下方 NODE_PROFILES 覆盖 A_SUPPLIERS 之前保存）。
# 不在这里、也不在 B_SUPPLIERS 里的供货商（例如被注释掉的 houseoffraser）视为已停用，
# B 阶段会删除它们在 barbour_offers 里的残留数据（见 PURGE_STALE_OFFERS）。
ALL_SUPPLIERS = tuple(A_SUPPLIERS)

# ══════════════════════════════════════════════════════════════════
#  B 阶段：要导入的供应商列表
# ══════════════════════════════════════════════════════════════════
B_SUPPLIERS = [
    "barbour",
    "outdoorandcountry",
    "allweathers",
    "terraces",
    "philipmorris",
    "cho",
    "magrigg",
    "williampowell",
    "samturner",
    "stewardsons",
    # "very",
    # houseoffraser 已在 A 阶段屏蔽，不再重复导入
    # "houseoffraser",
]

# B 阶段并发线程数：每个供应商内部会各自新建一条独立数据库连接
# （products 按 product_code+size UPSERT，offers 按 site_name+offer_url+size
#  UPSERT，不同供应商不会写同一行），因此可以安全并行。默认等于供应商数量，
# 超过供应商数量没有意义；如需限制数据库并发连接数可调小。
B_IMPORT_MAX_WORKERS = len(B_SUPPLIERS)

# B 阶段导入完成后，删除"本轮没有导入"的供货商在 barbour_offers 里的旧数据，
# 不再保留上一轮的 offers（避免停用/抓取失败的供货商用过期库存参与 C 阶段分配）：
#   - 在 B_SUPPLIERS 里、但本轮 TXT 未就绪 / A 阶段抓取失败而被跳过的供货商
#   - 已停用的供货商：既不在 A_SUPPLIERS 也不在 B_SUPPLIERS（例如注释掉的 houseoffraser）
# 只在 A_SUPPLIERS 里、被临时从 B_SUPPLIERS 拿掉的供货商不删（方便只重导部分供货商）。
# 某供货商被删后对应商品库存会变 0，修好后重新跑一次流水线即可恢复。
# False = 旧行为（保留上一轮 offers）。
PURGE_STALE_OFFERS = True

# ══════════════════════════════════════════════════════════════════
#  多机协作：清空保护 + 主机等待各供货商 TXT 就绪
# ══════════════════════════════════════════════════════════════════
# 清空保护：RUN_A_BACKUP=True 时，如果共享盘上任一供货商 TXT 目录在最近
# 这么多分钟内有文件写入（说明别的机器正在抓），拒绝清空并中止本机运行。
BACKUP_GUARD_MINUTES = 10

# 副机等待主机清空：多机模式（指定了节点）且 RUN_A_BACKUP=False 的机器，开抓前
# 先轮询 _ROUND_STARTED.json，等主机备份清空完成后再开始，副机可以和主机同时启动。
#   WORKER_WAIT_ROUND_MAX_AGE_MINUTES：副机启动前这么多分钟内写入的清空标记都算"本轮"
#     （主机比副机早启动、已经清空完的情况会立即通过；更早的视为上一轮，继续等）。
#   WORKER_WAIT_ROUND_TIMEOUT_MINUTES：等这么久主机还没清空，副机中止（不抓，避免被清掉）。
WORKER_WAIT_FOR_ROUND_START       = True
WORKER_WAIT_ROUND_MAX_AGE_MINUTES = 180
WORKER_WAIT_ROUND_TIMEOUT_MINUTES = 240
WORKER_WAIT_ROUND_POLL_SEC        = 30

# 主机在 B 阶段前是否等待各供货商 TXT 就绪（只在 RUN_B_IMPORT=True 时生效）。
# 单机全跑时也可以保持 True：A 阶段刚跑完，文件都已就绪，会立即通过。
WAIT_FOR_SUPPLIERS = True

# 要等待的供货商（None = B_SUPPLIERS 全部）。
# 未就绪的供货商在 B 阶段被跳过；PURGE_STALE_OFFERS=True 时其上一轮 offers 会被删除，
# 对应商品库存变 0，修好后重跑即可。
WAIT_SUPPLIERS: list[str] | None = None

# 就绪条件（同时满足）：
#   1) TXT 数量 >= 门槛（按供货商单独设，未列出的用默认值）
#   2) 文件是本轮生成的（晚于本轮清空时间；本轮没人清空时，取最近 WAIT_MAX_AGE_HOURS 小时内）
#   3) 抓取机器已写完成标记 _DONE.json，或者连续 WAIT_STABLE_MINUTES 分钟文件数量/大小无变化
WAIT_MIN_TXT_DEFAULT = 100
WAIT_MIN_TXT: dict[str, int] = {
    # "barbour":           300,
    # "outdoorandcountry": 300,
}
# 无完成标记时的兜底稳定时间。须大于 ops/barbour/run_barbour_jingya_listing.py 的
# SILENCE_TIMEOUT_SEC（20 分钟）：抓取卡死时文件也"无变化"，看门狗要 20 分钟后才 kill，
# 太短会把抓了一半的 TXT 当成就绪导入（B 阶段 clear_first 会清掉缺失部分的库存）。
# 正常完成的供货商都有 _DONE.json，不受这个值影响，立即就绪。
WAIT_STABLE_MINUTES  = 30
WAIT_POLL_SEC        = 60
WAIT_TIMEOUT_MINUTES = 360   # 超时后跳过未就绪的供货商，用已就绪的继续跑 B/C/D
WAIT_MAX_AGE_HOURS   = 20

# ══════════════════════════════════════════════════════════════════
#  多机节点档案：每台虚拟机一个档案，入口脚本通过环境变量 BARBOUR_NODE 选择
#
#  "a_suppliers"：本机负责抓取的供货商（get_links / fetch_info 开关沿用上方
#                 A_SUPPLIERS 表里的值；不在列表里的供货商本机不抓）。
#  其余键覆盖同名 RUN_* 开关，没写的沿用上方的值。
#  所有档案的 a_suppliers 合起来应覆盖 A_SUPPLIERS 全部供货商，且不要重复。
#  增加第三台机器：加一个档案，再复制一份 ops/barbour/run_barbour_jingya_listing_worker.py
#  把 NODE 改成新名字即可。
# ══════════════════════════════════════════════════════════════════
NODE_PROFILES: dict[str, dict] = {
    # 主机：先启动，清空 publication，抓一部分供货商，等全部 TXT 就绪后跑 B/C/D
    "main": {
        "RUN_A_BACKUP":    True,
        "RUN_A_CRAWL":     True,
        "RUN_B_IMPORT":    True,
        "RUN_C_INVENTORY": True,
        "RUN_D_EXPORT":    True,
        "a_suppliers": ["barbour",  "philipmorris", "allweathers", "terraces"],
    },
    # 副机：可与主机同时启动，自动等主机清空完成后再抓自己那部分供货商
    "worker": {
        "RUN_A_BACKUP":    False,
        "RUN_A_CRAWL":     True,
        "RUN_B_IMPORT":    False,
        "RUN_C_INVENTORY": False,
        "RUN_D_EXPORT":    False,
        "a_suppliers": ["outdoorandcountry","cho", "magrigg", "williampowell", "samturner", "stewardsons"],
    },
}

_RUN_FLAGS = ("RUN_A_BACKUP", "RUN_A_CRAWL", "RUN_B_IMPORT", "RUN_C_INVENTORY", "RUN_D_EXPORT")

NODE_NAME = os.environ.get("BARBOUR_NODE", "").strip() or None

if NODE_NAME:
    if NODE_NAME not in NODE_PROFILES:
        raise ValueError(f"未知节点 BARBOUR_NODE={NODE_NAME!r}，可选：{list(NODE_PROFILES)}")
    _profile = NODE_PROFILES[NODE_NAME]
    _unknown = [k for k in _profile if k not in _RUN_FLAGS and k != "a_suppliers"]
    if _unknown:
        raise ValueError(f"节点 {NODE_NAME!r} 含未知配置项：{_unknown}")
    for _flag in _RUN_FLAGS:
        if _flag in _profile:
            globals()[_flag] = _profile[_flag]
    if "a_suppliers" in _profile:
        _missing = [s for s in _profile["a_suppliers"] if s not in A_SUPPLIERS]
        if _missing:
            raise ValueError(f"节点 {NODE_NAME!r} 的 a_suppliers 不在 A_SUPPLIERS 中：{_missing}")
        A_SUPPLIERS = {s: A_SUPPLIERS[s] for s in _profile["a_suppliers"]}
