from ..paths import BASE_DIR, GEI_SHARED_BASE
from ..db_config import PGSQL_CONFIG
from ops.image_rename.image_priority_config import IMAGE_PRIORITY_CONFIG

MARKSANDSPENCER_BASE = BASE_DIR / "marksandspencer"
_PUB = MARKSANDSPENCER_BASE / "publication"

MARKSANDSPENCER = {
    "BRAND": "marksandspencer",
    "BASE": MARKSANDSPENCER_BASE,
    "GEI_DIR": GEI_SHARED_BASE / "marksandspencer",
    "SITE_ROOT": "https://www.marksandspencer.com",
    # 所有请求之间的最小间隔（秒），多线程共用
    "REQUEST_MIN_INTERVAL": 0.3,
    "FEATURE_DELIMITER": "|",
    **IMAGE_PRIORITY_CONFIG["marksandspencer"],
    # ── 文本 ──────────────────────────────────────────────────────
    "TXT_DIR": _PUB / "TXT",
    # ── 图片处理流程（均在 publication/ 下，整批清理只需清此目录）──
    "IMAGE_DOWNLOAD":  _PUB / "image_download",   # 下载原图
    "IMAGE_PROCESS":   _PUB / "image_process",    # 防指纹后的长方形图 → 3:4 / HTML
    "IMAGE_CUTTER":    _PUB / "image_cutter",     # 正方形图 → 1:1
    # 白底正方形备选图：与 IMAGE_CUTTER 同名，LaMa 补错的图用这里的替换
    "IMAGE_CUTTER_WHITE": _PUB / "image_cutter_white",
    "MERGED_DIR":      _PUB / "image_merged",
    # ── HTML 生成 ─────────────────────────────────────────────────
    "HTML_DIR":               _PUB / "html",
    "HTML_DIR_DES":           _PUB / "html" / "description",
    "HTML_DIR_FIRST_PAGE":    _PUB / "html" / "first_page",
    "HTML_IMAGE":             _PUB / "html_image",
    "HTML_IMAGE_DES":         _PUB / "html_image" / "description",
    "HTML_IMAGE_FIRST_PAGE":  _PUB / "html_image" / "first_page",
    "HTML_CUTTER_DES":        _PUB / "html_cutter" / "description",
    "HTML_CUTTER_FIRST_PAGE": _PUB / "html_cutter" / "first_page",
    # ── 其他 ──────────────────────────────────────────────────────
    "OUTPUT_DIR": MARKSANDSPENCER_BASE / "repulibcation",
    "STORE_DIR":  MARKSANDSPENCER_BASE / "document" / "store",
    # 长期图库：IMAGE_DIR 是正方形成品图，发布 Excel 从这里取图
    "ORG_IMAGE_DIR": MARKSANDSPENCER_BASE / "document" / "orgin_images",
    "DEF_IMAGE_DIR": MARKSANDSPENCER_BASE / "document" / "DEF_images",
    "IMAGE_DIR":     MARKSANDSPENCER_BASE / "document" / "images",
    # ── 数据库 ────────────────────────────────────────────────────
    "TABLE_NAME": "marksandspencer_inventory",
    "PGSQL_CONFIG": PGSQL_CONFIG,
    "LINKS_FILE": _PUB / "product_links.txt",
    # 类目路径（官网 /l/ 后面那段）-> 默认性别（以商品自身面包屑为准）
    "COLLECTIONS": {
        "women/knitwear/cardigans": "Women",
        "women/knitwear/jumpers": "Women",
        "women/coats-and-jackets": "Women",
        "women/dresses": "Women",
        "women/tops/shirts-and-blouses": "Women",
        "women/tops/tshirts": "Women",
        "women/skirts": "Women",
        "men/mens-coats-and-jackets": "Men",
        "men/mens-coats-and-jackets/mens-gilets": "Men",
        "men/mens-sweatshirts": "Men",
        "men/mens-knitwear": "Men",
        "men/mens-tops/mens-polo-shirts": "Men",
        "men/mens-shirts": "Men",
        "men/mens-shirts/casual-shirts": "Men",
        "men/mens-shirts/fs5/overshirts": "Men",
        "lingerie/bras": "Women",
        "lingerie/knickers": "Women",
        "lingerie/nightwear": "Women",
    },
    # 只收这些品牌；官网还有 Autograph / Goodmove 等自有子品牌和第三方品牌，要收就加进来，None = 全部
    "BRAND_FILTER": ["M&S"],
    # ── 以下仅 brands/marksandspencer/legacy/ 的旧脚本使用（旧抓取、换脸流程）──
    "LINKS_FILE_JACKET":   _PUB / "links_jacket.txt",
    "LINKS_FILE_LINGERIE": _PUB / "links_lingerie.txt",
    "IMAGE_FINAL":         _PUB / "image_final",
    "FIELDS": {
        "product_code": "product_code",
        "url": "product_url",
        "discount_price": "discount_price_gbp",
        "original_price": "original_price_gbp",
        "size": "size",
        "stock": "stock_count",
        "gender": "gender"
    }
}
