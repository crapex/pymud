# 配置字段速查（pymud.yaml）

> 全部配置段与字段的类型、默认值、生效时机，以及配置页读写规则（参考表）。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

| 类别 | 内容 |
|---|---|
| 加载 | 配置文件查找顺序、深合并、生效时机 |
| 配置页规则 | 来源、只读、隐藏、密钥、需重启、错误码 |
| 字段表 | `language`（隐藏，固定 `zh-CN`） / `fastapi` / `appinfo` / `terminal` / `sessions` / `preset_servers` / `auto_chars` / `client` / `network` / `default` / `persistence` / `update` / `memory` |
| 差异 | 模型默认值与 `config/default.yaml` 生效值不同的字段 |

> 面向使用者的配置说明与修改方式见 [配置（pymud.yaml）](../getting-started/settings.md)；配置页界面见 [配置页](../ui/config-page.md)。

## 2. 文件与加载

| 项 | 说明 |
|---|---|
| 查找顺序 | 启动目录下依次查找 `pymud.yaml` → `pymud.yml` → `pymud.cfg` → `pymud.json`（命中第一个即用） |
| 文件格式 | `.yaml` / `.yml` 按 YAML 解析；`.cfg` / `.json` 按 JSON 解析 |
| 合并语义 | 基线 `config/default.yaml` 与用户配置**递归深合并**（dict 逐层递归，list / 标量整体替换） |
| 无用户配置时 | 使用内置基线运行；首次保存配置时在启动目录新建 `pymud.yaml` |
| 写入粒度 | 只写变化的叶子键（不覆盖同级其它键；YAML 文件保留注释与键序） |
| 格式转换 | 配置页顶部可在 YAML（`pymud.yaml`）与 JSON（`pymud.cfg`）间互转：目标文件名固定这两个（`pymud.yml` / `pymud.json` 只能作源）；转换后配置值不变、原格式文件与同目录其它候选配置被移除、后续写入落到新文件；YAML 注释不保留 |
| 启动目录 | 由 `pymud -s <目录>` 指定；未指定时为进程工作目录 |

### 2.1 生效时机

| 配置范围 | 生效时机 |
|---|---|
| `fastapi.*` | 修改后**需重启**后端服务 |
| `memory.*` | 修改后**需重启**后端服务（运行期开关用 `#mem on` / `#mem off`） |
| `persistence.*` | 下次创建会话（L1） |
| `update.*` | 立即生效（下次点击「检查更新」） |
| `sessions` / `default` | 下次创建会话 |
| `preset_servers` | 界面重新拉取列表即见 |
| `terminal.*` / `client.*` / `network.*` | 写内存并 WS 广播 `mud.app.config.reload`，立即生效；少数在会话初始化时引用的字段（`terminal.newline` 等）对已有会话下次建会话生效 |
| `language` | 固定 `zh-CN`（加载时归一；配置页隐藏且只读，i18n 支持留待下一正式版本） |

## 3. 配置页读写规则（`ConfigStore`）

| 规则 | 值 |
|---|---|
| 只读段 `READ_ONLY_SECTIONS` | `appinfo`、`default`、`language` |
| 隐藏段 `HIDDEN_SECTIONS` | `default`、`appinfo`、`language`（不在配置页 schema 出现；隐藏 `language` 后「基础」分类取消） |
| 只读路径 `READ_ONLY_PATHS` | `fastapi.db_url`、`fastapi.files_root_dir` |
| 密钥路径 `SECRET_PATHS` | `fastapi.jwt_secret`、`fastapi.service_tokens`（不回显；写空串 / 空列表表示不修改） |
| 角色密码 | `sessions.<名称>.chars.<角色>` 的三元组第 2 位为只写不读（提交空表示不修改） |
| 需重启判定 | 路径为 `fastapi` / `memory` 或以其开头；容器项（`sessions` / `preset_servers`）恒为 `requires_restart=False` |
| 来源徽标 | `user`（用户配置）/ `baseline`（基线）/ `model`（模型默认值）/ 环境变量（`APP_*`，仅 `fastapi` 段） |

| 配置错误码 | 含义 | 配置页端点 HTTP |
|---|---|---|
| `23501` | 路径非法 | `400` |
| `23502` | 值非法 | `400` |
| `23503` | 只读项不可写 / 密钥不回显 | `400` |
| `23504` | 配置项不存在（删除未找到） | `404`（其它路径 `400`） |
| `23505` | 配置文件损坏 / 解析失败 | `400` / `500` |
| `23599` | 兜底 | `500` |
| `10001` | 旧端点 `POST /config` 校验失败 | `400` |

> 错误码规范见 [错误码速查](error-codes.md)。

## 4. 顶层段

| 段 | 类型 | 说明 |
|---|---|---|
| `language` | `str`，固定 `"zh-CN"` | 界面语言固定 `zh-CN`（配置页隐藏且只读；原「基础」分类取消，i18n 支持留待下一正式版本） |
| `fastapi` | 模型 | 服务器 / 框架配置（改后需重启） |
| `appinfo` | 模型（全 frozen） | 应用信息（只读，不在配置页显示） |
| `terminal` | 模型 | 终端本身配置（主题 / 渲染形态 / 输出样式 / 网格 / 滚动 / 显示开关） |
| `sessions` | `Dict[str, 会话配置]`，基线 `{}` | 已配置的 MUD 服务器（键 = 会话名） |
| `preset_servers` | `Dict[str, 预设配置]` | 预设服务器（键 = 显示名） |
| `auto_chars` | `list[str]`，默认 `[]` | 自动登录角色名列表（当前代码无其它消费方） |
| `client` | 模型 | 客户端 / 前端行为配置 |
| `network` | 模型 | 网络 / 出口配置 |
| `default` | 会话配置模型（只读） | 新建会话的默认参数 |
| `persistence` | 模型 | 会话数据 SQLite 持久化（trace / 变量 / logger_logs） |
| `update` | 模型 | PyPI 版本更新检查（只探查并给版本链接，不自动更新） |
| `memory` | 模型 | 内存监控（tracemalloc，调试用；默认关闭，改后需重启） |

## 5. `fastapi`（服务器 / 框架）

默认值列中「基线」指 `config/default.yaml` 的生效值；未列出者为框架 / 模型默认值。

| 字段 | 生效默认值 | 来源 | 说明 |
|---|---|---|---|
| `env` | `dev` | 基线 | 运行环境标识（`dev` / `prod`） |
| `host` | `0.0.0.0` | 基线 | 监听地址 |
| `port` | `8000` | 基线 | 监听端口 |
| `log_level` | `info` | 基线 | 日志级别 |
| `default_locale` | `zh-CN` | 基线 / 模型 | 默认语言 |
| `app_name` | `pymud` | 基线 | 服务名（模型默认 `PYMUD`，基线覆盖为 `pymud`） |
| `api_version` | `0.52.0` | 基线 | 对外 API 版本（OpenAPI 元数据） |
| `api_description` | `PyMUD FastAPI ASGI` | 模型 | API 描述 |
| `jwt_secret` | 占位值（`change-me-in-prod-...`） | 基线 | JWT 签名密钥（只写不读；生产走环境变量 `APP_JWT_SECRET`） |
| `jwt_access_expire_minutes` | `30` | 框架默认 | 访问令牌有效期（分钟） |
| `jwt_refresh_expire_days` | `7` | 框架默认 | 刷新令牌有效期（天） |
| `service_tokens` | `[]` | 框架默认 | 服务令牌列表（只写不读） |
| `register_enabled` | `true` | 基线 | 是否开放自助注册 |
| `db_url` | `sqlite+aiosqlite:///./app.db` | 基线 | 主数据库 URL（启动时覆写为 `<files_root_dir>/app.db`；只读） |
| `create_default_admin` | `true` | 基线 | 首次启动是否创建默认管理员 |
| `refresh_token_retention_days` | `7` | 框架默认 | 已撤销刷新令牌保留天数（`0` = 不清理） |
| `refresh_token_cleanup_interval_minutes` | `60` | 框架默认 | 刷新令牌清理间隔（分钟） |
| `ratelimit_enabled` | `false` | 框架默认 | 是否启用接口限流 |
| `cors_allow_origins` | `["*"]` | 基线 | 允许的跨域来源 |
| `ws_heartbeat_interval` | `30` | 基线 | WS 心跳广播间隔（秒，`0` = 关闭） |
| `files_enabled` | `true` | 基线 | 是否开放文件管理端点 |
| `files_root_dir` | `./userscripts` | 基线 | 文件管理沙箱根目录（启动时覆写：启动目录中命中用户配置文件时为启动目录，否则为 `userscripts_dir()`；只读） |
| `files_max_file_size_bytes` | `20971520` | 基线 | 单文件大小上限（20 MiB） |
| `files_quota_bytes` | `524288000` | 基线 | 工作目录总配额（500 MiB） |
| `files_extra_text_extensions` | `[]` | 框架默认 | 额外按文本处理的后缀列表 |
| `menu_endpoint_enabled` | `true` | 基线 | 是否开放菜单端点（当前无消费方，预留开关） |
| `trusted_proxies` | `[]` | 基线 | 可信反向代理 IP/CIDR 列表；仅来自这些来源的转发头会被采信（改后需重启） |
| `local_login_enabled` | `false` | 基线 | 本机 loopback 免密登录开关（默认关闭） |
| `lifecycle_enabled` | `true` | 基线 | 是否开放进程生命周期端点（重启 / 关闭） |
| `lifecycle_timeout` | `10` | 基线 | 优雅退出等待时长（秒） |
| `log_db_enabled` | `true` | 基线 | 日志是否异步落库 |
| `log_db_url` | `""` | 框架默认 | 日志独立数据库 URL（留空 = 与主库同库） |
| `log_enabled` | `true` | 基线 | 是否开放日志管理端点 |
| `log_retention_days` | `7` | 基线 | 日志保留天数（`0` = 永不清理） |

## 6. `appinfo`（只读）

| 字段 | 值 |
|---|---|
| `appname` | `PYMUD` |
| `appdesc` | `a MUD client written in Python` |
| `version` | 当前安装包版本（如 `0.27.dev+92`） |
| `release` | `2027-01-01` |
| `author` | `本牛(newstart@pymud)` |
| `email` | `contact@pymud.cn` |
| `website` | `https://www.pymud.cn/` |
| `forum` | `https://bbs.pymud.cn/` |

## 7. `terminal`

终端本身的配置统一由 `terminal` 段承载（`TerminalSettings`）；原顶层 `styles` 段已删除，
旧 `styles.*` 键不再兼容。输出样式键统一为小写 snake_case。

| 字段 | 默认值 | 说明 |
|---|---|---|
| `theme` | `default` | 终端主题名（预设名或 `custom`） |
| `theme_custom.colors` | 默认 Tango 16 色（见下） | 16 色映射（基本色 8 + 亮色 8） |
| `theme_custom.foreground` | `#d4d4d4` | 默认前景色 |
| `theme_custom.background` | `#1e1e1e` | 默认背景色 |
| `blink_mode` | `inverse` | 闪烁（SGR 5/6）的**视觉形态**：`inverse` = 前景/背景互换（缺省）· `hidden` = 文字消失/出现 · `background` = 只闪底色；非法值回落 `inverse` |
| `bold_mode` | `bright_bold` | 粗体（SGR 1）的显示形态：`none` / `bold` / `bright` / `bright_bold`（缺省） |
| `italic_mode` | `italic` | 斜体（SGR 3）的显示形态：`none` / `italic`（缺省） |
| `info_style` | `\x1b[48;5;22m\x1b[38;5;252m` | info 行 ANSI 样式 |
| `warn_style` | `\x1b[48;5;220m\x1b[38;5;238m` | warning 行 ANSI 样式 |
| `err_style` | `\x1b[48;5;160m\x1b[38;5;252m` | error 行 ANSI 样式 |
| `cmd_style` | `\x1b[48;5;22m\x1b[38;5;252m` | 命令回显样式 |
| `clr_style` | `\x1b[0m` | 复位序列 |
| `show_cursor` | `false` | 终端内是否画光标（默认不画；终端是只读显示面） |
| `padding.left` / `.right` | `4` | 终端绘制区左右内边距（px，范围 0–64） |
| `padding.top` / `.bottom` | `0` | 终端绘制区上下内边距（px，范围 0–64） |
| `buffer_lines` | `5000` | 终端回滚缓冲行数（Trace 容量 / 前端消息上限 / scrollback 同源） |
| `naws_width` | `150` | NAWS 协商终端宽度（列） |
| `naws_height` | `40` | NAWS 协商终端高度（行） |
| `tabstop` | `8` | 制表位宽度 |
| `newline` | `"\n"` | 终端输出换行符 |
| `scroll_mode` | `continuous` | 终端滚动模式：`continuous`（连续滚动）/ `split`（上下分屏滚动） |
| `split_ratio` | `0.5` | 上下分屏时上半屏（历史窗）占终端区域的比例（0.2–0.8，配置页步进 0.05） |
| `split_anchor_policy` | `seam` | 分屏锚点策略：`seam`（默认，首次分屏在接缝，回接缝合并）/ `bottom`（首次在底部，可下翻到底，再下翻取消分屏） |
| `echo_input` | `false` | 是否回显本地输入到终端 |
| `gmcp_info` | `true` | 是否显示后端推送的 GMCP 数据 |
| `msdp_info` | `true` | 是否显示后端推送的 MSDP 数据 |
| `mssp_info` | `true` | 是否显示后端推送的 MSSP 数据 |
| `show_trigger_marks` | `false` | 是否在实时终端显示「触发标记」（回放页使用独立的局部开关，默认开，不受本项影响） |
| `watcher_debug` | `true` | 是否把条件命中（`watcher_fired`）渲染成终端调试行 |

16 色默认值：`black #2e3436`、`red #cc0000`、`green #4e9a06`、`yellow #c4a000`、`blue #3465a4`、`magenta #75507b`、`cyan #06989a`、`white #d3d7cf`、`brightBlack #555753`、`brightRed #ef2929`、`brightGreen #8ae234`、`brightYellow #fce94f`、`brightBlue #729fcf`、`brightMagenta #ad7fa8`、`brightCyan #34e2e2`、`brightWhite #eeeeec`。

> 旧字段已删除或迁移：`styles.custom`、`styles.blink_style`、`client.lazy_mode`、`client.cursor`、
> `client.cmd_prefix` 之外的终端字段（`client.echo_input` / `client.gmcp_info` / `client.msdp_info` /
> `client.mssp_info` / `client.buffer_lines` / `client.tabstop` / `client.newline` / `client.naws_*` /
> `client.scroll_mode` / `client.split_ratio` / `client.split_anchor_policy` / `client.show_cursor` /
> `client.padding` / `client.frontend.show_trigger_marks` / `client.frontend.watcher_debug`）均已迁入
> `terminal.*`；`client.remain_last_input`、`client.encoding_errors`、`client.status_divider`、
> `client.status_width`、`client.status_height`、`client.frontend.overview_panel`、
> `client.frontend.refresh_interval` 已删除。

## 8. `sessions` / `preset_servers` / `default`（MUD 服务器配置）

`sessions` 的键是会话名；`preset_servers` 的键是显示名；`default` 使用同一字段模型（只读，作为新建会话初始值）。

| 字段 | 默认值 | 说明 |
|---|---|---|
| `host` | `""` | 服务器地址 |
| `port` | `5555` | 服务器端口 |
| `autologin` | `""` | 自动登录命令模板 |
| `encoding` | `utf-8` | 服务器编码 |
| `encoding_errors` | `ignore` | 编码转换失败时的处理 |
| `newline` | `"\n"` | 服务器端换行符特性 |
| `SGA` | `true` | 启用 SGA（抑制 Go Ahead） |
| `ECHO` | `false` | 启用服务器回显 |
| `GMCP` | `true` | 启用 GMCP |
| `MSDP` | `true` | 启用 MSDP |
| `MSSP` | `true` | 启用 MSSP |
| `MCCP2` | `false` | 启用 MCCP2 压缩 |
| `MCCP3` | `false` | 启用 MCCP3 压缩 |
| `MSP` | `false` | MSP 音频协议（暂未实现） |
| `MXP` | `false` | MXP 扩展协议（暂未实现） |
| `default_script` | `null` | 默认加载脚本（单个路径或路径列表） |
| `chars` | `{}` | 角色信息：键 = 角色名，值 = `(登录名, 密码, 自定义加载脚本)` 三元组；密码只写不读，留空表示不改 |

- `preset_servers` 模型字段为 `host` / `port` / `encoding` / `encoding_errors`。
- 基线预置 2 个预设服务器：`北大侠客行`（`mud.pkuxkx.net:8081`，`utf8`）与 `清华西游记`（`xyj.thu.cn:6666`，`gbk`）。
- 基线 `sessions` 刻意留空 `{}`（会话地址与环境相关，应由用户配置提供）。

## 9. `client`

`client` 只保留客户端行为配置（终端本身配置见 `terminal` 段）。

| 字段 | 默认值 | 说明 |
|---|---|---|
| `encoding` | `utf8` | 协议协商的客户端编码能力（CHARSET） |
| `verbatim` | `false` | 命令行输入原样透传到服务器（不解析命令 / 变量 / 转义，所有 `#`、`%`、`@` 原样发送；仅命令行回车生效，脚本与其它 UI 动作不受影响）；底部状态栏 `verbatim` 按钮可即时切换（运行时生效，不落盘） |
| `cmd_prefix` | `""` | 终端回显 `client_input` 时加在行首的前缀（为空则不加）；不参与发送解析 |
| `noparser` | `"/"` | 输入以此前缀开头时去掉首字符再发送（如 `/look` 发送 `look`），不进入命令 / 别名解析 |
| `seperator` | `";"` | 命令分隔符（原文拼写） |
| `appcmdflag` | `"#"` | 应用命令前缀（前端拦截交后端执行） |
| `var_eval` | `"@"` | 变量求值前缀 |
| `interval` | `10` | 数据推送间隔（毫秒） |
| `auto_connect` | `true` | 启动后是否自动连接上次会话 |
| `auto_reconnect` | `false` | 断线后是否自动重连 |
| `reconnect_wait` | `15` | 自动重连等待时长（秒） |
| `var_autosave` | `true` | 变量是否自动保存 |
| `var_autoload` | `true` | 启动时是否自动加载变量 |
| `trace_watchers` | `true` | 条件命中是否写进 Trace（占 `seq`、可补发重放；变量值原样记录） |
| `history_records` | `500` | 命令历史保留条数；实际容量 `max(9, 本值)` |
| `history_popup_records` | `20` | 历史弹窗一次显示条数 |
| `refresh_interval` | `100` | 状态窗口刷新推送周期（毫秒，`0` = 关闭） |
| `status_display` | `1` | 状态窗口显示位置：`0`=不显示 · `1`=终端下方（默认） · `2`=终端右侧；非法值回落 `1` |

### 9.1 `client.frontend`

| 字段 | 默认值（基线生效） | 说明 |
|---|---|---|
| `right_panels` | 基线 `[{system, 系统消息}, {chat, 聊天消息}]` | 右侧面板列表（模型默认 `[]`）；每项 `{id, title}` |
| `pad.enabled` | **基线 `true`**（模型默认 `false`） | 是否显示方向 Pad |
| `pad.max_size` | `160` | 方向 Pad 最大外圆直径（px） |
| `pad.right_gap` | `12` | 距终端右边界距离（px） |
| `pad.bottom_gap` | `8` | 距状态栏上边界距离（px） |
| `completion.auto_show` | `true` | 打字时自动弹出候选面板 |
| `completion.digit_select` | `true` | 数字键 1–9 是否被候选占用 |
| `completion.include_history` | `true` | 补全是否并入历史前缀匹配 |
| `keys.bindings` | 基线 1 条（`F2` → `#help`，备注「查看帮助」；`F2` 不在浏览器保留键内，默认生效）；模型默认 `[]` | 静态按键绑定表；每条字段 `keys` / `command` / `enabled`(默认 `true`) / `repeat`(默认 `false`) / `note`(默认 `""`) |
| `keys.pad_numpad.enabled` | **基线 `true`**（模型默认 `false`） | 小键盘数字区是否归方向 Pad 映射（开启后同键静态绑定禁用） |
| `keys.pad_numpad.hub` | `true` | `Numpad5` / `Numpad0` 是否映射轮毂（`u` / `d`） |

### 9.2 模型与基线默认值不同

| 字段 | 模型默认 | `config/default.yaml`（生效） |
|---|---|---|
| `fastapi.app_name` | `PYMUD` | `pymud` |
| `client.frontend.right_panels` | `[]` | 2 项（`system` / `chat`） |
| `client.frontend.pad.enabled` | `false` | `true` |
| `client.frontend.keys.bindings` | `[]` | 1 条（`F2` → `#help`） |
| `client.frontend.keys.pad_numpad.enabled` | `false` | `true` |

> 未在用户配置中显式声明时，基线值生效；配置页对这类字段会标「默认（基线）」。

## 10. `network`

| 字段 | 默认值 | 说明 |
|---|---|---|
| `multiport` | `false` | 是否支持多出口选择（关时世界菜单不展开出口项） |
| `ipv6` | `false` | 自动探测出口地址时是否并入 IPv6 |
| `local_addr` | `auto` | 出口地址来源：`auto` 自动探测 / `preset` 用预设列表 |
| `ip_list` | `[]` | 预设出口地址列表（`local_addr=preset` 时生效） |
| `proxy` | `false` | 是否显示代理服务器分组 |
| `proxies` | `{}` | 代理预设（键 = 显示名，值 = 代理地址，如 `socks5://127.0.0.1:1080`） |

## 11. `persistence`（会话库）

| 字段 | 默认值 | 说明 |
|---|---|---|
| `enabled` | `true` | 持久化总开关（关 = 不建库、不写库） |
| `dir` | `save` | 会话库根目录；相对路径相对 `fastapi.files_root_dir`，也可写绝对路径 |
| `trace_enabled` | `false` | 新建会话时运行时 trace 落库开关的初始值（可由 `#log start/stop` 运行期切换） |
| `store_display` | `false` | 是否保留 `ServerText.display`（默认裁掉，由 raw 重算） |
| `exclude_kinds` | `["telnet_command"]` | 不落库的 Trace 载荷 kind 列表 |
| `redact_secrets` | `true` | `ClientInput` 中登录密码替换为 `***` |
| `variables_enabled` | `true` | 变量快照落库（唯一持久化存储） |
| `variables_changelog` | `false` | 是否记录变量变更日志（`var_changes` 表） |
| `variables_exclude` | `[]` | 不落库的变量名通配黑名单（如 `["*password*"]`） |
| `queue_size` | `10000` | 写入队列容量（满则丢弃新事件并计数，不阻塞） |
| `flush_interval` | `1.0` | 后台批量刷盘间隔（秒） |
| `batch_size` | `500` | 单批写入条数上限 |
| `max_rows` | `200000` | `traces` 表行数上限（`0` = 不限制） |
| `retention_days` | `30` | `traces` / `var_changes` / `logger_logs` 保留天数（`0` = 不清理） |
| `max_bytes` | `268435456` | 会话库文件字节上限（`0` = 不限制） |
| `prune_interval` | `60` | 清理检查间隔（秒） |

- 会话库路径：`{files_root_dir}/{persistence.dir}/{slug}.db`（`slug` 为会话名清洗结果；冲突时追加 `slug-{hash8}.db`）。旧 `{slug}/session.db` 目录布局首次访问或列表扫描时自动迁移。
- 会话库 schema v2 新增 `logger_logs` 表（命名 Logger 日志）；默认会话日志仅作 `trace_enabled` 开关，不写该表。旧 `log/*.log` 文件不再创建。
- 早期设计文档中 `persistence.dir` 示例曾写 `sessions`；当前模型默认与基线生效值均为 `save`。

## 12. `update`（版本更新检查）

| 字段 | 默认值 | 说明 |
|---|---|---|
| `enabled` | `true` | 是否允许从前端「关于」面板检查 PyPI 更新 |
| `pypi_url` | `https://pypi.org/pypi/pymud/json` | PyPI JSON API 地址（可配置镜像） |
| `timeout` | `5.0` | 请求超时秒数 |
| `include_prerelease` | `false` | 稳定版是否也把预发布版本视为可用更新；当前版本本身为预发布/dev 时始终纳入预发布 |

- 更新检查只返回是否有新版本与对应 PyPI 版本页链接（`GET /api/v1/pymud/update/check`，需登录），**不执行自动更新**。
- 检查失败或 `enabled=false` 时返回错误码 `33002`。

## 13. `memory`（内存监控）

| 字段 | 默认值 | 说明 |
|---|---|---|
| `enabled` | `false` | 是否在启动时开启内存监控（tracemalloc）；命令行 `-m/--memory` 会在本次启动强制开启并覆盖该值 |
| `frames` | `10` | tracemalloc 追踪栈帧深度（最小 1）；越大越能定位调用链，性能开销越高 |

- 改动后需重启后端服务生效（配置页标记「需重启」）。
- 运行期可用 `#mem on` / `#mem off` 按需开关，无需重启；完整说明见 [内存监控调试](../memory-monitor.md)。

## 14. 待补充（需实测 / 核对）

- 已删除字段（`client.lazy_mode`、`client.cursor`、`client.remain_last_input`、`client.encoding_errors`、`client.status_divider`、`client.status_width`、`client.status_height`、`client.frontend.overview_panel`、`client.frontend.refresh_interval`、`client.frontend.theme`、`styles.custom`）不再出现在配置页 schema 中。
- `fastapi.jwt_secret` 经 `APP_JWT_SECRET` 环境变量注入时的配置页来源徽标显示，需截图确认。
- `.json` 用户配置文件经配置页写入后的格式保留策略（整体重写）需实测确认注释 / 键序行为。
