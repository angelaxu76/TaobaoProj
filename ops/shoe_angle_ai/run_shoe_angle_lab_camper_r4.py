"""
鞋子 AI 视角旋转实验 —— 第四轮：重复性测试（Camper，实验用，不接入正式流水线）。

问题：第三轮 G 组（nano-banana-3 + 2 张参考 + 15°）下，部分 _1 图几乎没转、
个别转过头。这是图片本身决定的，还是每次生成的随机结果？

做法：同一参数对这几张图各再跑 RUNS 次（加上第三轮那一次 = 每张 RUNS+1 个样本），
并给每个结果算"轮廓变化度"：
    抠出鞋子轮廓（非白像素）→ 按外接框裁剪、缩放到同一尺寸 → 跟原图轮廓算 IoU
    变化度 = 1 - IoU，越接近 0 越像原图（没转），越大变化越大（可能转过头）

输出：ai_rotate_lab\\output_r4\\
    run1 ~ runN\\       每次的结果
    compare\\           每张图一行：原图 | 第三轮 G | run1..runN，标注变化度
    scores.csv         所有样本（含前三轮同图）的变化度

运行：python ops/shoe_angle_ai/run_shoe_angle_lab_camper_r4.py
"""
import csv
import os
import sys
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(_HERE)))  # project root

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ops.shoe_angle_ai import run_shoe_angle_lab_camper as r1
from ops.shoe_angle_ai import run_shoe_angle_lab_camper_r2 as r2

# ── 本轮参数 ────────────────────────────────────────────────────────────────
CODES = ["K101098-015", "K101163-001", "K201885-014",   # 第三轮 15° 几乎没转
         "K201976-001"]                                  # 第三轮 15° 转过头
SUFFIX = "_1"
RUNS = 4
# 轮廓变化度：用前几轮结果校验过，白鞋白底时轮廓抠不准，数值跟肉眼判断对不上，先关掉
SCORE = False

R2_OUT = r2.OUT_DIR                                      # 第二轮输出（取 F 组 30° 做参照）
R3_G_DIR = r1.LAB_DIR / "output_r3" / "G_nb3_refs2_15deg"

r2.OUT_DIR = r1.LAB_DIR / "output_r4"
r2.TARGET_SUFFIXES = [SUFFIX]
r2.DEGREES_BY_VIEW = {SUFFIX: 15}
r2.GROUPS = {f"run{i}": {"dir": f"run{i}", "refs": "two"} for i in range(1, RUNS + 1)}
r1._read_codes = lambda: CODES


# ── 轮廓变化度 ──────────────────────────────────────────────────────────────
def _mask(path: Path, size: int = 256, thresh: int = 235) -> np.ndarray:
    """非白像素 = 鞋子（阈值放低一点，把很淡的接地阴影排除掉），按外接框裁剪后缩放。"""
    g = np.asarray(Image.open(path).convert("L"))
    m = g < thresh
    ys, xs = np.where(m)
    if len(xs) == 0:
        return np.zeros((size, size), bool)
    crop = m[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
    return np.asarray(Image.fromarray(crop.astype(np.uint8) * 255).resize((size, size))) > 127


def change_score(orig: Path, out: Path) -> float:
    a, b = _mask(orig), _mask(out)
    union = (a | b).sum()
    return round(1 - (a & b).sum() / union, 3) if union else 0.0


# ── 对比图 + 打分 ───────────────────────────────────────────────────────────
def _build_compare(codes: list[str], tile: int = 360) -> None:
    out_dir = r2.OUT_DIR
    cmp_dir = out_dir / "compare"
    cmp_dir.mkdir(parents=True, exist_ok=True)
    cols = ([("原图", None), ("第三轮 G", R3_G_DIR)]
            + [(k, out_dir / g["dir"]) for k, g in r2.GROUPS.items()])
    # 参照：同一张图在其他轮的结果，只进 scores.csv，不进对比图
    refs = [("第一轮 C(15°,4参考)", r1.OUT_DIR / "C_nb3_refs"),
            ("第二轮 F(30°,2参考)", R2_OUT / "F_nb3_refs2_strong")]
    try:
        font = ImageFont.truetype("msyh.ttc", 20)
    except Exception:
        font = ImageFont.load_default()
    label_h = 30

    rows_csv = []
    sheet = Image.new("RGB", (tile * len(cols), (tile + label_h) * len(codes)), "white")
    draw = ImageDraw.Draw(sheet)
    for r, code in enumerate(codes):
        orig = r1._local_image(code, SUFFIX)
        y = r * (tile + label_h)
        for c, (name, d) in enumerate(cols):
            x = c * tile
            p = orig if d is None else r2._existing(d, code, SUFFIX)
            label = f"{code} {name}"
            if SCORE and p and d is not None:
                s = change_score(orig, p)
                label += f"  变化 {s:.2f}"
                rows_csv.append({"code": code, "sample": name, "change": s, "file": str(p)})
            draw.text((x + 6, y + 4), label, fill="black", font=font)
            if p:
                im = Image.open(p).convert("RGB")
                im.thumbnail((tile, tile))
                sheet.paste(im, (x + (tile - im.width) // 2, y + label_h + (tile - im.height) // 2))
        for name, d in refs:
            p = r2._existing(d, code, SUFFIX)
            if SCORE and p:
                rows_csv.append({"code": code, "sample": name, "change": change_score(orig, p), "file": str(p)})

    out = cmp_dir / f"repeat{SUFFIX}_compare.jpg"
    sheet.save(out, quality=90)
    print(f"[对比图] {out}")
    if not SCORE:
        return

    with open(out_dir / "scores.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["code", "sample", "change", "file"])
        w.writeheader()
        w.writerows(rows_csv)
    print("\n轮廓变化度（1-IoU，越小越像原图）：")
    for code in codes:
        vals = [f"{r['sample']}={r['change']:.2f}" for r in rows_csv if r["code"] == code]
        print(f"  {code}: " + "  ".join(vals))


r2._build_compare = _build_compare

if __name__ == "__main__":
    r2.main()
