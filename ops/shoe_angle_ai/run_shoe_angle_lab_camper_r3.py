"""
鞋子 AI 视角旋转实验 —— 第三轮（Camper，实验用，不接入正式流水线）。

第二轮结论：提示词写 30° 后转动够了，但 _1（前 3/4）、_5（后 3/4）转过头，
前 3/4 被转成了后 3/4。这一轮只重跑这两个视角：
    G_nb3_refs2_15deg   2 张相邻视角参考图（同第二轮 F），提示词角度改为 15°
_2/_3/_4 沿用第二轮 F 的 30° 结果，不重跑。

输出：ai_rotate_lab\\output_r3\\，前两轮不动。
对比图：原图 | 第一轮 C | 第二轮 F | 第三轮 G

运行：python ops/shoe_angle_ai/run_shoe_angle_lab_camper_r3.py
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(_HERE)))  # project root

from PIL import Image, ImageDraw, ImageFont

from ops.shoe_angle_ai import run_shoe_angle_lab_camper as r1
from ops.shoe_angle_ai import run_shoe_angle_lab_camper_r2 as r2

# ── 本轮参数：直接覆盖第二轮模块里的配置，复用它的生成逻辑 ──────────────────
R2_F_DIR = r2.OUT_DIR / "F_nb3_refs2_strong"

r2.OUT_DIR = r1.LAB_DIR / "output_r3"
r2.TARGET_SUFFIXES = ["_1", "_5"]
r2.DEGREES_BY_VIEW = {"_1": 15, "_5": 15}
r2.GROUPS = {"G": {"dir": "G_nb3_refs2_15deg", "refs": "two"}}


def _build_compare(codes: list[str], tile: int = 420) -> None:
    cmp_dir = r2.OUT_DIR / "compare"
    cmp_dir.mkdir(parents=True, exist_ok=True)
    cols = [("原图", None), ("第一轮 C", r2.R1_C_DIR), ("第二轮 F 30°", R2_F_DIR),
            ("第三轮 G 15°", r2.OUT_DIR / r2.GROUPS["G"]["dir"])]
    try:
        font = ImageFont.truetype("msyh.ttc", 22)
    except Exception:
        font = ImageFont.load_default()
    label_h = 34

    for code in codes:
        rows = [s for s in r2.TARGET_SUFFIXES if r1._local_image(code, s)]
        sheet = Image.new("RGB", (tile * len(cols), (tile + label_h) * len(rows)), "white")
        draw = ImageDraw.Draw(sheet)
        for r, s in enumerate(rows):
            y = r * (tile + label_h)
            for c, (name, d) in enumerate(cols):
                x = c * tile
                p = r1._local_image(code, s) if d is None else r2._existing(d, code, s)
                draw.text((x + 8, y + 4), f"{code}{s}  {name}", fill="black", font=font)
                if p:
                    im = Image.open(p).convert("RGB")
                    im.thumbnail((tile, tile))
                    sheet.paste(im, (x + (tile - im.width) // 2, y + label_h + (tile - im.height) // 2))
        out = cmp_dir / f"{code}_compare.jpg"
        sheet.save(out, quality=90)
        print(f"[对比图] {out}")


r2._build_compare = _build_compare

if __name__ == "__main__":
    r2.main()
