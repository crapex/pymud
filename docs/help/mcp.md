# MCP 接口

> 面向希望让外部 AI 助手 / 自动化客户端接入 PyMUD 的用户：说明如何安装、启用与鉴权 MCP 接口，以及可用的工具、资源和提示词。
> 适用版本：api_version 0.49.0 · 自 0.27 起

## 1. 功能概述

PyMUD 后端提供标准 **MCP（Model Context Protocol）** 接口，供支持 MCP 的外部客户端读取会话、检索历史、发送命令和管理脚本对象。

- **传输**：只支持 **Streamable HTTP**，默认端点为 `http://<host>:<port>/mcp`（路径由 `mcp.path` 配置，改后需重启）；**不提供 stdio 桥接**。
- **功能默认关闭**：`config/default.yaml` 中 `mcp.enabled: false`；未开启时不挂载 `/mcp`。
- **依赖为可选 extra**：`mcp` Python 包不在默认依赖中，需要显式安装额外组；未安装时默认启动不受影响，且不会导入 `mcp` 包。
- **默认只读**：`mcp.read_only: true` 时只开放只读工具；写类 / 管理类工具需要显式关闭只读并配置白名单。

> MCP 接口与前端、REST、WebSocket 共用同一套会话与配置；它只是把已有后端能力以 MCP 协议暴露出来，不另起一套会话状态。

## 2. 安装与启用

### 2.1 安装可选依赖

```bash
# pip
pip install "pymud[mcp]"

# uv（推荐）
uv add "pymud[mcp]"        # 或在项目内：uv sync --extra mcp
```

开发主仓库中运行 MCP 测试：

```bash
uv sync --extra dev --extra mcp
uv run pytest -q
```

`mcp` 依赖有 Python 版本要求：Python 3.11+ 使用 mcp 2.4.x；Python 3.10 使用 mcp 2.3.x。MCP 接口按 SDK 2.x 编写（`MCPServer`）。

### 2.2 配置示例

在启动目录的 `pymud.yaml`（或 `pymud.yml` / `pymud.cfg` / `pymud.json`）中增加 `mcp:` 段：

```yaml
mcp:
  enabled: true                  # 默认 false；开启才挂载 /mcp（改后需重启）
  path: /mcp                     # Streamable HTTP 端点路径
  read_only: true                # 默认只读：拦截全部写类 / 管理类工具
  allow_write_tools: []          # 非只读模式的工具白名单；["*"] = 全部允许
  denied_patterns: []            # 命令黑名单正则（作用于 send_command / send_and_wait）
  auth: [jwt, service_token]     # 允许的鉴权通道
  max_output_chars: 20000        # 单次返回 / 读取的字符上限
  audit_log: true                # 记录 MCP 工具调用审计日志
  wait_timeout_seconds: 10.0     # send_and_wait 默认超时（秒）
  wait_quiet_ms: 200             # send_and_wait 默认静默判定（毫秒）
```

如果设置了 `mcp.enabled: true` 但没有安装可选依赖，启动会直接报错并提示安装命令（而不是静默关闭端点）。

## 3. 鉴权

MCP 端点使用独立的 HTTP 鉴权，支持两种凭据通道（由 `mcp.auth` 控制，默认两者都允许）：

| 通道 | 请求头 | 说明 |
|---|---|---|
| 用户令牌 | `Authorization: Bearer <access_token>` | 用 `/api/v1/auth/login` 登录后获得的 access token；与 REST / WS 使用同一套 JWT |
| 服务令牌 | `X-Service-Token: <token>` | 机器凭据；配置在 `fastapi.service_tokens`（可由环境变量 `APP_SERVICE_TOKENS` 注入，支持多值轮换） |

鉴权失败返回 HTTP `401`，JSON 体含业务码，并附带 `WWW-Authenticate: Bearer`：

| 业务码 | 含义 |
|---|---|
| `10202` | 缺少访问令牌 |
| `10203` | 访问令牌已过期 |
| `10204` | 访问令牌无效（或对应用户不存在） |
| `10206` | 服务令牌缺失 / 无效 / 未配置 |

只允许服务令牌时可将配置收窄为 `mcp.auth: [service_token]`；只允许 JWT 时改为 `mcp.auth: [jwt]`。

## 4. 安全默认与权限控制

建议保持默认的只读模式；需要写入能力时再按最小权限放开：

1. **只读开关**：`read_only: true` 时所有写类 / 管理类工具返回 `10205`（`reason: "read_only"`），不会产生副作用。
2. **工具白名单**：`read_only: false` 时，只有列入 `allow_write_tools` 的工具才可调用（`"*"` 表示全部允许）；否则返回 `10205`（`reason: "tool_not_allowed"`）。
3. **命令黑名单**：`denied_patterns` 是正则表达式列表；`send_command` / `send_and_wait` 的文本命中任意一条即返回 `10205`（`reason: "denied_pattern"`）且不发送。例如阻止退出类命令：

   ```yaml
   mcp:
     enabled: true
     read_only: false
     allow_write_tools: ["send_command", "send_and_wait"]
     denied_patterns: ["^#exit", "^#close", "^#shutdown"]
   ```

4. **审计日志**：`audit_log: true` 时每次工具调用以 JSON 行写入 logger `pymud.mcp.audit`（记录调用者类型 / 主体、工具名与参数）。**写类 / 管理类工具审计写入失败时 fail-closed**（返回 `10803` 且不执行）；只读工具 fail-open（记录告警但仍返回结果）。

## 5. 客户端连接

在支持 Streamable HTTP 的 MCP 客户端中配置：

- **URL**：`http://<host>:<port>/mcp`（生产环境建议经 HTTPS 反向代理）
- **请求头**：`Authorization: Bearer <access_token>` 或 `X-Service-Token: <token>`

可用下面的请求验证端点是否可用（`access_token` 请替换为实际值）：

```bash
curl -sS http://127.0.0.1:8000/mcp \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"demo","version":"1.0"}}}'
```

协议版本由客户端与 pyMUD 使用的 MCP SDK 协商；当前 SDK 2.x 支持 `2024-11-05` 至 `2026-07-28` 的协议版本（最新为 `2026-07-28`）。MCP 客户端会话建立后会返回 `Mcp-Session-Id`，后续请求需按客户端 SDK 自动携带。

> PyMUD 不提供 stdio 命令行桥接；只支持 Streamable HTTP 的客户端可直接连接；仅支持 stdio 的客户端需要自行用代理工具转换。

## 6. 能力清单

### 6.1 资源（Resources）

资源是只读 URI，客户端可通过 `resources/read` 读取：

| URI | 内容 |
|---|---|
| `pymud://sessions` | 会话列表与连接状态 |
| `pymud://config` | 当前生效配置（密钥、服务令牌、角色密码等已脱敏为 `null`） |
| `pymud://session/{name}/output` | 指定会话最近输出（纯文本，已去除 ANSI 转义） |
| `pymud://session/{name}/status` | 指定会话的连接状态、状态面板与概览快照 |
| `pymud://session/{name}/scripts` | 指定会话已加载的脚本模块清单 |
| `pymud://help/{topic}` / `pymud://help/{+topic}` | 内置帮助文档 Markdown 片段（多级路径用 `{+topic}`，如 `scripting/execution-api`） |

### 6.2 工具（Tools）

**只读工具（P0，不受 `read_only` / 白名单限制）**

| 工具 | 说明 |
|---|---|
| `list_sessions()` | 列出全部会话、连接状态、时长等 |
| `get_session_status(name)` | 读取会话状态面板与概览快照 |
| `read_session_output(name, since_seq?, lines?, max_chars?)` | 读取会话输出（已去 ANSI）；`since_seq` 与 `lines` 不可同时指定；超长时 `truncated: true` |
| `search_session_events(name, q?, kinds?, since?, until?, q_mode?, limit?, offset?, order?)` | 在会话持久化库中检索事件（时间用 ISO8601；`q_mode` 为 `raw` / `text`） |
| `list_session_objects(name, kind?)` | 列出对象清单；`kind` 可取 `trigger` / `alias` / `command` / `timer` / `watcher` / `gmcp` |
| `list_scripts(name)` | 列出会话已加载脚本模块 |
| `get_config()` | 读取当前生效配置（已脱敏） |

**写类工具（P1，需要 `read_only: false` 且命中白名单）**

| 工具 | 说明 |
|---|---|
| `send_command(name, text)` | 向会话发送 MUD 命令（先记录命令历史，再按正常解析执行；`source="mcp"`） |
| `send_and_wait(name, text, quiet_ms?, timeout_seconds?, max_chars?)` | 发送命令并等待服务端新增输出静默后返回（排除命令自身回显）；超时返回 `23702` |
| `connect_session(name, local_addr?, proxy?)` | 启动会话的 MUD 连接（异步调度，不阻塞等待握手） |
| `disconnect_session(name)` | 断开连接（未连接时幂等成功） |
| `create_session(name, host, port, encoding?, encoding_errors?, address_index?, local_addr?, proxy?)` | 创建新会话；会话名重复返回 `23101` |
| `close_session(name)` | 关闭并移除会话 |
| `reload_script(name, script_name)` | 重载指定脚本模块（模块未加载返回 `23704`） |
| `unload_script(name, script_name)` | 卸载指定脚本模块 |

**管理类工具（P2，需要 `read_only: false` 且命中白名单）**

| 工具 | 说明 |
|---|---|
| `add_trigger(name, patterns, code, id?, group?, enabled?, priority?)` | 添加简单触发器 |
| `remove_trigger(name, id)` | 移除触发器 |
| `add_alias(name, patterns, code, id?, group?, enabled?, priority?)` | 添加简单别名 |
| `remove_alias(name, id)` | 移除别名 |
| `broadcast(name, panel, text)` | 以会话名义向右侧面板广播消息 |
| `set_variable(name, key, value)` | 设置会话变量 |
| `set_config(path, value)` | 按点号路径写入一个配置项（遵循配置页的校验与落盘规则） |

### 6.3 提示词（Prompts）

| 提示词 | 说明 |
|---|---|
| `analyze_session_output(session_name?, focus?)` | 注入指定会话最近输出，引导分析状态与下一步操作 |
| `write_pymud_script(topic?)` | 注入对应帮助文档片段作为脚本编写上下文（默认 `scripting/execution-api`） |
| `debug_trigger(pattern, sample)` | 根据匹配模式和样例文本辅助调试触发器 / 正则 |

## 7. 返回格式与错误处理

- **成功**：`CallToolResult.isError = false`，`structuredContent` 含 `code: 0` 与结构化结果；文本内容同时给出可读文本或 JSON。
- **失败**：`isError = true`，`structuredContent` 含 `code`（5 位业务码）、`message` 与可选的 `reason` / `detail`；文本内容以 `[code] message` 开头。
- **协议层错误**：未知方法 / 参数校验失败等由 MCP（JSON-RPC）协议层返回负码，不占业务码位。
- 输出截断不是错误：返回 `code: 0` 且 `truncated: true`；调大 `max_output_chars` 或使用 `since_seq` 增量读取。

常见业务码速查：

| 业务码 | 含义 |
|---|---|
| `10001` | 工具参数非法 |
| `10008` | 参数组合非法（如 `since_seq` 与 `lines` 同时指定） |
| `10205` | 权限不足：只读模式 / 不在白名单 / 命中命令黑名单 |
| `10803` | 审计日志写入失败（写类工具拒绝执行） |
| `10901` | 工具内部未预期错误 |
| `23101` / `23102` | 会话名已存在 / 会话不存在 |
| `23104` / `23105` | 会话创建失败 / 会话参数非法 |
| `23702` / `23703` | `send_and_wait` 超时 / 命令执行失败 |
| `23704` | 脚本重载 / 卸载失败 |
| `23801` / `23803` | 持久化查询参数非法 / 会话库不可读 |

完整错误码说明见 [错误码速查](reference/error-codes.md)。

## 8. 常见问题

- **启动提示未安装 mcp**：已设置 `mcp.enabled: true`，但仍使用默认安装；执行 `pip install "pymud[mcp]"` 或 `uv sync --extra mcp` 后重启。
- **`/mcp` 返回 404 / 落到前端页面**：确认 `mcp.enabled: true` 且已重启；未开启时端点不挂载。
- **401 / 10202 / 10206**：检查请求头是否带了有效的 access token 或已配置的服务令牌；确认 `mcp.auth` 包含对应通道。
- **工具返回 10205**：默认 `read_only: true` 会拦截全部写类 / 管理类工具；或该工具不在 `allow_write_tools` 白名单；若为 `denied_pattern`，检查命令是否命中 `denied_patterns`。
- **想只读给 AI 看，不允许操作**：保持默认 `enabled: true` + `read_only: true` 即可；只读工具与资源不受影响。
- **关于面板的依赖清单**：MCP 依赖显示在「可选依赖」分组；未安装 `pymud[mcp]` 时版本与许可证显示占位值（未知 / 未声明），不影响其它功能。
