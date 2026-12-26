PymudMono SC —— 后端内置等宽字体（Regular / Bold / Italic 三个 face）
=====================================================================

本目录是**随包发布的唯一运行时字体目录**：后端通过 `/fonts/default/*`
静态托管三个 woff2，前端 `@font-face` 直接引用后端同源 URL；前端构建产物
与发布包其它位置不再携带字体文件。内置 PymudMono SC 是前端字体菜单写死的
默认字体（第一项）；运行时目录 `files_root_dir/fonts` 下的用户自定义字体
仍可通过字体菜单选用。

来源（**两个源合并**，都是 SIL Open Font License 1.1 / OFL-1.1）：

  1. Sarasa Term SC（简体中文子集，Regular / Bold / Italic 三个字重）
     Sarasa Gothic 项目，https://github.com/be5invis/Sarasa-Gothic
     版本 v1.0.43，取自发布件 SarasaTermSC-TTF-Unhinted-1.0.43.7z
     —— 主体：汉字、拉丁、假名、框线与块元素的**笔画形状**。

  2. Noto Sans Mono CJK SC（Regular / Bold）
     Noto CJK 项目，https://github.com/notofonts/noto-cjk
     `Sans/Mono/NotoSansMonoCJKsc-{Regular,Bold}.otf`
     —— 只取**「2 格宽的全角符号」**那部分字形（± § ¶ × © ® … 共 481 个码位）。
     Noto 源文件只在构建期使用（已从随包默认字体目录移除），不单独随包分发。

产物（均在本目录 `fonts/`）：

    fonts/pymud-mono.woff2          （Regular，400 normal，约 1.10MB）
    fonts/pymud-mono-bold.woff2     （Bold，700 normal，约 1.13MB）
    fonts/pymud-mono-italic.woff2   （Italic，400 italic，约 1.18MB）

**OFL-1.1 的合规要点**：合并件是「modified version」→ 名字不含原名
（已改名为 PymudMono SC）、随包带本许可、整体仍以 OFL-1.1 分发。
两个源都是 OFL-1.1，合并后不引入任何非 OFL 条款。
完整许可文本见同目录 `OFL-1.1.txt`。

为什么需要自带字体
------------------
终端列对齐取决于「一个字符格有多宽」。浏览器量格子用的是所配置字体的
字符宽度，于是：

  * 英文 advance = 0.5em、中文 advance = 1.0em  →  中文正好占两格，列不错位；
  * 英文 advance = 0.5em、中文 advance = 0.75em →  中文挤在一格里，列全歪。

系统自带的比例中文字体（PingFang SC / 微软雅黑 / Droid Sans Fallback 等）
中文 advance 是 1.0em，但它们配的英文等宽字体（Menlo / Consolas）advance 是 0.6em，
1.0 / 0.6 = 1.67 ≠ 2 → 中文会比两格窄，ASCII 表格和中文混排就会错位。

所以这里自带一份「英文 0.5em + 中文 1.0em」的字体，保证任何设备、任何浏览器上
中英文都严格 2:1。（已实测：canvas measureText 量得 6.5px vs 13.0px，比值 2.0000023）

为什么要「合并」
--------------
终端的网格由**引擎按码位**分配（EAW ∈ {F,W,A} → 2 格），与字体无关；
而 Sarasa Term SC 的符号区是 **1 格宽** → 渲染层只能靠「往宽回落」
（跨度 2 格但字形只有 1 格时改用 Noto 的 2 格字形直绘）。

跨字体回落有三个绕不开的代价（实测见
`pymud/docs/design/terminal/terminal-render-layer-spec.md` §13）：

  1. 每格要多量一次 Noto 的 advance（`cell.ts` 无条件量两次）；
  2. **Noto 的框线纵向只占 1.000em（y[-120,880]），主字体行框是 1.250em
     （y[-285,965]）→ 竖线够不到相邻行的横线 → 「框线断成虚线」**；
  3. Noto 的框线笔宽 0.040em，主字体是 0.070em → 笔重不搭。

把字形并进主字体后，这三件事都变成构建期问题：

  * **框线 / 块元素**（U+2500-259F）→ 取**主字体自己的字形**，横向 ×2
    （1 格 → 2 格）。实测 Sarasa 与 Noto 的框线用的是**同一套 3×3 网格设计**，
    只是尺度不同 → 笔重、行框对齐、拐角形状全部天然继承主字体；
    只需把笔画粗细统一到该 face 的目标值（Regular/Italic 70、Bold 90）。
  * **其余 2 格符号** → 取 **Noto 的字形**（CFF → 二次曲线转换后搬过来）。

  ⇒ 渲染层的「往宽回落」分支对合并集**彻底失效**（实测 481 个字符
    从 wide-fallback 变 direct，往宽回落数 481 → 0），框线连成整片。

它也是「往宽回落」的目标字体
--------------------------
**2026-12-25 起**：四象限那条「往宽回落」分支（跨度 2 格、当前字体字形不足
2 格 → 改用目标字体的 2 格字形直绘铺满）的**目标字体**由「后端托管的
Noto Sans Mono CJK SC」改成**本字体**（`PymudMono SC`）。

  * **分支保留** —— 用户在「视图 → 字体」里自选了别的字体时，这条分支仍然
    会走到（那时当前字体的框线只有 1 格）。
  * **能力不降级** —— 合并集判据与该分支的触发判据**同源** → 本字体在那些
    码位上**就是 2 格**。fontTools 实测（读**两套落盘字体**：本字体 vs Noto）：
    在「引擎跨度 = 2 格」的集合上，两者的 2 格覆盖**逐码位相等**
    （各 7685 个，差集 **0** / **0**）→ 换目标不丢一个字。
  * **由后端 `@font-face` 提供源文件** —— 字体文件只存一份在 `fonts/`，
    前端 CSS 引用 `/fonts/default/pymud-mono*.woff2`。

子集内容
--------
ASCII + Latin-1 + GB2312 全集（6763 汉字）+ 假名、西里尔、以及终端会用到的符号区段：
制表符 U+2500-257F、块元素 U+2580-259F、几何 U+25A0-25FF、杂项符号 U+2600-26FF、
装饰 U+2700-27BF、箭头 U+2190-21FF、数学 U+2200-22FF、杂项技术 U+2300-23FF、
CJK 符号 U+3000-303F、CJK 兼容 U+FE10-FE4F、全角 U+FF00-FFEF。woff2 约 1.10MB。

**这些区段不能漏**：字符一缺，浏览器就回退到系统字体（本机 `monospace` →
DejaVu Sans Mono，CJK → 文泉驿正黑），advance 不再由本字体决定，列就错位。
2026-11-22 修过一次 —— U+2700-27BF / U+2300-23FF / U+FE10-FE4F 被整个漏掉，
表现为「中文英文都对，但特殊符号宽度不对」。重建后 `build_font.py` 会自检覆盖度。

family 名
---------
原始 family 是 "Sarasa Term SC"，这里改名成 "PymudMono SC"，
避免和用户机器上可能已安装的 Sarasa Term SC 抢名导致版本不确定。

重建方式
--------
见根目录 `scripts/build_font.py`（需 fonttools + brotli + py7zr）。
核心逻辑同目录的 `font_merge.py`，单测在 `scripts/tests/`：

    cd pymud
    uv run --with fonttools --with brotli pytest scripts/tests -q
    uv run --with fonttools --with brotli --with py7zr python scripts/build_font.py \
        --source <解压好的 Sarasa 目录> --noto-source scripts/_cache

构建后的自检（硬要求，失败即不交付）：
  · 关键区段无缺字；
  · **跨度 1 格的码位没有被加宽**（加宽会让四象限从「直绘」退化成「往窄回落」）；
  · 嫁接字形的 hmtx lsb == 字形 xMin（不等就等于把字形平移）。
