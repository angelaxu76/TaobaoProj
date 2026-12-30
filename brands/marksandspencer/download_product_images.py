# -*- coding: utf-8 -*-
"""
Marks & Spencer 商品图片下载

- 保存为 IMAGE_DOWNLOAD/{商品编码}_{序号}.jpg，序号从 1 开始：主图 → 模特图 → 平铺图（最后一张）
- 两种入口：
    download_ms_images()                    按 LINKS_FILE 下载全部
    download_images_from_codes(codes_file)  按编码清单下载（编码 → TXT 里的 Source URL）
"""
from __future__ import annotations

import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional, Tuple

import requests

from config import MARKSANDSPENCER
from brands.marksandspencer.ms_api import HEADERS, fetch_product, image_urls, product_code

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

IMAGE_DIR = Path(MARKSANDSPENCER["IMAGE_DOWNLOAD"])
TXT_DIR = Path(MARKSANDSPENCER["TXT_DIR"])


def _download_file(file_url: str, save_path: Path, max_retries: int = 3, timeout: int = 30) -> bool:
    if save_path.exists() and save_path.stat().st_size > 0:
        return True
    tmp = save_path.with_suffix(save_path.suffix + ".part")
    for attempt in range(1, max_retries + 1):
        try:
            r = requests.get(file_url, headers=HEADERS, timeout=timeout)
            r.raise_for_status()
            if not r.headers.get("Content-Type", "").startswith("image/"):
                raise RuntimeError(f"返回的不是图片：{r.headers.get('Content-Type')}")
            tmp.write_bytes(r.content)
            os.replace(tmp, save_path)
            return True
        except Exception as e:
            if attempt == max_retries:
                print(f"❌ 下载失败: {save_path.name} ← {file_url}: {e}")
                tmp.unlink(missing_ok=True)
                return False
            time.sleep(attempt)
    return False


def download_product(url: str, idx: int = 0, code: Optional[str] = None) -> Tuple[str, int, int]:
    """下载单个商品全部图片，返回 (编码, 成功数, 总数)"""
    product = fetch_product(url)
    code = code or product_code(product)
    imgs = image_urls(product)
    ok = sum(_download_file(u, IMAGE_DIR / f"{code}_{n}.jpg") for n, u in enumerate(imgs, 1))
    print(f"{'✅' if imgs and ok == len(imgs) else '⚠️'} {idx:04d} {code}: 图片 {ok}/{len(imgs)}")
    return code, ok, len(imgs)


def _run(tasks: List[Tuple[str, Optional[str]]], max_workers: int) -> None:
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    failed: List[str] = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(download_product, url, i, code): url for i, (url, code) in enumerate(tasks, 1)}
        for fut in as_completed(futs):
            try:
                _, ok, total = fut.result()
                if total == 0 or ok < total:
                    failed.append(futs[fut])
            except Exception as e:
                print(f"💥 {futs[fut]}: {e}")
                failed.append(futs[fut])
    print(f"🎯 下载完成：{len(tasks) - len(failed)}/{len(tasks)} 个商品完整，图片目录：{IMAGE_DIR}")
    if failed:
        print("⚠️ 未完整下载：", failed[:10])


def download_ms_images(links_file: Optional[Path] = None, max_workers: int = 5) -> None:
    links_file = Path(links_file or MARKSANDSPENCER["LINKS_FILE"])
    with open(links_file, "r", encoding="utf-8") as f:
        urls = list(dict.fromkeys(u.strip() for u in f if u.strip()))
    print(f"📦 共 {len(urls)} 个商品，开始下载图片...")
    _run([(u, None) for u in urls], max_workers)


def _url_from_txt(code: str) -> Optional[str]:
    txt = TXT_DIR / f"{code}.txt"
    if not txt.exists():
        return None
    with open(txt, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("Source URL:"):
                return line.split(":", 1)[1].strip()
    return None


def download_images_from_codes(codes_file: str | Path, max_workers: int = 5) -> None:
    with open(codes_file, "r", encoding="utf-8") as f:
        codes = list(dict.fromkeys(re.sub(r"\s+", "", c).upper() for c in f if c.strip()))

    tasks: List[Tuple[str, Optional[str]]] = []
    for code in codes:
        url = _url_from_txt(code)
        if url:
            tasks.append((url, code))
        else:
            print(f"⚠️ 找不到 TXT / Source URL，跳过：{code}")
    print(f"📦 编码 {len(codes)} 个，可下载 {len(tasks)} 个，开始下载图片...")
    _run(tasks, max_workers)


if __name__ == "__main__":
    # 默认按 product_links.txt 下载全部
    download_ms_images()

    # 只下载指定编码时，改用：
    # download_images_from_codes(r"D:\TB\Products\marksandspencer\repulibcation\publication_codes_outerwear.txt")
