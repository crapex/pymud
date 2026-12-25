# PyMUD

Python 原生 MUD 客户端，**2027 版** —— FastAPI 后端 + Vue 3 前端的**前后端分离**架构。

会话状态完全脱离浏览器存在：前端可以全部断开，后端会话照常运行（后台挂机 / 跨设备继续）；
多个浏览器 / 多台设备可以同时连同一个后端，连接之间看到的内容是同步广播的。

## 当前版本

| 维度 | 版本 | 权威源 |
|---|---|---|
| 包版本 | `0.27.dev+250` | [`pyproject.toml`](pyproject.toml) 的 `[project].version` |
| API 版本 | `0.33.0` | [`config/default.yaml`](config/default.yaml) 的 `fastapi.api_version` |
| PyPI 预发布 | `0.27.0a3` | `pip install --pre pymud` 装到的版本 |

两者**语义不同、各自管理**：包版本面向 pip/uv 发布，API 版本面向 OpenAPI 与客户端文档。
当前包版本仍在 `0.27.dev` 系列（未正式发布），因此新功能用 PEP 440 本地标识 `+N` 标记，不提前越过 `0.27`。

> PyPI 上的 `pymud` 稳定版（`0.22.x`）是**旧版终端客户端**（prompt_toolkit 单进程实现，对应发布仓库的 `main` 分支）。
> 本 README 描述的是 2027 版，对应发布仓库的 `0.27.dev` 分支，必须带 `--pre` 安装。

## 特性

- **后端**：FastAPI 服务，独立进程长期运行；与 MUD 服务器维持 TCP 长连接，与浏览器维持 WebSocket 长连接
- **前端**：Vue 3 + Vite + TypeScript 构建的 Web UI（libghostty-vt WASM 引擎 + 自研 Canvas2D 渲染层），编译产物随包分发（`pymud/_data/frontend-web/dist`），`pip install` 后开箱即用
- **多会话**：每个会话独立持久化，支持多标签页并行
- **会话数据持久化（SQLite）**：每会话独立一个库 `{files_root_dir}/{persistence.dir}/{slug}/session.db`（默认 `userscripts/save/<会话名>/session.db`，落在文件沙箱内，`/editor` 可看），落库 TraceHistory（默认关）、变量快照（默认开）与变量变更日志（默认关）；支持重启变量自动加载与 seq 续接、容量清理（行数 / 天数 / 字节）、`#persist on|off` 运行时开关，以及 `GET /api/v1/session/{name}/events` 按序号 / 时间窗 / kind / 全文检索分页回查与全量导出。详见 [docs/design/persistence.md](docs/design/persistence.md)
- **日志回放（`/replay`）**：独立路由页只读回放持久化 Trace，按终端实际格式渲染（字体/主题/宽字符对齐与实时终端同源）；支持 kind 筛选、每条记录行首时间戳前缀（毫秒/秒/关）、窗口内与全库搜索（文本 / ANSI 标记）、ESC 显形「原始视图」、行内触发标记（⚡ 随行滚动，悬停显示触发器详情）、跳 seq、导出 `.ansi` / `.txt` / `.json`，状态写入 URL 可分享复现。详见 [docs/design/replay.md](docs/design/replay.md)
- **内置帮助站点（`/help`）**：源码 `docs/help/`（Sphinx + MyST）构建成 dirhtml，构建 wheel 时自动打包进 `pymud/_data/help`，装完即可在线查阅「安装启动 / 界面操作 / 脚本开发 / 命令参考 / API 速查 / 旧版迁移」
- **协议栈**：Telnet 基础、CHARSET、TTYPE/MTTS、NAWS、GMCP、MSDP、MSSP、MCCP2（收流解压）/ MCCP3（发流压缩）；MXP 目前只做到握手与链接子集，完整路线见 [docs/design/mxp-plan.md](docs/design/mxp-plan.md)
- **终端配置统一归并（`terminal` 段）**：`Settings.terminal`（`TerminalSettings`）集中承载终端本身的配置——主题与渲染形态（`theme` / `theme_custom` / `blink_mode` / `bold_mode` / `italic_mode`）、输出样式（`info_style` / `warn_style` / `err_style` / `cmd_style` / `clr_style`）、绘制（`show_cursor` / `padding`）、网格与滚动（`buffer_lines` / `naws_width` / `naws_height` / `tabstop` / `newline` / `scroll_mode` / `split_ratio` / `split_anchor_policy`）、显示开关（`echo_input` / `gmcp_info` / `msdp_info` / `mssp_info` / `show_trigger_marks` / `watcher_debug`）；`client` 只保留客户端行为（编码、命令前缀 / 分隔符、自动连接 / 重连、变量、历史、状态窗口、`frontend` 界面配置）。原顶层 `styles` 段已删除，旧 `styles.*` / 搬入 `terminal.*` 的 `client.*` 路径不再兼容；`client.frontend.theme` 亦已移除（前端界面样式统一跟随终端主题）；`client.status_display` 控制状态窗口位置：`0`=不显示、`1`=终端下方（默认）、`2`=终端右侧
- **终端主题与 BLINK**：16 色调色板 + 预设与自定义、BLINK 真闪烁形态（`terminal.blink_mode`；旧 `styles.blink_style` 已移除，触发器预览用 CSS 闪烁）、主窗体背景 / 前景跟随主题、界面全局亮暗档位（编辑器页除外）；主题目录由 `GET /api/v1/pymud/styles/themes` 下发；Solarized Light 的 `white` / `brightWhite` 调整为可读深色以提升亮白 / 粗白对比度
- **终端绘制区 padding**：`terminal.padding`（`left` / `right` 默认 4px，`top` / `bottom` 默认 0px，范围 0–64，配置页四个数值控件）为终端网格四周留白；实时终端与回放页的指针命中、分屏矩形、触发标记、选区叠加层 / 放大镜均跟随网格原点
- **视图菜单「全屏」**：调用浏览器全屏（`utils/fullscreen.js` 兼容标准 / webkit / moz / ms 前缀；已全屏时切换为「退出全屏」，不支持或拒绝时提示原因）
- **终端滚动两种模式**：连续滚动（用户上滚后新内容不再把视口推走）/ 上下分屏（`terminal.scroll_mode: split`，上半屏翻历史、下半屏锁底跟随，分隔线可拖动并写回配置）
- **键盘按键绑定**：`client.frontend.keys.bindings` 静态绑定表（按键组合 → 命令文本，键位白名单 F1–F12 与小键盘区块，浏览器保留键会被拦下提示）+ 小键盘数字区 → 方向 Pad 的动态映射（`keys.pad_numpad`）
- **命令补全**：候选面板自动弹出、数字键直选、历史前缀匹配，行为由 `client.frontend.completion` 控制（也可由 `Session.setCompletionPredictor` 逐项覆盖）
- **世界菜单四级联动**：预置服务器组 → 角色 → 网络项（本地出口地址 / 代理服务器），点哪一级就用哪一级建会话；也可弹窗手动新建会话，能从预设服务器一键回填主机端口编码（选预设即统一改写会话名），编码/编码错误用下拉（Python 常用编码 + 标准错误处理方式）。菜单按「预设服务器 / 订阅会话」分组，会话列表不再单占顶级菜单
- **出口选择总开关**：`network.multiport` 决定世界菜单要不要展开「本地地址 / 代理服务器」三级项（关 = 菜单观感上少一层；列表照常下发，弹窗与后端 API 仍可选出口）
- **命令行可选出口**：`#session 名字 主机 端口 >>#1`（第 N 个本地 IP 预设，1 起）、`>>@代理预设`（按显示名）、`>>IP` / `>>socks5://…`（直写）——与 `#connect` 共用一套解析；选择串非法时报错并放弃建会话，不会静默连到默认出口
- **新建会话表单对齐**：标签文字一律右对齐、输入框左对齐；两两并排的一行里，左列输入框与单列输入框左边缘对齐、右列输入框与单列输入框右边缘对齐（统一标签宽度 + 不用行间距 + 输入框撑满，三者缺一即错位）
- **菜单分层清晰**：会话级动作归「会话」，全局显示开关归「视图 → 显示」（开启项打 √），账号与服务归「系统」分组；后端连接入口（未登录「连接到远程」/ 已登录「切换后端地址」）在账号组里，不在「世界」菜单
- **GMCP 信息可开关**：「视图 → 显示 → GMCP信息」控制后端推送的 GMCP 内容是否显示到终端（`terminal.gmcp_info`，默认开）；服务端日志页不再叠一条返回条，返回出口是顶栏菜单、筛选行按钮与 ESC
- **MSDP / MSSP 数据接入 Trace**：一条子协商 = 一个组合对象 = 一条 Trace（`server_msdp` / `server_mssp`），前端把整个组合对象转成 JSON 整块显示；「视图 → 显示 → MSDP信息 / MSSP信息」两个独立开关控制是否显示（`terminal.msdp_info` / `terminal.mssp_info`，默认开）
- **状态面板 / 会话概览表 / 右侧面板广播**：状态面板与概览表按各自协议由脚本推送点键与字段，右侧面板按多通道模型广播 `app_message` 并做离线缓冲
- **socks5 代理可用**：走 SOCKS5 代理建会话时握手、认证与目标连接全链路正常
- **脚本机制**：用户脚本为纯 Python 源码，可直接在会话中运行；触发器与条件订阅都能直接 `await`
- **自托管等宽字体**：内置合并字体 `PymudMono SC`（Sarasa Term SC 主体 + Noto Sans Mono CJK SC 的 2 格符号字形，Regular/Bold/Italic 三个 face，OFL-1.1）中英文严格 2:1 等宽，保证终端列对齐不错位；启动目录 `fonts/` 下可再放本地字体、后端 `fonts/` 托管可选字体供终端字体菜单选用
- **统一鉴权**：JWT + 用户体系，文件沙箱受目录白名单约束
- **网页标题带版本**：标签页标题 = 大写应用名 + 后端版本号（如 `PYMUD - 0.27.dev+250`），多后端并行时一眼分清连的是哪个；独立页面（`/editor` / `/config` / `/replay`）再带页面名与会话名前缀
- **在线文件编辑**：`/editor` 页面支持文件树浏览、CodeMirror 语法高亮编辑与文件锁
- **图形化配置页**：`/config` 页面按后端 schema 反射全部配置项并分类渲染，改一项即落盘到用户配置文件（保留注释与键序）；终端 ANSI 样式用**颜色选择器**（xterm 256 色调色板）而不是手敲转义码；「会话服务器」新增一项时 host / port 必填、其余留空即不写进配置文件（加载时用模型默认值）
- **SQLite 在线查看编辑**：沙箱内的 `.db` / `.sqlite` / `.sqlite3` 可在浏览器里浏览表结构、查看与修改数据（应用自身 `app.db` 强制只读）；支持服务端筛选（通配符 / 部分子串）、分页导航、列宽调整、批量删除与批量改字段、显式设为 NULL
- **通用二维表格**：表格 UI 与数据源解耦（`components/table/`），SQLite 之外的数据表只需写适配层即可复用筛选、分页、列宽拖动、批量操作与单元格编辑
- **系统服务命令行**：`pymud service install|list|status|uninstall|enable|disable|start|stop|restart`（Linux systemd / macOS launchd），详见 [docs/design/service-cli.md](docs/design/service-cli.md)
- **界面与 CLI 多语言**：中文（`zh-CN`）/ 英文（`en-US`），可用 `--locale` 或 `PYMUD_LOCALE` 指定

## 安装

需要 Python >= 3.10。新版目前以**预发布**形式发布：

```bash
# pip
pip install --pre pymud

# uv（推荐）
uv add --prerelease=allow pymud
```

不带 `--pre` / `--prerelease=allow` 时，装到的是 PyPI 上的旧版终端客户端 `0.22.x`。

## 使用

启动服务（默认监听 `0.0.0.0:8000`）：

```bash
pymud              # 或 uv run pymud / python -m pymud
```

浏览器打开 <http://127.0.0.1:8000> 即可使用；帮助站点在 <http://127.0.0.1:8000/help/>。

> 首次启动会自动创建默认管理员账号 **`admin` / `admin123`**，打开页面后需先登录，登录后请立即改密码。

常用参数：

| 参数 | 说明 |
|---|---|
| `-s, --startup_dir DIR` | 指定启动目录（默认当前目录）。该目录下的 `pymud.yaml` 作为用户配置 |
| `--locale LOCALE` | 指定界面语言（`zh-CN` / `en-US`）；优先级高于 `PYMUD_LOCALE` 环境变量 |
| `-d, --debug` | 调试模式，日志等级降至最低 |
| `-l, --logfile FILE` | 调试日志文件（默认 `pymud.log`） |
| `-a, --appendmode` | 日志文件以追加模式写入（默认开启，保留兼容） |
| `-h, --help` | 显示帮助信息 |

### 用户配置

在启动目录下放置 `pymud.yaml` 即可覆盖默认配置（按 `pymud.yaml` → `pymud.yml` → `pymud.cfg` → `pymud.json` 顺序查找，第一个命中即生效）。
未提供时使用包内置的基线配置 [`config/default.yaml`](config/default.yaml)。

- **深合并**：两边都是 dict 就逐层递归，list / 标量整体替换 —— 用户配置里只写 `terminal.padding.top` 不会冲掉同级的 `terminal` 字段，写 `client.frontend.pad.max_size` 不会冲掉同级的 `theme` / `right_panels`。
- **服务器与框架配置必须放在 `fastapi:` 下**（`host` / `port` / `jwt_secret` 等平铺在顶层会被静默丢弃）。
- 配置页改一项即写回启动目录的用户配置文件（保留注释与键序）。

### 用户脚本

用户脚本放在启动目录下，由脚本引擎加载执行；脚本可访问会话状态、发送命令、修改显示。
`plugins/` 下的插件会在启动时自动加载，`#load <模块名>` 可按 Python 导入名加载脚本模块或包。

### 作为系统服务运行

```bash
pymud service install      # 注册后端服务（systemd / launchd）
pymud service list         # 列出已注册服务
pymud service status       # 查看状态
pymud service enable       # 开机 / 登录自启
pymud service start        # 启动
pymud service restart      # 重启
pymud service stop         # 停止
pymud service uninstall    # 卸载
```

服务单元会写死当前 venv 的解释器与启动目录，因此不同 venv / 启动目录可注册成不同服务，但监听地址与端口不允许冲突。
详细参数见 [`docs/help/getting-started/install-and-run.md`](docs/help/getting-started/install-and-run.md) 与 [docs/design/service-cli.md](docs/design/service-cli.md)。

## 从源码开发

源码有两处，分工不同：

| 仓库 | 分支 | 内容 |
|---|---|---|
| [`gitea.crapex.cc/liuyang/pymud-pip`](https://gitea.crapex.cc/liuyang/pymud-pip.git) / [`github.com/crapex/pymud`](https://github.com/crapex/pymud.git) | `0.27.dev` | **发布仓库**：可独立克隆构建的 2027 版（框架内联进同一个 wheel），PyPI 的 `0.27.0aN` 由此发布 |
| 同上 | `main` | **旧版终端客户端**（prompt_toolkit 单进程实现，0.22.x），与 2027 版无关 |
| [`gitea.crapex.cc/liuyang/fastapi-apps`](https://gitea.crapex.cc/liuyang/fastapi-apps.git) | `master` | **开发主仓库**（monorepo）：`pymud/` 子目录 + `app-framework/` 框架，改框架与改业务一起做 |

### 开发主仓库（monorepo，改框架 / 改业务）

```bash
git clone https://gitea.crapex.cc/liuyang/fastapi-apps.git
cd fastapi-apps

# 框架是 path editable 依赖，先装框架
cd app-framework && uv sync --extra dev && cd ..

cd pymud
uv sync --extra dev
uv run pymud            # 后端

uv run pytest -q        # 后端测试
```

前端（另开终端，热更新）：

```bash
cd frontend-web
npm install
npm run dev             # vite dev server，代理 /api /ws /fonts /help 到后端
```

前端构建产物输出到 `frontend-web/dist/`，构建时会随包一起分发。

### 发布仓库（独立构建发行版）

`0.27.dev` 分支由开发主仓库导出而来，目录被重排成「单仓可独立构建」的形式：`src/app_framework` 与 `src/pymud` 合成一个 wheel，运行时资源（`config` / `fonts` / 前端 `dist` / 已构建的帮助站点）收在 `src/pymud/_data/`（该目录在 `packages` 内，自动进 wheel）。

```bash
git clone -b 0.27.dev https://gitea.crapex.cc/liuyang/pymud-pip.git
cd pymud-pip
uv sync
uv run pymud
```

> 发布分支只带 `help/`（帮助站点源码）与已构建产物，**不含 `docs/design/` 设计文档**；设计文档以开发主仓库为准。

**打包说明**：开发主仓库里，wheel 构建钩子（[`hatch_build.py`](hatch_build.py)）会自动执行 `sphinx-build -b dirhtml` 并把帮助站点打包到 `pymud/_data/help`；
`config/`、`fonts/`、`frontend-web/dist/` 则由导出步骤拷入 `src/pymud/_data/`（该导出脚本不在本仓库内）。
**在开发主仓库直接构建出的 wheel 只含后端代码与帮助站点**，缺这三项资源，运行时会因找不到前端产物而没有 Web 界面 —— 发行请走发布仓库的构建流程。

## 项目文档

#### 面向用户

用户帮助文档位于 [`docs/help/`](docs/help/)（Sphinx 工程），构建后由后端挂到 `/help`：

| 章节 | 内容 |
|---|---|
| [`getting-started/install-and-run.md`](docs/help/getting-started/install-and-run.md) | 安装、启动、命令行参数、启动目录结构、系统服务 |
| [`getting-started/first-login.md`](docs/help/getting-started/first-login.md) | 默认账号、改密、关闭自助注册 |
| [`getting-started/basic-usage.md`](docs/help/getting-started/basic-usage.md) | 创建 / 连接会话与常用界面操作 |
| [`getting-started/settings.md`](docs/help/getting-started/settings.md) | 会话、角色与常用配置项 |
| [`getting-started/first-script.md`](docs/help/getting-started/first-script.md) | 放置并加载第一个脚本 |
| [`ui/`](docs/help/ui/) | 工作区、世界菜单与会话、终端、输入与补全、按键绑定、方向 Pad、面板、配置页、编辑器与 SQLite、日志回放、服务端日志 |
| [`scripting/`](docs/help/scripting/) | 脚本开发：对象与装饰器、变量、事件与回调、异步与任务、插件、模块与配置 |
| [`commands/`](docs/help/commands/) | `#` 嵌入命令参考（会话与显示、对象、变量与模块、高级） |
| [`reference/`](docs/help/reference/) | Session / 对象 / 条件 API 速查、事件与回调、状态面板 schema、配置项 schema、错误码 |
| [`migration/`](docs/help/migration/) | 从 0.22 旧版迁移、破坏性变更清单 |
| [`faq.md`](docs/help/faq.md) / [`glossary.md`](docs/help/glossary.md) / [`changelog.md`](docs/help/changelog.md) | 常见问题、术语表、变更记录 |

#### 面向开发

设计与实现文档位于 [`docs/design/`](docs/design/)（不随用户帮助文档发布）：

| 文档 | 内容 |
|---|---|
| [`docs/design/README.md`](docs/design/README.md) | 设计文档总览（按主题分类） |
| [`docs/design/architecture.md`](docs/design/architecture.md) | 顶层架构契约（会话生命周期、事件流管道、持久化、REST/WS 边界、脚本加载） |
| [`docs/design/scripting-api.md`](docs/design/scripting-api.md) | 脚本作者 API（装饰器 / 对象 / `Session` 接口 / 插件 / 迁移） |
| [`docs/design/watcher.md`](docs/design/watcher.md) | 变量事件总线：可观测变量 / 条件族 / 值历史 / 订阅与扩展方式 / 生命周期 |
| [`docs/design/websocket-protocol.md`](docs/design/websocket-protocol.md) | WebSocket 帧协议（15 帧）与事件通道 |
| [`docs/design/link-protocol.md`](docs/design/link-protocol.md) | 链接协议（命令型 / URL 型链接与上行帧） |
| [`docs/design/persistence.md`](docs/design/persistence.md) | 会话数据持久化（每会话 `session.db`、Trace / 变量快照、回查端点） |
| [`docs/design/replay.md`](docs/design/replay.md) | 日志回放（`/replay`）：渲染链 / 筛选 / 搜索 / 原始视图 / 导出 / 回放端点 |
| [`docs/design/frontend.md`](docs/design/frontend.md) | 前端总览：多栏工作区、标签拖拽、布局持久化与能力文档索引 |
| **终端相关（`docs/design/terminal/`）** | |
| [`terminal-render-layer-spec.md`](docs/design/terminal/terminal-render-layer-spec.md) | 终端渲染层设计规范（格位 / 字体基线 / 调色板 / 样式 / 重绘 / 跨端一致性） |
| [`web-frontend-rewrite.md`](docs/design/terminal/web-frontend-rewrite.md) | Web 前端重建方案与实施实况（当前默认前端） |
| [`terminal-split.md`](docs/design/terminal/terminal-split.md) | 终端连续 / 上下分屏滚动（历史窗 / 滚轮分流 / 复制与字体同源） |
| [`terminal-theme.md`](docs/design/terminal/terminal-theme.md) | 终端主题与 BLINK / 粗体 / 斜体显示形态 |
| [`cross-platform-terminal.md`](docs/design/terminal/cross-platform-terminal.md) | 跨端终端渲染方案（Web 已落地，其他端规划） |
| [`android-client.md`](docs/design/terminal/android-client.md) | Android 客户端方案（规划中，未实施） |
| [`ambiguous-width-charset.md`](docs/design/terminal/ambiguous-width-charset.md) | 模糊宽度字符替换范围附表（历史口径说明） |
| **其他** | |
| [`key-bindings.md`](docs/design/key-bindings.md) | 键盘按键绑定（后端配置 → 前端绑定 / 小键盘 → 方向 Pad 动态映射） |
| [`direction-pad.md`](docs/design/direction-pad.md) | 方向 Pad 悬浮窗 |
| [`right-panel.md`](docs/design/right-panel.md) | 右侧面板广播（`app_message`）与离线缓冲 |
| [`log-panel.md`](docs/design/log-panel.md) | 服务端日志页（筛选 / 删除 / 清空 / 回收 / 体积显示） |
| [`overview-panel.md`](docs/design/overview-panel.md) | 会话概览表（`overview_maker`）协议规范 |
| [`status-panel.md`](docs/design/status-panel.md) | 状态面板协议 |
| [`protocol-support.md`](docs/design/protocol-support.md) | MUD 协议支持矩阵（Telnet / GMCP / MSDP / MSSP / MCCP / MXP 等） |
| [`mxp-plan.md`](docs/design/mxp-plan.md) | MXP 支持评估与分期计划（阶段 0 已落地，后续待决策） |
| [`config-page-design.md`](docs/design/config-page-design.md) | 配置页设计与 API 契约（含「关于」面板、依赖清单） |
| [`sqlite-editor.md`](docs/design/sqlite-editor.md) | `/editor` 文件树过滤规则与 SQLite 在线编辑 API 契约 |
| [`service-cli.md`](docs/design/service-cli.md) | `pymud service` 系统服务命令行（systemd / launchd） |
| [`embedded-commands.md`](docs/design/embedded-commands.md) | `#` 嵌入命令实现约定 |
| [`known-defects.md`](docs/design/known-defects.md) | 已知缺陷登记 |
| [`CHANGELOG.md`](docs/design/CHANGELOG.md) | 架构文档修订与 `api_version` 变更记录 |

> 2026-12-25 文档整理后，仅记录已完成实施过程的设计文档（原 TDD 阶段计划、文档审查清单、
> 渲染优化计划、宽度原型目录）已清理，历史记录保留在 git 历史与 `docs/design/CHANGELOG.md`。

## 包结构

```
pymud/
├── LICENSE                         # MIT（0.27 起；此前为 GPL-3.0-or-later）
├── THIRD_PARTY_NOTICES.md          # 第三方组件授权说明
├── pyproject.toml                  # uv 包，依赖 app-framework（path editable）
├── hatch_build.py                  # wheel 构建钩子：构建 Sphinx 帮助站点并打进 _data/help
├── config/default.yaml             # 唯一基线配置（用户覆盖配置放启动目录）
├── src/pymud/                      # 后端业务包
│   ├── app.py                      # PymudFastAPIApp(FrameworkApp) + create_app + SPA / 帮助站点挂载
│   ├── main.py                     # pymud 命令入口（含 service 子命令）
│   ├── paths.py                    # 运行时资源解析：环境变量 > 源码树 > 包内 _data
│   ├── static_spa.py / static_mime.py  # SPA 挂载 / 平台无关 MIME 兜底
│   ├── help_site.py                # 内置 Sphinx 帮助站点（dirhtml）挂载
│   ├── auth/ core/ extras/ models/ persistence/ providers/ ws/ i18n/
├── frontend-web/                   # 默认前端：Vue 3 + Vite + TS + Ghostty WASM 引擎 + Canvas2D 渲染层
├── docs/
│   ├── design/                     # 设计与开发文档（面向开发者）
│   └── help/                       # Sphinx 帮助站点源码（面向使用者与脚本作者）
├── fonts/                          # 默认字体目录（内置等宽字体随前端产物分发）
├── tests/                          # 后端 pytest（前端 vitest 在 frontend-web/tests/）
└── AGENTS.md                       # 项目级 agent 指令
```

`app_framework` 是**独立依赖包**（开发主仓库内 `app-framework/` 以 path editable 方式引入，也可单独安装），在开发主仓库里不与 `pymud` 打进同一个 wheel；**发布仓库**则把两者内联进同一个 wheel（`packages = ["src/pymud", "src/app_framework"]`），分发时只需装一个包。

运行时资源解析顺序：环境变量（`APP_CONFIG_DIR`）> 开发源码树 > 包内 `_data/`。

## 许可

自 **0.27 版**起采用 **MIT License**（见 [`LICENSE`](LICENSE)）；0.27 之前的版本（含 0.22.x）仍按
GPL-3.0-or-later 发布。随包分发的第三方组件（字体 OFL-1.1、Ghostty VT WASM MIT、Python/npm
依赖等）的授权清单见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 更新历史

> 以下内容来自 `docs/help/changelog.md`（用户向更新记录）；完整帮助文档见发布包内 `help/`。

> 本页只记录**用户可见**的版本变更：新增功能、行为变化、破坏性变更与迁移提示。
> 适用版本：api_version 0.33.0 · 包 0.27.dev 系列

## 本页覆盖

- 新版（0.27.dev / Web 架构）用户可见的主要变化
- 按 `api_version` 的破坏性变更索引
- 更早的终端版历史在哪看

## 1. 新版（Web 架构，0.27.dev 系列）

相对旧版终端客户端（0.22.x）是一次架构重写，用户可见的主要变化：

- **前后端分离**：后端 FastAPI 服务长期运行，前端为浏览器 Web UI；关闭浏览器不影响会话，多设备/多浏览器同步。
- **会话数据持久化**：每会话独立 SQLite 库（`save/<会话名>/session.db`，根目录由 `persistence.dir` 决定），支持 Trace 落库、变量快照/变更日志、按条件清理与自动加载。
- **日志回放页 `/replay`**：按终端格式只读回放持久化 Trace，支持筛选、搜索、触发标记、导出与 URL 复现。
- **配置页 `/config`**：按 schema 反射渲染全部配置项，颜色选择器、主题控件、保存即落盘（保留注释与键序）。
- **在线文件与 SQLite 编辑 `/editor`**：文件树 + 在线编辑 + SQLite 表格浏览编辑（应用主库只读）。
- **服务端日志页**：查看 / 筛选 / 清理后端日志。
- **终端主题与 BLINK 样式**：9 套内置配色 + 自定义 16 色映射；BLINK 为真闪烁形态（`terminal.blink_mode` 可配 `inverse` / `hidden` / `background`），粗体 / 斜体显示形态可配。主题的背景与前景同时作用于主窗口界面（概览表、状态栏、右侧面板、菜单、命令行等）；上半屏历史窗与触发器预览也跟随主题，彩色文本用主题的 16 色板渲染，与终端观感一致；除脚本编辑器页（`/editor`）外，日志回放页、配置页与各类下拉 / 对话框都跟随主题的明暗切换。
- **终端分屏滚动**：连续滚动 / 分屏滚动两种模式。
- **方向 Pad、键盘按键绑定**：方向罗盘悬浮窗；F 键与小键盘可绑定命令，小键盘可映射到方向 Pad。
- **条件订阅（Watcher）**：基于变量/条件驱动的新自动化能力（旧版没有）。
- **状态面板重做**：layout + data 双生成器（旧版 `status_maker` 不再存在）；新增会话概览、右侧面板、命令补全预测器。状态面板另支持 **ANSI 旁路**（文本里直接写颜色码，原样透传服务端带色原文）、**Text 对象**（一段文字分段着色）、进度条**数值写进条中间**（`valuePosition`）与**「字高倍数」条高**（`height`）。
- **GMCP / MSDP / MSSP 数据显示开关**，MUD 协议新增 MCCP2 / MCCP3 压缩支持。
- **`pymud service`**：把后端注册为系统服务（Linux systemd / macOS launchd）。
- **账号体系**：JWT 登录、默认管理员账号、自助注册开关、文件沙箱。
- **许可证变更**：自 0.27 版起授权由 GPL-3.0-or-later 变更为 **MIT License**（第三方组件清单见 `THIRD_PARTY_NOTICES.md`）。

## 2. 破坏性变更索引

按 `api_version` 汇总的用户可见破坏性变更（配置键变化、旧 API 移除、响应形状变化等）见
[破坏性变更](help/migration/breaking-changes/index.html)；
从旧版终端客户端迁移的完整对照见 [从旧版迁移](help/migration/from-0.22/index.html)。

## 3. 更早的终端版历史

旧版（0.22.x 及更早）的更新历史以旧文档站与仓库 release 记录为准，本页不重复收录。

## 待补充（需实测 / 核对）

- 按日期整理的逐版本用户向更新条目（需要从内部变更台账筛选改写）。
- 每条的「升级影响」一句话说明。
