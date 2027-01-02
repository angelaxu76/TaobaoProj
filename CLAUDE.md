# TaobaoProj — 项目说明（供 Claude 参考）

## 项目概述

英国品牌代购运营自动化系统。核心功能：
- 从英国各大供应商网站抓取商品信息（价格、库存、尺码）
- 写入本地 PostgreSQL 数据库
- 生成淘宝/精雅渠道所需的上架 Excel、价格 Excel、菜鸟绑货 Excel
- 生成商品详情 HTML 页面、淘宝标题

运营品牌：Barbour、Camper、Clarks（精雅渠道）、ECCO、GEOX、Birkenstock、SCARPA、REISS、Marks & Spencer

---

## 顶层目录结构

```
TaobaoProj/
├── cfg/            全局配置（路径、数据库、品牌参数、定价策略）
├── config.py       配置统一入口，从 cfg/ 聚合再导出
├── brands/         各品牌专属逻辑（抓取、数据库、发布流水线）
│   ├── barbour/
│   ├── birkenstock/   （旧脚本在 legacy/）
│   ├── camper/
│   ├── clarks/
│   ├── ecco/
│   ├── geox/
│   ├── marksandspencer/
│   ├── reiss/
│   └── scarpa/
├── cainiao/        菜鸟仓储绑货、货品更新、HS Code Excel 生成（常用，从 channels/jingya/ 移出）
│   └── hscode/     海关备案：brands/（品牌层，取数据+判断类目）→ categories.py（类目层，与品牌无关）；
│                   海关编码/商品类目统一在 cainiao/hscode_config.py；入口 run_hscode_from_order_pipeline.py
├── channels/       销售渠道逻辑（淘宝、精雅）
│   ├── jingya/     精雅渠道（主力）
│   └── taobao/
├── common/         跨品牌/渠道的公共工具（见下方详细说明）
├── ops/            运营入口脚本（直接运行的 CLI）
│   ├── pricing/    价格相关操作
│   └── stock/      库存相关操作
├── creative/       淘宝商品素材（文案生成，后续短视频等），说明见 creative/__init__.py
├── analytics/      数据分析流水线
├── finance/        财务数据处理
├── helper/         底层工具脚本（图片处理/HTML转图/通用Excel工具）
├── research/       生意参谋数据研究
├── test/           测试脚本
└── _legacy/        旧代码存档（不维护）
```

---

## common/ 模块结构（2025-02 重构后）

原 `common/core/` 已按功能拆分到顶层子包，不再存在 `common/core/`。

```
common/
├── browser/        Chrome driver 与 Selenium 管理
│   ├── driver_auto.py      自动适配 Chrome 版本，构建 undetected_chromedriver
│   └── selenium_utils.py   共享 driver 池（get_driver / quit_driver）
├── image/          图片文件操作
│   ├── image_utils.py      copy_images_by_code()
│   ├── group_images_by_code.py
│   └── check_missing_images.py
├── ingest/         数据导入解析（完整版 TXT 解析）
│   ├── txt_parser.py       parse_txt_to_record() — 多品牌/多格式
│   └── txt_writer.py
├── maintenance/    维护工具
│   └── backup_and_clear.py
├── pricing/        价格计算与导出
│   ├── price_utils.py              calculate_discount_price() / calculate_jingya_prices()
│   └── export_discount_price.py    export_discount_excel()
├── product/        商品属性处理（类别/分类/尺码）
│   ├── category_utils.py   infer_style_category() — 从编码前缀推断类别
│   ├── shoe_style.py       birkenstock / scarpa 的 Style Category → 标题鞋型 + 发布类目（按官网类目，不扫全文）
│   ├── classifier.py       SHOE_KEYWORDS 等关键词分类器
│   ├── size_normalizer.py  尺码归一化
│   └── size_utils.py       clean_size_for_barbour()
├── publication/    发布 HTML 生成
│   ├── generate_html.py
│   ├── generate_html_FristPage.py
│   └── generate_html_noImage.py
├── stock/          库存数据导出
│   └── export_store_stock.py   export_store_stock_excel()
├── text/           文本生成与处理
│   ├── ad_sanitizer.py                     sanitize_text() / sanitize_features()
│   ├── translate.py                        safe_translate() — 腾讯云翻译
│   ├── generate_taobao_title.py            最新版标题生成入口
│   ├── generate_taobao_title_v1.py
│   ├── generate_taobao_title_apparel.py    服装类标题生成
│   ├── generate_taobao_title_outerwear.py  外套类标题生成
│   └── style_extractors.py
└── utils/          通用小工具
    ├── logger_utils.py     setup_logger()
    └── txt_parser.py       extract_product_info() — 简版字段提取
```

**import 规范示例：**
```python
from common.browser.selenium_utils import get_driver, quit_driver
from common.pricing.price_utils import calculate_jingya_prices
from common.product.size_utils import clean_size_for_barbour
from common.product.category_utils import infer_style_category
from common.text.translate import safe_translate
from common.text.ad_sanitizer import sanitize_text
from common.utils.logger_utils import setup_logger
from common.image.image_utils import copy_images_by_code
from common.utils.txt_parser import extract_product_info   # 简版
from common.ingest.txt_parser import parse_txt_to_record   # 完整版（多品牌）
```

---

## 配置体系（cfg/）

```
cfg/
├── settings.py         API_KEYS、SETTINGS（汇率/库存模式）、GLOBAL_CHROMEDRIVER_PATH
├── db_config.py        PGSQL_CONFIG（PostgreSQL 192.168.1.44）、BRAND_TABLE 映射
├── paths.py            BASE_DIR、DISCOUNT_EXCEL_DIR、ensure_all_dirs()
├── brand_config.py     BRAND_CONFIG — 各品牌路径/参数字典
├── brand_strategy.py   TAOBAO_STORES、BRAND_STRATEGY、BRAND_NAME_MAP、BRAND_DISCOUNT
├── publish_config.py   EXCEL_CONSTANTS_BASE/BY_BRAND、PUBLISH_RULES
├── size_ranges.py      SIZE_RANGE_CONFIG
├── brands/             各品牌专属配置文件
└── taobao_title_keyword_config.py  标题关键词配置
```

**使用方式：** 统一从 `config.py` 导入，不直接导 `cfg.*`（除非在 common/ 内部）：
```python
from config import BRAND_CONFIG, BRAND_NAME_MAP, PGSQL_CONFIG
```

---

## 数据库

- PostgreSQL，host: `192.168.1.44:5432`，dbname: `taobao_inventory_db`（当前 active）
- 各品牌独立表：`camper_inventory`、`barbour_inventory`、`clarks_inventory` 等
- 连接通过 `psycopg2`，配置见 `cfg/db_config.py`

---

## 品牌/渠道内部结构模式

每个品牌目录下通常包含：
- `supplier/`：各供应商抓取脚本（`*_fetch_info.py`、`*_get_links.py`）
- `database/`：DB 读写操作
- `pipeline/`：完整自动化流水线（抓取 → 入库 → 导出）
- `core/`：品牌专属工具（Barbour 有较多 core 文件）
- `legacy/`：旧脚本存档

精雅渠道（`channels/jingya/`）按操作类型分：
- `ingest/`：导入 TXT/Excel 到数据库
- `export/`：生成各类 Excel（发布、价格、SKU、宝贝ID）
- `pricing/`：定价策略、折扣计算、折扣候选商品导出
- `check/`：价格校验、鲸芽数据解析、商家编码重复检查
- `maintenance/`：库存维护、下架操作

---

## 运营入口（ops/）

直接运行的 CLI 脚本，修改文件内的参数后执行：

| 脚本 | 用途 |
|------|------|
| `ops/stock/run_set_stock_zero_by_codes.py` | 将 TXT 里指定商品编码的数据库库存设为 0（下架，会改数据库） |
| `ops/stock/run_export_low_stock_list.py` | 导出各品牌无货 / 低库存 / 断码商品清单到桌面 `remove_<品牌>.xlsx`（只导出，不改数据库） |
| `ops/stock/run_compare_db_vs_jingya_stock.py` | 核对数据库库存 vs 鲸芽导出 Excel 库存，输出差异报告（不改数据库） |
| `ops/pricing/run_taobao_profit_report.py` | 淘宝一口价利润率/倒挂检查（唯一在用版本），每品牌一个 Excel：利润率 / 倒挂需调价 / 高利润，参数在文件顶部；旧版检查脚本在 `ops/pricing/legacy/` |
| `ops/run_all_jingya_listing.py` | 鞋类品牌（clarks / camper / ecco / geox；birkenstock / scarpa 正式上架时在 `BRANDS_TO_RUN` 取消注释）上架流水线顺序执行 |
| `ops/run_all_jingya_listing_apparel.py` | 服装品牌（toast / arket / cos / marksandspencer）上架流水线顺序执行；与鞋类、Barbour 三个入口互不包含 |
| `ops/barbour/` | Barbour 上架流水线入口：单机全跑 / 双机主机 `_main` / 双机副机 `_worker` / 只重算导出 `run_export_only.py`，索引见 `ops/barbour/__init__.py` |
| `ops/blocklist/` | 发布黑名单（DB 表 `publish_blocklist`）：建表迁移、刷新折扣、导出/导入 Excel、手动加入/解除，索引见 `ops/blocklist/__init__.py` |
| `ops/creative/run_generate_copy_excel.py` | 生成卖点1/卖点2/推荐理由/短标题/宝贝名称 → 审核 Excel + 每店一个淘宝素材导入文件（不入库），配置 `cfg/creative_config.py` |
| `ops/creative/run_generate_video.py` | 商品图片（品牌 IMAGE_PROCESS 目录）→ 1:1 主图视频 + 视频清单（需 `pip install imageio-ffmpeg`）；鞋类 image_pipeline_runner 另调 `generate_3x4_for_codes_file()` 出 3:4 图片（裁剪在 `helper/image/crop_to_3x4.py`）和 3:4 视频；1:1 图由 `export_1x1_images()` 从 `image_process` 复制。8 个 image_pipeline_runner 改名后先导出图片到 `media\`，再生成 HTML，HTML 直接从 media 取图（`media_aspect="1x1"`，服装 `"3x4"`；没有图的商品不生成页面；不传则仍读 `IMAGE_PROCESS`，Barbour / REISS 用）。服装品牌（toast / arket / cos / marksandspencer）的 `image_process` 是长方形图，1:1 图和 1:1 视频改用 `IMAGE_CUTTER` 方图（`export_1x1_images(brand, src=...)` / `generate_videos_for_codes_file(..., images=...)`），3:4 仍从 `image_process` 出。成品都输出到共享盘 `media\<品牌>\`，见下方「上传素材目录」 |
| `ops/creative/run_collect_media.py` | 按商品编码列表（txt/xlsx，可不写品牌）把 `media\` 下的图片/视频汇总到 `media\_upload\<日期>_<批次>\`，图片（含页面图）在 `images\<类型>\`（复制到本机上传）、视频在 `videos\<类型>\`（虚拟机内程序上传），附缺失清单 |
| `ops/creative/run_collect_videos_from_store_excel.py` | 按淘宝店铺导出 Excel（商品ID / 商家编码 / 宝贝标题，品牌从标题识别）把各品牌 1:1 视频平铺汇总到 `media\_upload\<日期时间>_<Excel名>_video_1x1\`，附视频汇总清单 |
| `ops/creative/run_migrate_media.py` | 一次性：旧位置（`publication/image_1x1`、`document/video` 等）→ `media\`，默认 DRY_RUN |

**跳过已有素材**（clarks / camper / ecco / geox / birkenstock / scarpa / toast / marksandspencer 的 `image_pipeline_runner.py`；toast / marksandspencer 仅在开着 `RUN_1_DOWNLOAD` 时检查）：`common/media/pending.py` 的 `prepare_pending(brand, code_file)` 先查 `media\`，1:1/3:4 图片、视频和页面图（first_page / description / merged）七类齐全的商品跳过，其余写入 `publication_codes_pending.txt` 再处理；最后 `collect_media()` 按完整编码列表汇总到 `media\_upload\<日期>_<品牌>\`。跳过的商品不会生成详情页/首页图（toast 还包括尺码表图）。

**上传素材目录**：`MEDIA_BASE`（`cfg/paths.py`，本机 `E:\shared\GEI_SHARED\media`，VM 内走共享盘），按 品牌 / 类型_画幅 平铺：
`media\<品牌>\image_1x1\{code}__N_1x1.jpg`、`image_3x4\{code}__N_3x4.jpg`、`video_1x1\{code}_video_1x1.mp4`、`video_3x4\{code}_video_3x4.mp4`、`first_page\{code}_First.png`、`description\{code}_Details.png`、`merged\{code}_merged.jpg`、`manifest\视频清单_*.xlsx`。
路径统一用 `common/media/media_paths.py`（`media_dir` / `find_images` / `find_video` / `locate_brands` / 批量 `scan_media` / `scan_set`），不要自己拼；页面图在 `common/media/pages.py`：首页/详情页截图用 `trim_pages_to_media(brand, page)` 裁边后直接写进 media（HTML 和截图只是本地临时文件，不再写本地 `html_cutter`），合并图用 `export_page_images(brand)` 复制；品牌配置 `IMAGE_1X1` / `IMAGE_3X4` / `VIDEO_DIR` 仍可单独覆盖。

**发布黑名单**：核心库 `common/publication/publish_blocklist.py`，数据在 PostgreSQL 表 `publish_blocklist`（不再用 Excel）。
`generate_publication_excel_*.py` 调 `load_publish_blocklist()` 过滤；`release_on_discount=TRUE` 的商品在供应商打折后自动放行。
判断是否打折统一用 `common/pricing/discount_status.py` 的 `fetch_discount_status()`（Barbour 看 `barbour_offers`）。

---

## helper/ 与 channels/ 的边界

`helper/` 只放**底层工具**，不含业务逻辑：
- `helper/image/`：图片格式转换、裁剪、水印、反指纹等 — 被多个品牌 pipeline import，**不要移动**
- `helper/html/`：HTML → PNG 转换（Firefox/Selenium）— 同上，被品牌 pipeline import
- `helper/excel/`：仅保留纯通用工具（`split_excel_by_rows.py` 等）
- `helper/txt/`：adhoc 文本处理（硬编码路径，一次性用）

**业务相关的 Excel 脚本已归入渠道目录**（2025-02 整理）：
| 原位置 | 新位置 |
|--------|--------|
| `helper/excel/export_discount_candidates_excel.py` | `channels/jingya/pricing/` |
| `helper/excel/get_taobao_ids_from_discount_list.py` | `channels/jingya/pricing/` |
| `helper/excel/export_excel_from_jingya_copy.py` | `channels/jingya/check/parse_jingya_copy_to_excel.py` |
| `helper/excel/find_duplicate_codes_excel.py` | `channels/jingya/check/find_duplicate_item_id_codes.py` |
| `helper/excel/export_tb_item_ids_from_productCode.py` | `channels/jingya/export/export_item_ids_by_code.py` |

---

## 关键约定

- Python 3.13，Windows 11，ChromeDriver 路径：`D:\chromedriver\chromedriver.exe`
- 汇率固定在 `cfg/settings.py`（EXCHANGE_RATE = 9.7），不要硬编码
- `_legacy/` 和 `*/legacy/` 目录内的脚本**不维护**，只做参考
- 品牌 key 统一小写：`"barbour"`, `"camper"`, `"clarks"`, `"ecco"`, `"geox"`, `"birkenstock"`, `"scarpa"`
- Birkenstock 标准宽 / 窄宽是两个独立货号（各一个 TXT），官网商品页默认显示的是两种宽度合并后的库存，必须带宽度参数抓；SCARPA 货号只在详情页有，缓存在 `document\product_code_cache.json`
- Marks & Spencer 商品编码是 `{款号}-{颜色}`（如 `T385940-CHILLI`），商品编码里不能用 `_`：图片改名 / 合并图 / media 检查都按第一个 `_` 切编码。抓取用 requests 直接读页面 `__NEXT_DATA__`（`brands/marksandspencer/ms_api.py`），旧抓取和换脸脚本在 `legacy/`
- 海关备案的原产国按品牌配置在 `cainiao/hscode_config.py` 的 `ORIGIN_BY_BRAND`，没配置的用 `DEFAULT_ORIGIN`（越南）
- 所有 TXT 商品文件编码为 UTF-8
- 新增业务脚本优先放 `channels/jingya/` 对应子目录或 `ops/`，不放 `helper/`
- 各品牌 `prepare_jingya_listing.py`（Barbour 除外）的导出统一走 `channels/jingya/export/export_listing_excels.py` 的 `export_listing_excels(brand, 发布函数)`：鲸芽价格 → 等待价格导入（Excel 数 × 33 秒 + 60 秒）→ 鲸芽库存 → 淘宝店铺价格 → 新品发布；鲸芽有了价格才能导库存，顺序不要改
- 鲸芽导出 Excel 统一放 `JINGYA_EXPORT_DIR`（本机 `E:\shared\GEI_SHARED\jingya_export`），文件名 `<品牌>_jingya_export*.xlsx`；查找统一用 `channels/jingya/ingest/jingya_export_file.py` 的 `find_jingya_export_file(brand)`（找不到时回退旧的按品牌子目录 GEI*.xlsx）
- 淘宝店铺导出价格 Excel 统一放 `STORE_PRICES_DIR`（本机 `E:\shared\GEI_SHARED\store_prices`），文件名 `<店铺>_<品牌>.xlsx`；查找统一用 `channels/jingya/pricing/store_price_files.py` 的 `list_store_price_files(brand)`（该品牌在统一目录一个文件都没有时才回退旧的 `<品牌>/store_prices/`）
- 店铺改价黑名单统一放 `PRICE_EXCLUDE_DIR`（本机 `E:\shared\GEI_SHARED\exclude`），文件名 `<品牌>_exclude.xlsx`，用 `price_exclude_file(brand)` 取；鲸芽库存排除名单同目录 `<品牌>_stock_exclude.xlsx`，用 `stock_exclude_path(brand)` 取；三类文件的运营说明见 `ops/运营输入文件放置说明.txt`
- 新品发布 Excel（`generate_publication_excels` / `generate_publication_excels_clothing`）统一输出到 `PUBLICATION_EXCEL_DIR`（本机 `E:\shared\GEI_SHARED\publication_excels`），文件名 `<品牌>_<性别>_<类目>.xlsx`；导出前由 `common/publication/publication_output.py` 把该品牌上一批移到 `_backup\`。图片和编码清单 txt 仍在各品牌 `OUTPUT_DIR`；Barbour 发布 Excel 不走这里（仍在 `PUBLICATION_DIR`，历史文件会被 `allocate_supplier_and_price.py` 读取）
