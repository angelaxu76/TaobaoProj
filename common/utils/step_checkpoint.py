# -*- coding: utf-8 -*-
"""
步骤级断点续跑 — 配合 ops/_jingya_runner.py 的看门狗重试使用。

runner 判定卡死 kill 子进程后会重试，并通过环境变量告诉子进程：
  JINGYA_RUN_ATTEMPT        第几次尝试（1 = 首次）
  JINGYA_FIRST_ATTEMPT_TS   本轮第一次尝试的开始时间戳（同一轮的所有重试相同）

本模块把每个已完成的步骤记到 logs/checkpoints/<brand>.json。重试时，
本轮已完成的步骤直接跳过，从卡住的那一步重新开始；首次运行或手动直接
运行脚本（没有 runner 环境变量）时总是从头执行全部步骤。

用法：
    ck = StepCheckpoint("camper")
    ck.run("clear", "1️⃣ 清空 TXT + 发布目录", backup_and_clear_brand_dirs, CAMPER)
    ck.run("fetch", "3️⃣ 抓取商品信息", camper_fetch_product_info, max_workers=1)

注意：步骤 key 一旦用于某轮运行就不要在该轮中途改名；被跳过的步骤不会
执行，因此后续步骤不要依赖前面步骤的返回值（需要的话从文件/数据库读）。
"""

import json
import os
import time
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent.parent.parent
CHECKPOINT_DIR = _ROOT_DIR / "logs" / "checkpoints"


class StepCheckpoint:
    def __init__(self, brand: str):
        self.brand = brand.lower()
        self.path = CHECKPOINT_DIR / f"{self.brand}.json"
        self.attempt = int(os.environ.get("JINGYA_RUN_ATTEMPT", "1") or 1)
        first_ts = float(os.environ.get("JINGYA_FIRST_ATTEMPT_TS", "0") or 0)
        # 没有 runner 环境变量（手动运行）时用当前时间作为本轮标识
        self.round_ts = first_ts or time.time()
        self.done: list[str] = []

        state = self._load()
        if self.attempt > 1 and state.get("round_ts") == self.round_ts:
            self.done = list(state.get("done", []))
            if self.done:
                print(
                    f"\n🔁 [{self.brand.upper()}] 第 {self.attempt} 次尝试：续跑模式，"
                    f"跳过本轮已完成的 {len(self.done)} 个步骤：{', '.join(self.done)}",
                    flush=True,
                )
        else:
            self._save()  # 新一轮：重置进度

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save(self):
        CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"round_ts": self.round_ts, "done": self.done}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def is_done(self, key: str) -> bool:
        return key in self.done

    def mark_done(self, key: str):
        if key not in self.done:
            self.done.append(key)
            self._save()

    def run(self, key: str, title: str, fn, *args, **kwargs):
        """执行一个步骤；本轮已完成则跳过。返回 fn 的返回值（跳过时返回 None）。"""
        if self.is_done(key):
            print(f"\n⏭️  Step: {title}（本轮已完成，跳过）", flush=True)
            return None
        print(f"\n🟡 Step: {title}", flush=True)
        t0 = time.time()
        result = fn(*args, **kwargs)
        self.mark_done(key)
        print(f"   ⏱️ [{key}] 完成，用时 {(time.time() - t0) / 60:.1f} 分钟", flush=True)
        return result
