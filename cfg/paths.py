# config/paths.py
import os
from functools import lru_cache
from pathlib import Path

BASE_DIR = Path("D:/TB/Products")
DISCOUNT_EXCEL_DIR = Path("D:/TB/DiscountCandidates")

# ===== 共享盘路径双栈解析 =====
# 虚拟机(VM)里跑：走 \\vmware-host\Shared Folders\...
# 本地(宿主机)里跑：上面的 UNC 访问不到，自动切到 E:\shared\...
# 前缀直接替换：\\vmware-host\Shared Folders\shared\ecco  <->  E:\shared\shared\ecco
# 例外：店铺导出价格 store_prices / exclude.xlsx 等运营输入在本机是 E:\shared\GEI_SHARED，
#       请用下面的 gei_shared_path()，不要用 resolve_shared_path()。
VM_SHARED_PREFIX = r"\\vmware-host\Shared Folders"
LOCAL_SHARED_PREFIX = r"E:\shared"


@lru_cache(maxsize=1)
def _vm_shared_accessible() -> bool:
    """检测首选共享盘（VM 内的 UNC 路径）能否访问。结果缓存，整个进程只探一次。"""
    try:
        return os.path.isdir(VM_SHARED_PREFIX)
    except OSError:
        return False


def resolve_shared_path(path) -> str:
    r"""
    把以 VM_SHARED_PREFIX 开头的共享盘路径解析成当前环境可访问的实际路径：
    - 首选 \\vmware-host\Shared Folders\...；能访问就原样返回（VM 内运行）
    - 访问不到就把前缀换成 E:\shared\...（本地运行）
    其它路径原样返回。
    """
    s = str(path)
    norm = s.replace("/", "\\")
    if not norm.startswith(VM_SHARED_PREFIX):
        return s
    if _vm_shared_accessible():
        return s
    rel = norm[len(VM_SHARED_PREFIX):].lstrip("\\")
    return str(Path(LOCAL_SHARED_PREFIX) / rel)


GEI_SHARED_VM = r"\\vmware-host\Shared Folders\shared"
GEI_SHARED_LOCAL = r"E:\shared\GEI_SHARED"


def gei_shared_path(rel: str = "") -> str:
    r"""
    运营输入文件（店铺导出价格 store_prices、exclude.xlsx 等）所在共享目录：
      VM 内：\\vmware-host\Shared Folders\shared\<rel>
      本机：  E:\shared\GEI_SHARED\<rel>
    注意不要用 resolve_shared_path 处理这类输入：它在本机会映射到 E:\shared\shared，
    那里是报表/barbour publication 目录，store_prices 是旧副本。
    """
    base = GEI_SHARED_VM if _vm_shared_accessible() else GEI_SHARED_LOCAL
    rel = str(rel).replace("/", "\\").strip("\\")
    return str(Path(base) / rel) if rel else base


def first_existing_path(*paths) -> str:
    r"""
    按顺序返回第一个存在的路径；都不存在则返回第一个（交给调用方按"未找到"处理）。
    用于 VM 与本机目录结构不一致的场景，例如：
      \\vmware-host\Shared Folders\shared\camper\stock_exclude.xlsx  (VM)
      E:\shared\GEI_SHARED\camper\stock_exclude.xlsx                  (本机)
    """
    for p in paths:
        try:
            if os.path.exists(p):
                return str(p)
        except OSError:
            continue
    return str(paths[0])


def stock_exclude_path(brand: str) -> str:
    r"""
    各品牌鲸芽库存导出排除名单。
    优先统一目录：<共享根>\exclude\<品牌>_stock_exclude.xlsx（与改价黑名单 <品牌>_exclude.xlsx 同目录）
    没有时回退旧位置：<共享根>\<品牌>\stock_exclude.xlsx（打印 ⚠️）
    都没有返回新路径（export_stock_excel 会提示“未找到，不做排除”）。
    """
    b = brand.lower().strip()
    new_path = Path(gei_shared_path("exclude")) / f"{b}_stock_exclude.xlsx"
    if new_path.is_file():
        print(f"🚫 [{b}] 库存排除名单: {new_path}")
        return str(new_path)
    legacy = Path(gei_shared_path(b)) / "stock_exclude.xlsx"
    if legacy.is_file():
        print(f"⚠️ [{b}] 未找到 {new_path}，回退旧库存排除名单: {legacy}")
        return str(legacy)
    return str(new_path)


GEI_SHARED_BASE = Path(resolve_shared_path(r"\\vmware-host\Shared Folders\shared"))

# 鲸芽渠道价格更新 Excel（export_jiangya_channel_prices）统一输出目录，所有品牌共用。
# Playwright 脚本会扫描这里并自动上传，不要把其它文件写进来。
JINGYA_PRICE_EXPORT_DIR = resolve_shared_path(r"\\vmware-host\Shared Folders\VMShared\input_price")

# 鲸芽后台导出的渠道产品目录文件（GEI@sales_catalogue_export@...xlsx）存放目录，按品牌分子目录
GEI_EXPORT_BASE = Path(gei_shared_path())  # 本机 E:\shared\GEI_SHARED，VM 内走共享盘

# 鲸芽导出 Excel 统一存放目录（所有品牌放一起，按文件名区分品牌）：
#   camper_jingya_export.xlsx / clarks_jingya_export_1213.xlsx / barbour_jingya_export.xlsx ...
#   规则：文件名以 "<品牌小写>_jingya_export" 开头，同品牌有多个时取修改时间最新的。
# 本机 E:\shared\GEI_SHARED\jingya_export，VM 内 \\vmware-host\Shared Folders\shared\jingya_export
JINGYA_EXPORT_DIR = GEI_EXPORT_BASE / "jingya_export"

# 淘宝店铺导出的价格 Excel 统一存放目录（所有品牌、所有店铺放一起）：
#   文件名 "<店铺>_<品牌小写>.xlsx"，如 英国伦敦代购_camper.xlsx / 五小剑_clarks.xlsx / fireman_ecco.xlsx
# 本机 E:\shared\GEI_SHARED\store_prices，VM 内 \\vmware-host\Shared Folders\shared\store_prices
STORE_PRICES_DIR = GEI_EXPORT_BASE / "store_prices"

# 排除名单统一存放目录（两种文件放一起，按文件名区分）：
#   "<品牌小写>_exclude.xlsx"       店铺改价黑名单（保价期内不改价），由 ops/pricing/run_generate_exclude_from_orders.py 生成
#   "<品牌小写>_stock_exclude.xlsx" 鲸芽库存导出排除名单（见 stock_exclude_path）
# 注意：不要放进 STORE_PRICES_DIR（那里 *_<品牌>.xlsx 都会被当成店铺价格文件）
# 本机 E:\shared\GEI_SHARED\exclude，VM 内 \\vmware-host\Shared Folders\shared\exclude
PRICE_EXCLUDE_DIR = GEI_EXPORT_BASE / "exclude"

# 新品发布 Excel（generate_publication_excels / generate_publication_excels_clothing）统一输出目录，所有品牌放一起：
#   文件名 "<品牌小写>_<性别>_<类目>.xlsx"；每次导出前该品牌上一批自动移到 _backup\<品牌>\<时间>
# 本机 E:\shared\GEI_SHARED\publication_excels，VM 内 \\vmware-host\Shared Folders\shared\publication_excels
PUBLICATION_EXCEL_DIR = GEI_EXPORT_BASE / "publication_excels"

# 上传淘宝用的成品图片/视频（各品牌集中放共享盘，按 品牌/类型_画幅 平铺，不按商品分子目录）：
#   media\<品牌>\image_1x1\{编码}__N_1x1.jpg     media\<品牌>\video_1x1\{编码}_video_1x1.mp4
#   media\<品牌>\image_3x4\{编码}__N_3x4.jpg     media\<品牌>\video_3x4\{编码}_video_3x4.mp4
#   media\<品牌>\first_page\{编码}_First.png   description\{编码}_Details.png   merged\{编码}_merged.jpg
#   media\<品牌>\manifest\视频清单_*.xlsx          media\_upload\<批次>\   按编码列表汇总出来的上传包
# 路径统一用 common/media/media_paths.py 取，不要自己拼。
# 本机 E:\shared\GEI_SHARED\media，VM 内 \\vmware-host\Shared Folders\shared\media
MEDIA_BASE = GEI_EXPORT_BASE / "media"

# 发布黑名单已迁到数据库表 publish_blocklist（见 ops/blocklist/）。
# 以下路径仅用于：旧 Excel 迁移（run_init_blocklist）和导出 Excel 的默认目录。
# 按顺序取第一个存在的目录（VM 内优先走共享盘，宿主机回退到 E:\shared\GEI_SHARED）。
PUBLISH_BLOCKLIST_FILENAME = "publish_blocklist.xlsx"
PUBLISH_BLOCKLIST_DIRS = [
    Path(r"\\vmware-host\Shared Folders\shared"),
    Path(r"E:\shared\GEI_SHARED"),
]

# 当前 Windows 用户目录及常用子目录。换电脑/换用户名后自动跟随系统，
# 不再需要在各脚本里硬编码 C:\Users\<某用户名>。
USER_HOME = Path.home()
DESKTOP_DIR = USER_HOME / "Desktop"
DOWNLOADS_DIR = USER_HOME / "Downloads"
ONEDRIVE_UK_DIR = USER_HOME / "OneDrive" / "CrossBorderDocs_UK"
ONEDRIVE_HK_DIR = USER_HOME / "OneDrive" / "CrossBorderDocs_HK"

def ensure_all_dirs(*dirs):
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
