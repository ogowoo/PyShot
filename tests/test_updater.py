# -*- coding: utf-8 -*-
"""updater.py 单测：版本解析/比较、最新 tag 选取、检查结论、git 检出判定。

全部离线跑（不碰 GitHub）：网络层用 monkeypatch 掉，只验证本机逻辑。
想真查一次线上可以单独跑：python updater.py
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PYSHOT_LANG", "zh_CN")
HERE = Path(__file__).resolve().parent.parent   # 项目根（本文件在 tests/ 里）
sys.path.insert(0, str(HERE))

import updater
from updater import (UpdaterError, check_for_update, compare_versions,
                     is_git_checkout, latest_remote, parse_version)

failures = []


def check(name, cond, extra=""):
    print(("PASS" if cond else "FAIL"), name, extra)
    if not cond:
        failures.append(name)


# ---------- 1) 版本号解析 ----------
check("'v2.25.1-qt' → (2, 25, 1)", parse_version("v2.25.1-qt") == (2, 25, 1))
check("'2.9' → (2, 9)", parse_version("2.9") == (2, 9))
check("'v2.25-qt' → (2, 25)", parse_version("v2.25-qt") == (2, 25))
check("'v3.0-tk' → (3, 0)", parse_version("v3.0-tk") == (3, 0))
check("'V2.4-QT' 大小写不敏感", parse_version("V2.4-QT") == (2, 4))
check("垃圾串 → None", parse_version("latest") is None)
check("空串 → None", parse_version("") is None)
check("'v2.25.1-beta' 非 qt/tk 后缀也认", parse_version("v2.25.1-beta") == (2, 25, 1))
check("'v2' 单段也算", parse_version("v2") == (2,))

# ---------- 2) 版本比较（字符串比会把 2.9.2 当成比 2.25.1 新 —— 就是当年踩的坑）----------
check("2.9.2 < 2.25.1（不能按字符串比）",
      compare_versions("2.9.2", "2.25.1") == -1)
check("2.25.1 > 2.25", compare_versions("2.25.1", "2.25") == 1)
check("2.25 == 2.25.0（段数不同补 0）", compare_versions("2.25", "2.25.0") == 0)
check("相等", compare_versions((2, 25, 1), "v2.25.1-qt") == 0)
try:
    compare_versions("junk", "2.0")
    check("非法版本抛 UpdaterError", False)
except UpdaterError:
    check("非法版本抛 UpdaterError", True)

# ---------- 3) latest_remote：从一堆 tag 里挑最大的 ----------
real_api, real_git = updater._fetch_tags_via_api, updater._fetch_tags_via_git

updater._fetch_tags_via_api = lambda timeout=8: [
    "v2.8.4-qt", "v2.25.1-qt", "v2.9.2-qt", "v2.25-qt", "latest", "beta-1"]
info = latest_remote()
check("latest_remote 挑出 v2.25.1-qt", info["tag"] == "v2.25.1-qt"
      and info["version"] == (2, 25, 1), str(info))

# API 挂了回落到 git
def _boom_api(timeout=8):
    raise UpdaterError("GitHub API 不可达: boom")
updater._fetch_tags_via_api = _boom_api
updater._fetch_tags_via_git = lambda timeout=8: ["v1.0-qt", "v1.1-qt"]
info = latest_remote()
check("API 失败回落 git ls-remote", info["tag"] == "v1.1-qt", str(info))

# 两个渠道都没有可识别标签 → UpdaterError
updater._fetch_tags_via_git = lambda timeout=8: ["latest", "snapshot"]
try:
    latest_remote()
    check("无可识别标签时抛 UpdaterError", False)
except UpdaterError:
    check("无可识别标签时抛 UpdaterError", True)

updater._fetch_tags_via_api, updater._fetch_tags_via_git = real_api, real_git

# ---------- 4) check_for_update 的结论 ----------
real_latest = updater.latest_remote

updater.latest_remote = lambda timeout=8: {"version": (9, 9, 9), "tag": "v9.9.9-qt"}
r = check_for_update()
check("线上更新 → available=True", r["available"] and r["latest"] == "9.9.9"
      and r["current"] == updater.APP_VERSION, str(r))

updater.latest_remote = lambda timeout=8: {"version": (0, 0, 1), "tag": "v0.0.1-qt"}
r = check_for_update()
check("线上更旧 → available=False", not r["available"] and not r["error"], str(r))

def _boom_latest(timeout=8):
    raise UpdaterError("GitHub API 不可达: no network")
updater.latest_remote = _boom_latest
r = check_for_update()
check("网络失败 → error 非空且 available=False",
      bool(r["error"]) and not r["available"], str(r))

updater.latest_remote = real_latest

# ---------- 5) git 检出判定 + git_pull 的失败路径（临时目录，离线）----------
tmp = Path(tempfile.mkdtemp(prefix="pyshot_upd_"))
check("普通目录不是 git 检出", not is_git_checkout(tmp))
(tmp / ".git").mkdir()
check("有 .git 才算 git 检出", is_git_checkout(tmp))

ok, msg = updater.git_pull(tmp, timeout=30)
check("非仓库目录 git pull 失败且带原因", not ok and bool(msg), msg[:60])

# ---------- 6) 单文件版自更新：下载 → 校验 → 原子替换 ----------
# 真单文件 ~580KB，这里造 >100KB 的合法内容（编译要通过）
_PAD = "# padding\n" * 12000                     # ~108KB


def make_single(version: str) -> bytes:
    return (f'# -*- coding: utf-8 -*-\n'
            f'"""PyShot {version} 单文件版"""\n'
            f'APP_VERSION = "{version}"\n{_PAD}').encode("utf-8")


# 文档字符串里引了历史写法 APP_VERSION = "2.6"，行首锚定不能取错
mixed = ('"""以前写死 `APP_VERSION = "2.6"`"""\n'
         'APP_VERSION = "2.27"\n').encode("utf-8")
check("版本解析跳过文档字符串里的旧写法",
      updater.single_file_version(mixed) == (2, 27),
      str(updater.single_file_version(mixed)))

work = Path(tempfile.mkdtemp(prefix="pyshot_selfupd_"))
target = work / "PyShot.py"
target.write_text('APP_VERSION = "2.26.1"\nprint("old")\n', encoding="utf-8")

real_fetch = updater.fetch_single_file


def _fetch_ok(timeout=120):
    return make_single("2.27")


updater.fetch_single_file = _fetch_ok
ok, msg = updater.apply_single_file_update("2.27", target=target)
check("自更新成功并替换目标文件", ok and Path(msg) == target.resolve(), str(msg))
check("替换后的文件是新版内容",
      'APP_VERSION = "2.27"' in target.read_text(encoding="utf-8"))
check("临时文件已清理（没有 .new 残留）", not (work / "PyShot.py.new").exists())

# 下载比预期旧 → 拒绝（防止"下到旧版把新版盖了"）
ok, msg = updater.apply_single_file_update("2.28", target=target)
check("下载版本低于预期 → 拒绝替换", not ok and "旧版" in msg, msg[:50])
check("拒绝时原文件没被动过",
      'APP_VERSION = "2.27"' in target.read_text(encoding="utf-8"))

# 太小（错误页）
updater.fetch_single_file = lambda timeout=120: b"404 not found"
ok, msg = updater.apply_single_file_update("2.27", target=target)
check("内容太小 → 拒绝", not ok and "太小" in msg, msg[:50])

# 没有 APP_VERSION
updater.fetch_single_file = lambda timeout=120: b"# nothing\n" + b"#" * 200000
ok, msg = updater.apply_single_file_update("2.27", target=target)
check("缺 APP_VERSION → 拒绝", not ok and "APP_VERSION" in msg, msg[:50])

# 截断（编译不过）
updater.fetch_single_file = lambda timeout=120: (
    b'APP_VERSION = "2.27"\ndef broken(:\n' + b"#" * 200000)
ok, msg = updater.apply_single_file_update("2.27", target=target)
check("编译不过（截断）→ 拒绝", not ok, msg[:50])

# 网络失败
def _boom_fetch(timeout=120):
    raise UpdaterError("下载单文件失败: no network")
updater.fetch_single_file = _boom_fetch
ok, msg = updater.apply_single_file_update("2.27", target=target)
check("下载失败 → 返回失败原因", not ok and "no network" in msg, msg[:50])

# 没写权限（指向不存在目录）→ 明确报错而不是抛到界面
updater.fetch_single_file = _fetch_ok
ok, msg = updater.apply_single_file_update(
    "2.27", target=work / "no_such_dir" / "PyShot.py")
check("目标不可写 → 返回失败原因", not ok and bool(msg), msg[:70])

updater.fetch_single_file = real_fetch

# ---------- 7) 没有 git 命令时的源码包更新 ----------
import io
import random
import zipfile


def _filler() -> bytes:
    """不可压缩的填充（否则 zip 压完太小，会被容量校验拦下）。"""
    return random.Random(42).randbytes(40000)


def make_source_zip(version="2.29", extra=None) -> bytes:
    """造一个 GitHub 风格的源码 zip（顶层目录 PyShot-main/）。"""
    files = {
        "version.py": f'APP_VERSION = "{version}"\n',
        "main.py": "# main\nprint('new')\n",
        "editor.py": "# editor\n",
        "sub/helper.py": "# helper\n",
    }
    if extra:
        files.update(extra)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in files.items():
            zf.writestr(f"PyShot-main/{name}", text.encode("utf-8"))
        zf.writestr("PyShot-main/filler.bin", _filler())
    return buf.getvalue()


_real_zip = updater.fetch_source_zip
real_git_avail = updater.git_available
real_mode_is_single, real_mode_is_git = updater.is_single_file, updater.is_git_checkout

# —— update_mode：三种安装形态 ——
updater.is_single_file = lambda: True
check("单文件版 → single 模式", updater.update_mode() == "single")
updater.is_single_file = lambda: False
updater.is_git_checkout = lambda: True
updater.git_available = lambda: True
check("git 检出且有 git → git 模式", updater.update_mode() == "git")
updater.git_available = lambda: False
check("git 检出但没装 git → source 模式（关键修复）",
      updater.update_mode() == "source")
updater.is_git_checkout = lambda: False
check("普通源码树 → source 模式", updater.update_mode() == "source")
updater.is_single_file = real_mode_is_single
updater.is_git_checkout = real_mode_is_git
updater.git_available = real_git_avail

# —— apply_source_update：成功覆盖 + 备份 + 防穿越 ——
src_root = Path(tempfile.mkdtemp(prefix="pyshot_src_"))
(src_root / "version.py").write_text('APP_VERSION = "2.28"\n', encoding="utf-8")
(src_root / "main.py").write_text("# old main\n", encoding="utf-8")

updater.fetch_source_zip = lambda timeout=120: make_source_zip(
    "2.29", {"../../evil.txt": "pwned"})

ok, msg = updater.apply_source_update("2.29", target=src_root)
check("源码包更新成功", ok, msg[:80])
check("源码文件被覆盖",
      "print('new')" in (src_root / "main.py").read_text(encoding="utf-8"))
check("子目录文件也写入了", (src_root / "sub" / "helper.py").exists())
check("版本文件更新", 'APP_VERSION = "2.29"' in
      (src_root / "version.py").read_text(encoding="utf-8"))
backups = list(src_root.glob(".update_backup_*"))
check("旧文件已备份", len(backups) == 1, str([b.name for b in backups]))
check("备份里是旧内容",
      backups and "# old main" in
      (backups[0] / "main.py").read_text(encoding="utf-8"))
check("路径穿越被拦住", not (src_root.parent / "evil.txt").exists())

# —— 中途写失败：已覆盖文件必须回滚，本次新建文件必须删除 ——
rollback_root = Path(tempfile.mkdtemp(prefix="pyshot_src_rollback_"))
for name in ("version.py", "main.py", "editor.py"):
    (rollback_root / name).write_text(f"old-{name}\n", encoding="utf-8")
updater.fetch_source_zip = lambda timeout=120: make_source_zip("2.30")
real_write_bytes = Path.write_bytes

def fail_editor_write(self, data):
    if self.name == "editor.py":
        raise OSError("simulated write failure")
    return real_write_bytes(self, data)

Path.write_bytes = fail_editor_write
try:
    ok, msg = updater.apply_source_update("2.30", target=rollback_root)
finally:
    Path.write_bytes = real_write_bytes
check("源码包中途写失败 → 返回失败", not ok and "simulated" in msg, msg[:80])
check("写失败后所有旧文件都回滚",
      all((rollback_root / name).read_text(encoding="utf-8") == f"old-{name}\n"
          for name in ("version.py", "main.py", "editor.py")),
      {name: (rollback_root / name).read_text(encoding="utf-8").strip()
       for name in ("version.py", "main.py", "editor.py")})
check("写失败后本次新建文件被移除", not (rollback_root / "sub" / "helper.py").exists())

# —— 版本更旧 → 拒绝 ——
updater.fetch_source_zip = lambda timeout=120: make_source_zip("2.20")
ok, msg = updater.apply_source_update("2.29", target=src_root)
check("源码包版本更旧 → 拒绝更新", not ok and "低于线上" in msg, msg[:60])

# —— 包里没有 version.py → 拒绝 ——
def _zip_without_version(timeout=120):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("PyShot-main/main.py", b"x")
        zf.writestr("PyShot-main/filler.bin", _filler())
    return buf.getvalue()
updater.fetch_source_zip = _zip_without_version
ok, msg = updater.apply_source_update("2.29", target=src_root)
check("缺 version.py → 拒绝更新", not ok and "version.py" in msg, msg[:60])

# —— 不是 zip / 太小 / 网络失败 ——
updater.fetch_source_zip = lambda timeout=120: b"not a zip" + _filler()
ok, msg = updater.apply_source_update("2.29", target=src_root)
check("不是 zip → 明确报错", not ok and "zip" in msg, msg[:60])

updater.fetch_source_zip = lambda timeout=120: b"tiny"
ok, msg = updater.apply_source_update("2.29", target=src_root)
check("源码包太小 → 拒绝", not ok and "太小" in msg, msg[:60])


def _boom_zip(timeout=120):
    raise UpdaterError("下载源码包失败: no network")
updater.fetch_source_zip = _boom_zip
ok, msg = updater.apply_source_update("2.29", target=src_root)
check("下载源码包失败 → 返回原因", not ok and "no network" in msg, msg[:60])

updater.fetch_source_zip = _real_zip

print()
if failures:
    print("失败项:", failures)
    sys.exit(1)
print("updater 检查全部通过 ✔")
