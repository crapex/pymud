"""字体合并核心逻辑 —— 把「2 格宽」的符号字形并进 Sarasa（PymudMono）。

为什么需要它
------------
终端的网格由**引擎按码位**分配（EAW ∈ {F,W,A} → 2 格），与字体无关；
而主字体 Sarasa Term SC 的符号区是 **1 格宽**。渲染层因此要靠「往宽回落」：
跨度 2 格但当前字体的字形只有 1 格时，改用 Noto 的 2 格字形直绘。

跨字体回落有三个绕不开的代价：
  ① 每格要多量一次 Noto 的 advance（cell.ts 无条件量两次）；
  ② Noto 的框线纵向只占 1.000em，主字体行框是 1.250em → 竖线够不到
     相邻行的横线 → 「框线断成虚线」；
  ③ Noto 的框线笔宽 0.040em，主字体是 0.070em → 笔重不搭。

把字形**并进主字体**之后，这三件事全部变成构建期问题。

两类字形，两套来源
------------------
实测（fontTools，见 docs/design/terminal/terminal-render-layer-spec.md §13）显示
Sarasa Term SC 与 Noto Sans Mono CJK SC 的框线用的是**同一套 3×3 网格设计**，
只是尺度不同：

    ┌──────────┬──────────┐   Noto：2 格宽（1000 units），竖线在 x=500
    │  符号区  │  块元素  │   Sarasa：1 格宽（500 units），竖线在 x=250
    └──────────┴──────────┘   行框都是「上沿 - 中线 - 下沿」三线

于是：

  · **框线 / 块元素**（U+2500-259F）→ 取**主字体自己的字形**，横向 ×2
    （1 格 → 2 格）。笔重、行框对齐、拐角形状全部天然继承主字体，
    不需要任何几何补偿；只需把笔画粗细统一到目标值。
  · **其余符号**（± § ¶ × © ® …）→ 取 **Noto 的字形**（它们本来就是 2 格宽
    的全角符号），轮廓原样搬过来。

本模块只放**纯逻辑**（不碰字体文件），便于单测：
  · {@link compute_merge_set} —— 算「哪些字符要并 Noto 的字形」；
  · {@link decompose_rectangles} —— 正交多边形轮廓 → 矩形并集；
  · {@link build_box_rects} —— 框线字形：横向 ×2 + 笔宽统一 + 拐角吸附。

字体单位约定：upem = 1000，1 格 = 500 units（两套字体的 'M' advance 都是 500）。
"""
from __future__ import annotations

from dataclasses import dataclass

CELL = 500  # 1 格 = 0.5em = 500 units

#: 四象限判「2 格字形」的阈值（格）—— 与 src/terminal/width/quadrant.ts 同源。
WIDE_GLYPH_THRESHOLD = 1.5


@dataclass(frozen=True)
class Box:
    """轴对齐包围盒（字体单位）。"""

    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0


@dataclass(frozen=True)
class Rect:
    """轴对齐矩形（字体单位）。"""

    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0


def compute_merge_set(
    cur_adv: dict[int, int],
    noto_adv: dict[int, int],
    span2: set[int],
    cell: int = CELL,
) -> list[int]:
    """算「要并入 Noto 字形」的码位集合（升序）。

    判据**三条同时成立**才并入：

    ① 引擎给的跨度是 2 格（``span2``）—— 否则加宽它会让四象限从「直绘」
       退化成「往窄回落」，而窄体资产尚不存在 → 那个分支会画溢出；
    ② 当前字体里该字形不足 1.5 格；
    ③ Noto 里该字形够 1.5 格 —— 否则今天也没有回落可走，并进去没意义。

    阈值按**格数**判，不按原始 units（Noto 的 ¤ 是 555 units = 1.11 格，
    ¼ 是 873 units = 1.746 格 —— 按原始 units 判会把前者误判成 2 格体）。

    @param cur_adv  当前字体：码位 → advance（units）
    @param noto_adv 往宽回落目标字体：码位 → advance（units）
    @param span2    引擎判 2 格的码位集合
    """
    out: list[int] = []
    for cp in sorted(set(cur_adv) & set(noto_adv)):
        if cp not in span2:
            continue
        if cur_adv[cp] / cell >= WIDE_GLYPH_THRESHOLD:
            continue
        if noto_adv[cp] / cell < WIDE_GLYPH_THRESHOLD:
            continue
        out.append(cp)
    return out


def merged_glyph_name(cp: int, taken: set[str]) -> str:
    """给合并进来的码位分配一个**全新**的字形名。

    ⚠️ **绝不返回 `taken` 里已有的名字**（2026-12-24 实测踩到的坑）：

    源字体里同一个字形名可能被

    ① **多个码位共用**（实测 Sarasa Term SC 有 460 个共用名，如
       ``'periodcentered'`` ← U+00B7 / U+2022 / U+2027），
    ② **被别的字形当作部件引用**（如 ``'arrowleft'`` / ``'arrowright'``
       被 ``'⇄'(U+21C4)`` 这个复合字形引用；而 ``'←'(U+2190)`` /
       ``'→'(U+2192)`` 在 cmap 里正好指向这两个部件名）。

    覆盖它 → 另一个码位（或那个复合字形）的轮廓跟着变宽，而 advance 不变
    → **ink 越界**（实测 ``'⇄'`` 越 0.93 格、``'∛'`` 越 1.00 格）。

    → 合并进来的字形一律**另起新名**，源字形一个字都不动。

    @param cp    码位
    @param taken 已占用的字形名集合（会被本函数扩充）
    @return 新字形名
    """
    name = f"u{cp:04X}"
    while name in taken:
        name += "_"
    return name


def _covered_x(contours: list[list[tuple[float, float]]], y: float) -> list[tuple[float, float]]:
    """水平扫描线 y 处的**非零环绕**覆盖区间。

    只处理竖边（水平边不产生穿越）；半开区间约定避免顶点重复计数。
    """
    crossings: list[tuple[float, int]] = []
    for contour in contours:
        n = len(contour)
        for i in range(n):
            x0, y0 = contour[i]
            x1, y1 = contour[(i + 1) % n]
            if y0 == y1:
                continue
            if (y0 <= y < y1) or (y1 <= y < y0):
                crossings.append((x0, 1 if y1 > y0 else -1))
    crossings.sort()
    spans: list[tuple[float, float]] = []
    winding = 0
    start = 0.0
    for x, delta in crossings:
        prev = winding
        winding += delta
        if prev == 0 and winding != 0:
            start = x
        elif prev != 0 and winding == 0:
            spans.append((start, x))
    return spans


def decompose_rectangles(
    contours: list[list[tuple[float, float]]],
) -> list[Rect]:
    """正交多边形轮廓 → **面积等价的矩形并集**。

    做法：按所有顶点的 y 值切出横带，每带取中线做扫描线填充拿到覆盖区间，
    再把「覆盖区间相同」的相邻带纵向合并 → 每条矩形。

    为什么用矩形而不是直接偏移轮廓：矩形并集的 **Minkowski 膨胀等于各矩形
    膨胀的并集**（并集对 Minkowski 和可分配）—— 于是「加粗笔画」只需把每条
    矩形各自加宽，不用处理 L 形拐角处偏移多边形的自交。
    """
    ys = sorted({y for contour in contours for (_x, y) in contour})
    if len(ys) < 2:
        return []
    bands: list[tuple[float, float, list[tuple[float, float]]]] = []
    for i in range(len(ys) - 1):
        y0, y1 = ys[i], ys[i + 1]
        bands.append((y0, y1, _covered_x(contours, (y0 + y1) / 2)))

    rects: list[Rect] = []
    i = 0
    while i < len(bands):
        y0, _y1, spans = bands[i]
        j = i
        while j + 1 < len(bands) and bands[j + 1][2] == spans:
            j += 1
        y_end = bands[j][1]
        for x0, x1 in spans:
            rects.append(Rect(round(x0), round(y0), round(x1), round(y_end)))
        i = j + 1
    return rects


def scale_x(rects: list[Rect], factor: int) -> list[Rect]:
    """横向缩放（1 格 → 2 格就是 ×2）；纵向不动。"""
    return [
        Rect(r.x0 * factor, r.y0, r.x1 * factor, r.y1)
        for r in rects
    ]


def thicken_strokes(rects: list[Rect], target: int) -> list[Rect]:
    """把每条笔画的**细边**统一成 ``target``（中心线不动）。

    · 细边在横向（竖条）→ 改宽度；
    · 细边在纵向（横条）→ 改笔厚；
    · **不是笔画**（细边超过目标笔宽的 2 倍 → 是「面」如块元素）→ 不动。

    注意：分解出来的矩形在**交叉处会被切成几段**（例如 ┼ 的竖线被横线切成
    两段）。这不影响结果 —— 交叉的那条笔画足够粗，会把断口盖住
    （见 {@link snap_junctions}）。
    """
    out: list[Rect] = []
    for r in rects:
        x0, y0, x1, y1 = r.x0, r.y0, r.x1, r.y1
        thin = min(r.width, r.height)
        if thin > target * 2:
            out.append(r)  # 是「面」不是笔画，不动
            continue
        if r.width > r.height:
            center = (y0 + y1) / 2
            y0, y1 = center - target / 2, center + target / 2
        else:
            center = (x0 + x1) / 2
            x0, x1 = center - target / 2, center + target / 2
        out.append(Rect(round(x0), round(y0), round(x1), round(y1)))
    return out


def snap_junctions(before: list[Rect], after: list[Rect]) -> list[Rect]:
    """拐角吸附：把笔画的端点对齐到**对方的新边缘**。

    加粗之后，竖条的左右边缘会内缩，而横条的端点还停在旧位置 →
    拐角处会多出一截「悬空」的线头（┌ 的横线会伸出竖线左边 35 units）。
    这里把「加粗前正好对齐」的端点重新对齐到「加粗后」的边缘：

    · 竖条左沿 == 横条左端 → 横条左端 = 竖条**新**左沿；
    · 竖条右沿 == 横条右端 → 横条右端 = 竖条**新**右沿；
    · 竖条下沿 == 横条上沿 → 竖条下沿 = 横条**新**下沿（竖线穿过横线）；
    · 竖条上沿 == 横条下沿 → 竖条上沿 = 横条**新**上沿。

    @param before 加粗前的矩形（用来判断「原本是否对齐」）
    @param after  加粗后的矩形（就地修正后返回）
    """
    out = list(after)
    for i, b in enumerate(before):
        if b.width > b.height:
            continue  # 只拿「竖条」当基准
        for j, h in enumerate(before):
            if h.height > h.width:
                continue  # 只处理「横条」
            v_new, h_new = out[i], out[j]
            if b.x0 == h.x0:
                h_new = Rect(h_new.x0 if h_new.x0 == h.x0 else h_new.x0,
                             h_new.y0, h_new.x1, h_new.y1)
                h_new = _with_x0(h_new, v_new.x0)
            if b.x1 == h.x1:
                h_new = _with_x1(h_new, v_new.x1)
            if b.y1 == h.y0:
                v_new = _with_y1(v_new, h_new.y1)
            if b.y0 == h.y1:
                v_new = _with_y0(v_new, h_new.y0)
            out[i] = v_new
            out[j] = h_new
    return out


def _with_x0(rect: Rect, x0: int) -> Rect:
    return Rect(x0, rect.y0, rect.x1, rect.y1)


def _with_x1(rect: Rect, x1: int) -> Rect:
    return Rect(rect.x0, rect.y0, x1, rect.y1)


def _with_y0(rect: Rect, y0: int) -> Rect:
    return Rect(rect.x0, y0, rect.x1, rect.y1)


def _with_y1(rect: Rect, y1: int) -> Rect:
    return Rect(rect.x0, rect.y0, rect.x1, y1)


def build_box_rects(
    contours: list[list[tuple[float, float]]],
    factor: int,
    target: int,
    thicken: bool = True,
) -> list[Rect]:
    """框线 / 块元素字形的完整重建：分解 → 横向 ×2 → 笔宽统一 → 拐角吸附。

    @param contours 源字体的轮廓（正交多边形）
    @param factor  横向缩放倍数（1 格 → 2 格 = 2）
    @param target  目标笔宽（units）—— Regular/Italic 70，Bold 90
                   （= 目标 Sarasa face 自己 '│' 的实测笔宽）
    @param thicken 是否统一笔宽。块元素（U+2580-259F）是**面**不是笔画，
                   只能横向 ×2，不能改厚度。
    """
    rects = decompose_rectangles(contours)
    scaled = scale_x(rects, factor)
    if not thicken:
        return scaled
    thickened = thicken_strokes(scaled, target)
    return snap_junctions(scaled, thickened)


def rects_to_contours(rects: list[Rect]) -> list[list[tuple[int, int]]]:
    """矩形 → 轮廓点列（顺时针；TrueType 非零环绕下同向轮廓自动求并）。"""
    return [
        [(r.x0, r.y0), (r.x0, r.y1), (r.x1, r.y1), (r.x1, r.y0)]
        for r in rects
    ]
