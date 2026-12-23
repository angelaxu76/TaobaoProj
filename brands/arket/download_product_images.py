# -*- coding: utf-8 -*-
"""
ARKET 商品图片下载

- 图片 URL 来自 fetch_product_info 保存的 PRODUCT_META_FILE（编码 → images，按官网展示顺序）
  meta 里没有的编码才会打开浏览器重新请求商品详情
- 图片在 media.arket.com，直接 requests 下载（原图约 2250x3000，本身就是 3:4）
- 保存为 IMAGE_DOWNLOAD/{商品编码}_{序号}.jpg，序号从 1 开始（1 是官网主图）
- ARKET 商品没有视频
- 两种入口：
    download_arket_images()                 按 LINKS_FILE 下载全部
    download_images_from_codes(codes_file)  按编码清单下载
"""
from __future__ import annotations

import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

from config import ARKET
from brands.arket.arket_api import HEADERS, code_from_url, fetch_product, image_urls, product_code

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

IMAGE_DIR = Path(ARKET["IMAGE_DOWNLOAD"])
TXT_DIR = Path(ARKET["TXT_DIR"])


def _download_file(file_url: str, save_path: Path, max_retries: int = 3, timeout: int = 30) -> bool:
    if save_path.exists() and save_path.stat().st_size > 0:
        return True
    tmp = save_path.with_suffix(save_path.suffix + ".part")
    for attempt in range(1, max_retries + 1):
        try:
            with requests.get(file_url, headers=HEADERS, timeout=timeout, stream=True) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1024 * 256):
                        if chunk:
                            f.write(chunk)
            os.replace(tmp, save_path)
            return True
        except Exception as e:
            if attempt == max_retries:
                print(f"❌ 下载失败: {save_path.name} ← {file_url}: {e}")
                tmp.unlink(missing_ok=True)
                return False
            time.sleep(attempt)
    return False


def _load_meta() -> Dict[str, dict]:
    # 延迟导入：fetch_product_info 依赖 bs4 等，只下载图片时也能用
    from brands.arket.fetch_product_info import load_product_meta
    return load_product_meta()


def _resolve_images(code: str, url: Optional[str], meta: Dict[str, dict]) -> Tuple[str, List[str]]:
    entry = meta.get(code) if code else None
    if entry and entry.get("images"):
        return code, entry["images"]
    if not url:
        return code, []
    # meta 里没有（比如没跑过 fetch_product_info）：打开浏览器请求一次
    product = fetch_product(url)
    return code or product_code(product), image_urls(product)


def download_product(code: str, imgs: List[str], idx: int = 0) -> Tuple[str, int, int]:
    ok = 0
    for n, img_url in enumerate(imgs, 1):
        ext = os.path.splitext(img_url.split("?")[0])[1].lower() or ".jpg"
        if _download_file(img_url, IMAGE_DIR / f"{code}_{n}{ext}"):
            ok += 1
    print(f"✅ {idx:04d} {code}: 图片 {ok}/{len(imgs)}")
    return code, ok, len(imgs)


def _run(tasks: List[Tuple[str, Optional[str]]], max_workers: int) -> None:
    """tasks: [(编码, 商品链接)]；先在主线程解析出图片 URL（可能要用浏览器），再多线程下载"""
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    meta = _load_meta()

    jobs: List[Tuple[str, List[str]]] = []
    failed: List[str] = []
    for code, url in tasks:
        try:
            c, imgs = _resolve_images(code, url, meta)
        except Exception as e:
            print(f"💥 {code or url}: 取图片链接失败：{e}")
            failed.append(code or url or "")
            continue
        if not imgs:
            print(f"⚠️ {code or url}: 没有图片")
            failed.append(code or url or "")
            continue
        jobs.append((c, imgs))

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(download_product, c, imgs, i): c for i, (c, imgs) in enumerate(jobs, 1)}
        for fut in as_completed(futs):
            try:
                _, ok, total = fut.result()
                if total == 0 or ok < total:
                    failed.append(futs[fut])
            except Exception as e:
                print(f"💥 {futs[fut]}: {e}")
                failed.append(futs[fut])

    print(f"🎯 下载完成：{len(tasks) - len(failed)}/{len(tasks)} 个商品完整")
    print(f"   图片目录：{IMAGE_DIR}")
    if failed:
        print("⚠️ 未完整下载：", failed[:10])


def download_arket_images(links_file: Optional[Path] = None, max_workers: int = 8) -> None:
    links_file = Path(links_file or ARKET["LINKS_FILE"])
    with open(links_file, "r", encoding="utf-8") as f:
        urls = list(dict.fromkeys(u.strip() for u in f if u.strip()))
    print(f"📦 共 {len(urls)} 个商品，开始下载图片...")
    _run([(code_from_url(u), u) for u in urls], max_workers)


def _url_from_txt(code: str) -> Optional[str]:
    txt = TXT_DIR / f"{code}.txt"
    if not txt.exists():
        return None
    with open(txt, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("Source URL:"):
                return line.split(":", 1)[1].strip()
    return None


def download_images_from_codes(codes_file: str | Path, max_workers: int = 8) -> None:
    with open(codes_file, "r", encoding="utf-8") as f:
        codes = list(dict.fromkeys(re.sub(r"\s+", "", c).upper() for c in f if c.strip()))
    meta = _load_meta()

    tasks: List[Tuple[str, Optional[str]]] = []
    for code in codes:
        url = (meta.get(code) or {}).get("url") or _url_from_txt(code)
        if url or code in meta:
            tasks.append((code, url))
        else:
            print(f"⚠️ 找不到 meta / TXT Source URL，跳过：{code}")
    print(f"📦 编码 {len(codes)} 个，可下载 {len(tasks)} 个，开始下载图片...")
    _run(tasks, max_workers)


if __name__ == "__main__":
    # 默认按 product_links.txt 下载全部
    download_arket_images()

    # 只下载指定编码时，改用：
    # download_images_from_codes(r"D:\TB\Products\arket\repulibcation\publication_codes_outerwear.txt")
