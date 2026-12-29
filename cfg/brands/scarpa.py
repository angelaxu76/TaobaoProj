from ..paths import BASE_DIR, GEI_SHARED_BASE
from ..db_config import PGSQL_CONFIG
from ops.image_rename.image_priority_config import IMAGE_PRIORITY_CONFIG

SCARPA_BASE = BASE_DIR / "scarpa"
SCARPA = {
    "BRAND": "scarpa",
    "BASE": SCARPA_BASE,
    "GEI_DIR": GEI_SHARED_BASE / "scarpa",
    "FEATURE_DELIMITER": "|",
    **IMAGE_PRIORITY_CONFIG["scarpa"],
    "TXT_DIR": SCARPA_BASE / "publication" / "TXT",
    "ORG_IMAGE_DIR": SCARPA_BASE / "publication" / "orgin_images",
    "DEF_IMAGE_DIR": SCARPA_BASE / "publication" / "DEF_images",
    "IMAGE_DIR": SCARPA_BASE / "publication" / "images",
    "IMAGE_DOWNLOAD": SCARPA_BASE / "publication" / "image_download",
    "IMAGE_PROCESS": SCARPA_BASE / "publication" / "image_process",
    "IMAGE_CUTTER": SCARPA_BASE / "publication" / "image_cutter",
    "IMAGE_ROTATED": SCARPA_BASE / "publication" / "image_rotated",
    "MERGED_DIR": SCARPA_BASE / "publication" / "image_merged",
    "HTML_DIR": SCARPA_BASE / "publication" / "html",
    "HTML_DIR_DES": SCARPA_BASE / "publication" / "html"/ "description",
    "HTML_DIR_FIRST_PAGE": SCARPA_BASE / "publication" / "html"/ "first_page",
    "HTML_IMAGE": SCARPA_BASE / "publication" / "html_image",
    "HTML_IMAGE_DES": SCARPA_BASE / "publication" / "html_image"/ "description",
    "HTML_IMAGE_FIRST_PAGE": SCARPA_BASE / "publication" / "html_image"/"first_page",
    "HTML_CUTTER_DES": SCARPA_BASE / "publication" / "html_cutter"/ "description",
    "HTML_CUTTER_FIRST_PAGE": SCARPA_BASE / "publication" / "html_cutter"/ "first_page",
    "STORE_DIR": SCARPA_BASE / "document" / "store",
    "OUTPUT_DIR": SCARPA_BASE / "repulibcation",
    # 未标 Woman / Kid 的款式（含男女通用的攀岩鞋）归到这里
    "UNISEX_GENDER": "男款",
    # 滑雪靴用 mondo 尺码（245/250…），和鞋类 EU 尺码模板不兼容，默认不抓
    "INCLUDE_SKI_BOOTS": False,
    # 官网货号要进详情页才有，缓存 {handle: 货号/颜色}；放 document 下，不会被每轮清空
    "CODE_CACHE_FILE": SCARPA_BASE / "document" / "product_code_cache.json",
    "TABLE_NAME": "scarpa_inventory",
    "PGSQL_CONFIG": PGSQL_CONFIG,
    "LINKS_FILE": SCARPA_BASE / "publication" / "product_links.txt",
    "FIELDS": {
        "product_code": "product_code",
        "url": "product_url",
        "discount_price": "discount_price_gbp",
        "original_price": "original_price_gbp",
        "size": "size",
        "stock": "stock_count",  # ✅ 实数库存
        "gender": "gender"
    }
}
