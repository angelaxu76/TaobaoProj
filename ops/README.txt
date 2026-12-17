【ops/ — 运营脚本入口层（原 maintain）】
规则：日常运营时直接执行的 run_*.py 脚本，不放工具函数。

  barbour/  →  Barbour 上架流水线入口（单机 / 主机 / 副机 / 只导出），说明见 barbour/__init__.py
  stock/    →  库存维护脚本（低库存清单导出、批量设零）
  pricing/  →  价格校验脚本（店铺价差检查）

新增维护脚本统一放在对应子目录，命名格式：run_*.py
