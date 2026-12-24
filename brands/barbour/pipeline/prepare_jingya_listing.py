# -*- coding: utf-8 -*-
"""
Barbour 日常运营流水线（单一入口）

对应操作步骤：
  1. [A] 抓取各供货商商品数据 → TXT 文件
  2. [B] TXT 导入 barbour_products + barbour_offers
  ── 此处人工操作：在鲸芽发布新商品，并更新本地鲸芽 Excel ──
  3. [C] 重建 barbour_inventory + 供应商组合/价格/库存分配（allocate_and_sync，每次全量重算）
  4. [D] 导出库存/价格 Excel → 用于批量更新鲸芽

使用方式：
  - 修改下方 ══ CONFIG ══ 区域的开关 / 路径，然后直接运行此脚本。
  - 如果本次跳过某个阶段（例如 A 已跑过），将对应 RUN_* 设为 False 即可。
"""

import logging
import os
import sys
import tempfile
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

# ══════════════════════════════════════════════════════════════════
#  CONFIG — 按需修改
#
#  参数索引（想改什么参数，去哪个文件）：
#    - brands/barbour/pipeline/session_config.py
#      —— 阶段开关 RUN_*、A/B 阶段供应商列表、C 阶段供应商/定价策略
#         （价格容忍比例 SUPPLIER_PRICE_TOLERANCE_PCT、最多合并几家供应商
#         SUPPLIER_MAX_SITES、淘宝店铺折扣 TAOBAO_STORE_DISCOUNT）、手动库存/
#         手动价格清单路径 MANUAL_STOCK_XLSX / MANUAL_PRICE_XLSX、各类导出路径、日志目录。
#      —— 每次跑流水线最常改的参数，都集中在这一个文件里。
#    - cfg/brands/barbour.py 里的 BARBOUR["SUPPLIER_DISCOUNT_RULES"]
#      —— 各供应商在"落地成本价"计算时的折扣策略/运费（影响 B 阶段导入
#         offers 时算出的 sale_price_gbp，进而影响 C 阶段选供应商的排序）。
#         留在 cfg/ 里是因为 cfg/ 层不能反过来 import brands/ 下的模块。
#    - cfg/settings.py
#      —— 汇率 EXCHANGE_RATE、API_KEYS 等全品牌共用的全局设置。
# ══════════════════════════════════════════════════════════════════

from brands.barbour.pipeline.session_config import (
    # 阶段开关
    RUN_A_BACKUP,
    RUN_A_CRAWL,
    RUN_B_IMPORT,
    RUN_C_INVENTORY,
    RUN_D_EXPORT,
    # C 阶段
    C_MIN_SIZES_IN_STOCK,
    # 路径配置
    MANUAL_STOCK_XLSX,
    MANUAL_PRICE_XLSX,
    STOCK_EXPORT_DIR,
    PRICE_EXPORT_DIR,
    STORE_PRICE_INPUT_DIR,
    STORE_PRICE_OUTPUT_DIR,
    LOG_DIR,
    # A 阶段
    A_SUPPLIERS,
    # B 阶段
    B_SUPPLIERS,
    B_IMPORT_MAX_WORKERS,
    PURGE_STALE_OFFERS,
    ALL_SUPPLIERS,
    # 多机协作
    BACKUP_GUARD_MINUTES,
    WORKER_WAIT_FOR_ROUND_START,
    WORKER_WAIT_ROUND_MAX_AGE_MINUTES,
    WORKER_WAIT_ROUND_TIMEOUT_MINUTES,
    WORKER_WAIT_ROUND_POLL_SEC,
    WAIT_FOR_SUPPLIERS,
    WAIT_SUPPLIERS,
    WAIT_MIN_TXT_DEFAULT,
    WAIT_MIN_TXT,
    WAIT_STABLE_MINUTES,
    WAIT_POLL_SEC,
    WAIT_TIMEOUT_MINUTES,
    WAIT_MAX_AGE_HOURS,
    # 多机节点档案
    NODE_NAME,
)

# ══════════════════════════════════════════════════════════════════
#  日志：同时写 console + 文件
# ══════════════════════════════════════════════════════════════════

class _Tee:
    """将 stdout 的 print() 同时写到控制台和日志文件。"""
    def __init__(self, *streams):
        self._streams = streams

    def write(self, data):
        for s in self._streams:
            s.write(data)

    def flush(self):
        for s in self._streams:
            s.flush()

    @property
    def encoding(self):
        return self._streams[0].encoding

    def fileno(self):
        return self._streams[0].fileno()

    def reconfigure(self, **kwargs):
        for s in self._streams:
            if hasattr(s, "reconfigure"):
                s.reconfigure(**kwargs)


def _cleanup_old_logs(log_dir: Path, keep: int = 10) -> None:
    """删除多余的旧日志，只保留最新的 keep 个文件。"""
    logs = sorted(
        log_dir.glob("barbour_pipeline_*.log"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in logs[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def _setup_file_log() -> str | None:
    """
    在 LOG_DIR 下创建带时间戳的日志文件，同时捕获：
      - logging.* （来自 base_fetcher / fetch_info 模块）
      - print()   （来自本 pipeline 脚本）
    返回日志文件路径字符串，若未配置则返回 None。
    """
    if not LOG_DIR:
        return None

    log_dir = Path(LOG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)

    # 清理旧日志，只保留最新 10 个
    _cleanup_old_logs(log_dir, keep=10)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = log_dir / f"barbour_pipeline_{ts}.log"

    # ── 1. root logger → 文件（单文件最大 50 MB，轮转保留 3 个）──
    fh = RotatingFileHandler(
        log_path, maxBytes=50 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    fh.setLevel(logging.INFO)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    ))
    logging.getLogger().setLevel(logging.INFO)
    logging.getLogger().addHandler(fh)

    # ── 2. stdout Tee → 文件（捕获本脚本的 print() 调用）────────
    log_file = open(log_path, "a", encoding="utf-8", buffering=1)
    sys.stdout = _Tee(sys.__stdout__, log_file)

    print(f"📄 日志文件：{log_path}", flush=True)
    return str(log_path)


# ══════════════════════════════════════════════════════════════════
#  工具：计时 + 步骤打印
# ══════════════════════════════════════════════════════════════════

def _banner(text: str):
    print(f"\n{'═'*60}")
    print(f"  {text}")
    print(f"{'═'*60}")

def _step(text: str):
    print(f"\n>>> {text}")

def _ok(text: str, elapsed: float):
    print(f"✅ {text}  ({elapsed:.1f}s)")

def _skip(text: str):
    print(f"⏭  跳过：{text}")

def _fail(step: str, exc: Exception):
    print(f"\n{'!'*60}")
    print(f"❌ [{step}] 失败，错误信息：")
    print(f"   {type(exc).__name__}: {exc}")
    print(f"{'!'*60}")
    raise SystemExit(f"流程中断于 [{step}]，请检查上方错误后重新运行。")


# ══════════════════════════════════════════════════════════════════
#  阶段 A：抓取供货商数据
# ══════════════════════════════════════════════════════════════════

def run_a_crawl():
    _banner("阶段 A：抓取供货商商品数据")

    from config import BARBOUR
    from common.maintenance.backup_and_clear import backup_and_clear_brand_dirs
    from brands.barbour.pipeline import multi_node
    pub_base = BARBOUR["PUBLICATION_BASE"]

    # 外层 runner 重试（第 2 次及以后）时：第一次尝试已经清空过 publication，
    # 不能再清空（会把本机和其它机器本轮已抓好的 TXT 清掉，且其它机器正在写时
    # 会被 backup-guard 拦下），并跳过本轮已完成的供货商，只续跑没完成的
    attempt = int(os.environ.get("JINGYA_RUN_ATTEMPT", "1") or 1)
    first_ts = float(os.environ.get("JINGYA_FIRST_ATTEMPT_TS", "0") or 0)
    resume = attempt > 1 and first_ts > 0 and multi_node.round_started_after(pub_base, first_ts)
    if resume:
        print(f"\n🔁 第 {attempt} 次尝试：续跑模式，不再备份清空，跳过本轮已完成的供货商")

    if RUN_A_BACKUP and not resume:
        _step("备份并清空 publication / repulibcation 目录")
        try:
            multi_node.assert_no_active_crawl(pub_base, BACKUP_GUARD_MINUTES)
        except Exception as e:
            _fail("A-backup-guard", e)
        backup_and_clear_brand_dirs(BARBOUR)
        multi_node.mark_round_started(pub_base)
    elif resume:
        _skip("备份/清空（续跑模式，第一次尝试已清空）")
    elif NODE_NAME and WORKER_WAIT_FOR_ROUND_START:
        # 多机副机：等主机备份清空完成再开抓，否则本机抓的 TXT 会被主机清掉
        _step("等待主机备份并清空 publication")
        ok = multi_node.wait_for_round_start(
            pub_base,
            max_age_minutes=WORKER_WAIT_ROUND_MAX_AGE_MINUTES,
            poll_sec=WORKER_WAIT_ROUND_POLL_SEC,
            timeout_minutes=WORKER_WAIT_ROUND_TIMEOUT_MINUTES,
            ref_ts=first_ts or None,
        )
        if not ok:
            _fail("A-wait-round", RuntimeError(
                f"等待 {WORKER_WAIT_ROUND_TIMEOUT_MINUTES} 分钟主机仍未清空 publication，"
                f"本机不抓取（请确认主机已启动）"))
    else:
        _skip("备份/清空（RUN_A_BACKUP=False）")

    from brands.barbour.supplier.barbour_get_links        import barbour_get_links
    from brands.barbour.supplier.barbour_fetch_info       import barbour_fetch_info
    from brands.barbour.supplier.outdoorandcountry_get_links  import outdoorandcountry_fetch_and_save_links
    from brands.barbour.supplier.outdoorandcountry_fetch_info import outdoorandcountry_fetch_info
    from brands.barbour.supplier.allweathers_get_links    import allweathers_get_links
    from brands.barbour.supplier.allweathers_fetch_info   import allweathers_fetch_info
    from brands.barbour.supplier.terraces_get_links       import collect_terraces_links
    from brands.barbour.supplier.terraces_fetch_info      import terraces_fetch_info
    from brands.barbour.supplier.philipmorrisdirect_get_links  import philipmorris_get_links
    from brands.barbour.supplier.philipmorrisdirect_fetch_info_v2 import philipmorris_fetch_info
    from brands.barbour.supplier.cho_get_links            import cho_get_links
    from brands.barbour.supplier.cho_fetch_info           import cho_fetch_info
    from brands.barbour.supplier.magrigg_get_links        import magrigg_get_links
    from brands.barbour.supplier.magrigg_fetch_info       import magrigg_fetch_info
    from brands.barbour.supplier.williampowell_get_links  import williampowell_get_links
    from brands.barbour.supplier.williampowell_fetch_info import williampowell_fetch_info
    from brands.barbour.supplier.samturner_get_links       import samturner_get_links
    from brands.barbour.supplier.samturner_fetch_info      import samturner_fetch_info
    from brands.barbour.supplier.stewardsons_get_links     import stewardsons_get_links
    from brands.barbour.supplier.stewardsons_fetch_info    import stewardsons_fetch_info
    # houseoffraser 单次运行需 4-6 小时，太耗时，暂时屏蔽（保留 import 供随时恢复）
    # from brands.barbour.supplier.houseoffraser_get_links  import houseoffraser_get_links
    # from brands.barbour.supplier.houseoffraser_fetch_info import houseoffraser_fetch_info

    _FETCH_MAP = {
        "barbour":           (barbour_get_links,                  lambda: barbour_fetch_info()),
        "outdoorandcountry": (outdoorandcountry_fetch_and_save_links, lambda: outdoorandcountry_fetch_info(max_workers=1)),
        "allweathers":       (allweathers_get_links,              lambda: allweathers_fetch_info(7)),
        "terraces":          (collect_terraces_links,             lambda: terraces_fetch_info(max_workers=7)),
        "philipmorris":      (philipmorris_get_links,             lambda: philipmorris_fetch_info(max_workers=3)),
        "cho":               (cho_get_links,                      lambda: cho_fetch_info(max_workers=7)),
        "magrigg":           (magrigg_get_links,                  lambda: magrigg_fetch_info(max_workers=7)),
        "williampowell":     (williampowell_get_links,             lambda: williampowell_fetch_info(max_workers=7)),
        "samturner":         (samturner_get_links,                 lambda: samturner_fetch_info(max_workers=7)),
        "stewardsons":       (stewardsons_get_links,               lambda: stewardsons_fetch_info(max_workers=4)),
        # "houseoffraser":   (houseoffraser_get_links,            lambda: houseoffraser_fetch_info(max_workers=7, headless=False)),
    }

    # 这些供货商的 TXT 里混有非 Barbour 编码文件，抓完后移到 TXT.bk
    from brands.barbour.tools.move_non_barbour_files import move_non_barbour_files
    _FILTER_SUPPLIERS = ["cho", "philipmorris", "terraces", "magrigg", "williampowell", "samturner", "stewardsons"]

    # 单个供货商失败不中断整个 A 阶段：写 _FAILED.json 让主机跳过它，继续跑其余供货商
    failed_suppliers: dict[str, str] = {}

    def _supplier_fail(step: str, supplier: str, exc: Exception):
        print(f"\n{'!'*60}")
        print(f"❌ [{step}] 失败，错误信息：")
        print(f"   {type(exc).__name__}: {exc}")
        print(f"   → 已标记 {supplier} 失败，继续下一个供货商")
        print(f"{'!'*60}", flush=True)
        multi_node.mark_supplier_failed(pub_base, supplier, exc)
        failed_suppliers[supplier] = f"{step}: {type(exc).__name__}: {exc}"

    for supplier, (do_get_links, do_fetch_info) in A_SUPPLIERS.items():
        if not do_get_links and not do_fetch_info:
            _skip(f"[{supplier}] get_links + fetch_info（均已关闭）")
            continue

        if supplier not in _FETCH_MAP:
            print(f"⚠️  未知供应商，跳过：{supplier}")
            continue

        if resume and multi_node.supplier_done_this_round(pub_base, supplier):
            _skip(f"[{supplier}] 本轮已完成（续跑模式）")
            continue

        get_links_fn, fetch_fn = _FETCH_MAP[supplier]

        if do_get_links:
            _step(f"[{supplier}] 获取商品链接")
            t = time.time()
            try:
                get_links_fn()
                _ok(f"{supplier} 链接获取完成", time.time() - t)
            except Exception as e:
                multi_node.clear_supplier_markers(pub_base, supplier)
                _supplier_fail(f"A-get_links-{supplier}", supplier, e)
                continue   # 没有新链接，不跑 fetch_info
        else:
            _skip(f"[{supplier}] get_links（沿用上次链接）")

        if do_fetch_info:
            _step(f"[{supplier}] 抓取商品详情 → TXT")
            multi_node.clear_supplier_markers(pub_base, supplier)
            txt_dir = Path(BARBOUR["TXT_DIRS"][supplier])
            t = time.time()
            try:
                fetch_fn()
                # 过滤放在写完成标记之前：主机看到 _DONE.json 时文件数量已是最终值
                if supplier in _FILTER_SUPPLIERS:
                    move_non_barbour_files(str(txt_dir), str(txt_dir.with_name("TXT.bk")))
            except Exception as e:
                _supplier_fail(f"A-fetch_info-{supplier}", supplier, e)
                continue
            n = multi_node.mark_supplier_done(pub_base, supplier, txt_dir)
            _ok(f"{supplier} 详情抓取完成，{n} 个 TXT", time.time() - t)
        else:
            _skip(f"[{supplier}] fetch_info（保留上次 TXT）")

    if failed_suppliers:
        print(f"\n⚠️  A 阶段有 {len(failed_suppliers)} 个供货商失败（已写 _FAILED.json，主机 B 阶段会跳过）：")
        for s, err in failed_suppliers.items():
            print(f"   - {s}: {err}")


# ══════════════════════════════════════════════════════════════════
#  阶段 B：TXT 导入数据库
# ══════════════════════════════════════════════════════════════════

def _run_b_stage_parallel(stage_name: str, label: str, fn, suppliers=B_SUPPLIERS, max_workers=B_IMPORT_MAX_WORKERS):
    """
    并行跑某个 B 阶段子步骤（products 导入 / offers 导入）。
    每个 supplier 各自持有独立 DB 连接，互不干扰，因此用线程池并行即可。
    任一 supplier 失败不会打断其它 supplier，全部跑完后统一汇报错误。
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    t0 = time.time()
    errors: dict[str, Exception] = {}
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as ex:
        futures = {ex.submit(fn, supplier): supplier for supplier in suppliers}
        for fut in as_completed(futures):
            supplier = futures[fut]
            try:
                fut.result()
                print(f"   ✅ [{supplier}] {label} 完成")
            except Exception as e:
                errors[supplier] = e
                print(f"   ❌ [{supplier}] {label} 失败：{type(e).__name__}: {e}")

    if errors:
        failed = ", ".join(errors)
        _fail(stage_name, RuntimeError(f"以下供应商失败：{failed}"))
    _ok(f"{label}（全部 {len(suppliers)} 个供应商，{max_workers} 线程并行）", time.time() - t0)


def _wait_for_suppliers() -> list[str]:
    """
    等待各供货商 TXT 就绪（多机抓取时其他机器可能还在跑）。返回可以导入的供货商。
    未就绪 / 抓取失败的供货商被跳过：B 阶段不导入（B 阶段 clear_first=True，导入半截
    TXT 会把该供货商的库存大面积清零）；PURGE_STALE_OFFERS=True 时其上一轮 offers 会被
    删除（见 _purge_stale_offers），修好后重跑即可恢复。
    """
    from config import BARBOUR
    from brands.barbour.pipeline.multi_node import wait_for_suppliers

    targets = [s for s in (WAIT_SUPPLIERS or B_SUPPLIERS) if s in B_SUPPLIERS]
    _banner(f"等待各供货商 TXT 就绪（{len(targets)} 个供货商）")
    t = time.time()
    ready = wait_for_suppliers(
        publication_base=BARBOUR["PUBLICATION_BASE"],
        txt_dirs=BARBOUR["TXT_DIRS"],
        suppliers=targets,
        min_txt=WAIT_MIN_TXT,
        min_txt_default=WAIT_MIN_TXT_DEFAULT,
        stable_minutes=WAIT_STABLE_MINUTES,
        poll_sec=WAIT_POLL_SEC,
        timeout_minutes=WAIT_TIMEOUT_MINUTES,
        max_age_hours=WAIT_MAX_AGE_HOURS,
    )
    # 不在等待名单里的 B_SUPPLIERS 照常导入
    result = [s for s in B_SUPPLIERS if s in ready or s not in targets]
    skipped = [s for s in B_SUPPLIERS if s not in result]
    if skipped:
        note = "上一轮 offers 将被删除，对应库存变 0" if PURGE_STALE_OFFERS else "数据库保留上一轮数据"
        print(f"\n⚠️  以下供货商未就绪，本轮 B 阶段跳过（{note}）：{', '.join(skipped)}")
    _ok(f"等待结束，{len(result)} 个供货商进入 B 阶段", time.time() - t)
    return result


def run_b_import(suppliers: list[str] = B_SUPPLIERS):
    _banner("阶段 B：TXT 导入 barbour_products + barbour_offers")
    workers = max(1, min(B_IMPORT_MAX_WORKERS, len(suppliers)))

    from brands.barbour.common.import_txt_to_products_v2 import batch_import_txt_to_barbour_product
    from brands.barbour.common.import_supplier_to_db_offers import import_txt_for_supplier

    _step(f"导入商品基础信息 → barbour_products（{workers} 线程并行）")
    _run_b_stage_parallel("B-products", "→ products", batch_import_txt_to_barbour_product, suppliers, workers)

    # clear_first=True：先删除该 supplier 的所有旧 offer 行，再从 TXT 重建，
    # 彻底避免"TXT 无此商品但 DB 仍有旧数据"导致的库存残留问题。
    _step(f"导入供应商库存/价格 → barbour_offers（先清空再导入，确保与 TXT 完全一致；{workers} 线程并行）")
    _run_b_stage_parallel(
        "B-offers", "→ offers",
        lambda supplier: import_txt_for_supplier(supplier, dryrun=False, full_sweep=True, clear_first=True),
        suppliers, workers,
    )

    if PURGE_STALE_OFFERS:
        _purge_stale_offers(suppliers)
    else:
        _skip("删除未导入供货商的旧 offers（PURGE_STALE_OFFERS=False）")


def _purge_stale_offers(imported: list[str]):
    """
    删除本轮没有导入的供货商在 barbour_offers 里的旧数据（规则见 session_config.PURGE_STALE_OFFERS）：
      - B_SUPPLIERS 里本轮被跳过的（TXT 未就绪 / 抓取失败）
      - 已停用的：既不在 ALL_SUPPLIERS 也不在 B_SUPPLIERS
    """
    from brands.barbour.core.site_utils import canonical_site
    from brands.barbour.common.import_supplier_to_db_offers import get_connection

    def canon(s: str) -> str:
        return canonical_site(s) or s

    imported_set = {canon(s) for s in imported}
    b_set = {canon(s) for s in B_SUPPLIERS}
    known = b_set | {canon(s) for s in ALL_SUPPLIERS}

    _step("删除本轮未导入供货商的旧 offers（不保留上一轮数据）")
    t = time.time()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT site_name, COUNT(*) FROM barbour_offers GROUP BY site_name")
            db_sites = dict(cur.fetchall())
            to_purge = [
                s for s in db_sites
                if canon(s) not in imported_set and (canon(s) in b_set or canon(s) not in known)
            ]
            if not to_purge:
                _ok("没有需要删除的旧 offers", time.time() - t)
                return
            cur.execute("DELETE FROM barbour_offers WHERE site_name = ANY(%s)", (to_purge,))
        conn.commit()
    finally:
        conn.close()
    for s in to_purge:
        reason = "本轮未就绪/抓取失败" if canon(s) in b_set else "已停用"
        print(f"   🗑️  {s}：删除 {db_sites[s]} 行（{reason}）")
    _ok(f"已删除 {len(to_purge)} 个供货商的旧 offers", time.time() - t)


# ══════════════════════════════════════════════════════════════════
#  阶段 C：重建 inventory + 供应商/价格/库存分配（一次完成，不重复）
# ══════════════════════════════════════════════════════════════════

def run_c_inventory():
    _banner("阶段 C：重建 inventory + 供应商/价格/库存分配")

    from brands.barbour.jingya.insert_jingyaid_mapping import (
        clear_barbour_inventory,
        insert_missing_products_with_zero_stock,
        insert_jingyaid_to_db,
    )
    from brands.barbour.jingya.allocate_supplier_and_price import allocate_and_sync

    # ── 步骤 C1：重建 inventory 骨架 ────────────────────────────────
    # 必须先建骨架，allocate_and_sync 才能读到 is_published=TRUE 的商品
    _step("C1：清空 barbour_inventory")
    try:
        clear_barbour_inventory()
    except Exception as e:
        _fail("C1-clear_inventory", e)

    _step("C2：插入鲸芽已发布商品（含新上架，stock=0 占位）")
    try:
        insert_missing_products_with_zero_stock("barbour")
    except Exception as e:
        _fail("C2-insert_missing", e)

    _step("C3：写入鲸芽 ID 映射（is_published=TRUE）")
    try:
        insert_jingyaid_to_db("barbour")
    except Exception as e:
        _fail("C3-jingya_id", e)

    # ── 步骤 C4：供应商组合 + 价格 + 库存一次性同步 ───────────────────
    # 选择策略由 session_config.SUPPLIER_STRATEGY 决定（price_window / fill_sizes），以下为策略一 price_window：
    # 每个商品：按真实落地成本找出最低价供应商作为基准，成本不超过基准
    # × (1 + SUPPLIER_PRICE_TOLERANCE_PCT) 的供应商都一并纳入（最多凑满
    # SUPPLIER_MAX_SITES 家）；库存取这几家的并集，定价取这几家里成本
    # 最高的那个。手动库存清单里"ID + 供货商"的商品强制用该供货商；
    # 手动价格清单里填了价格的商品，最后用人工价覆盖。
    _step("C4：供应商组合 + 价格 + 库存同步（allocate_and_sync）")
    t = time.time()
    try:
        allocate_and_sync(
            brand="barbour",
            manual_stock_xlsx=MANUAL_STOCK_XLSX,
            manual_price_xlsx=MANUAL_PRICE_XLSX,
            min_sizes_in_stock=C_MIN_SIZES_IN_STOCK,
            dry_run=False,
        )
        _ok("供应商/价格/库存同步完成", time.time() - t)
    except Exception as e:
        _fail("C4-allocate_and_sync", e)


# ══════════════════════════════════════════════════════════════════
#  阶段 D：导出 Excel
# ══════════════════════════════════════════════════════════════════

def run_d_export():
    _banner("阶段 D：导出库存 / 价格 Excel")

    from channels.jingya.export.export_stock_to_excel import export_stock_excel
    from channels.jingya.export.export_channel_price_excel_jingya import export_jiangya_channel_prices
    from channels.jingya.pricing.generate_taobao_store_price_for_import_excel import generate_price_excels_bulk
    from channels.jingya.pricing.store_price_files import price_exclude_file as store_price_exclude_file
    from brands.barbour.jingya.allocate_supplier_and_price import (
        load_manual_stock,
        load_manual_price,
        codes_by_channel_id,
        write_codes_excel,
    )

    # ── D0：手动库存清单"只填 ID"、手动价格清单"价格留空"的渠道商品ID ──────
    # 按 ID 展开成其下全部颜色编码，分别从库存导出 / 价格导出（鲸芽 + 淘宝店铺）
    # 中跳过，沿用鲸芽/平台端手动设置好的库存和价格。
    # 注意：跳过名单是纯内部中间文件（供导出函数的 exclude 参数读取），绝不能
    # 写进 STOCK_EXPORT_DIR —— 那是 UiPath 扫描的 input 目录，混进去会被当成
    # 待处理文件。因此落到系统临时目录，只在本次运行内使用。
    skip_stock_ids, _forced = load_manual_stock(MANUAL_STOCK_XLSX)
    locked_price_ids, _fixed = load_manual_price(MANUAL_PRICE_XLSX)
    by_id = codes_by_channel_id(skip_stock_ids | locked_price_ids)

    skip_stock_codes = {c for cid in skip_stock_ids for c in by_id.get(cid, set())}
    stock_exclude_file = None
    if skip_stock_codes:
        stock_exclude_file = write_codes_excel(
            skip_stock_codes, str(Path(tempfile.gettempdir()) / "_barbour_manual_stock_skip.xlsx")
        )
        print(f"   🛡️ 手动库存：{len(skip_stock_ids)} 个渠道商品ID（{len(skip_stock_codes)} 个颜色编码）"
              f"跳过库存导出，沿用鲸芽端库存。")

    locked_codes = {c for cid in locked_price_ids for c in by_id.get(cid, set())}
    price_exclude_file = None
    if locked_codes:
        price_exclude_file = write_codes_excel(
            locked_codes, str(Path(tempfile.gettempdir()) / "_barbour_manual_price_skip.xlsx")
        )
        print(f"   🔒 手动价格：{len(locked_price_ids)} 个渠道商品ID（{len(locked_codes)} 个颜色编码）"
              f"跳过鲸芽价格和淘宝店铺价格导出，沿用平台价格。")

    _step("导出库存 Excel → 用于鲸芽批量更新库存")
    t = time.time()
    try:
        export_stock_excel("barbour", STOCK_EXPORT_DIR, exclude_excel_file=stock_exclude_file)
        _ok(f"库存 Excel 已生成：{STOCK_EXPORT_DIR}", time.time() - t)
    except Exception as e:
        _fail("D-export_stock", e)

    _step("导出价格 Excel → 用于鲸芽批量更新价格")
    t = time.time()
    try:
        export_jiangya_channel_prices(brand="barbour", output_dir=PRICE_EXPORT_DIR, exclude_excel_file=price_exclude_file, chunk_size=100)
        _ok(f"价格 Excel 已生成：{PRICE_EXPORT_DIR}", time.time() - t)
    except Exception as e:
        _fail("D-export_price", e)

    _step(f"导出淘宝店铺价格 Excel → 用于批量更新淘宝店铺价格\n   输入：{STORE_PRICE_INPUT_DIR}\n   输出：{STORE_PRICE_OUTPUT_DIR}")
    t = time.time()
    try:
        generate_price_excels_bulk(
            brand="barbour",
            input_dir=STORE_PRICE_INPUT_DIR,
            output_dir=STORE_PRICE_OUTPUT_DIR,
            suffix="_价格",
            drop_rows_without_price=False,
            # 保价名单 PRICE_EXCLUDE_DIR\barbour_exclude.xlsx：只允许涨价，降价/持平不动（避免买家退差价）
            blacklist_excel_file=store_price_exclude_file("barbour"),
            allow_blacklist_price_increase=True,
            # 手动价格清单里价格留空的 ID（锁价）：涨降都不动，优先于保价名单
            locked_excel_file=price_exclude_file,
        )
        _ok(f"淘宝店铺价格 Excel 已生成：{STORE_PRICE_OUTPUT_DIR}", time.time() - t)
    except Exception as e:
        _fail("D-export_store_price", e)


# ══════════════════════════════════════════════════════════════════
#  主入口
# ══════════════════════════════════════════════════════════════════

def main():
    _setup_file_log()
    start = time.time()
    print(f"\n{'★'*60}")
    print(f"  Barbour 日常流水线  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  节点：{NODE_NAME or '单机（未指定 BARBOUR_NODE）'}")
    print(f"  A 阶段供货商：{', '.join(A_SUPPLIERS) if RUN_A_CRAWL else '（跳过）'}")
    print(f"  阶段开关：BACKUP={RUN_A_BACKUP} A={RUN_A_CRAWL} B={RUN_B_IMPORT} C={RUN_C_INVENTORY} D={RUN_D_EXPORT}")
    print(f"{'★'*60}")

    if RUN_A_CRAWL:
        run_a_crawl()
    else:
        _skip("阶段 A（RUN_A_CRAWL=False）")

    if RUN_B_IMPORT:
        b_suppliers = _wait_for_suppliers() if WAIT_FOR_SUPPLIERS else B_SUPPLIERS
        if not b_suppliers:
            _fail("B-wait", RuntimeError("没有任何供货商的 TXT 就绪，不执行 B/C/D"))
        run_b_import(b_suppliers)
    else:
        _skip("阶段 B（RUN_B_IMPORT=False）")

    if RUN_C_INVENTORY:
        print("\n" + "─"*60)
        print("  ⚠️  即将执行阶段 C：请确认已完成以下人工操作：")
        print("     1. 在鲸芽发布需要上架的新商品")
        print("     2. 将最新的鲸芽商品 Excel 下载并放置到对应目录")
        print("─"*60)
        run_c_inventory()
    else:
        _skip("阶段 C（RUN_C_INVENTORY=False）")

    if RUN_D_EXPORT:
        run_d_export()
    else:
        _skip("阶段 D（RUN_D_EXPORT=False）")

    total = time.time() - start
    print(f"\n{'★'*60}")
    print(f"  ✅ 全部完成！总耗时 {total/60:.1f} 分钟")
    print(f"{'★'*60}\n")


def _hard_exit(code: int) -> None:
    """
    强制退出：先杀掉本进程派生的 chromedriver / chrome 子进程，再 os._exit。
    正常退出时 Python 要等非 daemon 线程 + 跑 atexit（selenium_utils 的
    driver.quit()），残留的 driver 卡住时会一直挂着不退出，外层看门狗要
    20 分钟后才会 kill 并整轮重跑。
    """
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    try:
        import psutil
        children = psutil.Process().children(recursive=True)
        for child in children:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        psutil.wait_procs(children, timeout=10)
    except Exception as e:
        print(f"⚠️ 清理子进程失败：{e}", flush=True)
    os._exit(code)


if __name__ == "__main__":
    import traceback

    exit_code = 0
    try:
        main()
    except SystemExit as e:
        if isinstance(e.code, int):
            exit_code = e.code
        elif e.code is not None:
            print(e.code, flush=True)
            exit_code = 1
    except BaseException:
        traceback.print_exc()
        exit_code = 1
    _hard_exit(exit_code)
