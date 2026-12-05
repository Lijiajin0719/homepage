"""让裸 `pytest`（不经 `python -m`）也能 import 到仓库根目录下的 sitekit。

`python -m pytest` 会把 CWD 放进 sys.path，裸 `pytest` 不会，
因此在这里把仓库根目录显式插入 sys.path。两种调用方式都能直接运行。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
