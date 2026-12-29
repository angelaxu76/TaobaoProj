# -*- coding: utf-8 -*-
"""
以官网类目 / 官网鞋面材质为准的鞋类品牌（birkenstock / scarpa）。

老品牌（camper / clarks / ecco / geox）的标题鞋型、发布类目、材质都是在 TXT 全文里扫关键词，
这两个品牌不能这样做：
  - Birkenstock 合成革款的资料里写着"鞋垫：真皮 / 内里：反毛皮"，全文扫描会把鞋面误标成牛皮，税号也跟着错；
  - SCARPA 的低帮鞋描述里常出现 boot，会被归到靴子。
所以抓取脚本把官网类目归一成下面的 key 写进 TXT 的 Style Category，鞋面材质写进 Product Material，
标题、发布 Excel 直接读这两个字段。

新增品牌要用这套规则：抓取脚本输出这里的 key，并把品牌加进 SITE_STYLE_BRANDS。
"""
from __future__ import annotations

import re
from typing import NamedTuple

SITE_STYLE_BRANDS = {"birkenstock", "scarpa"}


class ShoeStyle(NamedTuple):
    title_cn: str           # 淘宝标题里的鞋型
    publish_category: str   # 发布 Excel 类目：靴子 / 凉鞋拖鞋 / 其他休闲鞋


# key 写入库存表 style_category（VARCHAR(20)，不能超长）。
# 菜鸟货品名按关键词判断：含 boot → 靴子；含 sandal / slipper / mule → 凉鞋；其余休闲鞋，key 的用词要与之匹配。
SHOE_STYLES: dict[str, ShoeStyle] = {
    # 靴
    "boots":               ShoeStyle("短靴", "靴子"),
    "hiking boots":        ShoeStyle("徒步靴", "靴子"),
    "mountain boots":      ShoeStyle("登山靴", "靴子"),
    # 凉鞋 / 拖鞋
    "slide sandals":       ShoeStyle("凉拖鞋", "凉鞋拖鞋"),   # 一字带 / 两条带，脚后跟没有带子
    "thong sandals":       ShoeStyle("人字拖", "凉鞋拖鞋"),
    "strap sandals":       ShoeStyle("凉鞋", "凉鞋拖鞋"),     # 后跟带 / 多条带
    "clog mules":          ShoeStyle("包头拖鞋", "凉鞋拖鞋"),
    "slippers":            ShoeStyle("居家拖鞋", "凉鞋拖鞋"),
    # 户外 / 运动
    "climbing shoes":      ShoeStyle("攀岩鞋", "其他休闲鞋"),
    "trail running shoes": ShoeStyle("越野跑鞋", "其他休闲鞋"),
    "approach shoes":      ShoeStyle("徒步鞋", "其他休闲鞋"),
    "hiking shoes":        ShoeStyle("徒步鞋", "其他休闲鞋"),
    # 日常
    "loafers":             ShoeStyle("乐福鞋", "其他休闲鞋"),
    "ballet flats":        ShoeStyle("芭蕾鞋", "其他休闲鞋"),
    "casual shoes":        ShoeStyle("休闲鞋", "其他休闲鞋"),
}
DEFAULT_STYLE = "casual shoes"

# 名字里带皮革词、实际是合成革的材料，判断材质前要先去掉。
# Birko-Flor Nubuck / Birko-Flor Patent / Birkibuc 都是勃肯的合成革，不是磨砂皮、漆皮。
_FAKE_LEATHER_RE = re.compile(
    r"birko-?\s?flor\W*(?:nubuck|patent|leather)?|birkibuc|microsuede"
    r"|(?:vegan|synthetic|faux|imitation)[\s-]+(?:leather|suede|nubuck)", re.IGNORECASE)


def txt_field(content: str, name: str) -> str:
    m = re.search(rf"^{re.escape(name)}\s*:[ \t]*(.*)$", content or "", re.MULTILINE)
    value = m.group(1).strip() if m else ""
    return "" if value.lower() == "no data" else value


def real_upper_material(content: str) -> str:
    """TXT 的 Product Material（鞋面），去掉冒名的合成革词"""
    return _FAKE_LEATHER_RE.sub(" ", txt_field(content, "Product Material")).strip()


def site_shoe_style(brand: str, content: str) -> ShoeStyle | None:
    """TXT 内容 → 官网类目对应的鞋型；不属于 SITE_STYLE_BRANDS 返回 None（调用方走原来的关键词扫描）。"""
    if (brand or "").lower() not in SITE_STYLE_BRANDS:
        return None
    return SHOE_STYLES.get(txt_field(content, "Style Category").lower(), SHOE_STYLES[DEFAULT_STYLE])
