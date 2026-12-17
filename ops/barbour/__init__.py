"""
Barbour 运营入口脚本（在项目根目录用 python -m 运行，或在 VS Code 里按 F5）

| 脚本                                  | 用途                                                        |
|---------------------------------------|-------------------------------------------------------------|
| run_barbour_jingya_listing.py         | 单机全跑：清空 → A 抓取 → B 导入 → C 分配 → D 导出            |
| run_barbour_jingya_listing_main.py    | 双机运行的主机：清空 + 抓一部分供货商，等 TXT 到齐后跑 B/C/D   |
| run_barbour_jingya_listing_worker.py  | 双机运行的副机：只抓另一部分供货商                            |
| run_export_only.py                    | 不抓取不导入，只跑 C + D 或只跑 D（文件内 RUN_C_INVENTORY）    |

依赖关系：
  _main / _worker → run_barbour_jingya_listing → ops/_jingya_runner.py（与鞋类品牌共用）
                  → 子进程 brands/barbour/pipeline/prepare_jingya_listing.py
  run_export_only → 直接调用 prepare_jingya_listing.py 的 C / D 阶段

参数统一在 brands/barbour/pipeline/session_config.py 修改。
"""
