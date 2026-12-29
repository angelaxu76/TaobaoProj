from ..paths import BASE_DIR, GEI_SHARED_BASE
from ..db_config import PGSQL_CONFIG
from ops.image_rename.image_priority_config import IMAGE_PRIORITY_CONFIG

BIRKENSTOCK_BASE = BASE_DIR / "birkenstock"
BIRKENSTOCK = {
    "BRAND": "birkenstock",
    "BASE": BIRKENSTOCK_BASE,
    "GEI_DIR": GEI_SHARED_BASE / "birkenstock",
    "FEATURE_DELIMITER": "|",
    **IMAGE_PRIORITY_CONFIG["birkenstock"],
    "TXT_DIR": BIRKENSTOCK_BASE / "publication" / "TXT",
    "ORG_IMAGE_DIR": BIRKENSTOCK_BASE / "publication" / "orgin_images",
    "DEF_IMAGE_DIR": BIRKENSTOCK_BASE / "publication" / "DEF_images",
    "IMAGE_DIR": BIRKENSTOCK_BASE / "publication" / "images",
    "IMAGE_DOWNLOAD": BIRKENSTOCK_BASE / "publication" / "image_download",
    "IMAGE_PROCESS": BIRKENSTOCK_BASE / "publication" / "image_process",
    "IMAGE_CUTTER": BIRKENSTOCK_BASE / "publication" / "image_cutter",
    "IMAGE_ROTATED": BIRKENSTOCK_BASE / "publication" / "image_rotated",
    "MERGED_DIR": BIRKENSTOCK_BASE / "publication" / "image_merged",
    "HTML_DIR": BIRKENSTOCK_BASE / "publication" / "html",
    "HTML_DIR_DES": BIRKENSTOCK_BASE / "publication" / "html"/ "description",
    "HTML_DIR_FIRST_PAGE": BIRKENSTOCK_BASE / "publication" / "html"/ "first_page",
    "HTML_IMAGE": BIRKENSTOCK_BASE / "publication" / "html_image",
    "HTML_IMAGE_DES": BIRKENSTOCK_BASE / "publication" / "html_image"/ "description",
    "HTML_IMAGE_FIRST_PAGE": BIRKENSTOCK_BASE / "publication" / "html_image"/"first_page",
    "HTML_CUTTER_DES": BIRKENSTOCK_BASE / "publication" / "html_cutter"/ "description",
    "HTML_CUTTER_FIRST_PAGE": BIRKENSTOCK_BASE / "publication" / "html_cutter"/ "first_page",
    "STORE_DIR": BIRKENSTOCK_BASE / "document" / "store",
    "OUTPUT_DIR": BIRKENSTOCK_BASE / "repulibcation",
    # 官网大量款式标 Unisex（35~46/50 码同一货号），库存表一个货号只能有一个性别，默认归到这里；
    # 只有大码（38 码起）的通用款会自动归男款
    "UNISEX_GENDER": "女款",
    # 抓哪些宽度：N=Regular 标准宽，S=Narrow 窄宽。两种宽度官网是两个独立货号，各写一个 TXT
    "WIDTHS": ("N", "S"),
    "TABLE_NAME": "birkenstock_inventory",
    "PGSQL_CONFIG": PGSQL_CONFIG,
    "LINKS_FILE": BIRKENSTOCK_BASE / "publication" / "product_links.txt",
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
