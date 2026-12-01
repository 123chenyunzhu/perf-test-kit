"""控制实验用：把库擦到固定基线再重启后端做一次同档位复测。

只做两件事——清掉 PERF- 压测数据、重新灌 20000 条——然后由外层脚本重启后端跑 locust。
这样 before/after 两轮的数据量完全一致，只有配置不同，差值才能归因到配置。
"""

from __future__ import annotations

import subprocess
import sys

API_PY = r"D:\code\api-test-kit\.venv\Scripts\python.exe"
SEED = r"D:\code\perf-test-kit\seed_data.py"

for cmd in ([API_PY, SEED, "--count", "20000"],):
    print("执行:", " ".join(cmd))
    # seed_data.py 自带「先清后灌」，一次跑完就是干净基线
    subprocess.run(cmd, check=True)
sys.exit(0)
