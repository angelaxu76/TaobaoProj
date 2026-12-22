"""
鞋子 AI 视角旋转实验 —— 第二轮（Camper，实验用，不接入正式流水线）。

第一轮结论：C 组（nano-banana-3 + 参考图 + 模型画白底）商品一致性最好，但转动幅度
太小，很多张几乎没转。这一轮只在 C 的基础上解决"转动幅度"：

    E_nb3_refs4_strong   4 张参考图 + 加强旋转提示词 + 按视角区分一双/单只
    F_nb3_refs2_strong   2 张相邻视角参考图 + 加强旋转提示词 + 按视角区分一双/单只

输入跟第一轮共用 ai_rotate_lab\\input\\ 和 codes.txt；输出到 ai_rotate_lab\\output_r2\\，
第一轮 output\\ 不动。对比图：原图 | 第一轮 C | E | F。

运行：python ops/shoe_angle_ai/run_shoe_angle_lab_camper_r2.py
"""
import csv
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(_HERE)))  # project root

import time
from PIL import Image, ImageDraw, ImageFont

from common.ai.image import GrsAIClient
from config import GRSAI_API_KEY, GRSAI_HOST
from ops.shoe_angle_ai import run_shoe_angle_lab_camper as r1

# ============================================================
# 第二轮参数
# ============================================================
OUT_DIR = r1.LAB_DIR / "output_r2"
R1_C_DIR = r1.OUT_DIR / "C_nb3_refs"           # 第一轮 C 组，放进对比图当基线

MODEL = "nano-banana-3"
ASPECT_RATIO = "1:1"
IMAGE_SIZE = "2K"

ROTATE_DIRECTION = "LEFT"
# 第一轮写 15° 实际转动明显不足，这里提示词里要求 30°，目标是实际看起来 15° 左右
ASKED_DEGREES = 30
# 按视角单独指定角度（第三轮用），没写的视角用 ASKED_DEGREES
DEGREES_BY_VIEW: dict[str, float] = {}

TARGET_SUFFIXES = ["_1", "_2", "_3", "_4", "_5"]

# Camper 固定 5 个视角（5 个样本编码都核对过）
VIEWS = {
    "_1": {"count": "a PAIR of shoes (two shoes)", "view": "front three-quarter view", "overhead": False},
    "_2": {"count": "a PAIR of shoes (two shoes)", "view": "top-down view from above", "overhead": True},
    "_3": {"count": "ONE single shoe",             "view": "side profile view",        "overhead": False},
    "_4": {"count": "ONE single shoe, sole facing the camera", "view": "view of the outsole", "overhead": True},
    "_5": {"count": "a PAIR of shoes (two shoes)", "view": "rear three-quarter view",  "overhead": False},
}

# F 组：每个目标图只给 2 张参考，挑转过去之后最可能露出来的那几面
REFS_2 = {
    "_1": ["_3", "_5"],
    "_2": ["_1", "_3"],
    "_3": ["_1", "_5"],
    "_4": ["_3", "_1"],
    "_5": ["_3", "_1"],
}

GROUPS = {
    "E": {"dir": "E_nb3_refs4_strong", "refs": "all"},
    "F": {"dir": "F_nb3_refs2_strong", "refs": "two"},
}

MAX_WORKERS = 3
MAX_RETRIES = 1
RETRY_DELAY = 8.0
RATE_LIMIT_SLEEP = 2.0


# ============================================================
# 提示词
# ============================================================
def build_prompt(suffix: str, n_refs: int, direction: str = ROTATE_DIRECTION) -> str:
    v = VIEWS[suffix]
    side, other = ("left", "right") if direction.upper() == "LEFT" else ("right", "left")
    deg = DEGREES_BY_VIEW.get(suffix, ASKED_DEGREES)

    if v["overhead"]:
        move = (f"Keep looking at the shoe(s) from roughly the same {v['view']}, but tilt and orbit "
                f"the camera about {deg:g} degrees toward the {side}, so the {side} side wall "
                f"of the shoe(s) becomes clearly visible and the outline is no longer symmetric as in img_1.")
    else:
        move = (f"Orbit the camera about {deg:g} degrees to the {side} around the vertical axis "
                f"of the shoe(s). Surfaces on the {side} that were hidden or seen edge-on in img_1 must "
                f"now be clearly visible, and the {other} side becomes narrower or partly hidden.")

    refs = ""
    if n_refs:
        refs = (f"img_2 to img_{n_refs + 1} are other photos of the SAME product from other angles. "
                "Use them as the ground truth for every surface that becomes visible after the camera "
                "move (shape, material, stitching, logo, heel, sole). Do not copy their composition "
                "and do not put them in the output. ")

    return (
        f"img_1 is a white-background e-commerce photo showing {v['count']}, {v['view']}. "
        f"{refs}"
        f"Re-photograph the exact same product from a NEW camera position. {move} "
        "The angle change must be obvious at first glance — an output that looks nearly identical "
        "to img_1 is a failure. "
        f"The output must show {v['count']}, same arrangement as img_1, nothing else: "
        "no extra shoes, no inset, no collage, no text. "
        "The product itself must not change: same shape, proportions, colors, materials, "
        "logo and lettering, stitching, perforations, laces, heel and sole pattern. "
        "Do not invent details; anything newly visible must match the reference photos. "
        "Keep the shoe(s) about the same size in the frame as img_1. "
        "Background: flat pure white (#FFFFFF), only a soft contact shadow under the sole(s). "
        "Photorealistic studio product photography, sharp focus."
    )


# ============================================================
def _run_one(client, limiter, urls, code, suffix, gkey) -> dict:
    g = GROUPS[gkey]
    out_dir = OUT_DIR / g["dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    out_stem = out_dir / f"{code}{suffix}"
    rec = {"code": code, "suffix": suffix, "group": gkey, "status": "", "note": "", "file": ""}

    existing = r1._find_existing(out_stem, gkey)
    if existing:
        rec.update(status="skip", file=str(existing))
        return rec

    ref_suffixes = ([s for s in TARGET_SUFFIXES if s != suffix] if g["refs"] == "all"
                    else REFS_2[suffix])
    refs = [urls[(code, s)] for s in ref_suffixes if (code, s) in urls][: r1.MAX_URLS - 1]
    target = urls[(code, suffix)]
    call_urls = [target] + refs if refs else [target, target]
    prompt = build_prompt(suffix, len(refs))
    rec["note"] = f"参考图 {len(refs)} 张 {ref_suffixes}"

    result_url = None
    for attempt in range(MAX_RETRIES + 1):
        if attempt:
            time.sleep(RETRY_DELAY)
        limiter.acquire()
        try:
            result_url = client.generate_and_wait(
                urls=call_urls, prompt=prompt, model=MODEL,
                aspect_ratio=ASPECT_RATIO, image_size=IMAGE_SIZE, negative_prompt=None,
            )
        except Exception as e:
            print(f"[{gkey}][{code}{suffix}] 调用异常: {e}")
        if result_url:
            break

    if not result_url:
        rec["status"] = "fail"
        return rec
    try:
        path, fmt = r1._save_result(gkey, result_url, out_stem)
        rec.update(status="ok", file=str(path), note=f"{rec['note']} {fmt}")
    except Exception as e:
        rec.update(status="fail", note=f"下载/保存失败: {e}")
    return rec


def _existing(dir_: Path, code: str, suffix: str) -> Path | None:
    for ext in (".png", ".jpg"):
        p = dir_ / f"{code}{suffix}{ext}"
        if p.is_file():
            return p
    return None


def _build_compare(codes: list[str], tile: int = 420) -> None:
    cmp_dir = OUT_DIR / "compare"
    cmp_dir.mkdir(parents=True, exist_ok=True)
    cols = [("原图", None), ("第一轮 C", R1_C_DIR)] + [(k, OUT_DIR / g["dir"]) for k, g in GROUPS.items()]
    try:
        font = ImageFont.truetype("msyh.ttc", 22)
    except Exception:
        font = ImageFont.load_default()
    label_h = 34

    for code in codes:
        rows = [s for s in TARGET_SUFFIXES if r1._local_image(code, s)]
        sheet = Image.new("RGB", (tile * len(cols), (tile + label_h) * len(rows)), "white")
        draw = ImageDraw.Draw(sheet)
        for r, s in enumerate(rows):
            y = r * (tile + label_h)
            for c, (name, d) in enumerate(cols):
                x = c * tile
                p = r1._local_image(code, s) if d is None else _existing(d, code, s)
                draw.text((x + 8, y + 4), f"{code}{s}  {name}", fill="black", font=font)
                if p:
                    im = Image.open(p).convert("RGB")
                    im.thumbnail((tile, tile))
                    sheet.paste(im, (x + (tile - im.width) // 2, y + label_h + (tile - im.height) // 2))
                else:
                    draw.text((x + tile // 2 - 30, y + label_h + tile // 2), "（无）", fill="gray", font=font)
        out = cmp_dir / f"{code}_compare.jpg"
        sheet.save(out, quality=90)
        print(f"[对比图] {out}")


def main() -> None:
    codes = r1._read_codes()
    if not codes:
        print(f"{r1.CODES_TXT} 里没有商品编码")
        return

    urls = r1._upload_inputs(codes)   # 图已在 R2 上，重传一遍保证跟 input 一致，很快
    tasks = [(c, s, g) for c in codes for s in TARGET_SUFFIXES if (c, s) in urls for g in GROUPS]
    print(f"编码 {len(codes)} 个，任务 {len(tasks)} 个（组: {list(GROUPS)}），"
          f"{ROTATE_DIRECTION}，提示词要求 {ASKED_DEGREES}°\n")

    client = GrsAIClient(api_key=GRSAI_API_KEY, host=GRSAI_HOST)
    limiter = r1._RateLimiter(RATE_LIMIT_SLEEP)
    records = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futs = [pool.submit(_run_one, client, limiter, urls, c, s, g) for c, s, g in tasks]
        for i, f in enumerate(as_completed(futs), 1):
            rec = f.result()
            records.append(rec)
            print(f"[{i}/{len(tasks)}] {rec['group']} {rec['code']}{rec['suffix']}: {rec['status']} {rec['note']}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUT_DIR / "results.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["code", "suffix", "group", "status", "note", "file"])
        w.writeheader()
        w.writerows(sorted(records, key=lambda r: (r["code"], r["suffix"], r["group"])))

    _build_compare(codes)
    ok = sum(r["status"] in ("ok", "skip") for r in records)
    print(f"\n完成 {ok}/{len(records)}，结果在 {OUT_DIR}")


if __name__ == "__main__":
    main()
