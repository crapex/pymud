pymud-mono.woff2 —— 自托管等宽字体
================================

来源：Sarasa Term SC（简体中文子集，Regular 字重）
      Sarasa Gothic 项目，https://github.com/be5invis/Sarasa-Gothic
      版本 v1.0.43，取自发布件 SarasaTermSC-TTF-Unhinted-1.0.43.7z
许可：SIL Open Font License 1.1（OFL-1.1）

为什么需要自带字体
------------------
xterm.js 的列对齐取决于「一个字符格有多宽」，而 xterm 是按字符宽度分格渲染的。
浏览器量格子用的是所配置字体的字符宽度，于是：

  * 英文 advance = 0.5em、中文 advance = 1.0em  →  中文正好占两格，列不错位；
  * 英文 advance = 0.5em、中文 advance = 0.75em →  中文挤在一格里，列全歪。

系统自带的比例中文字体（PingFang SC / 微软雅黑 / Droid Sans Fallback 等）
中文 advance 是 1.0em，但它们配的英文等宽字体（Menlo / Consolas）advance 是 0.6em，
1.0 / 0.6 = 1.67 ≠ 2 → 中文会比两格窄，ASCII 表格和中文混排就会错位。

所以这里自带一份「英文 0.5em + 中文 1.0em」的字体，保证任何设备、任何浏览器上
中英文都严格 2:1。（已实测：canvas measureText 量得 6.5px vs 13.0px，比值 2.0000023）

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

一个不能违反的约束
------------------
xterm.js 的单元格宽度 = `"W".repeat(32)` 的 `offsetWidth / 32` = **0.5em**
（见 `@xterm/xterm` 的 `CharSizeService`），它的 UnicodeV6 宽度表又给
U+2500-257F / U+2190-21FF / U+2200-22FF 各分 **1 格**。
所以这些字符的字体 advance 必须是 0.5em。Sarasa Term SC 正好满足；
**Sarasa Mono 系（含 sarasa-mono-sc-nerd-regular.ttf）符号是全角 1.0em = 2 格，
不能直接拿来做终端字体** —— 边框会双倍宽、竖线偏移半格。

family 名
---------
原始 family 是 "Sarasa Term SC"，这里改名成 "PymudMono SC"，
避免和用户机器上可能已安装的 Sarasa Term SC 抢名导致版本不确定。

重建方式
--------
见 `frontend-web/scripts/build_font.py`（需 fonttools + brotli + py7zr）。
