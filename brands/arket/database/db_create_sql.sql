DROP TABLE IF EXISTS arket_inventory;

CREATE TABLE arket_inventory (
    id SERIAL PRIMARY KEY,

    -- 基础信息
    product_code VARCHAR(200) NOT NULL,               -- 商品编码（10 位货号 = 7 位款号 + 3 位颜色），如 1300864013
    product_url TEXT NOT NULL,                        -- 商品链接
    size VARCHAR(30) NOT NULL,                        -- 尺码，如 XS、36、28、One Size、XS/S、100x32
    gender VARCHAR(10),                               -- 性别：Women、Men、Unisex

    -- 商品补充字段
    product_description TEXT,                         -- 商品描述（来自 TXT）
    product_title TEXT,                               -- 商品标题（英文名称）
    style_category VARCHAR(50),                       -- 商品分类（pr_product_type_name），如 Jumper、Trousers、Coat
    color VARCHAR(100),                               -- 颜色（中文，导入 TXT 时由 Product Color 翻译）
    product_material TEXT,                            -- 材质（来自 TXT 的 Product Material）
    feature TEXT,                                     -- 卖点/技术规格（来自 TXT 的 Feature）

    -- 淘宝&渠道绑定信息（用于淘经销对接）
    channel_product_id VARCHAR(50),                   -- 渠道产品 ID（整个商品）
    channel_item_id VARCHAR(50),                      -- 渠道货品 ID（SKU 对应）
    item_id VARCHAR(50),                              -- 淘宝宝贝ID
    skuid VARCHAR(50),                                -- 淘宝 SKU ID
    sku_name VARCHAR(200),                            -- SKU 规格名

    -- 库存与价格
    ean VARCHAR(50),                                  -- 官网尺码 SKU（items[].ean，13 位 = 货号 + 3 位尺码）
    stock_count INTEGER DEFAULT 0,                    -- 实际库存数量
    original_price_gbp NUMERIC(10, 2),                -- 原价（单位 GBP）
    discount_price_gbp NUMERIC(10, 2),                -- 折扣价（单位 GBP）
    jingya_untaxed_price NUMERIC(10, 2),              -- 鲸芽经销商未税价格（CNY）
    taobao_store_price NUMERIC(10, 2),                -- 淘宝店铺销售价格（CNY）

    -- 状态控制
    last_checked TIMESTAMP DEFAULT CURRENT_TIMESTAMP, -- 最后检查时间
    is_published BOOLEAN DEFAULT FALSE,               -- 是否已发布（平台上架状态）

    -- 唯一约束：同一商品+尺码唯一
    UNIQUE (product_code, size)
);
