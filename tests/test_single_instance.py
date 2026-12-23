# -*- coding: utf-8 -*-
"""Windows 命名互斥锁单实例：第二个进程不得抢全局热键或会话缓存。"""
import os
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bootstrap import acquire_single_instance, release_single_instance

failures = []


def check(name, cond, extra=""):
    print(("PASS" if cond else "FAIL"), name, extra)
    if not cond:
        failures.append(name)


name = f"Local\\PyShot-test-{uuid.uuid4().hex}"
first = acquire_single_instance(name)
try:
    check("第一个实例取得互斥锁", bool(first), str(first))
    check("同名第二个实例被拒绝", acquire_single_instance(name) is None)
finally:
    release_single_instance(first)

third = acquire_single_instance(name)
try:
    check("句柄释放后允许下一实例启动", bool(third), str(third))
finally:
    release_single_instance(third)

# 锁必须发生在 Qt 应用和热键注册之前，否则第二个进程仍可能抢先占键。
source = (ROOT / "main.py").read_text(encoding="utf-8")
lock_pos = source.index("acquire_single_instance()")
app_pos = source.index("app = QApplication(sys.argv)")
core_pos = source.index("core = PyShotApp(app)")
check("单实例检查早于 QApplication 与热键注册",
      lock_pos < app_pos < core_pos)
check("正常退出路径释放互斥锁", "release_single_instance(_instance_handle)" in source)

print()
if failures:
    print("失败项:", failures)
    sys.exit(1)
print("单实例测试通过 ✔")
