#!/usr/bin/env python3
"""重新生成前端宽字符矫正用的 Unicode 宽度表与真值 fixture。

产出两个文件（都已在仓库里，一般不需要重跑）：

1. ``src/utils/eastAsianWidth.js``
   东亚宽度表：AMBIGUOUS / WIDE / ZERO_WIDTH / CONTROL 四张闭区间码点表。
2. ``tests/utils/fixtures/textWidth-cases.json``
   真值用例：期望值直接由**后端** ``TextWidthCorrection`` 算出，
   前端测试拿它逐字符比对，保证两边行为一致。

跑法（需要后端的依赖 unicodedata / wcwidth 与 pymud 包）::

    cd pymud && uv run python frontend-web/scripts/gen-east-asian-width.py

改这个脚本前先想清楚：表一变，前端和后端的「宽字符」判定就可能对不上了。
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from unicodedata import east_asian_width
from wcwidth import wcwidth, wcswidth

HERE = Path(__file__).resolve().parent
FE = HERE.parent                      # frontend-web/
BACKEND_SRC = FE.parent / "src"      # pymud/src/

sys.path.insert(0, str(BACKEND_SRC))
from pymud.extras.extras import TextWidthCorrection  # noqa: E402
from pymud.core.constants import PLAIN_TEXT_REGX  # noqa: E402

TABSTOP = 8


def ranges(chars: set[str]) -> list[list[int]]:
    """把码点集合压成有序不重叠的闭区间列表。"""
    out: list[list[int]] = []
    for c in sorted(chars):
        o = ord(c)
        if out and out[-1][1] == o - 1:
            out[-1][1] = o
        else:
            out.append([o, o])
    return out


def build_tables() -> tuple[list[list[int]], list[list[int]], list[list[int]], list[list[int]]]:
    """按后端判定口径扫全码位：EAW ∈ FWA 且 wcwidth == 1 / wcwidth == 2 / 0 / -1。"""
    amb: set[str] = set()
    wide: set[str] = set()
    zero: set[str] = set()
    ctrl: set[str] = set()
    for o in range(0x110000):
        ch = chr(o)
        e = east_asian_width(ch)
        w = wcwidth(ch)
        if e in "FWA" and w == 1:
            amb.add(ch)
        if w == 2:
            wide.add(ch)
        if w == 0:
            zero.add(ch)
        if w == -1:
            ctrl.add(ch)
    return ranges(amb), ranges(wide), ranges(zero), ranges(ctrl)


def fmt(rs: list[list[int]]) -> str:
    return "[" + ", ".join(f"[{a}, {b}]" for a, b in rs) + "]"


def write_table_module(amb_r, wide_r, zero_r, ctrl_r) -> None:
    js = f"""// 东亚宽度表：按 Unicode East Asian Width 与 wcwidth 的判定结果导出。
//
// 生成方式（勿手改，改了会和后端 Python 实现对不上）：
//   cd pymud && uv run python frontend-web/scripts/gen-east-asian-width.py
// 判定口径与后端 pymud/src/pymud/extras/extras.py 的 TextWidthCorrection 完全一致：
//   - AMBIGUOUS：east_asian_width ∈ "FWA" 且 wcwidth == 1
//     （实测其中不含 EAW=F/W 的字符，因此这批就是 East Asian Ambiguous 全集）
//   - WIDE：wcwidth == 2
//   - ZERO_WIDTH：wcwidth == 0（组合记号等）
//   - CONTROL：wcwidth == -1（控制符等），wcswidth 遇到它整体返回 -1
//
// 区间为闭区间 [start, end]，码点有序不重叠。
export const AMBIGUOUS_RANGES = {fmt(amb_r)}

export const WIDE_RANGES = {fmt(wide_r)}

export const ZERO_WIDTH_RANGES = {fmt(zero_r)}

export const CONTROL_RANGES = {fmt(ctrl_r)}
"""
    (FE / "src/utils/eastAsianWidth.js").write_text(js, encoding="utf-8")


def build_cases() -> list[dict]:
    """手工样本 + 固定种子的随机样本，期望值全部由后端实现算出。"""
    manual = [
        "",
        "hello world",
        "中文对齐测试",
        "中a文b",
        "█ full block",
        "▂▃▅▆▇▄ 六个半块",
        "┌───┐\n│ x │\n└───┘",
        "╔═══╗",
        "┏━━━┓",
        "├─┼─┤",
        "┠╭╰┘",
        "· ± ° ※ →",
        "①②③",
        "tab\there",
        "a\tb\tc",
        "中文\ta",
        "\x1b[31m红色\x1b[0m",
        "\x1b[1;32m绿\x1b[0m\ta",
        "emoji 😀 test",
        "combining é vs é",
        "ｆｕｌｌｗｉｄｔｈ",
        "─│┃║ mixed",
        "tab\tand\tambiguous\t·",
    ]
    rng = random.Random(20261127)
    pool = (
        list("abcXYZ 0123")
        + list("中文测试对齐")
        + list("█▂▄▆┌─┐│├┤┬┼┴╭╰═╔╗║━┏┓║")
        + list("·±°※→←↑↓①②③")
        + ["\t", "\x1b[31m", "\x1b[0m", "é", "😀", "ｆ", "　"]
    )
    samples = list(manual)
    for _ in range(300):
        samples.append("".join(rng.choice(pool) for _ in range(rng.randint(0, 24))))

    out = []
    for s in samples:
        out.append(
            {
                "input": s,
                "width_correction": TextWidthCorrection.width_correction(s),
                "tab_correction": TextWidthCorrection.tab_correction(s, TABSTOP),
                "line_correction": TextWidthCorrection.line_correction(s, TABSTOP),
                "display_width": wcswidth(PLAIN_TEXT_REGX.sub("", s)),
            }
        )
    return out


def main() -> None:
    amb_r, wide_r, zero_r, ctrl_r = build_tables()
    write_table_module(amb_r, wide_r, zero_r, ctrl_r)
    cases = build_cases()
    (FE / "tests/utils/fixtures").mkdir(parents=True, exist_ok=True)
    (FE / "tests/utils/fixtures/textWidth-cases.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(
        f"ambiguous={len(amb_r)} wide={len(wide_r)} zero={len(zero_r)} control={len(ctrl_r)} "
        f"cases={len(cases)}"
    )


if __name__ == "__main__":
    main()
