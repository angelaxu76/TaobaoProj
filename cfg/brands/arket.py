from ..paths import BASE_DIR, GEI_SHARED_BASE
from ..db_config import PGSQL_CONFIG
from ..settings import DEFAULT_STOCK_COUNT
from ops.image_rename.image_priority_config import IMAGE_PRIORITY_CONFIG

ARKET_BASE = BASE_DIR / "arket"
ARKET = {
    "BRAND": "arket",
    "BASE": ARKET_BASE,
    **IMAGE_PRIORITY_CONFIG["arket"],
    # 鲸芽导出 GEI@sales_catalogue_export@*.xlsx 放这里（与其他品牌一致）
    "GEI_DIR": GEI_SHARED_BASE / "arket",
    "SITE_ROOT": "https://www.arket.com",
    "LOCALE": "en-gb",
    # 站点前面有 Akamai：python requests 直接 403，只能用真实 Chrome 在页面内 fetch（见 brands/arket/arket_api.py）
    # 所有请求之间的最小间隔（秒），被拦截时会自动退避
    "REQUEST_MIN_INTERVAL": 1.0,
    # 官网库存只有三档：yes / few（仅剩少量）/ no
    #   few 记多少库存：默认与 yes 一样；改成 0 或 1 则视为无货（导入时 < 2 会被置 0）
    "STOCK_FEW_COUNT": DEFAULT_STOCK_COUNT,
    "FEATURE_DELIMITER": "|",
    "TXT_DIR": ARKET_BASE / "publication" / "TXT",
    # 抓商品信息时顺带保存：编码 → 图片 URL / 所属类目 / 尺码，下载图片和尺码表直接读它，不用再开浏览器
    "PRODUCT_META_FILE": ARKET_BASE / "publication" / "product_meta.json",
    "ORG_IMAGE_DIR": ARKET_BASE / "document" / "orgin_images",
    "DEF_IMAGE_DIR": ARKET_BASE / "document" / "DEF_images",
    "IMAGE_DIR": ARKET_BASE / "document" / "images",
    "IMAGE_DOWNLOAD": ARKET_BASE / "publication" / "image_download",
    "IMAGE_PROCESS": ARKET_BASE / "publication" / "image_process",
    "IMAGE_CUTTER": ARKET_BASE / "publication" / "image_cutter",
    # 白底正方形备选图：与 IMAGE_CUTTER 同名，LaMa 补错的图用这里的替换
    "IMAGE_CUTTER_WHITE": ARKET_BASE / "publication" / "image_cutter_white",
    "MERGED_DIR": ARKET_BASE / "publication" / "image_merged",
    "HTML_DIR": ARKET_BASE / "publication" / "html",
    "HTML_DIR_DES": ARKET_BASE / "publication" / "html" / "description",
    "HTML_DIR_FIRST_PAGE": ARKET_BASE / "publication" / "html" / "first_page",
    "HTML_IMAGE": ARKET_BASE / "publication" / "html_image",
    "HTML_IMAGE_DES": ARKET_BASE / "publication" / "html_image" / "description",
    "HTML_IMAGE_FIRST_PAGE": ARKET_BASE / "publication" / "html_image" / "first_page",
    "HTML_CUTTER_DES": ARKET_BASE / "publication" / "html_cutter" / "description",
    "HTML_CUTTER_FIRST_PAGE": ARKET_BASE / "publication" / "html_cutter" / "first_page",
    # 尺码表：{编码}_size.json（原始数据）+ {编码}_size.html（中文页面），截图输出到 SIZE_CHART_IMAGE_DIR
    # 数据来自官网尺码指南（customer-service/size-guide/women|men），按商品所属类目匹配
    "SIZE_CHART_DIR": ARKET_BASE / "publication" / "size",
    "SIZE_CHART_IMAGE_DIR": ARKET_BASE / "publication" / "size_image",
    "STORE_DIR": ARKET_BASE / "document" / "store",
    "OUTPUT_DIR": ARKET_BASE / "repulibcation",
    "TABLE_NAME": "arket_inventory",
    "PGSQL_CONFIG": PGSQL_CONFIG,
    "LINKS_FILE": ARKET_BASE / "publication" / "product_links.txt",
    # 类目路径（/en-gb/ 后面那段）-> 默认性别（以商品自身 pr_gender 为准）
    # 正价类目里不含打折商品，打折商品只在 sale/ 下，所以 sale 必须一起抓，否则一打折就会从链接里消失
    "COLLECTIONS": {
        "women/clothing": "Women",
        "women/accessories": "Women",
        "women/bags": "Women",
        "men/clothing": "Men",
        "men/accessories": "Men",
        "sale/women": "Women",
        "sale/men": "Men",
    },
    # 商品主类目（categoryUri 第一段）不在这里的不收（women/clothing 里混有 homeware / children 的商品）
    "ALLOWED_TOP_CATEGORIES": ["women", "men"],
    # categoryUri 里含这些段的不收（只要衣服和配件，不要鞋）
    "EXCLUDE_CATEGORY_SEGMENTS": ["shoes"],
    # 商品类型（pr_presentation_product_type_desc）含这些词的不收
    "EXCLUDE_PRODUCT_TYPE_KEYWORDS": [
        "Shoes", "Sandals", "Trainers", "Boots", "Slippers", "Clogs", "Shoelaces", "Book",
    ],
    # None = 全部保留；设为 ["ARKET"] 则只保留自有品牌（官网也卖 adidas / Veja 等第三方品牌）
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
