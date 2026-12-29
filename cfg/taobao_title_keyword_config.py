# taobao_title_keyword_config.py
# 所有词表/映射/规则集中在这里（可维护的冒号逗号风格）

# -------------------------
# 基础颜色映射（你原来的 그대로搬过来）
# -------------------------
COLOR_MAP = {
    "black": "黑色", "white": "白色", "red": "红色", "navy": "深蓝色", "tan": "浅棕色",
    "brown": "棕色", "blue": "蓝色", "grey": "灰色", "gray": "灰色", "green": "绿色", "olive": "橄榄绿",
    "pink": "粉色", "burgundy": "酒红色", "beige": "米色", "cream": "奶油色",
    "silver": "银色", "gold": "金色", "stone": "石灰色", "orange": "橙色",
    "plum": "梅子色", "taupe": "灰褐色", "cola": "可乐色", "off white": "米白色",
    "pewter": "锡色", "rust": "铁锈红", "light tan": "浅棕褐", "dark tan": "深棕褐",
    # —— 新增更常见色名与组合 —— #
    "dark brown": "深棕色", "mid brown": "中棕色", "light brown": "浅棕色",
    "dark blue": "深蓝色", "light blue": "浅蓝色", "sky blue": "天蓝色", "denim": "牛仔蓝",
    "charcoal": "炭灰色", "khaki": "卡其色", "camel": "驼色", "sand": "沙色", "cognac": "干邑棕",
    "ivory": "象牙白", "cream white": "奶油白", "off-white": "米白色", "multicolor": "多色", "multi": "多色"
}

COLOR_KEYWORDS = [
    "black", "tan", "navy", "brown", "white", "grey", "gray", "off white", "blue",
    "silver", "olive", "cream", "red", "green", "beige", "cola", "pink",
    "burgundy", "taupe", "stone", "bronze", "orange", "walnut", "pewter",
    "plum", "yellow", "rust", "khaki", "camel", "charcoal", "cognac", "sand", "multi"
]

COLOR_GUESS = {
    "black": "黑色", "white": "白色", "off white": "米白色", "ecru": "米色",
    "brown": "棕色", "tan": "棕色", "navy": "深蓝色", "blue": "蓝色", "green": "绿色",
    "red": "红色", "beige": "米色", "grey": "灰色", "gray": "灰色", "charcoal": "炭灰色",
    "khaki": "卡其色", "camel": "驼色", "cognac": "干邑棕", "sand": "沙色"
}


# -------------------------
# 材质映射（标题里“主材质”）
# -------------------------
MATERIAL_CANON_MAP = {
    "小牛皮": ["calfskin", "calf skin"],
    "头层牛皮": ["full grain", "full-grain"],
    "漆皮": ["patent leather", "patent"],
    "磨砂皮": ["nubuck"],
    "反毛皮": ["suede"],
    "牛皮": ["leather", "genuine leather"],
    "网布": ["mesh"],
    "织物": ["textile", "fabric"],
    "帆布": ["canvas"],
    "合成材质": ["synthetic"]
}

# 用于清理英文残留（可选：把英文词替换成中文）
TERM_REPLACE_MAP = {
    "防泼水": ["water resistant", "water-resistant"],
    "防水": ["waterproof", "gore tex", "gore-tex", "goretex", "gtx", "abx"],
    "头层牛皮": ["full grain", "full-grain"],
    "真皮": ["genuine leather"],
    "漆皮": ["patent leather"],
    "牛皮": ["leather"],
    "磨砂皮": ["nubuck"],
    "反毛皮": ["suede"],
    "织物": ["textile"],
    "网布": ["mesh"],
    "帆布": ["canvas"],
    "合成材质": ["synthetic"]
}

# -------------------------
# 鞋型（只选 1 个）：用“中文: [英文同义词...]”
# 说明：字典本身无序（py3.7+保持插入顺序），你按“优先级从高到低”写就行
# -------------------------
SHOE_TYPE_MAP = {
    # 靴类优先（你可按业务调整顺序）
    "雪地靴": ["snow boot", "snow boots"],
    "冬靴": ["winter boot", "winter boots"],
    "徒步靴": ["hiking boot", "hiking boots", "trek boot", "trek boots"],
    "马丁靴": ["combat boot", "combat boots"],
    "切尔西靴": ["chelsea"],
    "裸靴": ["ankle boot", "ankle boots", "bootie", "booties"],
    "系带靴": ["lace up boot", "lace-up boot", "lace up boots", "lace-up boots"],
    "短靴": ["boot", "boots"],

    # 皮鞋/乐福
    "孟克鞋": ["monk strap", "monk-strap"],
    "牛津鞋": ["oxford", "oxfords"],
    "德比鞋": ["derby", "derbys"],
    "布洛克鞋": ["brogue", "brogues"],
    "莫卡辛": ["moccasin", "moccasins", "moc"],
    "乐福鞋": ["loafer", "loafers", "penny loafer", "tassel loafer"],

    # 运动/休闲
    "跑步鞋": ["running shoe", "running shoes", "runner", "runners"],
    "健步鞋": ["walking shoe", "walking shoes"],
    "运动鞋": ["trainer", "trainers", "sport shoe", "sport shoes"],
    "休闲鞋": ["sneaker", "sneakers", "casual shoe", "casual shoes"],
    "板鞋": ["court shoe", "court shoes"],

    # 凉鞋/拖鞋
    "穆勒鞋": ["mule", "mules"],
    "一字拖": ["slide", "slides"],
    "人字拖": ["flip flop", "flip-flop", "flip flops", "flip-flops"],
    "拖鞋": ["slipper", "slippers"],
    "凉鞋": ["sandal", "sandals"],

    # 女鞋补充（可选）
    "芭蕾鞋": ["ballet", "ballet flat", "ballet flats"],
    "高跟鞋": ["pump", "pumps", "heel", "heels", "wedge", "wedges", "court"],
}

# -------------------------
# 功能特性（可多选）：中文 -> 同义词
# 你可以持续加词，不用写正则
# -------------------------
FEATURE_MAP = {
    "防水": ["waterproof", "gore tex", "gore-tex", "goretex", "gtx", "abx", "drytex", "aquatex"],
    "防泼水": ["water resistant", "water-resistant"],
    "透气": ["breathable", "mesh lining", "moisture wicking", "moisture-wicking"],
    "加绒": ["warm lined", "cosy lining", "cozy lining", "fleece lined", "fur lined"],
    "保暖": ["insulated", "thermal"],
    "防滑": ["non slip", "non-slip", "slip resistant", "slip-resistant", "grip", "traction", "mimic grip"],
    "橡胶底": ["rubber outsole", "rubber sole"],
    "轻盈": ["lightweight"],
    "缓震": ["cushioned", "cushioning"],
    "减震": ["shock absorbing", "shock-absorbing"],
    "记忆鞋垫": ["memory foam"],
    "可拆鞋垫": ["removable insole", "removable footbed"],
    "足弓支撑": ["arch support"],
    "一脚蹬": ["slip on", "slip-on"],
    "系带": ["lace up", "lace-up"],
    "拉链": ["zip", "zipped"],
    "魔术贴": ["velcro"],
    "宽楦": ["wide fit", "wide-width", "wide width", "wide"],
}

# -------------------------
# 羊毛/羊绒关键词（秋冬重点卖点）：命中后【必定】出现在标题中，且排在性别词后面，
# 超 60 字节截断时也会保留（不会像普通特性词那样被丢掉）。
# - 按顺序匹配，取第一个命中的（越具体的放越前面）
# - 英文按整词匹配（不区分大小写）；"lambskin"（小羊皮革）不算羊毛，不会命中
# - WOOL_IGNORE_PATTERNS：先从文本中剔除的洗涤说明等误判短语
# -------------------------
# 统一写成"羊绒"，方便运营在后台按"羊绒"一次搜出所有羊毛类商品
WOOL_KEYWORD_RULES = [
    ("羊绒", [
        r"cashmere", r"merino",
        r"lambs?['’]?\s?wool", r"lamb\s?fur", r"lamb",
        r"shearling", r"sheepskin", r"sheep\s?wool",
        r"wool(?:len)?", r"woolly", r"wooly",
    ]),
]

WOOL_IGNORE_PATTERNS = [
    r"(?:detergent|cycle|programme|program|wash|setting)\s+(?:\w+\s+){0,2}for\s+wool",
    r"wool\s+(?:cycle|wash|programme|program|setting|detergent)",
    # 仿羊毛 / 人造：不是真羊毛
    r"wool[\s-]+(?:touch|look|feel|effect|like)",
    r"(?:faux|fake|imitation|vegan|synthetic)[\s-]+(?:\w+[\s-]+)?(?:shearling|sheepskin|wool|lambswool|fur|lamb)",
]

# 特性合并：命中这两个/多个后，替换成一个（省字节更自然）
FEATURE_MERGE_RULES = [
    ({"加绒", "保暖"}, "加绒保暖"),
]

# 特性排序：强制某些词更靠前（比如“防水”极重要）
FEATURE_FORCE_FIRST = ["防水"]

# 每个标题最多保留多少个特性词
MAX_FEATURES = 3

# -------------------------
# 品牌差异（v1 只放“短码规则”和“是否加短码”）
# -------------------------
BRAND_SHORT_CODE_RULE = {
    "ecco": {"mode": "ecco_6", "enable": True},
    "camper": {"mode": "style", "enable": True},
    "clarks": {"mode": "style", "enable": True},
    "birkenstock": {"mode": "style", "enable": True},
    "scarpa": {"mode": "style", "enable": True},
    "default": {"mode": "style", "enable": False},
}

# 短码拼接是否加空格（你之前也在纠结空格；这里开关统一控制）
SHORT_CODE_JOIN_WITH_SPACE = True

# -------------------------
# 不足 60 字节补齐用（你也可以后续把“补齐词”改成由关键词触发而不是随机）
# -------------------------
FILLER_WORDS = [
    "新款", "百搭", "舒适", "潮流",  "时尚", "复古",
    "透气", "柔软", "减震", "轻盈", "耐穿", "通勤", "日常", 
]


MAX_SHOE_TYPES = 2  # 同时命中多个鞋型时，最多输出2个

# -------------------------
# 标题词语黑名单（涉及知识产权/品牌名等，生成后统一删除）
# 支持中文词和英文词（英文不区分大小写）
# -------------------------
TITLE_WORD_BLACKLIST = [
    # 示例（按需填写）：
    # "Gore-Tex",
    # "GORE-TEX",
    # "Vibram",
    "Brinkley",
    "Slide",
    "Kitly",
    "golf",
    "grace",
    "coach",
    "Ash",
    "Hunter",
    "高尔夫",
    "Belle",
]

# -------------------------
# ECCO 系列英文名 → 中文系列名（标题中输出为 "SOFT 7柔酷"）
# - key 用大写，按"最长前缀"匹配：SOFT 7 / SOFT 7 TRED / SOFT ZERO 都命中 "SOFT"；
#   需要更精确的名称时加更长的 key（如 "SOFT 7": "柔酷7号"），会优先于短 key
# - value 为空字符串 = 不加中文，只输出英文
# - 注意中文越长占用 60 字节越多，尽量 2~4 个字
# -------------------------
ECCO_SERIES_CN_MAP = {
    # ── 官方 / 国内常用叫法 ─────────────────────────
    "SOFT": "柔酷",
    "BIOM": "健步",
    "STREET 720": "街头",      # 官方名"街头720"；英文已含 720，这里只写"街头"避免标题出现 "STREET 720街头720"
    "RECEPTOR": "徒步",        # 官方宣传"徒步系列"（RECEPTOR XP 徒步）
    "EXOSTRIDE": "适动",
    "GRUUV": "灵动",           # 也有叫法"灵动混合"，需要的话改成 "灵动混合"
    "ULT-TRN": "奥途",
    "MX": "驱动",
    "COZMO": "科摩",
    "ASTIR": "雅跃",
    "LIVA": "丽芙",
    "SARTORELLE": "洒脱",
    "SCULPTED": "型塑",

    # ── 城市 / 地名系列（标准译名）─────────────────
    "LISBON": "里斯本",
    "HELSINKI": "赫尔辛基",
    "MELBOURNE": "墨尔本",
    "CHARLESTOWN": "查尔斯顿",
    "JAMESTOWN": "詹姆斯敦",
    "METROPOLE": "大都会",
    "METROPOLE VIENNA": "维也纳",
    "METROPOLE PRAGUE": "布拉格",
    "METROPOLE MILAN": "米兰",
    "METROPOLE LONDON": "伦敦",
    "METROPOLE VERONA": "维罗纳",
    "METROPOLE OSLO": "奥斯陆",
    "METROPOLE AMSTERDAM": "阿姆斯特丹",
    "METROPOLE SEOUL": "都市首尔",

    # ── 人名系列（音译）──────────────────────────
    "BELLA": "贝拉",
    "MARGOT": "玛格特",
    "VALERIE": "瓦莱丽",
    "ELAINA": "伊莲娜",
    "IRVING": "欧文",
    "FELICIA": "菲丽希亚",
    "ASTRID": "阿斯特丽德",

    # ── 英文词意译 ─────────────────────────────────
    "OFFROAD": "越野",
    "STREET": "街头",
    "CITY STRIDE": "城市漫步",
    "URBAN": "都市",
    "SNOW MOUNTAIN": "雪山",
    "GLACIA": "冰川",
    "CLASSIC": "经典",
    "DRESS CLASSIC": "经典正装",
    "XPEDITION": "远征",
    "WALKER": "步行者",

    # ── ECCO 自造词，暂无公认中文名（确认后填入）───────
    "GRAINER": "",
    "MOVE": "",
    "BYWAY": "步威",
    "TRACK": "",
    "TERRACRUISE": "热酷",
    "JOKE": "",

    # ── 具体型号（优先于上面的短 key）─────────────────
    "SOFT 7": "柔酷7号",
    "SOFT 10": "柔酷10号",
    "BIOM 2.0": "健步2.0",
    "BIOM C-TRAIL": "健步C踪迹",
    "RECEPTOR XP": "徒步XP",
    "SARTORELLE 25": "型塑25",
    "LIVA 35": "丽芙35",
    "GRUUV STUDIO": "灵动混合",
    "EXOSTRIKE": "突破",
}
