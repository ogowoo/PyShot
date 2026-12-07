# -*- coding: utf-8 -*-
"""滚动长截图：选区后自动向下滚动，逐帧截取并按重叠像素拼接。

工作流程
========
1. 用户在覆盖层框选一个可滚动区域（如浏览器页面）
2. ScrollCapture 启动：抓取首帧 → 发送滚轮滚动 → 等待渲染 → 再抓帧
3. 每帧与上一帧做重叠匹配，算出本次滚动的像素数 s，把新帧底部 s 行拼上去
4. 连续几帧没有新内容（滚到底）或用户点"停止"时结束，交给编辑器

拼接核心是纯函数 find_scroll()，可离屏单测。
"""
import ctypes
import ctypes.wintypes
import os
from pathlib import Path

from PySide6.QtCore import (QEventLoop, QObject, QPoint, QRect, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from i18n import tr
# 诊断日志（顶层导入：单文件合并时本地导入行会被删，
# 绝不能用 try/except 包着导入，否则留下空 try 块 → 语法错误）
from diag import log as _dlog

MOUSEEVENTF_WHEEL = 0x0800
user32 = ctypes.windll.user32          # 提到模块级，便于测试打桩


def _sleep_ms(ms: int):
    """等待若干毫秒，同时保持界面响应（处理事件）。"""
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


# ---------------------------------------------------------------- 图像帧
# 不依赖 numpy：一帧 = "每行 RGB 字节"的列表。纯 Python 足够快，
# 而且"行哈希投票"找重叠对静态界面截图比逐像素差值更准。

class Frame:
    __slots__ = ("rows", "w", "h", "dpr")

    def __init__(self, rows, w: int, h: int, dpr: float = 1.0):
        self.rows = rows            # [bytes, ...]，每行 w*3 字节
        self.w = w
        self.h = h
        self.dpr = dpr

    @classmethod
    def from_array(cls, arr) -> "Frame":
        """测试用：从 numpy 数组构造。"""
        h, w = int(arr.shape[0]), int(arr.shape[1])
        return cls([arr[y].tobytes() for y in range(h)], w, h, 1.0)

    def copy(self) -> "Frame":
        return Frame(list(self.rows), self.w, self.h, self.dpr)


def _as_frame(x) -> Frame:
    """接受 Frame 或（测试用的）numpy 数组。"""
    if isinstance(x, Frame):
        return x
    if hasattr(x, "shape") and hasattr(x, "__getitem__"):
        return Frame.from_array(x)
    raise TypeError(f"需要 Frame 或数组，收到 {type(x).__name__}")


def _crop_rows(fr: Frame, top: int, bpad: int) -> Frame:
    """裁掉上下各若干行（用于丢掉不随内容滚动的工具栏/列头/固定面板）。"""
    rows = fr.rows[top:fr.h - bpad] if bpad else fr.rows[top:]
    return Frame(rows, fr.w, len(rows), fr.dpr)


def _crop_cols(fr: Frame, left: int, right: int) -> Frame:
    """只保留 [left, right) 这些列（用于丢掉不随内容滚动的侧栏）。"""
    b0, b1 = left * 3, right * 3
    rows = [r[b0:b1] for r in fr.rows]
    return Frame(rows, max(0, right - left), fr.h, fr.dpr)


def pixmap_to_frame(pix: QPixmap) -> Frame:
    """QPixmap → Frame（只做一次拷贝）。"""
    img = pix.toImage().convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    data = bytes(img.constBits())
    rows = [data[y * bpl: y * bpl + w * 3] for y in range(h)]
    return Frame(rows, w, h, float(pix.devicePixelRatio() or 1.0))


def frame_to_pixmap(frame: Frame, dpr: float | None = None) -> QPixmap:
    """Frame → QPixmap。"""
    data = b"".join(frame.rows)
    img = QImage(data, frame.w, frame.h, frame.w * 3,
                 QImage.Format_RGB888).copy()
    pix = QPixmap.fromImage(img)
    pix.setDevicePixelRatio(frame.dpr if dpr is None else dpr)
    return pix


def frame_diff(a: Frame, b: Frame, row_step: int = 4, col_step: int = 4) -> float:
    """两帧的平均绝对差（抽样），用于判断画面是否已稳定。"""
    if a.h != b.h or a.w != b.w:
        return float("inf")
    total = n = 0
    for y in range(0, a.h, row_step):
        ra, rb = a.rows[y], b.rows[y]
        for x in range(0, a.w * 3, col_step * 3):
            total += abs(ra[x] - rb[x]) + abs(ra[x + 1] - rb[x + 1]) \
                + abs(ra[x + 2] - rb[x + 2])
            n += 3
    return total / max(1, n)


# ---- 兼容旧测试/诊断的 numpy 辅助（延迟导入，运行期完全不碰 numpy） ----

def pixmap_to_array(pix: QPixmap):
    """仅供测试/诊断：转成 numpy 数组（应用本身不使用）。"""
    import numpy as np
    img = pix.toImage().convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    arr = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes())
    return arr.reshape(h, img.bytesPerLine())[:, : w * 3].reshape(h, w, 3).copy()


def array_to_pixmap(arr, dpr: float = 1.0) -> QPixmap:
    """仅供测试/诊断：numpy 数组转 QPixmap。"""
    import numpy as np
    arr = np.ascontiguousarray(arr)
    h, w, _ = arr.shape
    img = QImage(arr.data, w, h, w * 3, QImage.Format_RGB888).copy()
    pix = QPixmap.fromImage(img)
    pix.setDevicePixelRatio(dpr)
    return pix


def _same_ratio(prev: Frame, cur: Frame, s: int, rows: int = 140) -> float:
    """重叠区域中"逐字节完全相同的行"占比（只做 bytes 比较，极快）。"""
    span = prev.h - s
    if span <= 0:
        return 0.0
    step = max(1, span // rows)
    same = total = 0
    for y in range(0, span, step):
        total += 1
        if prev.rows[s + y] == cur.rows[y]:
            same += 1
    return same / max(1, total)


def _match_stats(prev: Frame, cur: Frame, s: int,
                 rows: int = 140, col_step: int = 6) -> tuple:
    """返回 (完全相同行占比, 平均像素差)。只有需要时才调用（较慢）。"""
    return _same_ratio(prev, cur, s, rows), _overlap_diff(prev, cur, s)


def _overlap_diff(prev: Frame, cur: Frame, s: int,
                  row_step: int = 4, col_step: int = 6) -> float:
    """重叠区域的平均绝对差（稀疏抽样，仅作兜底判断）。"""
    total = n = 0
    for y in range(0, prev.h - s, row_step):
        a = prev.rows[s + y]
        b = cur.rows[y]
        if a == b:
            continue
        for x in range(0, len(a), col_step * 3):
            total += abs(a[x] - b[x]) + abs(a[x + 1] - b[x + 1]) \
                + abs(a[x + 2] - b[x + 2])
            n += 3
    return total / max(1, n) if n else 0.0


# ---------------------------------------------------------------- 抗噪匹配
# 背景：Citrix HDX / 远程桌面 / 硬件解码送过来的是**有损**画面 —— 同一行每帧
# 都被重新编码，字节不可能完全一样。原来的匹配是"整行字节哈希投票"，
# 于是有损源一行都对不上、连候选都提不出来，只能报"画面内容变化过快"。
# 下面这组用**分块均值 + 粗量化**做行的签名：编码噪声（±10 量级）落在同一个
# 量化台阶里，签名不变，而真正不同的内容仍会区分开。
def _row_key(rows: bytes, blocks: int = 12, quant: int = 24) -> tuple:
    """一行的抗噪签名：按列分块取绿色通道均值，再粗量化。"""
    n = len(rows)
    if n <= 0:
        return ()
    step = max(1, n // blocks)
    out = []
    for b in range(0, n, step):
        chunk = rows[b:b + step]
        cnt = 0
        total = 0
        for i in range(1, len(chunk), 3):          # 绿色通道足够、还省 2/3 计算
            total += chunk[i]
            cnt += 1
        out.append(int((total / cnt if cnt else 0) // quant))
    return tuple(out)


def _frame_keys(frame: Frame, blocks: int = 12, quant: int = 24) -> list:
    """整帧每行的签名（每帧只算一次，供多个候选复用）。"""
    return [_row_key(frame.rows[r], blocks, quant) for r in range(frame.h)]


def _vote_by_keys(pk: list, ck: list, min_overlap: int,
                  top_candidates: int = 6) -> dict:
    """按签名投票找候选位移（结构同精确哈希投票，但容忍编码噪声）。"""
    idx = {}
    for r, k in enumerate(ck):
        idx.setdefault(k, []).append(r)
    votes = {}
    H = len(pk)
    for r, k in enumerate(pk):
        for rc in idx.get(k, ())[:6]:
            d = r - rc
            if 0 <= d <= H - min_overlap:
                votes[d] = votes.get(d, 0) + 1
    return votes


def _same_ratio_keys(pk: list, ck: list, s: int, rows: int = 140) -> float:
    """重叠区域里"签名相同"的行占比（抗噪版的置信度）。"""
    span = len(pk) - s
    if span <= 0:
        return 0.0
    step = max(1, span // rows)
    same = total = 0
    for y in range(0, span, step):
        total += 1
        if pk[s + y] == ck[y]:
            same += 1
    return same / max(1, total)


def _best_offset_and_ratio(prev: Frame, cur: Frame, min_overlap: int,
                           top_candidates: int = 6) -> tuple:
    """行哈希投票 + 精修 + **抗噪签名兜底**。

    返回 (最佳位移, 相同行占比, 抗噪签名占比)；位移 -1 表示没候选。
    第三个值用于有损画面（Citrix/远程桌面）：那里精确占比上不去，
    但签名占比能到 0.6 以上，可据此判定匹配成功。
    """
    H = prev.h
    sig_cur = {}
    for r in range(H):
        sig_cur.setdefault(hash(cur.rows[r]), []).append(r)
    votes = {}
    for r in range(H):
        for rc in sig_cur.get(hash(prev.rows[r]), ())[:6]:
            s = r - rc
            if 0 <= s <= H - min_overlap:
                votes[s] = votes.get(s, 0) + 1
    if not votes:
        votes = {}
    candidates = [s for s, _ in
                  sorted(votes.items(), key=lambda kv: -kv[1])[:top_candidates]]
    if 0 not in candidates:
        candidates.append(0)

    def best_of(cands):
        ratios = [(s, _same_ratio(prev, cur, s)) for s in cands]
        top = max(r for _, r in ratios)
        tied = [s for s, r in ratios if r >= top - 1e-9]
        if len(tied) > 1:      # 打平时用像素差细分（最多 3 个，避免慢路径）
            scored = [(s, _overlap_diff(prev, cur, s)) for s in tied[:3]]
            return min(scored, key=lambda kv: kv[1])[0], top
        return tied[0], top

    if not candidates:                     # 精确哈希一个候选都没有
        best_s, best_same = -1, 0.0
    else:
        best_s, best_same = best_of(candidates)
        if best_s > 0:         # 精修 ±4，消除"行内容重复"带来的偏差
            cands = list(range(max(1, best_s - 4),
                               min(H - min_overlap, best_s + 4) + 1))
            s2, same2 = best_of(cands)
            if same2 > best_same + 1e-9:
                best_s, best_same = s2, same2

    # 精确匹配不够好（有损画面/编码噪声）→ 走抗噪签名再找一次
    key_ratio = 0.0
    if best_s < 0 or best_same < 0.5:
        pk, ck = _frame_keys(prev), _frame_keys(cur)
        kvotes = _vote_by_keys(pk, ck, min_overlap)
        if kvotes:
            kcands = [s for s, _ in sorted(kvotes.items(),
                                           key=lambda kv: -kv[1])[:top_candidates]]
            if 0 not in kcands:
                kcands.append(0)

            def best_of_keys(cands_):
                ratios = [(d, _same_ratio_keys(pk, ck, d)) for d in cands_]
                top = max(r for _, r in ratios)
                tied = [d for d, r in ratios if r >= top - 1e-9]
                return (tied[0], top)

            kb, key_ratio = best_of_keys(kcands)
            if kb > 0:
                kr = list(range(max(1, kb - 4), min(H - min_overlap, kb + 4) + 1))
                kb2, kr2 = best_of_keys(kr)
                if kr2 > key_ratio:
                    kb, key_ratio = kb2, kr2
            if key_ratio > best_same:
                best_s, best_same = kb, key_ratio
    return best_s, best_same, key_ratio


# ---------------------------------------------------------------- 条带匹配
def _bands(prev: Frame, cur: Frame, strips: int = 6) -> list:
    """按竖直切分，返回**确实在动**的条带 [(byte_start, byte_end), ...]。

    完全静止或仅有极轻微编码噪声（Citrix HDX/RDP 有损压缩）的条带必须剔除：
    它们每帧几乎不变，会把最佳对齐死死锚在偏移 0，让真正的滚动算不出来。
    """
    W, H = prev.w, prev.h
    sw = max(8, W // strips)
    moving = []
    row_step = max(1, H // 80)
    for i in range(strips):
        x0 = i * sw
        x1 = W if i == strips - 1 else min(W, x0 + sw)
        if x1 <= x0:
            continue
        b0, b1 = x0 * 3, x1 * 3
        if all(prev.rows[r][b0:b1] == cur.rows[r][b0:b1] for r in range(H)):
            continue
        # 容忍有损编码噪声：抽样绿色通道平均绝对差 < 2.5 且无明显变化行，视为静止条带
        tot = n = 0
        col_step = max(3, ((b1 - b0) // 24) * 3)
        for r in range(0, H, row_step):
            ra, rb = prev.rows[r], cur.rows[r]
            if ra[b0:b1] == rb[b0:b1]:
                continue
            for x in range(b0 + 1, b1, col_step):
                tot += abs(ra[x] - rb[x])
                n += 1
        if n > 0 and (tot / n) < 2.5:
            continue
        moving.append((b0, b1))
    return moving


def _strip_offset(prev: Frame, cur: Frame, min_overlap: int,
                  strips: int = 6, blocks: int = 6, quant: int = 20,
                  top_candidates: int = 8, bands=None) -> tuple:
    """只在"在动"的条带上算位移。

    返回 (位移, 命中占比, 在动条带比例)；位移 -1 表示没算出来。
    """
    H = prev.h
    if bands is None:
        bands = _bands(prev, cur, strips)
    moving_ratio = len(bands) / max(1, strips)
    if not bands:
        return -1, 0.0, 0.0

    # 每个动条带的逐行签名 + **信息量权重**（算一次，后面反复用）
    # 权重：一行如果整行几乎同色（空白/分隔带），它在任何偏移下都"能对上"，
    # 拿它计分会让偏移 1、2、3… 都拿满分 —— 必须排除，只让有内容的行计分。
    def row_weight(row: bytes) -> int:
        """这一行"有没有内容"：看绿色通道采样点的明暗跨度。

        白底黑字的跨度极大（250 vs 35），空白行跨度接近 0。
        用跨度而不是"相邻点差异"：细文字行也能稳定判出来（之前稀疏采样
        会把细文字漏掉，导致权重全 0、条带结果被弃用）。
        """
        n = len(row)
        if n < 6:
            return 0
        lo, hi = 255, 0
        for i in range(1, n - 2, 12):          # 每 4 个像素取一个绿色通道
            v = row[i]
            if v < lo:
                lo = v
            if v > hi:
                hi = v
            if hi - lo > 26:
                return 1
        return 0

    keys, weights = [], []
    for b0, b1 in bands:
        kp = [_row_key(prev.rows[r][b0:b1], blocks, quant) for r in range(H)]
        kc = [_row_key(cur.rows[r][b0:b1], blocks, quant) for r in range(H)]
        # 权重 = 有内容 **且** 这一行在该条带里确实变了。
        # 只按"有内容"是不够的：条带里还混着标题栏/列头这类静止行，
        # 它们在真位移处并不匹配，会把得分稀释掉。
        wt = [(row_weight(prev.rows[r][b0:b1])
               if prev.rows[r][b0:b1] != cur.rows[r][b0:b1] else 0)
              for r in range(H)]
        keys.append((kp, kc))
        weights.append(wt)

    # 投票：只统计动条带里的行
    votes = {}
    for kp, kc in keys:
        idx = {}
        for r, k in enumerate(kc):
            idx.setdefault(k, []).append(r)
        for r, k in enumerate(kp):
            for rc in idx.get(k, ())[:4]:
                d = r - rc
                if 0 <= d <= H - min_overlap:
                    votes[d] = votes.get(d, 0) + 1
    if not votes:
        return -1, 0.0, moving_ratio

    def score(d: int) -> float:
        """动条带上"有内容的行"里，签名相同者所占比例（空白行不计分）。"""
        tot = same = 0
        for (kp, kc), wt in zip(keys, weights):
            span = H - d
            if span <= 0:
                continue
            for y in range(0, span):
                if not wt[y + d]:
                    continue                   # 空白行不参与
                tot += 1
                if kp[y + d] == kc[y]:
                    same += 1
        return same / max(1, tot)

    cands = [d for d, _ in sorted(votes.items(), key=lambda kv: -kv[1])
             [:top_candidates]]
    if 0 not in cands:
        cands.append(0)

    def rank(d: int):
        """先看加权命中率，再看票数 —— 票数能压住"空白行造成的假高分"。"""
        return (score(d), votes.get(d, 0))

    best_d = max(cands, key=rank)
    best_sc = score(best_d)
    if best_d > 0:                       # 精修 ±4
        fine = list(range(max(1, best_d - 4),
                          min(H - min_overlap, best_d + 4) + 1))
        fd = max(fine, key=rank)
        fs = score(fd)
        if fs > best_sc:
            best_d, best_sc = fd, fs
    return best_d, best_sc, moving_ratio


def best_candidate_offset(prev, cur, min_overlap: int = 60) -> int:
    """不管置信度，返回匹配最好的候选位移（用于诊断"多块独立滚动区域"等场景）。"""
    prev, cur = _as_frame(prev), _as_frame(cur)
    if cur.h != prev.h or cur.w != prev.w:
        return -1
    return _best_offset_and_ratio(prev, cur, min_overlap)[0]


def find_scroll(prev, cur, min_overlap: int = 60, thresh: float = 3.0,
                loose_thresh: float = 12.0, top_candidates: int = 6,
                min_same_ratio: float = 0.9) -> tuple[int, float]:
    """在 cur 中找 prev 向下滚动的像素数 s：prev[s:] 应与 cur[:H-s] 一致。

    算法：**先裁掉行方向静止边缘，再"行哈希投票定候选 + 行级精确比较定胜负"**。
    - 相同行占比最高者为胜（静态界面截图能到 1.0），比逐像素差值更准
    - 再在胜者 ±4 内精修，消除"行内容重复"带来的偏差
    - 成本与图幅无关（固定抽样行数），比逐像素扫描快一个量级

    返回 (s, 差异值)。s == 0 表示没变化（到底了）；s == -1 表示匹配失败。
    """
    prev, cur = _as_frame(prev), _as_frame(cur)
    H = prev.h
    if cur.h != H or cur.w != prev.w:
        return -1, float("inf")
    if prev.rows == cur.rows:            # 整帧相同 → 没滚动
        return 0, 0.0

    # 行方向也会混进静止外壳（工具栏/列头/固定明细面板）。实测 Citrix 选区
    # 660x380 里有 171 行是静止的 ribbon + 列头，占 39%：它们在 d>0 时必然不匹配，
    # 把真位移的命中率从 0.74 稀释到 0.29，反而让"没滚动"（d=0）拿到假高分。
    # 先裁掉上下静止边缘，只在真正会滚的那条带里对齐。
    top, bpad = static_strips(prev, cur)
    if top or bpad:
        if H - top - bpad >= max(min_overlap + 40, H // 3):
            prev, cur = _crop_rows(prev, top, bpad), _crop_rows(cur, top, bpad)
            H = prev.h

    # 先看竖条带：如果存在**完全静止的条带**，说明选区里混进了窗口外壳
    # （标题栏/工具栏/侧边栏/滚动条），此时全局匹配会被它们锚在错误的偏移上
    # （实测：整个窗口 1131x830 时全局给 0 或 10，真值是 252）。
    # 这种情况下直接以条带匹配为准。
    bands = _bands(prev, cur, 6)
    if 0 < len(bands) < 6:
        sd, ssc, _ = _strip_offset(prev, cur, min_overlap, bands=bands)
        if sd >= 0 and ssc >= 0.5:
            _dlog("滚动·条带匹配", f"静止条带 {6 - len(bands)}/6，"
                                  f"算得 s={sd}（占比 {ssc:.2f}）")
            return sd, 0.0

    best_s, best_same, key_ratio = _best_offset_and_ratio(prev, cur, min_overlap,
                                                          top_candidates)
    if best_s < 0:
        sd, ssc = find_scroll_strip(prev, cur, min_overlap)
        if sd >= 0 and ssc > 0:
            _dlog("滚动·条带匹配", f"全局对不上，条带算出 s={sd}（占比 {ssc:.2f}）")
            return sd, 0.0
        return -1, float("inf")
    if best_s == 0:
        # 全局说"没滚动"，但区域里混了静止外壳时全局会被带偏 ——
        # 先用条带匹配复核一次，有明确位移就以它为准。
        sd, ssc = find_scroll_strip(prev, cur, min_overlap)
        if sd > 0:
            _dlog("滚动·条带匹配", f"全局 s=0，条带算出 s={sd}（占比 {ssc:.2f}）")
            return sd, 0.0
        diff = _overlap_diff(prev, cur, 0)
        # "最佳对齐就是 0" = 画面没滚动。此时哪怕区域里有一小块在变
        # （时钟、光标、动画、Citrix 编码噪声），也不该判成"滚太多/对不上" ——
        # 那会让驱动以为跳太远而反复减半重试，最后报一个看不出真相的错。
        # 判据：多数行仍对齐（精确或抗噪签名任一到 0.5）就算"没滚动"。
        same0 = _same_ratio(prev, cur, 0)
        key0 = key_ratio if key_ratio > 0 else _same_ratio_keys(
            _frame_keys(prev), _frame_keys(cur), 0)
        if diff < thresh or same0 >= 0.5 or key0 >= 0.5:
            return 0, diff
        return -1, diff
    if best_same >= min_same_ratio:
        return best_s, 0.0
    diff = _overlap_diff(prev, cur, best_s)
    # 抗噪验收：有损源（Citrix HDX / 远程桌面）像素差天然偏大，
    # 但"签名相同的行占比"仍能到 0.6+ —— 用它判定命中，比死阈值可靠
    if key_ratio >= 0.6:
        return best_s, diff
    if diff < loose_thresh:
        return best_s, diff
    # "明显胜过'没滚动'这个竞争假设"也算命中：有损画面（Citrix HDX / 远程桌面）
    # 里精确占比上不了 0.9，滚动后每行还有半像素错位导致的编码噪声，
    # 逐像素差也超 12。此时只要真位移的占比**明显高于 d=0**，就是它了。
    # （实测 Citrix：真位移 0.87 vs d=0 的 0.47，而 diff=19.7 把死阈值顶掉了。）
    r_best = _same_ratio(prev, cur, best_s)
    r0 = _same_ratio(prev, cur, 0)
    if r_best >= 0.6 and r_best >= r0 + 0.15:
        _dlog("滚动·占优判定", f"d={best_s} 占比 {r_best:.2f} 明显高于 d=0 的 {r0:.2f}"
                              f"（逐像素差 {diff:.1f} 偏大，按占优判为命中）")
        return best_s, diff
    return -1, diff


def find_scroll_strip(prev, cur, min_overlap: int = 60,
                      strips: int = 6, min_score: float = 0.5,
                      min_moving: float = 0.15) -> tuple[int, float]:
    """**条带匹配**：区域里混有大块静止外壳（标题栏/工具栏/侧栏/滚动条）时用。

    返回 (s, 命中占比)；s == -1 表示没算出来。
    只在"在动"的竖条带上定位移，所以"框得太大"不再致命。
    """
    prev, cur = _as_frame(prev), _as_frame(cur)
    if cur.h != prev.h or cur.w != prev.w:
        return -1, 0.0
    d, sc, moving = _strip_offset(prev, cur, min_overlap, strips)
    if d < 0 or sc < min_score or moving < min_moving:
        return -1, sc
    return d, sc


def static_strips(prev, cur, thresh: float = 3.0,
                  max_ratio: float = 0.45) -> tuple[int, int]:
    """检测两帧间静止的上/下边缘行数。

    用户框选的区域可能包含不随内容滚动的部分（窗口边框、固定工具栏、
    底部明细面板）。这类"静止条带"必须排除，否则每一帧都会把它们当新内容拼进去。
    max_ratio 放到 0.45：复杂业务界面（主列表 + 固定明细面板）里固定区域往往很高。
    """
    prev, cur = _as_frame(prev), _as_frame(cur)
    H = prev.h
    limit = max(1, int(H * max_ratio))

    def same(r: int) -> bool:
        a, b = prev.rows[r], cur.rows[r]
        if a == b:
            return True
        # 每 4 个像素比较一次（三通道都算），与原 numpy 版严格程度一致
        total = n = 0
        for x in range(0, len(a), 12):
            total += abs(a[x] - b[x]) + abs(a[x + 1] - b[x + 1]) \
                + abs(a[x + 2] - b[x + 2])
            n += 3
        return total / max(1, n) < thresh

    top = 0
    while top < limit and same(top):
        top += 1
    bottom = 0
    while bottom < limit and same(H - 1 - bottom):
        bottom += 1
    return top, bottom


def static_columns(prev, cur, thresh: float = 3.0, max_ratio: float = 0.5,
                   row_step: int = 7) -> tuple[int, int]:
    """检测两帧间静止的左/右边缘列数，返回 (左边静止列数, 右边静止列数)。

    和 static_strips（行方向）是一对：选区里混进**不随内容滚动的一列**时
    （Citrix 远程桌面左侧的导航树、网页的固定侧边栏、详情面板），
    每帧都会把它当新内容拼一次，长截图里就会出现重复的侧栏。
    逐列比较（抽样若干行），只有整列都没变过才算静止。
    """
    prev, cur = _as_frame(prev), _as_frame(cur)
    W, H = prev.w, prev.h
    if cur.w != W or cur.h != H:
        return 0, 0
    limit = max(1, int(W * max_ratio))
    rows = list(range(0, H, max(1, row_step)))
    if rows[-1] != H - 1:
        rows.append(H - 1)          # 保证最后一行的变化也能被发现

    def same(x: int) -> bool:
        b = x * 3
        for y in rows:
            a, c = prev.rows[y], cur.rows[y]
            if a[b] == c[b] and a[b + 1] == c[b + 1] and a[b + 2] == c[b + 2]:
                continue
            total = abs(a[b] - c[b]) + abs(a[b + 1] - c[b + 1]) \
                + abs(a[b + 2] - c[b + 2])
            if total / 3 >= thresh:
                return False
        return True

    left = 0
    while left < limit and same(left):
        left += 1
    right = 0
    while right < limit and same(W - 1 - right):
        right += 1
    return left, right


def content_band_residuals(prev, cur, s: int,
                           top: int, bottom: int, bands: int = 3) -> list:
    """在"已检测到的位移 s"下，检查内容区分成几带后是否都对得上。

    对不上（残差远大于其它带）说明那一带的滚动量和整体不一致 ——
    典型情况是选区里既有主列表又有固定/独立滚动的明细面板。
    返回每带的残差（无法判定的带为 None）。
    """
    prev, cur = _as_frame(prev), _as_frame(cur)
    out = []
    if bottom - top < 90 or s <= 0 or bands < 2:
        return out
    bands = min(bands, max(2, int((bottom - top) / (s * 1.3))))
    if (bottom - top) / bands <= s:          # 位移太大，分不了带
        return []
    step = max(1, (bottom - top) // bands)
    for i in range(bands):
        y0 = top + i * step
        y1 = bottom if i == bands - 1 else y0 + step
        if y1 - s <= y0:                     # 这一带装不下这个位移，跳过
            out.append(None)
            continue
        total = n = 0
        for y in range(y0, y1 - s, 4):
            a, b = prev.rows[y + s], cur.rows[y]
            if a == b:
                continue
            for x in range(0, len(a), 12):
                total += abs(a[x] - b[x]) + abs(a[x + 1] - b[x + 1]) \
                    + abs(a[x + 2] - b[x + 2])
                n += 3
        out.append(total / max(1, n) if n else 0.0)
    return out


# ---------------------------------------------------------------- 默认抓取/滚动

def make_default_grab(region: QRect):
    """按逻辑屏幕坐标区域抓帧。

    多屏 / 混合 DPI 下必须按"区域所在的显示器"抓取并按该屏 dpr 裁剪
    （用主屏 dpr 去裁所有屏会错位）。若常规抓屏是空白/纯色（远程桌面、
    虚拟化应用常见），再回退到 PrintWindow 让目标窗口自己渲染一遍。
    """
    from capture_utils import grab_region_printwindow, pixmap_is_blank
    from snipper import grab_logical_region, region_to_screen_pixels

    # 注意：用模块级已导入的 QGuiApplication（不要再局部 import），
    # 否则会绕过测试对 QGuiApplication 的打桩。
    def grab() -> QPixmap:
        out = grab_logical_region(region)
        if pixmap_is_blank(out):
            scr = QGuiApplication.screenAt(region.center()) \
                or QGuiApplication.primaryScreen()
            dpr = float(scr.devicePixelRatio() or 1.0)
            src = region_to_screen_pixels(region, scr.geometry(), dpr)
            alt = grab_region_printwindow(src, dpr)
            if alt is not None and not pixmap_is_blank(alt):
                return alt
        return out

    return grab


def make_default_scroll(region: QRect, notches: int = 3):
    """把光标移到区域中心并发送滚轮事件（向下滚动）。"""
    user32 = ctypes.windll.user32

    def scroll():
        QCursor.setPos(region.center())
        user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, -120 * notches, 0)

    return scroll


# ---------------------------------------------------------------- 滚动输入驱动

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
KEYEVENTF_KEYUP = 0x0002
VK_PAGEDOWN, VK_SPACE, VK_DOWN = 0x22, 0x20, 0x28

# 各模式的"每单位输入能滚动多少内容像素"的初值与合理范围（会实测校准）
_UNIT_DEFAULTS = {"wheel": 100.0, "drag": 3.0, "key": 420.0}
_UNIT_BOUNDS = {"wheel": (5.0, 1500.0), "drag": (0.2, 400.0), "key": (20.0, 30000.0)}
_PROBE_START = 4.0        # 拖拽模式首次试探的像素（长文档滑块行程短，必须从小往大试）
_DRAG_MAX = 160.0         # 单次拖拽上限，避免一次把滑块拉到底


def _send_vk(vk: int):
    user32.keybd_event(vk, 0, 0, 0)
    _sleep_ms(18)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def _drag_scrollbar(anchor: QPoint, dy: float, steps: int = 6):
    """在滚动条滑块上按住并向下拖拽 dy 像素（远程桌面里比滚轮可靠）。"""
    QCursor.setPos(anchor)
    _sleep_ms(30)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    for i in range(1, steps + 1):
        QCursor.setPos(QPoint(anchor.x(), int(anchor.y() + dy * i / steps)))
        _sleep_ms(12)
    _sleep_ms(25)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


class ScrollDriver:
    """把"想滚动多少内容像素"翻译成实际输入，并用实测位移自我校准。

    mode:
      wheel — 滚轮（默认；把光标移到区域中心后发滚轮）
      drag  — 在滚动条滑块上按住拖拽（远程桌面/Citrix 最可靠，步长可标定）
      key   — PageDown / 空格 / ↓（没有滚动条的应用）
    """

    def __init__(self, mode: str, region: QRect, anchor: QPoint | None = None,
                 key_vk: int = VK_PAGEDOWN):
        self.mode = mode
        self.region = QRect(region)
        self.anchor = QPoint(anchor) if anchor is not None else region.center()
        self.key_vk = key_vk
        self.px_per_unit = float(_UNIT_DEFAULTS.get(mode, 100.0))
        self.last_units = 0.0
        self.observations = 0
        self.moved_ever = False
        self.probe_px = _PROBE_START      # 拖拽模式：先用极小的步长试探
        self.probing = (mode == "drag")
        self.snapped = False              # 是否用系统接口校正过滑块位置
        self.native = None                # GetScrollInfo 可用时的原生滚动状态
        self.used_fallback = None         # 拖拽失效后自动降级到的模式

    # ---------- 前置 ----------
    def prepare(self):
        """开始前的准备。

        - 按键模式：把目标窗口拉到前台，否则按键会打到我们自己窗口
        - 拖拽模式：能读到原生滚动条状态就直接用 SetScrollInfo 设滚动位置
          （完全不动鼠标，绝对精准且不会溢出轨道）；读不到才用拖拽。
        """
        if self.mode == "key":
            try:
                from capture_utils import window_at
                hwnd = window_at(self.region.center().x(), self.region.center().y())
                if hwnd:
                    ctypes.windll.user32.SetForegroundWindow(ctypes.wintypes.HWND(hwnd))
                    _sleep_ms(120)
            except Exception:               # noqa: BLE001
                pass
            return
        if self.mode != "drag":
            return
        try:
            from PySide6.QtGui import QGuiApplication
            from capture_utils import get_scroll_info_at, scrollbar_thumb_at
            dpr = 1.0
            scr = QGuiApplication.screenAt(self.anchor)
            if scr is not None:
                dpr = float(scr.devicePixelRatio() or 1.0)
            ax, ay = int(self.anchor.x() * dpr), int(self.anchor.y() * dpr)
            # 先尽量找到可程序化滚动的窗口（比拖拽可靠得多）
            self.native = get_scroll_info_at(ax, ay)
            if self.native is not None:
                return
            # 退而求其次：点偏了就把锚点校正到真实滑块中心
            thumb = scrollbar_thumb_at(ax, ay)
            if thumb is not None:
                center = QPoint(int((thumb.left() + thumb.width() / 2) / dpr),
                                int((thumb.top() + thumb.height() / 2) / dpr))
                if (center - self.anchor).manhattanLength() <= 60:
                    self.anchor = center
                    self.snapped = True
        except Exception:                   # noqa: BLE001
            pass

    # ---------- 执行 ----------
    def __call__(self, step_px: float):
        units = step_px / max(0.05, self.px_per_unit)
        if self.mode == "wheel":
            notches = int(min(15, max(1, round(units))))
            self.last_units = float(notches)
            QCursor.setPos(self.region.center())
            user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, -120 * notches, 0)
        elif self.mode == "key":
            times = int(min(5, max(1, round(units))))
            self.last_units = float(times)
            for _ in range(times):
                _send_vk(self.key_vk)
        else:                            # drag
            if self.native is not None:
                # 原生滚动条：直接设滚动位置（不动鼠标，步长 = 视口的 45% 且绝对精准）
                info = self.native
                step_pos = max(1, int(info["page"] * 0.45))
                new_pos = min(info["max"], info["pos"] + step_pos)
                self.last_units = float(max(1, new_pos - info["pos"]))
                from capture_utils import set_scroll_pos
                set_scroll_pos(info["hwnd"], new_pos)
                info["pos"] = new_pos
                return
            if self.probing:
                dy = self.probe_px
            else:
                dy = float(min(_DRAG_MAX, max(4.0, units)))
            self.last_units = dy
            _drag_scrollbar(self.anchor, dy)
            # 关键：滑块已经被拖下去 dy，锚点必须跟着走。
            # 否则下一次会在原位置按下 —— 那里已经是轨道，变成翻页而不是继续拖拽。
            self.anchor = QPoint(self.anchor.x(), int(self.anchor.y() + dy))

    def recovery_after_jump(self) -> bool:
        """匹配失败（一次滚动太多，超出可拼接范围）时把步长改小再试。

        拖拽滚动条的"每像素滚动量"完全取决于内容长度（长文档滑块行程很短），
        事先无法得知，只能从小步试探并逐步收敛。最多试 4 次。
        """
        self._recovery_count = getattr(self, "_recovery_count", 0) + 1
        if self.observations >= 2 or self._recovery_count > 4:
            return False
        if self.mode == "drag":
            self.probing = True
            self.probe_px = max(1.5, self.probe_px / 2)
            self.px_per_unit = min(_UNIT_BOUNDS["drag"][1], self.px_per_unit * 2)
            return True
        lo, hi = _UNIT_BOUNDS.get(self.mode, (0.1, 10000.0))
        self.px_per_unit = min(hi, self.px_per_unit * 2)
        return True

    def observe(self, actual_px: int):
        """用实测位移校准"每单位输入滚动多少像素"。"""
        if self.last_units <= 0 or actual_px <= 0:
            return
        measured = actual_px / self.last_units
        lo, hi = _UNIT_BOUNDS.get(self.mode, (0.1, 10000.0))
        if not (lo <= measured <= hi):
            return                       # 明显被误匹配带偏，忽略这次
        weight = 0.6 if self.observations == 0 else 0.35
        self.px_per_unit = (1 - weight) * self.px_per_unit + weight * measured
        self.observations += 1
        if self.mode == "drag":
            self.probing = False         # 试探成功，之后按目标步长来

    def describe(self) -> str:
        return {"wheel": "滚轮", "drag": "拖拽滚动条", "key": "按键"}.get(self.mode, self.mode)


# ---------------------------------------------------------------- 进度控制条

class ScrollControlBar(QWidget):
    """浮在选区外的小条：显示帧数/总长，提供停止按钮。"""

    stopped = Signal()

    def __init__(self, region: QRect, manual: bool = False):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.Tool)
        self.manual = manual
        self.title = ""
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            "QWidget { background: #2f3542; color: white; border-radius: 6px; }"
            "QPushButton { background: #e53935; border: none; padding: 4px 14px;"
            "  border-radius: 4px; color: white; }"
            "QLabel { padding: 4px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        row = QHBoxLayout()
        self.label = QLabel(tr("滚动截图准备中…"))
        row.addWidget(self.label)
        btn = QPushButton("完成 (Enter)" if manual else "停止 (Esc)")
        btn.clicked.connect(self.stopped)
        row.addWidget(btn)
        lay.addLayout(row)
        if manual:
            hint = QLabel(tr("请用鼠标滚轮或 Page Down 自己滚动页面，滚到底后点「完成」"))
            hint.setStyleSheet("color: #aeb6c2; font-size: 11px;")
            lay.addWidget(hint)
        self.adjustSize()
        # 优先放在选区上方，放不下则放下方
        screen = QGuiApplication.screenAt(region.center()) or QGuiApplication.primaryScreen()
        sg = screen.availableGeometry()
        x = min(region.left(), sg.right() - self.width())
        y = region.top() - self.height() - 8
        if y < sg.top():
            y = region.bottom() + 8
        if y + self.height() > sg.bottom():
            y = region.top() + 8  # 实在没地方，放选区内顶部（会被拍到，用户可停止重来）
        self.move(x, y)

    def set_title(self, text: str):
        self.title = text
        self.adjustSize()

    def set_progress(self, frames: int, height: int, offset: int | None = None):
        prefix = f"{self.title} · " if self.title else ""
        text = prefix + tr("{}截图中… {} 帧 / {} px",
                                   tr("手动") if self.manual else tr("滚动"),
                                   frames, height)
        if offset:
            text += tr("（本帧 +{}）", offset)
        self.label.setText(text)
        self.adjustSize()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.stopped.emit()


# ---------------------------------------------------------------- 主控制器

class ScrollCapture(QObject):
    """滚动截图状态机。grab_fn / scroll_fn 可注入，便于离屏测试。"""

    finished_ok = Signal(QPixmap)
    failed = Signal(str)

    def __init__(self, region: QRect, grab_fn=None, scroll_fn=None,
                 interval_ms: int = 650, max_frames: int = 240,
                 manual: bool = False, driver=None, parent=None):
        super().__init__(parent)
        self.region = QRect(region)
        self.manual = manual            # 手动模式：用户自己滚动，不注入滚轮
        self.grab_fn = grab_fn or make_default_grab(region)
        self.driver = None              # 自动模式下的输入驱动（带自校准）
        if manual:
            self.scroll_fn = None
            self.interval_ms = min(interval_ms, 400)   # 采样更密，抓用户的滚动
        elif driver is not None:
            self.driver = driver
            self.scroll_fn = None
            self.interval_ms = interval_ms
        elif scroll_fn is not None:
            self.scroll_fn = scroll_fn  # 兼容：外部注入的滚动函数（无校准）
            self.interval_ms = interval_ms
        else:
            self.driver = ScrollDriver("wheel", region)
            self.scroll_fn = None
            self.interval_ms = interval_ms
        self.max_frames = max_frames

        self._acc: Frame | None = None    # 累积图像（行列表）
        self._prev: Frame | None = None   # 上一帧
        self._dpr = 1.0
        self._frames = 0
        self._no_progress = 0
        self._band_h = 0.0               # 实测"真正会滚"的内容高度（逻辑像素），0=未知
        self._col_span = None            # 实测"真正会滚"的列范围 [lo, hi)，None=未知
        self._stop_requested = False
        self._busy = False               # 抓帧内含嵌套事件循环，防重入

        self.bar = ScrollControlBar(self.region, manual=manual)
        self.bar.stopped.connect(self.stop)

        self._timer = QTimer(self)
        self._timer.setInterval(self.interval_ms)
        self._timer.timeout.connect(self._tick)

    def _fail(self, msg: str):
        """统一的失败出口：先写诊断日志，再发失败信号。"""
        _dlog("滚动·失败", msg.replace("\n", " / ")[:160])
        self.failed.emit(msg)

    def start(self):
        self.bar.show()
        if self.driver is not None:
            self.driver.prepare()        # 按键模式先把目标窗口拉到前台
        self._tick()                     # 首帧
        self._timer.start()

    def stop(self):
        self._stop_requested = True

    def _do_scroll(self):
        """执行一次滚动：希望滚动约半屏内容（保证足够重叠，拼接才稳）。

        步长按**真正会滚的那条带**算，而不是整个选区：选区里常常混着
        工具栏/列头（实测 Citrix 380 高的选区只有 208 在滚），按选区高度
        算会一次滚过头 —— 重叠不足就再也对不上。
        第一条带还没量出来（第一次滚动）时先用小步，量到之后按带高走。
        """
        frame_h = 0
        if self._prev is not None:
            frame_h = self._prev.h / max(0.01, self._dpr)
        step = max(60.0, frame_h * 0.45)
        if self._band_h > 0:
            step = min(step, max(48.0, self._band_h * 0.55))
        else:
            step = min(step, 60.0)       # 首次：1 格滚轮，稳妥起步
        if self.driver is not None:
            self.driver(step)
        elif self.scroll_fn is not None:
            self.scroll_fn()

    # ---------- 内部 ----------
    def _grab_settled(self) -> QPixmap:
        """抓一帧"稳定"的画面。

        远程桌面 / 虚拟化应用的画面重绘慢，刚滚完就抓容易拍到画了一半的中间态，
        拼接就会错位。手动模式和拖拽滚动条模式都多等一会儿再抓。
        """
        frame = self.grab_fn()
        slow = self.manual or (self.driver is not None
                               and self.driver.mode == "drag")
        if not slow:
            if self._prev is not None and not frame.isNull():
                prev_fr = pixmap_to_frame(frame)
                for wait_ms in (90, 120):
                    _sleep_ms(wait_ms)
                    again = self.grab_fn()
                    if again.isNull():
                        break
                    fr = pixmap_to_frame(again)
                    d = frame_diff(prev_fr, fr)
                    if d < 3.5:
                        return again
                    frame, prev_fr = again, fr
            return frame
        prev_fr = pixmap_to_frame(frame)
        # 判据从 1.0 放宽到 3.0：滚动动画/视频编码噪声下，"几乎逐字节相同"
        # 是等不到的，结果只会把中间态（撕裂帧）当成稳定帧拿去匹配 ——
        # 那正是 s=-1 的主要来源。3.0 仍远小于"滚动了一行"造成的差异。
        best, best_diff = frame, None
        for wait_ms in (110, 160, 240, 320):
            _sleep_ms(wait_ms)
            again = self.grab_fn()
            if again.isNull():
                break
            fr = pixmap_to_frame(again)
            d = frame_diff(prev_fr, fr)
            _dlog("滚动·等静止", f"差异 {d:.2f}（阈值 3.0）")
            if best_diff is None or d < best_diff:
                best, best_diff = again, d
            if d < 3.0:                            # 稳定了
                return again
            frame, prev_fr = again, fr
        # 一直没稳定：用**差异最小**的那一帧，而不是最后一帧
        _dlog("滚动·等静止", f"未达阈值，取差异最小的帧（{best_diff:.2f}）")
        return best

    def _debug_dump(self, fr: Frame, note: str):
        """PYSHOT_SCROLL_DEBUG=1 时把每一帧和判定结果存盘，便于排查拼接异常。"""
        if os.environ.get("PYSHOT_SCROLL_DEBUG") != "1":
            return
        try:
            folder = Path.home() / ".pyshot" / "scroll_debug"
            folder.mkdir(parents=True, exist_ok=True)
            frame_to_pixmap(fr).save(str(folder / f"frame_{self._frames:03d}.png"))
            with open(folder / "offsets.txt", "a", encoding="utf-8") as f:
                f.write(f"frame {self._frames:03d}: {note}\n")
        except Exception:                   # noqa: BLE001
            pass

    def _check_multi_pane(self, fr: Frame, s: int,
                          top: int, bottom: int) -> str | None:
        """识别"一个选区里有多块独立滚动的区域"，返回错误文案或 None。"""
        res = content_band_residuals(self._prev, fr, s, top, bottom)
        valid = [r for r in res if r is not None]
        if len(valid) < 2:
            return None
        if max(valid) > max(15.0, min(valid) * 4.5 + 8.0):
            return ("选区里似乎包含多块独立滚动的区域（例如上方列表 + 下方明细面板），"
                    "它们滚动量不同，拼不到一起。\n"
                    "请只框选其中一个面板（不含固定的明细面板/工具栏）后重试。\n"
                    "（排查用：设环境变量 PYSHOT_SCROLL_DEBUG=1 会把每帧存到 "
                    "~/.pyshot/scroll_debug）")
        return None

    def _tick(self):
        if self._busy:                   # 上一次还在抓帧（内部有事件循环），跳过这一次
            return
        self._busy = True
        try:
            self._tick_once()
        finally:
            self._busy = False

    def _tick_once(self):
        if self._frames == 0:
            _dlog("滚动·开始", f"模式={getattr(self.driver, 'mode', None)} "
                              f"driver={'有' if self.driver is not None else '无'} "
                              f"max_frames={self.max_frames}")
        if self._stop_requested or self._frames >= self.max_frames:
            self._finish()
            return
        try:
            frame = self._grab_settled()
        except Exception as ex:
            self._fail(tr("抓帧失败：") + str(ex))
            self._cleanup()
            return
        _dlog("滚动·帧", f"#{self._frames} 抓帧 {frame.width()}x{frame.height()}")
        # 每帧都存一份（PYSHOT_SCROLL_DEBUG=1）——出问题时能逐帧对比
        try:
            self._debug_dump(pixmap_to_frame(frame), f"帧#{self._frames}")
        except Exception:                          # noqa: BLE001
            pass
        if frame.isNull() or frame.width() < 8 or frame.height() < 80:
            self._fail(tr("抓帧失败：区域过小或被遮挡"))
            self._cleanup()
            return

        # 首帧就是空白/纯色：多半是硬件加速或内容保护窗口（Citrix/RDP 常见），
        # 早点说清楚原因，别让用户等一场拼不出东西的滚动。
        if self._prev is None and self._frames == 0:
            from capture_utils import pixmap_is_blank
            if pixmap_is_blank(frame, min_std=1.2, black_level=10):
                self._fail(
                    tr("抓到的画面是空白/纯色，无法拼接。\n"
                       "目标窗口（Citrix / 远程桌面 / Java 应用）多半在用硬件加速或"
                       "内容保护，GDI 抓屏拿不到内容。按顺序试：\n"
                       "① Citrix Workspace：关掉「使用硬件加速进行图形处理」；"
                       "服务端策略把「视频编解码压缩」设为不使用\n"
                       "② Java 应用：启动参数加 -Dsun.java2d.d3d=false "
                       "-Dsun.java2d.opengl=false -Dsun.java2d.noddraw=true"
                       "（强制走 GDI 绘制）\n"
                       "③ 托盘菜单用「滚动长截图（手动滚动）」：你自己滚，程序只拼帧\n"
                       "④ 把窗口最大化或调整大小后重试"))
                self._cleanup()
                return

        self._dpr = frame.devicePixelRatio()
        fr = pixmap_to_frame(frame)
        s = 0                                  # 本帧检测到的位移（首帧为 0）
        if self._prev is None:
            self._acc = fr
            self._debug_dump(fr, "首帧")
        else:
            if fr.h != self._prev.h or fr.w != self._prev.w:
                self._fail(tr("抓帧尺寸发生变化，已停止（请确保窗口未移动/缩放）"))
                self._cleanup()
                return
            s, diff = find_scroll(self._prev, fr)
            _dlog("滚动·位移", f"#{self._frames} s={s} diff={diff:.1f} "
                              f"累计={int(self._acc.h / (self._dpr or 1))}")
            if s < 0:
                # 一次滚太多（超出可拼接范围）：小步试探阶段可以自动减半重试，
                # 已经校准过就不折腾了，直接如实报错。
                if self.driver is not None and self.driver.recovery_after_jump():
                    _dlog("滚动·自动减半重试", f"#{self._frames} 对不上，"
                                            f"减小步长后重试")
                    self._prev = fr           # 画面确实动了，以新帧为基准继续
                    self._frames += 1
                    self._bar_call("set_progress", self._frames,
                                          int(self._acc.h / self._dpr))
                    self._do_scroll()
                    return
                # 手动模式下用户可能正在拖动滚动条，容忍几次再继续
                if self.manual and self._frames < self.max_frames:
                    self._prev = fr
                    self._frames += 1
                    self._bar_call("set_progress", self._frames,
                                          int(self._acc.h / self._dpr))
                    return
                # 已经拼出内容后的不可匹配帧（典型是滚到底或远程桌面突发丢帧），
                # 不该当成失败丢掉整张图 —— 计数后正常收尾保留已拼长图。
                if (self._frames >= 2 and self._acc is not None
                        and self._acc.h > fr.h):
                    self._no_progress += 1
                    self._prev = fr
                    self._frames += 1
                    self._bar_call("set_progress", self._frames,
                                          int(self._acc.h / self._dpr))
                    if self._no_progress >= 2:
                        self._finish()
                    return
                # 匹配失败时先做一次"多块独立滚动区域"诊断，给出更具体的建议
                from scroller import best_candidate_offset
                guess = best_candidate_offset(self._prev, fr)
                _dlog("滚动·位移", f"#{self._frames} s={guess} "
                                          f"累计高度 {int(getattr(getattr(self, '_acc', None), 'h', 0) / (self._dpr or 1))}")
                if guess > 0:
                    t2, b2 = static_strips(self._prev, fr)
                    problem = self._check_multi_pane(fr, guess, t2, fr.h - b2)
                    if problem:
                        self._fail(problem)
                        self._cleanup()
                        return
                self._fail(
                    "画面内容变化过快，无法对齐拼接。\n"
                    + ("拖拽滚动条模式下最常见的原因：点在了滚动条的**轨道**上而不是**滑块**上——"
                       "那样会一次翻整页，无法拼接。请重新框选并点中滑块本身。\n"
                       if self.driver is not None and self.driver.mode == "drag" else
                       "（请关闭动画/视频后重试）\n"))
                self._cleanup()
                return
            if s == 0:
                self._no_progress += 1
            else:
                H = fr.h
                top, bpad = static_strips(self._prev, fr)
                bottom = H - bpad
                # 记下"真正会滚"的内容高度，步长按它算（见 _do_scroll）
                self._band_h = max(0, bottom - top) / max(0.01, self._dpr)
                # 再看列方向：左右有没有"整列都没动过"的静止侧栏
                # （Citrix 左侧导航树 / 网页固定侧边栏）。有的画最后要裁掉，
                # 否则长图里每接一次就重复一条侧栏。
                cleft, cright = static_columns(self._prev, fr)
                lo, hi = cleft, fr.w - cright
                if hi - lo >= max(60, fr.w // 5):
                    if self._col_span is None:
                        self._col_span = (lo, hi)
                    else:
                        self._col_span = (max(self._col_span[0], lo),
                                          min(self._col_span[1], hi))
                # 多块独立滚动区域（上方列表 + 下方明细面板）拼不出来，早点说清楚
                problem = self._check_multi_pane(fr, s, top, bottom)
                if problem:
                    self._fail(problem)
                    self._cleanup()
                    return
                if self._frames == 1:
                    # 首次拼接：裁掉首帧的静止边缘，只保留真正的滚动内容区
                    kept = self._acc.rows[top:bottom]
                    self._acc = Frame(kept, self._acc.w, len(kept), self._acc.dpr)
                start = max(top, bottom - s)
                if bottom - start > 0:
                    self._acc.rows.extend(fr.rows[start:bottom])
                    self._acc.h = len(self._acc.rows)
                self._debug_dump(fr, f"拼接 +{s}px（静止边缘 top={top} bottom={bpad}）")
                self._no_progress = 0
                if self.driver is not None:
                    self.driver.moved_ever = True
                    self.driver.observe(s)      # 用实测位移校准步长
        self._prev = fr
        self._frames += 1
        self._bar_call("set_progress", self._frames,
                              int(self._acc.h / self._dpr),
                              s if s > 0 else None)
        # 拖拽没生效会先自动降级到滚轮重试（见下方 no_progress 分支）；
        # 这里不再硬失败。
        # 自动模式：连续几帧没新内容说明滚到底了；手动模式由用户点"完成"结束
        if not self.manual and self._no_progress >= 3:
            d = self.driver
            if (d is not None and d.mode == "drag" and not d.moved_ever
                    and d.used_fallback is None):
                # 拖拽一直没用（多半没点中滑块/该应用不吃拖拽）→ 自动改滚轮再试
                d.used_fallback = "wheel"
                d.mode = "wheel"
                d.px_per_unit = _UNIT_DEFAULTS["wheel"]
                self._no_progress = 0
                self._bar_call("set_title", "拖拽没生效，改用滚轮重试")
                self._bar_call("set_progress", self._frames,
                                      int(self._acc.h / self._dpr))
                self._do_scroll()
                return
            if d is not None and not d.moved_ever and d.used_fallback == "wheel":
                self._fail(
                    tr("拖拽和滚轮都没能让页面滚动。\n"
                    "可能原因：点击位置不在滚动区域，或该窗口不响应注入的输入。\n"
                    "建议改用「滚动长截图（PageDown 自动滚动）」或「手动滚动」。"))
                self._cleanup()
                return
            self._finish()
            return
        self._do_scroll()

    def _finish(self):
        self._cleanup()
        if self._acc is None:
            self._fail(tr("没有抓到任何内容"))
            return
        acc = self._acc
        # 全程都没动过的左右侧栏（导航树/固定侧边栏）裁掉：留着的话
        # 每接一帧就重复一条，长图看起来像是坏了。
        span = getattr(self, "_col_span", None)
        if span is not None:
            lo, hi = span
            # 只有裁完还剩足够宽度（≥20%）才裁：多帧求交集后万一缩得太窄，
            # 那是检测出了岔子，宁可原样输出也不要交出一张细条。
            if (lo > 0 or hi < acc.w) and hi - lo >= max(60, acc.w // 5):
                _dlog("滚动·裁侧栏", f"整幅 {acc.w} 列 → 保留 [{lo},{hi})"
                                    f"（左右共裁掉 {acc.w - (hi - lo)} 列）")
                acc = _crop_cols(acc, lo, hi)
        self.finished_ok.emit(frame_to_pixmap(acc, self._dpr))

    def _cleanup(self):
        self._timer.stop()
        if self.bar is not None:
            # 控制条可能已经被 Qt 回收（例如父窗口先销毁）——
            # 直接调方法会抛 "Internal C++ object already deleted"，这里显式判活。
            try:
                import shiboken6
                alive = shiboken6.isValid(self.bar)
            except Exception:      # noqa: BLE001
                alive = True
            if alive:
                self.bar.hide()
                self.bar.deleteLater()
            self.bar = None       # 之后所有 set_progress/set_title 都会跳过

    def _bar_call(self, method: str, *args):
        """安全地调用控制条方法（对象已销毁时静默跳过）。"""
        bar = self.bar
        if bar is None:
            return
        try:
            import shiboken6
            if not shiboken6.isValid(bar):
                return
        except Exception:          # noqa: BLE001
            pass
        try:
            getattr(bar, method)(*args)
        except RuntimeError:       # 对象已删除
            self.bar = None
