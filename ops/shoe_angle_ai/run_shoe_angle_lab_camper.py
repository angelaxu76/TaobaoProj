"""
鞋子 AI 视角旋转 —— 模型/输入方式对比实验（Camper，实验用，不接入正式流水线）。

目录（跟正式流水线的 image_cutter / image_rotated / publication_codes.txt 完全隔离）：
    D:\\TB\\Products\\camper\\ai_rotate_lab\\
    ├── codes.txt          商品编码，每行一个
    ├── input\\             原图（白底方图）：{编码}_1.jpg ~ {编码}_5.jpg
    │                       也可以直接放字母后缀 {编码}_F/C/L/P/T.jpg，脚本启动时自动改成数字
    │                       （F->1, C->2, L->3, P->4, T->5, DF->6, FF->7）
    └── output\\
        ├── A_nb2_same\\     nano-banana-2，同一张图传两次，现有提示词（= 现状基线）
        ├── B_nb3_same\\     nano-banana-3，同一张图传两次，现有提示词（只换模型）
        ├── C_nb3_refs\\     nano-banana-3，目标图 + 其余视角参考图，新提示词，模型画白底
        ├── D_nb3_alpha\\    nano-banana-3，同 C，但要求透明背景，再由脚本合成纯白底
        ├── compare\\        每个编码一张对比拼图：原图 | A | B | C | D
        └── results.csv     每张图每组的结果记录

用法：
    1. 编码写进 codes.txt，图片放进 input\\
    2. 终端已设置 R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY 环境变量
    3. python ops/shoe_angle_ai/run_shoe_angle_lab_camper.py

已生成的输出会跳过（断点续跑）；想重跑某一组就删掉对应子目录。
"""
import csv
import io
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(_HERE)))  # project root

import requests
from PIL import Image, ImageDraw, ImageFont

from common.ai.image import GrsAIClient
from common.ai.image.s3_utils import upload_local_file_to_r2
from brands.camper.helpers_local.rename_suffix import rename_letter_suffix_to_numbered
from brands.camper.pipeline.image_pipeline_step2_upload_to_r2 import R2_ACCOUNT_ID, R2_BUCKET_NAME
from ops.shoe_angle_ai.shoe_angle_config import SHOE_ANGLE_NEGATIVE_PROMPT
from ops.shoe_angle_ai.shoe_angle_rotate import build_shoe_angle_prompt, build_rotate_prompt_hint
from config import GRSAI_API_KEY, GRSAI_HOST, R2_PUBLIC_PREFIX

# ============================================================
# 实验参数
# ============================================================
LAB_DIR   = Path(r"D:\TB\Products\camper\ai_rotate_lab")
CODES_TXT = LAB_DIR / "codes.txt"
INPUT_DIR = LAB_DIR / "input"
OUT_DIR   = LAB_DIR / "output"

R2_LAB_PREFIX = "camper_lab"          # 跟正式的 "camper/" 分开

# 要旋转的图（数字后缀）。参考图只从这 5 张白底图里取，DF/FF（_6/_7 灰底特写）不用
TARGET_SUFFIXES = ["_1", "_2", "_3", "_4", "_5"]
REF_SUFFIXES    = ["_1", "_2", "_3", "_4", "_5"]
MAX_URLS        = 5                   # GrsAI 一次最多 5 张图：目标图 + 最多 4 张参考

ROTATE_DIRECTION = "LEFT"
ROTATE_DEGREES   = 15

MODEL_OLD = "nano-banana-2"
MODEL_NEW = "nano-banana-3"
ASPECT_RATIO = "1:1"
IMAGE_SIZE   = "2K"

# 要跑的组，想只跑一部分就删掉对应字母
GROUPS = ["A", "B", "C", "D"]

MAX_WORKERS      = 3
MAX_RETRIES      = 1
RETRY_DELAY      = 8.0
RATE_LIMIT_SLEEP = 2.0

GROUP_DIRS = {
    "A": "A_nb2_same",
    "B": "B_nb3_same",
    "C": "C_nb3_refs",
    "D": "D_nb3_alpha",
}


# ============================================================
# 新提示词（C / D 组）
# ============================================================
def _view_change_text(direction: str) -> str:
    if direction.upper() == "LEFT":
        return ("as if the camera moved slightly to the LEFT around the shoe, "
                "so a little more of the shoe's left-facing side becomes visible "
                "and the right-facing side becomes slightly narrower")
    return ("as if the camera moved slightly to the RIGHT around the shoe, "
            "so a little more of the shoe's right-facing side becomes visible "
            "and the left-facing side becomes slightly narrower")


def build_refs_prompt(n_refs: int, direction: str, transparent: bool) -> str:
    if n_refs > 0:
        refs = (f"img_2 to img_{n_refs + 1} are other photos of the SAME shoe from different "
                "angles. Use them only as reference for what the shoe really looks like "
                "on surfaces that become visible after the view change (material, stitching, "
                "logo, sole). Do not copy their composition and do not place them in the output. ")
    else:
        refs = ""
    if transparent:
        bg = ("Output the shoe on a fully TRANSPARENT background (PNG with alpha channel): "
              "no background, no floor, no shadow. ")
    else:
        bg = ("Background: flat pure white (#FFFFFF), with only a very soft contact shadow "
              "directly under the sole. ")
    return (
        "Edit img_1, a white-background e-commerce product photo of a shoe. "
        f"{refs}"
        f"Change only the camera viewpoint: a small horizontal turn of roughly "
        f"{ROTATE_DEGREES:g} degrees, {_view_change_text(direction)}. "
        "The change must be visible, but keep the same framing, size and lighting as img_1. "
        "The shoe must stay exactly the same product: same shape, colors, materials, "
        "logo and lettering, stitching, perforations, laces and sole pattern. "
        "Do not add, remove or invent any detail. "
        "Show the same number of shoes as img_1 and nothing else — "
        "no extra views, no inset, no collage, no text. "
        f"{bg}"
        "Photorealistic studio product photography, sharp focus."
    )


# ============================================================
# 工具
# ============================================================
class _RateLimiter:
    def __init__(self, min_interval: float) -> None:
        self._lock = threading.Lock()
        self._last = 0.0
        self._min = min_interval

    def acquire(self) -> None:
        with self._lock:
            delta = self._min - (time.monotonic() - self._last)
            if delta > 0:
                time.sleep(delta)
            self._last = time.monotonic()


def _read_codes() -> list[str]:
    if not CODES_TXT.is_file():
        return []
    return [l.strip() for l in CODES_TXT.read_text(encoding="utf-8").splitlines() if l.strip()]


def _local_image(code: str, suffix: str) -> Path | None:
    for ext in (".jpg", ".jpeg", ".png"):
        p = INPUT_DIR / f"{code}{suffix}{ext}"
        if p.is_file():
            return p
    return None


def _upload_inputs(codes: list[str]) -> dict[tuple[str, str], str]:
    """把实验输入图传到 R2 的 camper_lab/ 下，返回 {(code, suffix): url}。"""
    key_id = os.environ.get("R2_ACCESS_KEY_ID", "")
    secret = os.environ.get("R2_SECRET_ACCESS_KEY", "")
    if not key_id or not secret:
        raise RuntimeError("未读取到 R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY 环境变量，请先设置后重开终端")

    urls: dict[tuple[str, str], str] = {}
    suffixes = sorted(set(TARGET_SUFFIXES) | set(REF_SUFFIXES))
    for code in codes:
        for s in suffixes:
            p = _local_image(code, s)
            if not p:
                continue
            key = f"{R2_LAB_PREFIX}/{p.name}"
            ok = upload_local_file_to_r2(
                local_path=str(p), object_key=key, account_id=R2_ACCOUNT_ID,
                access_key_id=key_id, secret_access_key=secret, bucket_name=R2_BUCKET_NAME,
            )
            if ok:
                urls[(code, s)] = f"{R2_PUBLIC_PREFIX.rstrip('/')}/{key}"
            else:
                print(f"[上传失败] {p.name}")
    print(f"[上传] 完成 {len(urls)} 张 → {R2_PUBLIC_PREFIX}/{R2_LAB_PREFIX}/")
    return urls


def _has_alpha(img: Image.Image) -> bool:
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        alpha = img.convert("RGBA").getchannel("A")
        return alpha.getextrema()[0] < 255
    return False


def _save_result(group: str, result_url: str, out_stem: Path) -> tuple[Path, str]:
    """下载结果图。D 组有透明通道时额外合成纯白底 jpg。返回 (用于对比的图路径, 备注)。"""
    data = requests.get(result_url, timeout=90).content
    img = Image.open(io.BytesIO(data))
    img.load()
    fmt = (img.format or "PNG").lower()
    raw_path = out_stem.with_suffix(".png" if fmt == "png" else ".jpg")
    raw_path.write_bytes(data)

    if group != "D":
        return raw_path, fmt

    if _has_alpha(img):
        rgba = img.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        white.alpha_composite(rgba)
        comp = out_stem.with_name(out_stem.name + "_white.jpg")
        white.convert("RGB").save(comp, quality=95)
        return comp, f"{fmt}+alpha"
    return raw_path, f"{fmt}, 未返回透明通道"


def _find_existing(out_stem: Path, group: str) -> Path | None:
    if group == "D":
        white = out_stem.with_name(out_stem.name + "_white.jpg")
        if white.is_file():
            return white
    for ext in (".png", ".jpg"):
        if out_stem.with_suffix(ext).is_file():
            return out_stem.with_suffix(ext)
    return None


# ============================================================
# 单任务
# ============================================================
def _run_one(client, limiter, urls, code, suffix, group) -> dict:
    target = urls[(code, suffix)]
    out_dir = OUT_DIR / GROUP_DIRS[group]
    out_dir.mkdir(parents=True, exist_ok=True)
    out_stem = out_dir / f"{code}{suffix}"
    rec = {"code": code, "suffix": suffix, "group": group, "status": "", "note": "", "file": ""}

    existing = _find_existing(out_stem, group)
    if existing:
        rec.update(status="skip", file=str(existing))
        return rec

    if group in ("A", "B"):
        model = MODEL_OLD if group == "A" else MODEL_NEW
        prompt = build_shoe_angle_prompt(build_rotate_prompt_hint(ROTATE_DIRECTION, ROTATE_DEGREES))
        call_urls = [target, target]
        negative = SHOE_ANGLE_NEGATIVE_PROMPT
    else:
        model = MODEL_NEW
        refs = [urls[(code, s)] for s in REF_SUFFIXES if s != suffix and (code, s) in urls]
        refs = refs[: MAX_URLS - 1]
        prompt = build_refs_prompt(len(refs), ROTATE_DIRECTION, transparent=(group == "D"))
        call_urls = [target] + refs if refs else [target, target]  # 接口要求至少 2 张
        negative = None
        rec["note"] = f"参考图 {len(refs)} 张"

    result_url = None
    for attempt in range(MAX_RETRIES + 1):
        if attempt:
            time.sleep(RETRY_DELAY)
        limiter.acquire()
        try:
            result_url = client.generate_and_wait(
                urls=call_urls, prompt=prompt, model=model,
                aspect_ratio=ASPECT_RATIO, image_size=IMAGE_SIZE, negative_prompt=negative,
            )
        except Exception as e:
            print(f"[{group}][{code}{suffix}] 调用异常: {e}")
        if result_url:
            break

    if not result_url:
        rec["status"] = "fail"
        return rec
    try:
        path, note = _save_result(group, result_url, out_stem)
        rec.update(status="ok", file=str(path), note=f"{rec['note']} {note}".strip())
    except Exception as e:
        rec.update(status="fail", note=f"下载/保存失败: {e}")
    return rec


# ============================================================
# 对比拼图
# ============================================================
def _build_compare(codes: list[str], tile: int = 420) -> None:
    cmp_dir = OUT_DIR / "compare"
    cmp_dir.mkdir(parents=True, exist_ok=True)
    cols = ["原图"] + GROUPS
    try:
        font = ImageFont.truetype("msyh.ttc", 22)
    except Exception:
        font = ImageFont.load_default()
    label_h = 34

    for code in codes:
        rows = [s for s in TARGET_SUFFIXES if _local_image(code, s)]
        if not rows:
            continue
        sheet = Image.new("RGB", (tile * len(cols), (tile + label_h) * len(rows)), "white")
        draw = ImageDraw.Draw(sheet)
        for r, s in enumerate(rows):
            y = r * (tile + label_h)
            paths = [_local_image(code, s)] + [_find_existing(OUT_DIR / GROUP_DIRS[g] / f"{code}{s}", g) for g in GROUPS]
            for c, (name, p) in enumerate(zip(cols, paths)):
                x = c * tile
                draw.text((x + 8, y + 4), f"{code}{s}  {name}", fill="black", font=font)
                if p and p.is_file():
                    im = Image.open(p).convert("RGB")
                    im.thumbnail((tile, tile))
                    sheet.paste(im, (x + (tile - im.width) // 2, y + label_h + (tile - im.height) // 2))
                else:
                    draw.text((x + tile // 2 - 30, y + label_h + tile // 2), "（无）", fill="gray", font=font)
        out = cmp_dir / f"{code}_compare.jpg"
        sheet.save(out, quality=90)
        print(f"[对比图] {out}")


# ============================================================
def main() -> None:
    codes = _read_codes()
    if not codes:
        print(f"{CODES_TXT} 里没有商品编码")
        return

    rename_letter_suffix_to_numbered(INPUT_DIR)   # 字母后缀 → 数字后缀，已是数字的跳过

    missing = [f"{c}{s}" for c in codes for s in TARGET_SUFFIXES if not _local_image(c, s)]
    if missing:
        print(f"[提示] input 里缺这些图（会跳过）: {missing}")

    urls = _upload_inputs(codes)
    tasks = [(c, s, g) for c in codes for s in TARGET_SUFFIXES if (c, s) in urls for g in GROUPS]
    print(f"编码 {len(codes)} 个，任务 {len(tasks)} 个（组: {GROUPS}），{ROTATE_DIRECTION} {ROTATE_DEGREES}°\n")

    client = GrsAIClient(api_key=GRSAI_API_KEY, host=GRSAI_HOST)
    limiter = _RateLimiter(RATE_LIMIT_SLEEP)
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
