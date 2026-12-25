#!/usr/bin/env python3
"""重建自托管等宽字体（三个 face）：Regular / Bold / Italic。

产物
----
    src/assets/fonts/pymud-mono.woff2          （Regular，400 normal）
    src/assets/fonts/pymud-mono-bold.woff2     （Bold，700 normal）
    src/assets/fonts/pymud-mono-italic.woff2   （Italic，400 italic）

为什么是「合并」字体
--------------------
终端的网格由**引擎按码位**分配（EAW ∈ {F,W,A} → 2 格），与字体无关；
而 Sarasa Term SC 的符号区是 **1 格宽** → 渲染层只能靠「往宽回落」
（跨度 2 格但字形只有 1 格时，改用 Noto 的 2 格字形直绘）。

跨字体回落的代价：每格多量一次 Noto 的 advance；Noto 的框线纵向只占
1.000em（主字体行框 1.250em）→ 竖线接不上横线（框线断成虚线）；
Noto 的框线笔宽 0.040em（主字体 0.070em）→ 笔重不搭。

把字形并进主字体后，这三件事都变成构建期问题：

  · **框线 / 块元素**（U+2500-259F）→ 取**主字体自己的字形**，横向 ×2
    （1 格 → 2 格）。实测 Sarasa 与 Noto 用的是同一套 3×3 网格设计，只是
    尺度不同 → 笔重、行框对齐、拐角形状全部天然继承主字体；只需把笔画
    粗细统一到该 face 的目标值（Regular/Italic 70、Bold 90）。
  · **其余 2 格符号**（± § ¶ × © ® …）→ 取 **Noto 的字形**（CFF → 二次曲线
    转换后搬过来），轮廓原样。

  → 渲染层的「往宽回落」分支对合并集彻底失效。

依赖：fontTools + brotli（一次性装在独立 venv，不进项目依赖）。
用法：
    uv venv .venv && uv pip install --python .venv/bin/python fonttools brotli py7zr
    .venv/bin/python scripts/build_font.py \
        --source /path/to/SarasaTermSC-Regular.ttf \
        --noto-source vendor/fonts/NotoSansMonoCJKsc-Regular.otf

不联网时会直接失败——需要先手动下载 Sarasa 的 7z 与 Noto 的 OTF。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from fontTools import subset
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # frontend-web/
OUT_DIR = ROOT / "src" / "assets" / "fonts"

FAMILY = "PymudMono SC"
CELL = 500  # 1 格 = 0.5em = 500 units

#: 框线区（正交笔画）—— 取主字体自己的字形，横向 ×2。
BOX_RANGE = (0x2500, 0x257F)
#: 块元素区（面，不是笔画）—— 取主字体自己的字形，横向 ×2，不改厚度。
BLOCK_RANGE = (0x2580, 0x259F)

#: 引擎判 2 格的码位来源（替换表）。取不到就退化成「只有 standInMap2」。
REPLACE_MAP = ROOT / "src" / "terminal" / "width" / "replace-map.json"

FACES = (
    # (键, Sarasa 文件名, Noto 文件名, usWeightClass, style, 输出文件名)
    ("regular", "SarasaTermSC-Regular.ttf", "NotoSansMonoCJKsc-Regular.otf", 400, "Regular", "pymud-mono.woff2"),
    ("bold", "SarasaTermSC-Bold.ttf", "NotoSansMonoCJKsc-Bold.otf", 700, "Bold", "pymud-mono-bold.woff2"),
    ("italic", "SarasaTermSC-Italic.ttf", "NotoSansMonoCJKsc-Regular.otf", 400, "Italic", "pymud-mono-italic.woff2"),
)

# 子集字符集：ASCII + Latin-1 + GB2312 全集 + 标点/制表符/几何符号/假名/全角
EXTRA_RANGES = (
    (0x2000, 0x206F),  # general punctuation
    (0x2190, 0x21FF),  # arrows
    (0x2200, 0x22FF),  # math operators
    (0x2300, 0x23FF),  # misc technical (⌀ ⌂ ⌐ ┘ ┐ …)
    (0x2460, 0x24FF),  # enclosed alphanumerics
    (0x2500, 0x257F),  # box drawing
    (0x2580, 0x259F),  # block elements
    (0x25A0, 0x25FF),  # geometric shapes
    (0x2600, 0x26FF),  # misc symbols
    (0x2700, 0x27BF),  # dingbats (✓ ✂ ✈ ✉ …)
    (0x3000, 0x303F),  # CJK symbols & punctuation
    (0x3040, 0x30FF),  # kana
    (0xFE10, 0xFE4F),  # CJK compatibility forms
    (0xFF00, 0xFFEF),  # halfwidth & fullwidth forms
    (0x0400, 0x04FF),  # cyrillic
    (0x0100, 0x017F),  # latin extended-A
)

#: `build_charset()` 之外、**必须补上**的码位。
#:
#: 口径：仓库里原版 pymud-mono.woff2 的 cmap 减去 `build_charset()` 的差集
#: （用 fontTools 实测得出，2026-12-24）。少一个 → 浏览器 fallback 到系统字体
#: → 那一格的宽度不再由本字体决定 → 列错位。
#:
#: ⚠️ 这 10 个码位都落在 EXTRA_RANGES 没覆盖的 0x27C0–0x2BFF 段里；整段加进
#:    EXTRA_RANGES 会多带 ~1000 个字符（字体白白变大），所以**逐个列明**。
EXTRA_CODEPOINTS = (
    0x27DC,  # ⟜
    0x29A3,  # ⦣
    0x29B8,  # ⦸
    0x29F5,  # ⧵
    0x2ADE,  # ⫞
    0x2AE3,  # ⫣
    0x2AE4,  # ⫤
    0x2AE5,  # ⫥
    0x2AEE,  # ⫮
    0x2BFE,  # ⯾
)

#: 终端关键区段：这些字符一旦缺字，浏览器就 fallback 到系统字体，
#: advance 不再由本字体决定 → 列错位。
CRITICAL_RANGES = (
    (0x2190, 0x21FF), (0x2200, 0x22FF), (0x2300, 0x23FF),
    (0x2500, 0x257F), (0x2580, 0x259F), (0x25A0, 0x25FF),
    (0x2600, 0x26FF), (0x2700, 0x27BF), (0x3000, 0x303F),
    (0xFE10, 0xFE4F), (0xFF00, 0xFF60),
)


def build_charset() -> str:
    chars = set()
    for cp in range(0x20, 0x7F):
        chars.add(chr(cp))
    for cp in range(0xA0, 0x100):
        chars.add(chr(cp))
    # GB2312 可编码的全部汉字与符号（一级 3755 + 二级 3008）
    for hi in range(0xA1, 0xFE):
        for lo in range(0xA1, 0xFF):
            try:
                chars.add(bytes([hi, lo]).decode("gb2312"))
            except UnicodeDecodeError:
                pass
    for lo, hi in EXTRA_RANGES:
        for cp in range(lo, hi + 1):
            chars.add(chr(cp))
    chars.update(chr(cp) for cp in EXTRA_CODEPOINTS)
    # isprintable() 会把所有 Unicode 分隔符判为不可打印 —— 包括 U+3000 全角空格、
    # U+00A0 不换行空格、U+2000-200A 各种空格。这些是排版要的空位，缺了浏览器就
    # fallback 到系统字体，度量不再受本字体控制。只排除真正会断行的那几个。
    LINE_BREAKS = "\n\r\v\f  "
    chars = {c for c in chars if c.isprintable() or (c.isspace() and c not in LINE_BREAKS)}
    return "".join(sorted(chars))


# ── 引擎跨度（格）─────────────────────────────────────────────────────

def engine_span_map() -> dict[int, int]:
    """码位 → 引擎给的格数（1 或 2）。

    口径来自 ``src/terminal/width/replace-map.json``（构建期生成并入库）：
      · ``standInMap2`` 的原码位 → 被换成 2 格替身 → 跨度 2；
      · ``standInMap1`` 的原码位 → 被换成 1 格替身 → 跨度 1；
      · ``eng2Ranges``          → 引擎原生判 2 格 → 跨度 2；
      · 其余                    → 跨度 1。
    """
    if not REPLACE_MAP.exists():
        return {}
    data = json.loads(REPLACE_MAP.read_text(encoding="utf-8"))
    span: dict[int, int] = {}
    for orig, _stand in data.get("standInMap2", []):
        span[orig] = 2
    for orig, _stand in data.get("standInMap1", []):
        span[orig] = 1
    for lo, hi in data.get("eng2Ranges", []):
        for cp in range(lo, hi + 1):
            span.setdefault(cp, 2)
    return span


# ── 轮廓工具 ──────────────────────────────────────────────────────────

def glyph_contours(glyphset, name: str) -> list[list[tuple[float, float]]] | None:
    """取字形的轮廓点列；**有曲线就返回 None**（不是正交多边形）。"""
    rec = DecomposingRecordingPen(glyphset)
    glyphset[name].draw(rec)
    contours: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] | None = None
    for op in rec.value:
        if op[0] == "moveTo":
            current = [op[1][0]]
            contours.append(current)
        elif op[0] == "lineTo":
            if current is None:
                return None
            current.append(op[1][0])
        elif op[0] in ("curveTo", "qCurveTo"):
            return None
    return contours


def is_orthogonal(contours: list[list[tuple[float, float]]]) -> bool:
    for contour in contours:
        for i in range(len(contour)):
            x0, y0 = contour[i]
            x1, y1 = contour[(i + 1) % len(contour)]
            if x0 != x1 and y0 != y1:
                return False
    return True


def contours_to_glyph(contours) -> TTGlyphPen:
    pen = TTGlyphPen(None)
    for contour in contours:
        pen.moveTo(contour[0])
        for point in contour[1:]:
            pen.lineTo(point)
        pen.closePath()
    return pen


def noto_glyph_to_glyf(noto_glyphset, name: str):
    """Noto 的 CFF 字形 → 二次曲线（glyf）字形。

    Noto Sans Mono CJK 只发 OTF（CFF），Sarasa 是 TTF（glyf）→ 合并必须转换。
    fontTools 自带 cu2qu（``Cu2QuPen``），不需要额外装包；直线段无损，
    曲线有 ≤0.6 units（0.06% em）的误差。
    """
    rec = DecomposingRecordingPen(noto_glyphset)
    noto_glyphset[name].draw(rec)
    pen = TTGlyphPen(None)
    cu = Cu2QuPen(pen, max_err=0.6, reverse_direction=True)
    rec.replay(cu)
    return pen.glyph()


# ── 主流程 ────────────────────────────────────────────────────────────

def measure_bar_width(font: TTFont) -> int:
    """目标 face 自己的 '│' 笔宽（units）—— 框线笔画的目标粗细。"""
    cmap = font.getBestCmap()
    from fontTools.pens.boundsPen import BoundsPen
    name = cmap.get(0x2502)
    if name is None:
        return 70
    pen = BoundsPen(font.getGlyphSet())
    font.getGlyphSet()[name].draw(pen)
    if pen.bounds is None:
        return 70
    return pen.bounds[2] - pen.bounds[0]


def install_merged_glyph(
    font: TTFont,
    cp: int,
    name: str,
    glyph,
    advance: int,
) -> None:
    """把一个合并进来的字形装进字体（**新名字**），并把 cmap 指向它。

    ⚠️ **绝不覆盖源字体里已存在的字形名**（见 {@link merged_glyph_name} 的
    说明）：源字体里同一个字形名可能被多个码位共用、或被别的字形当作部件
    引用 → 覆盖它 → 别的字形的轮廓跟着变宽、advance 不变 → **ink 越界**。

    @param font    目标字体（会被就地修改）
    @param cp      码位
    @param name    新字形名（必须**不在**源字体的字形名集合里）
    @param glyph   新字形（TTGlyphPen 产的简单字形）
    @param advance 新字形的 advance（units）
    """
    font["glyf"][name] = glyph
    # ⚠️ hmtx 的 lsb 必须等于字形实际的 xMin —— 否则光栅器按 lsb 摆字形，
    #    整条笔画会被平移（曾把 '│' 的 xMin=465 配成 lsb=0 → 左移 465 units）。
    #    TTGlyphPen 产的字形不带 xMin → 先 recalcBounds 算出来。
    glyph.recalcBounds(font["glyf"])
    font["hmtx"].metrics[name] = (advance, glyph.xMin)
    vmtx = font["vmtx"] if "vmtx" in font else None
    if vmtx is not None and name not in vmtx.metrics:
        vmtx.metrics[name] = (1000, 0)
    # cmap 改指向新名（原名留给别的码位 / 部件）
    for table in font["cmap"].tables:
        if table.isUnicode():
            table.cmap[cp] = name


def build_face(
    sarasa_path: Path,
    noto_path: Path,
    style: str,
    weight: int,
    out_file: Path,
    charset: str,
    merge_set: list[int],
    span_map: dict[int, int],
) -> dict:
    """构建一个 face：主字体 + 合并集字形 → 子集 → 改名 → 落盘。"""
    from font_merge import build_box_rects, merged_glyph_name, rects_to_contours

    sarasa = TTFont(str(sarasa_path))
    noto = TTFont(str(noto_path))
    sarasa_cmap = sarasa.getBestCmap()
    noto_cmap = noto.getBestCmap()
    sarasa_glyphset = sarasa.getGlyphSet()
    noto_glyphset = noto.getGlyphSet()
    sarasa_hmtx = sarasa["hmtx"]
    noto_hmtx = noto["hmtx"]
    # ⚠️ vmtx 必须**先加载**：TTFont.save() 对未加载的表会原样拷贝，
    #    追加字形后 maxp.numGlyphs 与 vmtx 描述的字形数就对不上了
    #    （子集器反序列化 vmtx 时会越界）。
    sarasa_vmtx = sarasa["vmtx"] if "vmtx" in sarasa else None

    target_width = measure_bar_width(sarasa)
    order = list(sarasa.getGlyphOrder())
    order_set = set(order)
    stats = {"box": 0, "block": 0, "noto": 0, "skipped": 0}

    for cp in merge_set:
        if cp in sarasa_cmap:
            name = sarasa_cmap[cp]
            contours = glyph_contours(sarasa_glyphset, name)
            in_box = BOX_RANGE[0] <= cp <= BOX_RANGE[1]
            in_block = BLOCK_RANGE[0] <= cp <= BLOCK_RANGE[1]
            if contours and is_orthogonal(contours) and (in_box or in_block):
                # 框线 / 块元素：取主字体自己的字形，横向 ×2
                rects = build_box_rects(
                    contours, factor=2, target=target_width, thicken=in_box
                )
                if not rects:
                    stats["skipped"] += 1
                    continue
                glyph = contours_to_glyph(rects_to_contours(rects)).glyph()
                advance = 2 * CELL
                stats["box" if in_box else "block"] += 1
            else:
                # 非正交（如对角线 ╱ ╲）→ 用 Noto 的 2 格字形
                if cp not in noto_cmap:
                    stats["skipped"] += 1
                    continue
                glyph = noto_glyph_to_glyf(noto_glyphset, noto_cmap[cp])
                advance = noto_hmtx[noto_cmap[cp]][0]
                stats["noto"] += 1
        else:
            if cp not in noto_cmap:
                stats["skipped"] += 1
                continue
            glyph = noto_glyph_to_glyf(noto_glyphset, noto_cmap[cp])
            advance = noto_hmtx[noto_cmap[cp]][0]
            stats["noto"] += 1

        # ⚠️ **绝不覆盖源字体里已存在的字形名**（2026-12-24 实测踩到的坑）：
        #   ① Sarasa 里 '⇄'(U+21C4) 是**复合字形** —— 引用 'arrowleft' /
        #      'arrowright' 两个部件；而 '←'(U+2190) / '→'(U+2192) 在 cmap 里
        #      正好指向这两个部件名。合并时把 U+2190 换成 Noto 的 2 格字形 →
        #      **部件被改写** → '⇄' 的轮廓跟着变宽，而它的 advance 还是 1 格
        #      → **ink 越界 0.93 格**（tests/m2/ink-overflow.test.ts 实测抓到）。
        #   ② 源字体里**同一个字形名被多个码位共用**（实测 460 个，如
        #      'periodcentered' ← U+00B7 / U+2022 / U+2027）→ 覆盖它 →
        #      另一个码位的字形一起变宽（实测 U+221B / U+221C / U+23DB …）。
        #   → 合并进来的字形一律**另起新名**（uXXXX）+ 改 cmap 指向，
        #     源字形（及其部件）**一个字都不动**。
        final_name = merged_glyph_name(cp, order_set)
        order_set.add(final_name)
        order.append(final_name)

        install_merged_glyph(sarasa, cp, final_name, glyph, advance)

    # （cmap 指向新字形名这件事，`install_merged_glyph()` 已经做了。）

    sarasa.setGlyphOrder(order)
    sarasa["maxp"].numGlyphs = len(order)
    if "vhea" in sarasa:
        sarasa["vhea"].numberOfVMetrics = len(order)

    # 名称表：改名 + 权重 / 斜体
    name_table = sarasa["name"]
    full = f"{FAMILY} {style}"
    ps = f"PymudMonoSC-{style}"
    for record in list(name_table.names):
        pid, eid, lid = record.platformID, record.platEncID, record.langID
        if record.nameID == 1:
            name_table.setName(FAMILY, 1, pid, eid, lid)
        elif record.nameID == 2:
            name_table.setName(style, 2, pid, eid, lid)
        elif record.nameID == 4:
            name_table.setName(full, 4, pid, eid, lid)
        elif record.nameID == 6:
            name_table.setName(ps, 6, pid, eid, lid)
        elif record.nameID == 16:
            name_table.setName(FAMILY, 16, pid, eid, lid)
        elif record.nameID == 17:
            name_table.setName(full, 17, pid, eid, lid)
    sarasa["OS/2"].usWeightClass = weight
    fs = sarasa["OS/2"].fsSelection
    fs &= ~(1 << 0)
    fs &= ~(1 << 5)
    fs &= ~(1 << 6)
    if style == "Italic":
        fs |= 1 << 0
    if weight >= 700:
        fs |= 1 << 5
    elif style == "Regular":
        # bit6 = REGULAR —— 只在「正体常规」时置位；斜体/粗体必须清掉
        fs |= 1 << 6
    sarasa["OS/2"].fsSelection = fs
    sarasa["head"].macStyle = (1 if style == "Bold" else 0) | (2 if style == "Italic" else 0)
    sarasa["post"].italicAngle = -9.0 if style == "Italic" else 0.0

    # 落盘前的表间一致性自检（maxp / glyf / hmtx / vmtx 必须等长）
    count = len(sarasa.getGlyphOrder())
    hmtx_count = len(sarasa_hmtx.metrics)
    vmtx_count = len(sarasa_vmtx.metrics) if sarasa_vmtx else count
    assert count == hmtx_count == vmtx_count, (
        f"表间字形数不一致: order={count} hmtx={hmtx_count} vmtx={vmtx_count}"
    )

    # 子集 → woff2
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = ["*"]
    options.no_hinting = True
    options.desubroutinize = True
    options.name_IDs = ["*"]
    options.name_legacy = True
    options.notdef_outline = True
    options.recalc_bounds = True
    options.drop_tables = []
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(text=charset)
    subsetter.subset(sarasa)
    sarasa.flavor = "woff2"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    sarasa.save(str(out_file))
    sarasa.close()
    noto.close()
    return {"style": style, "weight": weight, "target_width": target_width, **stats}


def verify(out_file: Path, src_font: Path, noto_font: Path, merge_set: list[int]) -> int:
    """构建后自检。覆盖度与「span=1 的字符不得被加宽」是硬要求。

    覆盖度必须硬要求：缺字 → 浏览器 fallback → 度量失控。
    「跨度 1 格的字符被加宽」同样硬要求：它会让四象限从「直绘」退化成
    「往窄回落」，而窄体资产尚不存在 → 那个分支画溢出。
    """
    src = TTFont(str(src_font))
    out = TTFont(str(out_file))
    src_cmap = src.getBestCmap()
    out_cmap = out.getBestCmap()
    out_hmtx = out["hmtx"]
    src_hmtx = src["hmtx"]
    span_map = engine_span_map()

    missing = [
        cp
        for lo, hi in CRITICAL_RANGES
        for cp in range(lo, hi + 1)
        if cp in src_cmap and cp not in out_cmap
    ]
    widened = []
    for cp in out_cmap:
        # ⚠️ **不在 span_map 里 = 跨度 1 格**（引擎只给替换表与 eng2Ranges
        #    里的码位判 2 格；其余一律 1 格）。
        cells = span_map.get(cp, 1)
        if cells != 1:
            continue
        out_name = out_cmap[cp]
        out_adv = out_hmtx[out_name][0]
        src_name = src_cmap.get(cp)
        if src_name is None:
            continue
        src_adv = src_hmtx.metrics[src_name][0]
        # ⚠️ 判据是「**不许比源字体更宽**」，不是「绝对不许宽」——
        #   源字体自己就有 72 个跨度 1 格、字形却是 2 格宽的码位
        #   （如 U+2601 ☁：Sarasa 按 EAW 给了 1em，引擎按 xterm 宽度表判 1 格）
        #   → 那是**源字体与引擎的既有分歧**，不是合并造成的。
        if out_adv > src_adv:
            widened.append((cp, out_adv, src_adv))
    # hmtx 的 lsb 必须等于字形的 xMin —— 不等就等于把字形平移（错位不报错，
    # 只会「看起来歪了」）。只查**本次嫁接的字形**：源字体自己的合成字形
    # （如 Ӂ ӂ）本来就有 lsb≠xMin 的历史值，不归我们管。
    lsb_bad = []
    glyf = out["glyf"]
    out_cmap_all = out.getBestCmap()
    for cp in merge_set:
        name = out_cmap_all.get(cp)
        if name is None or name not in glyf.glyphs:
            continue
        glyph = glyf[name]
        if not hasattr(glyph, "xMin"):
            continue
        lsb = out_hmtx.metrics[name][1]
        if glyph.xMin != lsb:
            lsb_bad.append((name, glyph.xMin, lsb))

    # ⚠️ **ink 越界自检**：**不许比源字体更越界**。
    #
    # 口径：字形的 ink 应当落在它自己的 advance 盒里（越界 = 压到邻格）。
    # 源字体自身就有少量越界（斜体符号的倾斜溢出；实测上限：右侧 0.33、
    # 左侧 0.43）→ 判据是「不许比源字体更差」，而不是「绝对不许越界」。
    # 越界量按 **max(0, 超出比例)** 算 —— 「ink 在盒内但更满」不算越界
    # （合并后 advance 变大、ink 相对更满是正常的）。
    #
    # 为什么要这条：合并时若覆盖了**别的码位共用的字形名**（源字体实测 460 个
    # 共用名 + 大量部件引用）→ 那个字形的轮廓跟着变宽、advance 不变 →
    # ink 越界（实测 '⇄' 越 0.93 格、'∛' 越 1.00 格）。
    ink_worse = []
    src_glyf = src["glyf"]
    out_glyf = out["glyf"]
    for cp, out_name in out_cmap.items():
        src_name = src_cmap.get(cp)
        if src_name is None:
            continue
        out_adv = out_hmtx.metrics[out_name][0]
        src_adv = src_hmtx.metrics[src_name][0]
        if out_adv <= 0 or src_adv <= 0:
            continue
        out_g = out_glyf[out_name]
        src_g = src_glyf[src_name]
        out_right = max(0.0, (getattr(out_g, "xMax", 0) - out_adv) / out_adv)
        src_right = max(0.0, (getattr(src_g, "xMax", 0) - src_adv) / src_adv)
        out_left = max(0.0, (-getattr(out_g, "xMin", 0)) / out_adv)
        src_left = max(0.0, (-getattr(src_g, "xMin", 0)) / src_adv)
        if out_right > src_right + 0.02 or out_left > src_left + 0.02:
            ink_worse.append(
                (cp, out_name, round(out_right, 3), round(src_right, 3),
                 round(out_left, 3), round(src_left, 3))
            )
    # ⚠️ **「往宽回落」分支残余检查**：渲染层的四象限里，「往宽回落」的触发条件是
    #   「引擎跨度 2 格 ∧ 当前字体字形 < 1.5 格 ∧ **往宽回落字体字形 ≥ 1.5 格**」。
    #   合并集**恰好**取的就是这三条同时成立的码位 → 合并完它们全是 2 格 →
    #   **分支对合并字体彻底失效**（框线不再跨字体 → 跨字体的基线差与笔重差
    #   一起消失）。
    #   → 合并后仍满足这三条的码位必须**为 0**。
    #   ⚠️ 第三条不能省：引擎跨度 2 格、但 Noto 里也不够 2 格的码位
    #      （如 U+00A1 ¡ —— Noto 的拉丁-1 是半宽）走的是「居中」分支，
    #      不是「往宽回落」→ 不算残余。
    noto = TTFont(str(noto_font))
    noto_cmap = noto.getBestCmap()
    noto_hmtx = noto["hmtx"]
    wide_left = []
    for cp, name in out_cmap.items():
        if span_map.get(cp, 1) != 2:
            continue
        if out_hmtx.metrics[name][0] / CELL >= 1.5:
            continue
        noto_name = noto_cmap.get(cp)
        if noto_name is None:
            continue
        if noto_hmtx.metrics[noto_name][0] / CELL < 1.5:
            continue
        wide_left.append((cp, out_hmtx.metrics[name][0]))
    noto.close()
    src.close()
    out.close()

    print(
        f"    [自检] 关键区段缺字={len(missing)}  span=1 却加宽={len(widened)}  "
        f"lsb≠xMin={len(lsb_bad)}  ink 比源字体更越界={len(ink_worse)}  "
        f"往宽回落残余={len(wide_left)}",
        flush=True,
    )
    for cp in missing[:10]:
        print(f"      ✗ 缺字 U+{cp:04X}（源字体有、子集丢了 → 会 fallback）", file=sys.stderr)
    for cp, advance in widened[:10]:
        print(f"      ✗ U+{cp:04X} 跨度 1 格却被加宽到 {advance} units", file=sys.stderr)
    for name, x_min, lsb in lsb_bad[:10]:
        print(f"      ✗ {name}: lsb={lsb} 但 xMin={x_min}（字形会被平移）", file=sys.stderr)
    for cp, name, o_r, s_r, o_l, s_l in ink_worse[:10]:
        print(
            f"      ✗ U+{cp:04X} ({name}): ink 越界比源字体更严重"
            f"（右 {o_r} vs {s_r} / 左 {o_l} vs {s_l}）",
            file=sys.stderr,
        )
    for cp, advance in wide_left[:10]:
        print(
            f"      ✗ U+{cp:04X} 引擎跨度 2 格但字形只有 {advance} units"
            f"（< 1.5 格）→ 「往宽回落」分支对它仍然生效",
            file=sys.stderr,
        )
    if missing or widened or lsb_bad or ink_worse or wide_left:
        print("自检失败：这个字体不能交付", file=sys.stderr)
        return 1
    return 0


def resolve_source():
    """``--source <路径>`` 指定 Sarasa 目录或单个文件（离线重建用）。"""
    if "--source" not in sys.argv:
        return None
    index = sys.argv.index("--source")
    if index + 1 >= len(sys.argv):
        print("--source 缺少路径", file=sys.stderr)
        sys.exit(2)
    return Path(sys.argv[index + 1]).expanduser()


def resolve_noto_source():
    if "--noto-source" not in sys.argv:
        return None
    index = sys.argv.index("--noto-source")
    if index + 1 >= len(sys.argv):
        print("--noto-source 缺少路径", file=sys.stderr)
        sys.exit(2)
    return Path(sys.argv[index + 1]).expanduser()


def locate_sarasa(explicit: Path | None) -> dict[str, Path]:
    """找到三个 Sarasa face 的路径。"""
    if explicit is not None:
        if explicit.is_file():
            return {"regular": explicit, "bold": explicit, "italic": explicit}
        found = {}
        for key, filename, *_ in FACES:
            candidate = explicit / filename
            if not candidate.exists():
                print(f"缺少 Sarasa 文件：{candidate}", file=sys.stderr)
                sys.exit(2)
            found[key] = candidate
        return found
    archives = sorted(HERE.glob("SarasaTermSC-TTF-Unhinted-*.7z"))
    if not archives:
        print(
            "找不到 SarasaTermSC-TTF-Unhinted-*.7z（应放在本目录）；"
            "或用 --source 指定已解压的 ttf",
            file=sys.stderr,
        )
        sys.exit(2)
    extract_dir = HERE / "_extract"
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir()
    print("[1] 解压 7z …", flush=True)
    venv_python = ROOT / ".venv" / "bin" / "python"
    subprocess.run([str(venv_python), "-m", "py7zr", "x", str(archives[-1]), str(extract_dir)], check=True)
    found = {}
    for key, filename, *_ in FACES:
        matches = list(extract_dir.rglob(filename))
        if not matches:
            print(f"归档里没有 {filename}", file=sys.stderr)
            sys.exit(2)
        found[key] = matches[0]
    shutil.rmtree(extract_dir, ignore_errors=True)
    return found


def locate_noto(explicit: Path | None) -> dict[str, Path]:
    """找到两个 Noto face 的路径（默认在 vendor/fonts/）。"""
    if explicit is not None:
        if explicit.is_file():
            return {"regular": explicit, "bold": explicit}
        found = {}
        for key, filename in (("regular", "NotoSansMonoCJKsc-Regular.otf"),
                              ("bold", "NotoSansMonoCJKsc-Bold.otf")):
            candidate = explicit / filename
            if not candidate.exists():
                print(f"缺少 Noto 文件：{candidate}", file=sys.stderr)
                sys.exit(2)
            found[key] = candidate
        return found
    vendor = ROOT / "vendor" / "fonts"
    found = {}
    for key, filename in (("regular", "NotoSansMonoCJKsc-Regular.otf"),
                          ("bold", "NotoSansMonoCJKsc-Bold.otf")):
        candidate = vendor / filename
        if not candidate.exists():
            print(
                f"缺少 {candidate} —— 先跑 `npm run fetch:fonts`",
                file=sys.stderr,
            )
            sys.exit(2)
        found[key] = candidate
    return found


def main() -> int:
    sys.path.insert(0, str(HERE))
    from font_merge import compute_merge_set

    sarasa_files = locate_sarasa(resolve_source())
    noto_files = locate_noto(resolve_noto_source())

    charset = build_charset()
    print(f"[2] 字符集 {len(charset)} 字符", flush=True)

    # 合并集：跨度 2 格 ∧ 当前字体不足 1.5 格 ∧ Noto 够 1.5 格
    regular = TTFont(str(sarasa_files["regular"]))
    noto = TTFont(str(noto_files["regular"]))
    cur_adv = {cp: regular["hmtx"].metrics[name][0] for cp, name in regular.getBestCmap().items()}
    noto_adv = {cp: noto["hmtx"].metrics[name][0] for cp, name in noto.getBestCmap().items()}
    span_map = engine_span_map()
    span2 = {cp for cp, cells in span_map.items() if cells == 2}
    # 只在**字符集内**取合并集（字符集外的码位子集化时会被丢掉，算了也白算）
    in_charset = {ord(ch) for ch in charset}
    merge_set = compute_merge_set(cur_adv, noto_adv, span2)
    merge_set = [cp for cp in merge_set if cp in in_charset]
    ratio = cur_adv.get(0x4E2D, 0) / cur_adv.get(0x004D, 1)
    print(f"[3] 合并集 {len(merge_set)} 个字符（中英 advance 比 {ratio:.3f}）", flush=True)
    regular.close()
    noto.close()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for key, _sarasa_name, _noto_name, weight, style, out_name in FACES:
        out_file = OUT_DIR / out_name
        info = build_face(
            sarasa_files[key],
            noto_files["regular" if key in ("regular", "italic") else "bold"],
            style,
            weight,
            out_file,
            charset,
            merge_set,
            span_map,
        )
        size_mb = out_file.stat().st_size / 1e6
        print(
            f"[4] {style:<8} → {out_name}  {size_mb:.2f} MB"
            f"（框线 {info['box']} + 块元素 {info['block']} + Noto 符号 {info['noto']}"
            f"，笔宽目标 {info['target_width']} units）",
            flush=True,
        )
        # ⚠️ 「往宽回落残余」的自检**必须用 Noto Regular** —— 应用里
        #   「往宽回落」的目标字体就是后端托管的 Noto Sans Mono CJK SC **Regular**
        #   （见 src/termFont.js 的 WIDE_FALLBACK_FAMILY）→ 判据要与运行时一致。
        if verify(out_file, sarasa_files[key], noto_files["regular"], merge_set) != 0:
            return 1
    print("[5] 完成", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
