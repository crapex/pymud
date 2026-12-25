本目录 = 后端**随包分发**的终端字体（后端托管）
============================================

后端在这里放字体文件，「视图 → 字体」菜单就能列出它们、用户可以自选。
后端侧的两条通路：

- `GET /api/v1/pymud/fonts` —— 字体清单（family / subfamily / weight / url / size）；
- `GET /fonts/default/<文件名>` —— 字体文件本体（静态下发，`Content-Type: font/otf`）。

运行目录（`files_root_dir/fonts`）的字体走 `/fonts/local/*`，同名时**运行目录优先**。

⚠️ **2026-12-25 起：这里的 Noto 不再是「往宽回落」的自动目标**
----------------------------------------------------------------

渲染层的四象限有一条「往宽回落」分支（跨度 2 格、当前字体字形不足 2 格 →
改用**目标字体**的 2 格字形直绘铺满）。它的目标字体**曾经**是本目录的
Noto Sans Mono CJK SC，**现在**改成**前端自托管的合并字体 `PymudMono SC`**
（Sarasa Term SC 主体 + Noto 的 2 格宽符号字形）—— 用户 2026-12-25 裁定：
「还是要保留向宽回落能力（因为可能自选字体），但是是回落到此次新增的字体，
而不是 Noto」。

  * **能力不降级**：合并集判据与该分支的触发判据**同源** → 合并字体在那些
    码位上**就是 2 格**（fontTools 实测：两套字体在「引擎跨度 = 2 格」的集合上
    2 格覆盖**逐码位相等**，差集 **0** / **0**）。
  * **不再走后端**：合并字体由前端 CSS `@font-face` 提供 → 前端**不拉**
    `GET /api/v1/pymud/fonts` 清单、**不下载** 3MB 的 OTF。

**那为什么还留着它**：① 它仍是「**视图 → 字体**」菜单里的**可选项**
（用户可自选 Noto）；② 后端的字体托管通路本身（清单 + 静态下发 + 运行目录
覆盖）不因这一次裁定而作废。⚠️ 但请注意：**自选 Noto 时**，往宽回落的目标
仍然是合并字体（`defaultFont` 角色与「当前字体」是两个角色）。

NotoSansMonoCJKsc-Regular.otf —— Noto Sans Mono CJK SC（Regular）
================================================================

来源：Noto Sans Mono CJK SC Regular
      Noto CJK 项目，https://github.com/notofonts/noto-cjk
      文件 `Sans/Mono/NotoSansMonoCJKsc-Regular.otf`
      sha256 `ec04cc376b34887cedbdf84074e2e226ed2761eeabdcb9173fc1dd7bfd153ef7`
      原始体积 16,393,784 字节
许可：SIL Open Font License 1.1（OFL-1.1）

为什么托管它
------------
**作为「视图 → 字体」菜单里的一个可选项**（用户可自选）—— 它是**后端托管**
通路（清单 + 静态下发 + 运行目录覆盖）的示例字体。

**框线 / 块元素原生 2 格、笔画完全均匀。** 实测（1000 upem）：
    'M'  U+004D  advance 500  = 0.5em  = 1 格
    '中' U+4E2D  advance 1000 = 1.0em  = 2 格
    '─'  U+2500  advance 1000 = 1.0em  = 2 格
    '│'  U+2502  advance 1000 = 1.0em  = 2 格
    '█'  U+2588  advance 1000 = 1.0em  = 2 格

框线族在 Noto 里本来就是**全角**（2 格）→ 地图的上下边框天然跨行连续，
不需要「窄体 + 居中补偿」那套补丁（见 docs/design/terminal/web-frontend-rewrite.md
§7.2.4(6) 的四象限规则）。

⚠️ **但它不再承担「往宽回落的目标」这个角色**（见上面的 2026-12-25 说明）——
自选 Noto 时，往宽回落用的仍然是**合并字体**。

产物形态
--------
- **子集**（不是全量 16 MB）：字符集与前端自带的 `pymud-mono.woff2`
  **完全一致** —— 两个字体互为备选，覆盖必须逐码位相同，否则「换字体」就
  等于「换一批能显示的字」。
- **OTF**（不是 woff2）：后端读 woff2 的 name 表需要 brotli 解不开
  （`providers/fonts.py` 的 `_sfnt_tables` 对 `wOF2` 直接返回空）→
  family 只能回退成文件名。OTF 的 name 表能读出真实的
  family / subfamily / weight，菜单里显示的才是「Noto Sans Mono CJK SC · Regular」。
- 子集保留 **CFF 轮廓**（不转 TrueType）→ 产物仍是 OTF，name 表可读。

字符集（与前端 `frontend-web/scripts/build_font.py` 的 `build_charset()` 同源）
--------------------------------------------------------------------------
ASCII + Latin-1 + GB2312 全集（6763 汉字）+ 假名、西里尔，以及终端会用到的符号区段：
制表符 U+2500-257F、块元素 U+2580-259F、几何 U+25A0-25FF、杂项符号 U+2600-26FF、
装饰 U+2700-27BF、箭头 U+2190-21FF、数学 U+2200-22FF、杂项技术 U+2300-23FF、
CJK 符号 U+3000-303F、CJK 兼容 U+FE10-FE4F、全角 U+FF00-FFEF。9564 字符 → 3.24 MB。

重建方式
--------
    cd pymud
    uv venv .venv-fonts
    uv pip install --python .venv-fonts/bin/python fonttools brotli
    .venv-fonts/bin/python scripts/build_fonts.py

脚本会下载源字体到 `scripts/_cache/`（**不入库**）并做 sha256 + 体积双校验，
再用 `fontTools.subset` 子集化，最后自检：字符集不丢码位 + name 表读得出 family。

前端自带的字体
--------------
前端另有一份自托管字体 `frontend-web/src/assets/fonts/pymud-mono{,-bold,-italic}.woff2`
（**合并字体**：Sarasa Term SC 主体 + Noto 的 2 格宽符号字形，family = `PymudMono SC`，
**三个 face**：Regular 400 / Bold 700 / Italic 400-italic），来源说明见该目录下的
NOTICE.md。它是**前端 CSS @font-face** 提供的默认字体，**同时是「往宽回落」的目标
字体**；本目录的 Noto 是**后端托管**的可选字体。
