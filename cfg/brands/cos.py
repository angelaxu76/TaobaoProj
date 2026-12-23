from ..paths import BASE_DIR, GEI_SHARED_BASE
from ..db_config import PGSQL_CONFIG
from ..settings import DEFAULT_STOCK_COUNT
from ops.image_rename.image_priority_config import IMAGE_PRIORITY_CONFIG

COS_BASE = BASE_DIR / "cos"
COS = {
    "BRAND": "cos",
    "BASE": COS_BASE,
    **IMAGE_PRIORITY_CONFIG["cos"],
    # 鲸芽导出 GEI@sales_catalogue_export@*.xlsx 放这里（与其他品牌一致）
    "GEI_DIR": GEI_SHARED_BASE / "cos",
    "SITE_ROOT": "https://www.cos.com",
    "LOCALE": "en-gb",
    # 站点前面有 Akamai：python requests 直接 403（api.cos.com 也一样），只能用真实 Chrome 在页面内 fetch（见 brands/cos/cos_api.py）
    # 所有请求之间的最小间隔（秒），被拦截时会自动退避；实测单个商品约 0.5 秒
    "REQUEST_MIN_INTERVAL": 0.6,
    # 官网库存四档：yes（充足，没给数量）/ low / few（给了实际件数）/ no
    #   yes 记 DEFAULT_STOCK_COUNT；low / few 记实际件数，但不超过 DEFAULT_STOCK_COUNT（导入时 < 2 会被置 0）
    #   low / few 没给件数时记 STOCK_FEW_COUNT
    "STOCK_FEW_COUNT": DEFAULT_STOCK_COUNT,
    "FEATURE_DELIMITER": "|",
    "TXT_DIR": COS_BASE / "publication" / "TXT",
    # 抓商品信息时顺带保存：编码 → 图片 URL / 类目 / 尺码 / 尺码表数据，下载图片和生成尺码表直接读它，不用再开浏览器
    "PRODUCT_META_FILE": COS_BASE / "publication" / "product_meta.json",
    "ORG_IMAGE_DIR": COS_BASE / "document" / "orgin_images",
    "DEF_IMAGE_DIR": COS_BASE / "document" / "DEF_images",
    "IMAGE_DIR": COS_BASE / "document" / "images",
    "IMAGE_DOWNLOAD": COS_BASE / "publication" / "image_download",
    "IMAGE_PROCESS": COS_BASE / "publication" / "image_process",
    "IMAGE_CUTTER": COS_BASE / "publication" / "image_cutter",
    # 白底正方形备选图：与 IMAGE_CUTTER 同名，LaMa 补错的图用这里的替换
    "IMAGE_CUTTER_WHITE": COS_BASE / "publication" / "image_cutter_white",
    "MERGED_DIR": COS_BASE / "publication" / "image_merged",
    "HTML_DIR": COS_BASE / "publication" / "html",
    "HTML_DIR_DES": COS_BASE / "publication" / "html" / "description",
    "HTML_DIR_FIRST_PAGE": COS_BASE / "publication" / "html" / "first_page",
    "HTML_IMAGE": COS_BASE / "publication" / "html_image",
    "HTML_IMAGE_DES": COS_BASE / "publication" / "html_image" / "description",
    "HTML_IMAGE_FIRST_PAGE": COS_BASE / "publication" / "html_image" / "first_page",
    "HTML_CUTTER_DES": COS_BASE / "publication" / "html_cutter" / "description",
    "HTML_CUTTER_FIRST_PAGE": COS_BASE / "publication" / "html_cutter" / "first_page",
    # 尺码表：{编码}_size.json + {编码}_size.html，截图输出到 SIZE_CHART_IMAGE_DIR
    # 数据来自商品详情：成衣实测（sizeChart.measurementDetails）+ 参考身体尺寸（sizeGuide）
    "SIZE_CHART_DIR": COS_BASE / "publication" / "size",
    "SIZE_CHART_IMAGE_DIR": COS_BASE / "publication" / "size_image",
    "STORE_DIR": COS_BASE / "document" / "store",
    "OUTPUT_DIR": COS_BASE / "repulibcation",
    "TABLE_NAME": "cos_inventory",
    "PGSQL_CONFIG": PGSQL_CONFIG,
    "LINKS_FILE": COS_BASE / "publication" / "product_links.txt",
    # 类目路径（/en-gb/ 后面那段）-> 默认性别（以商品所属类目 / details.gender 为准）
    # view-all 不含打折商品，打折商品只在 sale 下，所以 sale 必须一起抓
    "COLLECTIONS": {
        "women/view-all": "Women",
        "men/view-all": "Men",
        "women/sale": "Women",
        "men/sale": "Men",
    },
    # 商品主类目（categoryUri 第一段）不在这里的不收（unisex/perfumes 香水等）
    "ALLOWED_TOP_CATEGORIES": ["women", "men"],
    # categoryUri 里含这些段的不收（只要衣服和配件，不要鞋）
    "EXCLUDE_CATEGORY_SEGMENTS": ["shoes", "perfumes", "beauty"],
    # 商品类型（pr_product_type_name）含这些词的不收
    "EXCLUDE_PRODUCT_TYPE_KEYWORDS": [
        "Shoes", "Sandals", "Trainers", "Sneakers", "Boots", "Slippers", "Clogs", "Loafers",
        "Ballerinas", "Pumps", "Mules", "Heels", "Parfum", "Perfume",
    ],
    # None = 全部保留；设为 ["COS"] 则只保留自有品牌
    "BRAND_FILTER": None,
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
