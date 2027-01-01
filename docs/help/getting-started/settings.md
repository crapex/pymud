# 配置（pymud.yaml）

PyMUD 的用户配置保存在**启动目录**下的配置文件中。推荐在 Web 界面的 `/config` 配置页中修改（按字段编辑、保存即落盘）；也可以直接编辑配置文件。

## 1. 配置文件位置与格式

启动时，PyMUD 在启动目录中按以下顺序查找用户配置（命中第一个即使用）：

1. `pymud.yaml`
2. `pymud.yml`
3. `pymud.cfg`
4. `pymud.json`

- 找不到用户配置文件时，使用内置默认配置运行。
- 保存配置时，若原先没有用户配置文件，默认在启动目录创建 `pymud.yaml`。
- YAML/JSON 均可；字段名相同。本文示例使用 YAML。

### 1.1 格式转换（YAML ↔ JSON）

在 Web 配置页（`/config`）顶部元信息行可以**一键转换配置文件格式**：

- 目标文件名只允许两个规范名：YAML → `pymud.yaml`，JSON → `pymud.cfg`；
- 源文件名仍兼容 `pymud.yml` / `pymud.json`（转换后会把旧别名收敛到规范名，不再保留旧文件）；
- 转换后**所有配置值保持不变**，原格式配置文件（以及同目录其它候选配置文件）被移除，后续保存落到新文件；
- 转换只重写文件格式，不改变正在运行的配置，也无需重启；YAML 注释无法保留到 JSON / 重写后的 YAML。
- 接口：`POST /api/v1/pymud/config/convert`，请求体 `{"format": "yaml" | "json"}`。

## 2. 生效规则

- 配置加载时按“**默认配置 + 用户配置**”深度合并：用户文件只需要写要覆盖的字段。
- 字典（dict）递归合并；列表/标量整体替换。
- `fastapi` 段部分字段受环境变量（`APP_*`）影响；带“只读”的字段由启动逻辑自动决定，手工写入通常不会生效。

配置按作用范围与生效时机分三层（改完“为什么没生效”先对照这张表）：

| 层 | 入口 | 作用范围 | 生效时机 | 典型例子 |
|---|---|---|---|---|
| **持久化配置（L1）** | 启动目录下的用户配置文件 / `/config` 配置页 | 进程级 | **下次创建会话**或**重启服务** | `sessions`、`preset_servers`、`persistence.*`、`network.*`、`memory.*` |
| **运行时开关（L2）** | `settings.terminal.*` / `settings.client.*`（脚本里用 `session.application.settings.terminal.xxx = ...` 改，类型校验立即生效） | 进程级所有会话 | **立即** | `terminal.blink_mode`、`terminal.echo_input`、`terminal.gmcp_info` |
| **单会话操作（L3）** | 脚本调用 `session.xxx(...)` 或嵌入命令 | 单个会话 | **立即** | `#clear`、`#persist on\|off`、`session.setStatusLayout(...)` |

> 配置页里标注“需重启”的字段（如 `fastapi.host` / `fastapi.port`）修改后必须重启后端服务；标注“只读”的字段（如 `fastapi.files_root_dir`、`fastapi.db_url`、`default.*`）不可在页面上修改。

## 3. 配置结构总览

顶层结构（对应 `Settings`）：

```yaml
language: zh-CN          # 界面语言（固定 zh-CN）
fastapi: { ... }         # 服务/框架配置（多项需重启）
appinfo: { ... }         # 应用信息（只读）
terminal: { ... }        # 终端本身配置（主题 / 渲染 / 样式 / 网格 / 滚动 / 显示开关）
sessions: { ... }        # 已配置的 MUD 会话/服务器（键 = 会话名）
preset_servers: { ... }  # 预设服务器（键 = 显示名）
auto_chars: []           # 自动登录的角色名列表
client: { ... }          # 客户端行为与前端界面配置（不含终端本身配置）
network: { ... }         # 网络/出口/代理配置
default: { ... }         # 新建 MUD 会话的默认参数模板
persistence: { ... }     # 会话数据持久化（SQLite）
update: { ... }          # PyPI 版本更新检查（只探查，不自动更新）
memory: { ... }          # 内存监控（tracemalloc，调试用；默认关闭，改后需重启）
```

最小示例：

```yaml
language: zh-CN

sessions:
  pkuxkx:
    host: mud.pkuxkx.net
    port: 8081
    encoding: utf8
    autologin: "{0};{1}"
    chars:
      myid: ["登录名", "密码", "myscript"]
    default_script: "my"

terminal:
  echo_input: false

client:
  auto_reconnect: false
```

---

## 4. `language`

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---:|---|
| `language` | string | `zh-CN` | 界面语言，固定为 `zh-CN`（配置页已隐藏该字段，「基础」分类取消；写入 / 删除返回只读错误；i18n 支持留待下一正式版本）。 |

## 5. `fastapi`（服务/框架配置）

服务端与框架行为。多数修改后**需要重启**服务生效。

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `app_name` | `pymud` | 服务名（OpenAPI 标题与日志前缀）。 |
| `api_version` | `0.52.0` | 对外 API 版本（OpenAPI 元数据）；由 `config/default.yaml` 显式声明。 |
| `api_description` | `PyMUD FastAPI ASGI` | API 描述。 |
| `default_locale` | `zh-CN` | 默认语言（i18n 回退语言）。 |
| `host` | `0.0.0.0` | 监听地址；**改后需重启**。 |
| `port` | `8000` | 监听端口；**改后需重启**。 |
| `jwt_secret` | （内置占位值） | JWT 签名密钥（**只写不读**）；修改后已签发令牌立即失效。生产环境应设置强密钥。 |
| `files_enabled` | `true` | 是否开放文件管理端点。 |
| `files_root_dir` | （条件推导） | 文件管理沙箱根目录（**只读**）：启动目录中命中用户配置文件时取启动目录，否则取 `userscripts_dir()`。 |
| `files_max_file_size_bytes` | `20971520` (20MB) | 单文件大小上限（字节）。 |
| `files_quota_bytes` | `524288000` (500MB) | 工作目录总配额（字节）。 |
| `menu_endpoint_enabled` | `true` | 是否开放菜单端点（当前无消费方，预留开关）。 |
| `trusted_proxies` | `[]` | 可信反向代理 IP / CIDR 列表（如 `["192.168.7.7"]`）；仅来自这些来源的 `X-Forwarded-For` / `X-Real-IP` 会被采信，**改后需重启**。 |
| `local_login_enabled` | `false` | 本机免密登录开关：仅当直连来源为 loopback（`127.0.0.1` / `::1`）、Host/Origin 均为本机且无不可信转发头时，为默认账号签发令牌。**默认关闭**。 |

框架继承字段（同样在 `fastapi` 下）：

| 字段 | 说明 |
|---|---|
| `env` | 运行环境标识（`dev` / `prod`）。 |
| `log_level` | 日志级别（`debug` / `info` / `warning` / `error`）。 |
| `jwt_access_expire_minutes` | 访问令牌有效期（分钟）。 |
| `jwt_refresh_expire_days` | 刷新令牌有效期（天）。 |
| `service_tokens` | 服务令牌（机器凭据）列表；**只写不读**，留空表示不改。 |
| `cors_allow_origins` | 允许的跨域来源列表（生产应收紧）。 |
| `register_enabled` | 是否开放自助注册端点。 |
| `db_url` | 主数据库 URL（**只读**：启动时派生为 `sqlite+aiosqlite:///<files_root_dir>/app.db`；`files_root_dir` 见上，命中用户配置时为启动目录，否则为 `userscripts_dir()`）。 |
| `create_default_admin` | 首次启动是否自动创建默认管理员。 |
| `refresh_token_retention_days` | 已撤销刷新令牌保留天数（0 = 不清理）。 |
| `refresh_token_cleanup_interval_minutes` | 刷新令牌清理任务执行间隔（分钟）。 |
| `ratelimit_enabled` | 是否启用接口限流。 |
| `ws_heartbeat_interval` | WebSocket 心跳广播间隔（秒），0 = 关闭。 |
| `files_extra_text_extensions` | 文件管理中额外按文本处理的后缀列表。 |
| `lifecycle_enabled` | 是否开放进程生命周期端点（重启/关闭）。 |
| `lifecycle_timeout` | 优雅退出等待时长（秒）。 |
| `log_db_enabled` | 日志是否异步落库。 |
| `log_db_url` | 日志独立数据库 URL（留空 = 与主库同库）。 |
| `log_enabled` | 是否开放日志管理端点。 |
| `log_retention_days` | 日志保留天数（0 = 永不清理）。 |

> `jwt_secret`、`service_tokens` 属于敏感字段：页面/接口不会回显明文；提交空值表示不修改。

## 6. `appinfo`（只读）

应用信息（名称、版本等），由程序提供，通常无需也不应手工修改。

> 该段**不在 `/config` 配置页中展示**；界面上的「关于」面板会只读显示应用信息（含版本与依赖包清单）。

## 7. `terminal`（终端配置）

终端本身的配置统一放在 `terminal` 段（`TerminalSettings`）；原顶层 `styles` 段已删除，旧 `styles.*` 键不再兼容。终端输出样式键统一为小写 snake_case。

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `theme` | `default` | 终端主题名（预设名或 `custom`）。 |
| `theme_custom` | （见下） | 自定义主题（`theme=custom` 时生效）。 |
| `blink_mode` | `inverse` | 闪烁（SGR 5/6）的**视觉形态**：`inverse` = 前景/背景互换（缺省）· `hidden` = 文字消失/出现 · `background` = 只闪底色；非法值回落到 `inverse`。详见 [终端显示](../ui/terminal.md)。 |
| `bold_mode` | `bright_bold` | 粗体（SGR 1）显示形态：`none` / `bold` / `bright` / `bright_bold`（缺省）。 |
| `italic_mode` | `italic` | 斜体（SGR 3）显示形态：`none` / `italic`（缺省）。 |
| `info_style` | `[48;5;22m[38;5;252m` | 信息行 ANSI 样式。 |
| `warn_style` | `[48;5;220m[38;5;238m` | 警告行 ANSI 样式。 |
| `err_style` | `[48;5;160m[38;5;252m` | 错误行 ANSI 样式。 |
| `cmd_style` | `[48;5;22m[38;5;252m` | 命令回显 ANSI 样式。 |
| `clr_style` | `[0m` | ANSI 复位序列。 |
| `show_cursor` | `false` | 终端内是否画光标（默认不画：终端是只读显示面）。 |
| `padding` | `{left: 4, right: 4, top: 0, bottom: 0}` | 终端绘制区四边内边距（px，范围 0–64）。 |
| `buffer_lines` | `5000` | 终端回滚缓冲行数（三处同源：Trace 容量 / 前端消息上限 / scrollback）。 |
| `naws_width` | `150` | NAWS 协商终端宽度（列）。 |
| `naws_height` | `40` | NAWS 协商终端高度（行）。 |
| `tabstop` | `8` | 制表位宽度。 |
| `newline` | `\n` | 终端输出换行符。 |
| `scroll_mode` | `continuous` | 终端滚动模式：`continuous`（连续滚动）/ `split`（上下分屏滚动）。 |
| `split_ratio` | `0.5` | 上下分屏时上半屏（历史窗）占终端区域的比例（0.2–0.8，配置页步进 0.05）。 |
| `split_anchor_policy` | `seam` | 分屏锚点策略：`seam`（默认，首次分屏在接缝）/ `bottom`（首次在底部，再下翻取消分屏）。 |
| `echo_input` | `false` | 是否回显本地输入到终端。 |
| `gmcp_info` | `true` | 是否显示后端推送的 GMCP 数据。 |
| `msdp_info` | `true` | 是否显示后端推送的 MSDP 数据。 |
| `mssp_info` | `true` | 是否显示后端推送的 MSSP 数据。 |
| `show_trigger_marks` | `false` | 是否在实时终端显示触发标记（回放页使用独立的局部开关，默认开，不受本项影响）。 |
| `watcher_debug` | `true` | 条件命中（`watcher_fired`）是否渲染为调试行。 |

`theme_custom`：

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `colors` | 默认 Tango 16 色 | 16 色映射（基本 8 + 亮 8），键名：`black, red, green, yellow, blue, magenta, cyan, white, brightBlack, brightRed, brightGreen, brightYellow, brightBlue, brightMagenta, brightCyan, brightWhite`。值为 `#RRGGBB`。 |
| `foreground` | `#d4d4d4` | 默认前景色。 |
| `background` | `#1e1e1e` | 默认背景色。 |

> 颜色值需为 `#RRGGBB`；非法值会回退到默认值。
>
> 已删除字段：`styles.custom`、`client.lazy_mode`、`client.cursor`、`client.remain_last_input`、`client.encoding_errors`、`client.status_divider`、`client.status_width`、`client.status_height`、`client.frontend.overview_panel`、`client.frontend.refresh_interval`、`client.frontend.theme`（前端界面样式跟随终端主题，不再有独立的前端主题配置）。

## 8. `sessions`（已配置的 MUD 服务器）

字典：键为**会话名**，值为服务器配置（`MudServerSettings`）。这是“世界/会话”菜单中已配置会话的来源。

每个会话项字段：

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `host` | `""` | 服务器地址。 |
| `port` | `5555` | 服务器端口。 |
| `autologin` | `""` | 自动登录命令模板：按角色信息做格式化，`{0}` = 登录名、`{1}` = 密码（例如 `"{0};{1}"`）。 |
| `encoding` | `utf-8` | 服务器编码。 |
| `encoding_errors` | `ignore` | 编码错误处理方式。 |
| `newline` | `\n` | 服务器端换行符特性。 |
| `SGA` | `true` | 是否启用 SGA（抑制 Go Ahead）。 |
| `ECHO` | `false` | 是否启用服务器回显。 |
| `GMCP` | `true` | 是否启用 GMCP。 |
| `MSDP` | `true` | 是否启用 MSDP。 |
| `MSSP` | `true` | 是否启用 MSSP。 |
| `MCCP2` | `false` | 是否启用 MCCP2 压缩（服务端数据压缩）。 |
| `MCCP3` | `false` | 是否启用 MCCP3 压缩（客户端数据压缩）。 |
| `MSP` | `false` | 是否启用 MSP 音频协议（暂未实现）。 |
| `MXP` | `false` | 是否启用 MXP 扩展协议（暂未实现）。 |
| `default_script` | `null` | 默认加载脚本（字符串或字符串列表）。 |
| `chars` | `{}` | 角色字典：键为角色名，值为三元组 `[登录名, 密码, 自定义加载脚本]`；第三项是该角色登录后自动加载的脚本（字符串或列表），留空则用 `default_script`。 |

`chars` 示例：

```yaml
sessions:
  pkuxkx:
    host: mud.pkuxkx.net
    port: 8081
    default_script: "my"
    chars:
      myid: ["mylogin", "mypassword", "my"]
```

> `chars` 中密码为敏感字段：界面不回显明文，留空保存表示不修改。

## 9. `preset_servers`（预设服务器）

字典：键为**显示名**，值为预设服务器信息。用于“创建新会话”弹窗中的预设下拉，方便快速回填主机/端口/编码。

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `host` | `""` | 服务器域名或 IP。 |
| `port` | `5555` | 服务器端口。 |
| `encoding` | `utf-8` | 服务器编码。 |
| `encoding_errors` | `ignore` | 编码错误处理方式。 |

示例：

```yaml
preset_servers:
  北大侠客行:
    host: mud.pkuxkx.net
    port: 8081
    encoding: utf8
    encoding_errors: ignore
```

## 10. `auto_chars`

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---:|---|
| `auto_chars` | list[string] | `[]` | 自动登录的角色名列表（当前无代码消费，预留）。 |

## 11. `client`（客户端行为配置）

控制客户端行为与前端界面（终端本身配置见第 7 节 `terminal`）。

```{warning}
命令分隔符的字段名是 **`seperator`**（不是 `separator`），按直觉拼成 `separator` 不会报错，但也不会生效。
`client.appcmdflag`（默认 `#`）只用于判断“该输入是否记为上次命令”（`#repeat` 重发用）：以它开头的输入不记入；
嵌入命令本身固定按 `#` 前缀识别，改这个字段不会改变命令前缀。
```

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `encoding` | `utf8` | 协议协商的客户端编码能力（CHARSET）。 |
| `verbatim` | `false` | 命令行输入是否原样透传到服务器（不解析命令 / 变量 / 转义，所有 `#`、`%`、`@` 原样发送；仅命令行回车生效，脚本与其它 UI 动作不受影响）；可用底部状态栏的 `verbatim` 按钮即时切换（运行时生效，不落盘）。 |
| `cmd_prefix` | `""` | 终端回显 `client_input` 时加在行首的前缀（为空则不加）；不参与发送解析。 |
| `noparser` | `/` | 输入以此前缀开头时去掉首字符再发送（如 `/look` 发送 `look`）；不进入命令 / 别名解析。 |
| `seperator` | `;` | 命令分隔符。 |
| `appcmdflag` | `#` | 判定“不计入上次命令（`#repeat`）”的输入前缀；与嵌入命令的 `#` 前缀保持一致即可。 |
| `var_eval` | `@` | 变量求值前缀。 |
| `interval` | `10` | 数据推送间隔（毫秒）。 |
| `auto_connect` | `true` | 启动后是否自动连接上次会话。 |
| `auto_reconnect` | `false` | 断线后是否自动重连。 |
| `reconnect_wait` | `15` | 自动重连等待时长（秒）。 |
| `var_autosave` | `true` | 变量是否自动保存。 |
| `var_autoload` | `true` | 启动时是否自动加载变量。 |
| `trace_watchers` | `true` | 条件命中（watcher）是否写入 Trace（占用 seq/环形缓冲，可补发重放）。 |
| `history_records` | `500` | 命令历史保留条数（实际容量 = `max(9, 本值)`）。 |
| `history_popup_records` | `20` | 历史弹窗一次显示的条数。 |
| `refresh_interval` | `100` | 状态窗口刷新推送周期（毫秒），0 = 关闭。 |
| `status_display` | `1` | 状态窗口显示位置：`0` = 不显示，`1` = 终端下方（默认），`2` = 终端右侧。 |
| `frontend` | （见下） | 前端界面配置。 |

### 11.1 `client.frontend`

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `right_panels` | 基线 2 项（`system` / `chat`）；模型默认 `[]` | 右侧面板配置列表（整体增删改），每项含 `id`、`title`。 |
| `pad` | （见下） | 方向 Pad 显示配置。 |
| `completion` | （见下） | 补全策略默认值。 |
| `keys` | （见下） | 键盘按键绑定配置。 |

`frontend.pad`：

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `enabled` | 模型默认 `false`，基线生效 `true` | 是否显示方向 Pad。 |
| `max_size` | `160` | 最大外圆直径（px）。 |
| `right_gap` | `12` | 距终端右边界距离（px）。 |
| `bottom_gap` | `8` | 距状态栏上边界距离（px）。 |

`frontend.completion`：

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `auto_show` | `true` | 是否自动弹出候选面板。 |
| `digit_select` | `true` | 数字键 1-9 是否用于选择候选（关闭则数字正常输入）。 |
| `include_history` | `true` | 补全时是否并入历史前缀匹配。 |

`frontend.keys`：

- `bindings`：静态按键绑定列表，每项字段：
  - `keys`：按键组合，如 `F2` / `Shift+F3` / `Ctrl+F5` / `Alt+Numpad8` / `Mod+F12`
    （F 键里 `F1` / `F3` / `F5` / `F6` / `F7` / `F10` / `F11` / `F12` 是浏览器保留键，绑上去会被禁用并提示）
  - `command`：命中后发送的命令文本
  - `enabled`：是否启用（默认 `true`）
  - `repeat`：长按是否连发（默认 `false`，只响应首次按下）
  - `note`：备注（可选）
- `pad_numpad`：小键盘 → 方向 Pad 动态映射：
  - `enabled`（模型默认 `false`，基线生效 `true`）：开启后小键盘数字区（`Numpad0`–`Numpad9` × 修饰键）归方向盘映射，同键静态绑定会被禁用；关闭则释放小键盘可用于其他绑定。
  - `hub`（默认 `true`）：`Numpad5` / `Numpad0` 是否映射轮毂（`u` / `d`）。

示例：

```yaml
terminal:
  echo_input: false
  scroll_mode: split
  show_trigger_marks: true
  padding:
    left: 4
    right: 4
    top: 0
    bottom: 0

client:
  seperator: ";"
  appcmdflag: "#"
  status_display: 1
  frontend:
    pad:
      enabled: true
    keys:
      bindings:
        - keys: "F2"
          command: "look"
          enabled: true
          repeat: false
          note: "看周围"
```

## 12. `network`（网络/出口配置）

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `multiport` | `false` | 是否支持多出口选择。关闭时世界菜单不展开本地地址/代理三级项（但创建会话弹窗与后端 API 仍可选出口）。 |
| `ipv6` | `false` | 自动探测出口地址时是否并入 IPv6。 |
| `local_addr` | `auto` | 出口地址来源：`auto` = 自动探测，`preset` = 使用预设列表。 |
| `ip_list` | `[]` | 预设出口地址列表（`local_addr=preset` 时生效）。 |
| `proxy` | `false` | 是否显示代理服务器分组。 |
| `proxies` | `{}` | 代理预设字典：键 = 显示名，值 = 代理地址（如 `socks5://...`）。 |

示例：

```yaml
network:
  multiport: true
  local_addr: preset
  ip_list:
    - "192.168.1.10"
  proxy: true
  proxies:
    本地socks5: "socks5://127.0.0.1:1080"
```

## 13. `default`（新建会话默认参数）

`default` 的结构与 `sessions` 中单个会话项相同（`MudServerSettings`），用于作为新建会话的初始默认值。字段说明见第 8 节。

```{note}
`default` 段**只读**：不在 `/config` 配置页的 schema 中出现，对 `default.*` 的写入 / 删除会返回错误码 `23503`（配置项只读）。
需要修改时请直接手工编辑 `pymud.yaml`（或对应格式）后重启服务。
```

## 14. `persistence`（会话数据持久化）

控制每个会话的 SQLite 持久化（TraceHistory 与变量）。**L1 配置：下次会话创建时生效**。

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `enabled` | `true` | 持久化总开关（关 = 不建库、不写库）。 |
| `dir` | `save` | 会话库根目录；相对路径相对 `fastapi.files_root_dir`（启动目录命中用户配置时为启动目录，否则为 `userscripts_dir()`），也可写绝对路径。所有持久化均写入该目录下的会话 SQLite 库（不再生成 `.mud`）。 |
| `trace_enabled` | `false` | 是否把 TraceHistory 内容落库。 |
| `store_display` | `false` | 是否保留 `ServerText.display`（默认裁掉，由 raw 重算）。 |
| `exclude_kinds` | `["telnet_command"]` | 不落库的 Trace 载荷 kind 列表。 |
| `redact_secrets` | `true` | ClientInput 文本中出现登录密码时替换为 `***`。 |
| `variables_enabled` | `true` | 是否把会话变量快照落库（作为主存储）。 |
| `variables_changelog` | `false` | 是否记录变量变更日志（`var_changes` 表）。 |
| `variables_exclude` | `[]` | 不落库的变量名通配黑名单（如 `*password*`）。 |
| `queue_size` | `10000` | 写入队列容量（满则丢弃新事件并计数，不阻塞）。 |
| `flush_interval` | `1.0` | 后台批量刷盘间隔（秒）。 |
| `batch_size` | `500` | 单批写入条数上限。 |
| `max_rows` | `200000` | `traces` 表行数上限（0 = 不限制），超出删最旧。 |
| `retention_days` | `30` | `traces` / `var_changes` / `logger_logs` 保留天数（0 = 不清理）。 |
| `max_bytes` | `268435456` (256MB) | 会话库文件字节上限（0 = 不限制），超出删最旧并 VACUUM。 |
| `prune_interval` | `60` | 清理检查间隔（秒）。 |

## 15. `update`（版本更新检查）

只探查 PyPI、不执行自动更新；字段见 [配置字段速查 §12](../reference/settings-schema.md)。

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `enabled` | `true` | 是否允许前端「关于」面板检查 PyPI 更新。 |
| `pypi_url` | `https://pypi.org/pypi/pymud/json` | PyPI JSON API 地址（可配置镜像）。 |
| `timeout` | `5.0` | 请求超时秒数。 |
| `include_prerelease` | `false` | 稳定版是否也把预发布版本视为可用更新；当前为预发布/dev 时始终纳入预发布。 |

## 16. `memory`（内存监控）

进程级 `tracemalloc` 内存监控，用于排查 pymud 本体与自定义脚本的内存泄漏。**默认关闭**，改动需重启服务生效。

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `enabled` | `false` | 启动时是否开启内存监控；命令行 `pymud -m` / `--memory` 会在本次启动强制开启并覆盖本项。 |
| `frames` | `10` | tracemalloc 追踪栈帧深度（正整数）；越大越能定位调用链，性能开销也越高。 |

运行期可随时用 `#mem on` / `#mem off` 开关，不影响配置。完整命令表与泄漏排查流程见 [内存监控调试](../memory-monitor.md)。

## 17. 修改配置的方式

- **推荐**：Web 界面 `/config` 配置页（按字段编辑，保存即写入用户配置文件）。页面用法见 [配置页](../ui/config-page.md)。
- **手工编辑**：直接修改启动目录下的 `pymud.yaml`（或对应格式文件），然后重启服务/重建会话使其生效。
- **敏感字段**（如 `jwt_secret`、`service_tokens`、角色密码）不会回显明文；留空保存表示“不修改”。
- **完整字段速查**（每字段的默认值与生效时机）：见 [配置字段速查](../reference/settings-schema.md)。
