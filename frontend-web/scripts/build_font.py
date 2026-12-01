#!/usr/bin/env python3
"""重建自托管等宽字体 src/assets/fonts/pymud-mono.woff2。

为什么需要它：xterm.js 的列对齐要求「中文 advance 正好是英文的 2 倍」。
系统自带的比例中文字体（PingFang SC / 微软雅黑 / Droid Sans Fallback）不满足，
所以仓库自带一份子集字体，从根上保证中英文严格等宽。

字体来源：Sarasa Term SC（Sarasa Gothic 项目，OFL 许可）——
    https://github.com/be5invis/Sarasa-Gothic/releases
英文 advance 0.5em / 中文 advance 1.0em，且 Latin 本身是等宽的。

用法（需要一次性装 fonttools + brotli + py7zr，装在独立 venv 里，不进项目依赖）：
    uv venv .venv
    uv pip install --python .venv/bin/python fonttools brotli py7zr
    .venv/bin/python scripts/build_font.py

已有解压好的 ttf 时可跳过 7z（离线重建 / CI）：
    .venv/bin/python scripts/build_font.py --source /path/to/SarasaTermSC-Regular.ttf

依赖说明：7z 归档用 py7zr 解（不依赖系统 7z）；woff2 压缩用 fontTools 自带的 brotli。
本脚本不联网时会直接失败——需要先手动下载 SarasaTermSC-TTF-Unhinted-<ver>.7z 到本目录。
"""

import shutil
import subprocess
import sys
from pathlib import Path

from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # frontend-web/
OUT_DIR = ROOT / "src" / "assets" / "fonts"
OUT_FILE = OUT_DIR / "pymud-mono.woff2"

FAMILY = "PymudMono SC"
FULL = "PymudMono SC Regular"
PS = "PymudMonoSC-Regular"

# 子集字符集：ASCII + Latin-1 + GB2312 全集（6763 汉字）+ 标点/制表符/几何符号/假名/全角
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
    # 下面三块原先整个漏掉了：字符缺失 → 浏览器 fallback 到系统字体（DejaVu Sans Mono /
    # 文泉驿正黑）→ 度量不再受本字体控制 → 制表符以外的特殊符号错位。
    (0x2700, 0x27BF),  # dingbats (✓ ✂ ✈ ✉ …)
    (0x3000, 0x303F),  # CJK symbols & punctuation
    (0x3040, 0x30FF),  # kana
    (0xFE10, 0xFE4F),  # CJK compatibility forms
    (0xFF00, 0xFFEF),  # halfwidth & fullwidth forms
    (0x0400, 0x04FF),  # cyrillic
    (0x0100, 0x017F),  # latin extended-A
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
    # isprintable() 会把所有 Unicode 分隔符判为不可打印 —— 包括 U+3000 全角空格、
    # U+00A0 不换行空格、U+2000-200A 各种空格。这些是排版要的空位，缺了浏览器就
    # fallback 到系统字体，度量不再受本字体控制。只排除真正会断行的那几个。
    LINE_BREAKS = "\n\r\v\f  "
    chars = {c for c in chars if c.isprintable() or (c.isspace() and c not in LINE_BREAKS)}
    return "".join(sorted(chars))


# 终端关键区段：这些字符一旦缺字，浏览器就 fallback 到系统字体，
# advance 不再由本字体决定 → 列错位。2026-11-22 就是漏了其中三段。
CRITICAL_RANGES = (
    (0x2190, 0x21FF),  # arrows
    (0x2200, 0x22FF),  # math operators
    (0x2300, 0x23FF),  # misc technical
    (0x2500, 0x257F),  # box drawing
    (0x2580, 0x259F),  # block elements
    (0x25A0, 0x25FF),  # geometric shapes
    (0x2600, 0x26FF),  # misc symbols
    (0x2700, 0x27BF),  # dingbats
    (0x3000, 0x303F),  # CJK symbols & punctuation
    (0xFE10, 0xFE4F),  # CJK compatibility forms
    (0xFF00, 0xFF60),  # fullwidth forms
)


def xterm_cells(cp: int) -> int:
    """复刻 @xterm/xterm 的 UnicodeV6 宽度表（BMP 部分）。

    xterm 的单元格宽度 = `"W".repeat(32)` 的 offsetWidth/32 = 0.5em
    （见 CharSizeService），所以「字体 advance(em) × 2」必须等于这里返回的格数，
    否则该字符会画得比它分到的格子宽/窄，列就错位。
    """
    if cp < 32:
        return 0
    if cp < 127:
        return 1
    if cp in (9001, 9002):
        return 2
    for lo, hi in (
        (4352, 4448),
        (11904, 42192),
        (44032, 55204),
        (63744, 64256),
        (65040, 65050),
        (65072, 65136),
        (65280, 65377),
        (65504, 65511),
    ):
        if lo <= cp < hi:
            return 2
    return 1


def verify(src_regular: Path, out_file: Path) -> int:
    """构建后自检。覆盖度是硬要求；宽度冲突只报告不失败。

    覆盖度必须硬要求：缺字 → 浏览器 fallback → 度量失控。
    宽度冲突不该让构建失败：源字体按 Unicode EAW 设计，与 xterm 的宽度表不同源，
    少数 emoji / 韩文字符天然对不上（Sarasa Term SC 实测 32 个），属已知残留。
    """
    src = TTFont(src_regular)
    out = TTFont(out_file)
    src_cmap = src.getBestCmap()
    out_cmap = out.getBestCmap()
    upem = out["head"].unitsPerEm
    hmtx = out["hmtx"]

    missing = [
        cp
        for lo, hi in CRITICAL_RANGES
        for cp in range(lo, hi + 1)
        if cp in src_cmap and cp not in out_cmap
    ]
    width_bad = []
    for lo, hi in CRITICAL_RANGES:
        for cp in range(lo, hi + 1):
            if cp not in out_cmap:
                continue
            cells = round(hmtx[out_cmap[cp]][0] / upem * 2, 3)
            if abs(cells - xterm_cells(cp)) > 0.01:
                width_bad.append((cp, cells, xterm_cells(cp)))
    src.close()
    out.close()

    print(f"[6] 自检：关键区段缺字={len(missing)}  宽度冲突={len(width_bad)}", flush=True)
    for cp in missing[:10]:
        print(f"    ✗ 缺字 U+{cp:04X}（源字体有、子集丢了 → 会 fallback）", file=sys.stderr)
    for cp, cells, want in width_bad[:10]:
        print(f"    ! 宽度 U+{cp:04X} 字体={cells}格 xterm={want}格（已知残留）", flush=True)
    if missing:
        print("自检失败：关键区段有缺字，这个字体不能交付", file=sys.stderr)
        return 1
    return 0


def resolve_source():
    """`--source <ttf>` 指定已解压的字体，跳过 7z 解压（离线重建用）。"""
    if "--source" not in sys.argv:
        return None
    i = sys.argv.index("--source")
    if i + 1 >= len(sys.argv):
        print("--source 缺少路径", file=sys.stderr)
        sys.exit(2)
    p = Path(sys.argv[i + 1]).expanduser()
    if not p.exists():
        print(f"--source 指向的文件不存在：{p}", file=sys.stderr)
        sys.exit(2)
    return p


def main() -> int:
    venv_python = HERE.parent / ".venv" / "bin" / "python"
    pyftsubset = HERE.parent / ".venv" / "bin" / "pyftsubset"
    if not pyftsubset.exists():
        print("缺少 pyftsubset：先按文件头注释建 venv 并装依赖", file=sys.stderr)
        return 2

    extract_dir = HERE / "_extract"
    source = resolve_source()
    if source is not None:
        regular = source
        print(f"[1] 使用 --source 字体 {regular.name}", flush=True)
    else:
        archives = sorted(HERE.glob("SarasaTermSC-TTF-Unhinted-*.7z"))
        if not archives:
            print(
                f"找不到 SarasaTermSC-TTF-Unhinted-*.7z（应放在 {HERE}）；"
                "或用 --source 指定已解压的 ttf",
                file=sys.stderr,
            )
            return 2

        if extract_dir.exists():
            shutil.rmtree(extract_dir)
        extract_dir.mkdir()
        print("[1] 解压 7z …", flush=True)
        subprocess.run([str(venv_python), "-m", "py7zr", "x", str(archives[-1]), str(extract_dir)], check=True)

        fonts = sorted(extract_dir.rglob("*.ttf"))
        regular = next((f for f in fonts if "Regular" in f.name), None)
        if regular is None:
            print("归档里没有 Regular 字重", file=sys.stderr)
            return 2
        print(f"    选用 {regular.name}", flush=True)

    # 硬判据：中英 advance 比必须正好 2.0，否则这个字体不合格，直接放弃。
    font = TTFont(regular)
    upem = font["head"].unitsPerEm
    cmap = font.getBestCmap()
    hmtx = font["hmtx"]
    latin = hmtx[cmap[ord("M")]][0]
    cjk = hmtx[cmap[ord("中")]][0]
    ratio = cjk / latin
    print(f"[2] latin={latin}/{upem}em  cjk={cjk}/{upem}em  比值={ratio}", flush=True)
    font.close()
    if abs(ratio - 2.0) > 0.001:
        print("字体不合格：中英 advance 比 != 2.0", file=sys.stderr)
        return 1

    charset = HERE / "_charset.txt"
    charset.write_text(build_charset(), encoding="utf-8")
    print(f"[3] 字符集 {len(charset.read_text(encoding='utf-8'))} 字符", flush=True)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"[4] 子集化 → {OUT_FILE}", flush=True)
    subprocess.run(
        [
            str(pyftsubset),
            str(regular),
            f"--text-file={charset}",
            "--flavor=woff2",
            "--layout-features=*",
            "--no-hinting",
            "--desubroutinize",
            f"--output-file={OUT_FILE}",
        ],
        check=True,
    )

    # 改名，避免与本机已安装的 Sarasa Term SC 抢 family 名
    print("[5] 改 family 名 …", flush=True)
    out_font = TTFont(OUT_FILE)
    name_tbl = out_font["name"]
    for rec in list(name_tbl.names):
        if rec.nameID == 1:
            name_tbl.setName(FAMILY, 1, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 4:
            name_tbl.setName(FULL, 4, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 6:
            name_tbl.setName(PS, 6, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 16:
            name_tbl.setName(FAMILY, 16, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 17:
            name_tbl.setName(FULL, 17, rec.platformID, rec.platEncID, rec.langID)
    out_font.save(OUT_FILE)
    out_font.close()

    # 自检不过就不交付：缺字的字体比没有字体更害人 —— 看起来正常，实则列在错位
    if verify(regular, OUT_FILE) != 0:
        return 1

    shutil.rmtree(extract_dir, ignore_errors=True)
    charset.unlink(missing_ok=True)
    size_mb = OUT_FILE.stat().st_size / 1e6
    print(f"完成：{OUT_FILE}（{size_mb:.2f} MB，family={FAMILY}，中英比 2.0）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
