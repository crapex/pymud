# 破坏性变更与行为变化

> 按 `api_version` 汇总对外可见的不兼容变更与默认行为变化（v0.3.1 → v0.47.0）。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

| 类别 | 内容 |
|---|---|
| 总原则 | 版本双轨、变更级别、错误码一次性迁移 |
| 破坏性变更 | 需要改脚本 / 改配置 / 改调用方才能恢复原行为的变更 |
| 行为变化 | 默认值、显示或交互改变，但无需改代码 |
| 旧写法 → 新写法 | 常用迁移动作汇总 |

> 包版本（`pyproject.toml`）与 API 版本（`config/default.yaml` 的 `fastapi.api_version`）各自管理；开发中的包版本形如 `0.27.dev+N`。

## 2. 破坏性变更（需迁移）

| 版本 | 变更 | 影响 | 迁移动作 |
|---|---|---|---|
| 错误码迁移（一次性） | 错误码整体迁到 16 位 5 位 `LAMSS` 结构，**不保留新旧双码并存** | 依赖旧 `code` 的脚本 / 客户端判断失效 | 对照 [错误码速查](../reference/error-codes.md) 第 9 节替换判断；`10038` → `23503` 等 |
| v0.19.0 | `#session` / `#connect` 的 `>>#N` 地址索引改为 **1 基**（`#1` = 第一个本地 IP 预设，`#0` = 不指定出口） | 原 0 基写法选错出口 | 把 `>>#0`（原第一个）改 `>>#1`，依此类推；想不指定出口用 `>>#0` |
| v0.16.0 | `GET /api/v1/session/{name}/scripts` 返回值由 JSON 字符串修正为**字符串数组** | 按字符串解析的调用方失败 | 改为按数组处理 |
| v0.5.0 | `GET /preset/iplist` 响应形状改为 `{ip_list, proxy_list}`（v0.19.0 再增加 `multiport`） | 按旧数组形状解析失败 | 按 `{ip_list, proxy_list, multiport}` 解析 |
| v0.11.0 | `terminal.split_ratio` 语义改写为「上半屏（历史窗）占终端区域的比例」 | 旧值含义不同（原「终端与状态栏分割比」，无消费方） | 重新按新语义设定（默认 `0.5`） |
| v0.8.0 | 配置页 schema：元组型值按位置拆开；`default` 段移出 schema；`default.*` 写入 / 删除一律只读（`23503`） | 依赖旧 schema 形状或写入 `default` 的客户端失败 | 按新 schema 渲染；改默认参数改用新建会话初始值 / 配置项 |
| v0.21.0 | 基线 `client.frontend.keys.pad_numpad.enabled=true`：小键盘数字区归方向 Pad 映射，同键静态绑定被禁用 | 原来用数字区做别的绑定的用户行为改变 | 把小键盘键位改到 `bindings` 前先将 `pad_numpad.enabled` 设为 `false`；或关闭方向 Pad 映射 |
| v0.30.0 | 移除 `client.beautify`（宽度替换恒开）与 `styles.blink_style`（触发器预览改用 CSS 闪烁）；新增 `client.split_anchor_policy` | 旧配置中的这两个键被忽略，不再改变外观 | 从配置中移除这两个旧键；如需调整分屏锚点用新的 `client.split_anchor_policy` |

## 3. 行为变化（无需改代码，但默认表现不同）

| 版本 | 变化 | 用户可见影响 |
|---|---|---|
| v0.4.0 | Trace 新增 `watcher_fired`（条件命中写入 Trace）；`client.trace_watchers` 默认**开** | 条件命中会占 `seq`、进回放历史、原样记录变量值；可在配置中关闭 |
| v0.5.0 | 世界菜单四级化，新增预设服务器入口 | 菜单层级与操作路径变化 |
| v0.6.0 | 新增 `terminal.gmcp_info`（默认开） | 终端默认显示后端推送的 GMCP 数据，可在「视图 → 显示」关闭 |
| v0.7.0 | 配置写入改为**落盘**（写回启动目录用户配置文件）；新增下行帧 `mud.app.config.reload`（帧数 14 → 15） | 配置修改持久化并广播；仍兼容旧客户端的未知帧忽略 |
| v0.10.0 | `language` 改为动态枚举；`appinfo` 移出配置页 schema，改由「关于」面板展示 | 界面语言下拉项来自后端语言清单；应用信息在「关于」面板查看 |
| v0.11.0 | 新增 `terminal.scroll_mode`（`continuous` / `split`）与 `terminal.buffer_lines` 进 schema | 可在配置页 / 视图切换分屏滚动 |
| v0.12.0 | `/events` 端点由 501 桩实装；新增 `persistence.*` 配置段与 `#persist` | 会话事件可回查；会话库默认开启（`enabled=true`，`trace_enabled=false`） |
| v0.13.0 | `/events` 支持 `q` + `q_mode` 检索；kind 白名单加入 `connection_opened` / `connection_closed`；新增导出与历史会话库列表；前端新增 `/replay` | 回放页可全库检索、导出事件 |
| v0.15.0 | 回放页新增会话库管理（删除筛选结果 / 清空 / 回收空间）；回放入口移至「系统」菜单 | 回放页可管理库体积；入口位置变化 |
| v0.15.1 | 静态资源 MIME 兜底：按扩展名强制 `Content-Type` | 修复 Windows 下 `.js` 判成 `text/plain` 导致页面黑屏 |
| v0.16.0 | 新增 `DELETE /api/v1/session/{name}`；前端识别 `app_control` 事件（`#clear` 清屏生效） | 可关闭会话；清屏命令真正生效 |
| v0.17.0 | 协议层实现 MCCP2 / MCCP3 压缩 | 服务器开启压缩时自动协商 |
| v0.17.1 | 修复 MXP 三个缺陷（能力声明对齐、`<SUPPORT>` 行首识别、链接段内复位不再降级） | MXP 链接与握手行为更正确 |
| v0.18.0 | MSDP / MSSP 数据接入 Trace 与前端显示；新增 `terminal.msdp_info` / `terminal.mssp_info`（默认开） | 终端与回放页显示 MSDP / MSSP，可在「视图 → 显示」关闭 |
| v0.18.1 | 回放页翻页改进；触发标记改为行内 3 格标记槽；已载入窗口上限 5000 条 | 回放触发标记随行滚动并可悬停查看详情；复制文本剔除标记槽 |
| v0.19.0 | 新增 `network.multiport`（默认 `false`）：关闭时世界菜单不展开「本地地址 / 代理服务器」三级项 | 世界菜单出口项默认隐藏；「创建新会话…」弹窗与 `#session` 仍可选出口 |
| v0.19.0 | 配置页「新增一项」允许留空（留空字段不写配置；`host` / `port` 必填）；`styles.*` ANSI 字段改颜色选择器 | 新增会话服务器时字段可暂不填（除地址端口） |
| v0.20.0 | 新增 `terminal.theme` / `terminal.theme_custom` / `styles.blink_style`；主题端点 `GET /api/v1/pymud/styles/themes`；「视图 → 主题」子菜单；BLINK 文本按配置改写为斜体 / 双下划线等 | 终端配色可切换（服务端全局共享所有客户端）；BLINK 文本不再闪烁 |
| v0.20.1 | 修复主题预设前景/背景被默认值覆盖、BLINK 修改后实时终端不重绘、切换主题闪屏 | 浅色主题正常、切换即时可见 |
| v0.21.0 | 新增 `client.frontend.keys`（`bindings` + `pad_numpad`）；补全数字选择改为**只认主键盘数字** | 可按 F 键 / 小键盘绑定命令；候选面板不再响应小键盘数字 |
| v0.21.1 | 持久化根目录默认值 `persistence.dir` 由 `sessions` 改为 `save`；默认按键绑定由 `F12` 改为 `F2`（F12 属浏览器保留键）；`#message` 弹窗在前后端分离后**暂未实现**（原会调用不存在的方法而报错） | 会话库默认落在 `save/<会话名>/session.db`（后续已扁平化为 `save/<会话名>.db` 并自动迁移）；查看帮助的默认按键为 `F2`；`#message` 不再弹窗（改用 `session.broadcast(...)` 推送右侧面板） |
| v0.32.0 | **终端配置归并**：新增顶层 `terminal` 段（`TerminalSettings`），原顶层 `styles` 段删除；原 `client.*` / `client.frontend.*` 中属于终端本身的字段全部迁入 `terminal.*`；ANSI 样式键改为小写 snake_case（`info_style` / `warn_style` / `err_style` / `cmd_style` / `clr_style`）；删除 `client.lazy_mode` / `client.cursor` / `client.remain_last_input` / `client.encoding_errors` / `client.status_divider` / `client.status_width` / `client.status_height` / `client.frontend.overview_panel` / `client.frontend.refresh_interval` / `styles.custom`；`client.status_display` 保留并接入前端：`0`=不显示、`1`=终端下方（默认）、`2`=终端右侧 | 旧 `styles.*` 与迁移字段的旧 `client.*` 路径不再兼容（需按新路径改 `pymud.yaml`）；`GET /api/v1/session/{name}/params` 新增 `terminal` 段 |
| 0.27 版（包版本） | 项目授权自 GPL-3.0-or-later 变更为 **MIT License**（0.27 之前版本仍为 GPL-3.0-or-later） | 再分发时遵循 MIT 与 `THIRD_PARTY_NOTICES.md`；已按旧版本授权取得的副本不受影响 |
| v0.33.0 | 移除 `client.frontend.theme`（前端样式随终端主题一并调整，不再保留独立的前端主题配置） | 旧配置中的 `client.frontend.theme` 会被忽略；前端界面配色统一走终端主题（`terminal.theme` 及其自定义色板 / 亮暗档位） |
| v0.34.0 | 新增 WS 上行帧 `mud.session.clipboard.copy`（单帧文本按 UTF-8 限 64 KiB，超限按非法帧拒绝 `10501`）；变量变更日志排除 `%line` / `%raw` / `%copy` | 前端复制成功会上报并写入会话系统变量 `%copy`；三个系统变量不再写 `var_changes` 变更日志 |
| v0.35.0 | 用户偏好支持设备级隔离：可选请求头 `X-Pymud-Client-Id`（8–64 位）存在时读写 `device_prefs`，缺失时维持用户级 `user_prefs`；非法设备标识返回错误码 `23206` | 布局、编辑器与 SQLite 列宽按浏览器设备隔离；旧全局 `ui.layout` 不再读取、也不自动复制到新设备 |
| v0.42.0 | 恢复 `#message` / `#mess` 全局模态提示（WS 下行帧 `mud.app.message.show`）：向所有在线前端广播、非阻塞，不写终端 / TraceHistory / 持久化；无在线前端时不缓存、不补发 | 旧脚本可继续使用 `#message` / `#mess`；需要可回看的面板消息仍用 `session.broadcast(...)` |
| v0.45.0 | 全局下行 WS 帧 `mud.app.resource.usage` 新增必填字段 `ws_client_count`（活跃 WS 客户端连接数）；底部状态栏在 CPU 前新增连接数图标与数字（缺失显示 `-`） | 状态栏多一项连接数指标；仍每 5 秒随采样刷新 |
| v0.46.0 | 状态面板协议升到 `version = 2`：新增 `panel` 分栏容器、span/panel 两级背景 token、ANSI 16 色背景；`version` 缺失或 `< 2` 的前端载荷整条丢弃 | 使用旧 `version: 1` 载荷的客户端需升级；脚本可选用 `panel` 与 `background` 新能力，原有控件布局无需改动 |

## 4. 常用迁移动作速查

| 遇到什么 | 怎么改 |
|---|---|
| 旧脚本判断旧错误码 | 按 [错误码速查](../reference/error-codes.md) 第 9 节映射到 5 位码 |
| 脚本依赖旧类名 / 旧设置写法 | 见 [从旧版迁移](from-0.22.md) 第 4 节 |
| `#session >>#0` 选出口 | 改为 `>>#1`（1 基）；`>>#0` 表示不指定出口 |
| 接口解析 `GET /preset/iplist` 返回值 | 按 `{ip_list, proxy_list, multiport}` 对象解析 |
| 小键盘想保留原用途 | 配置页把 `client.frontend.keys.pad_numpad.enabled` 设为 `false` |
| 不想让条件命中写进回放 / 历史 | 将 `client.trace_watchers` 设为 `false`（前端调试行另由 `terminal.watcher_debug` 控制） |
| 不想看到 GMCP / MSDP / MSSP 数据 | 分别关闭 `terminal.gmcp_info` / `terminal.msdp_info` / `terminal.mssp_info` |
| 回放页找不到入口 | 入口已移至「系统」菜单 |

## 5. 待补充（需实测 / 核对）

- 各版本升级后旧浏览器缓存的自动失效策略需实测（静态资源带 hash 时的缓存行为）。
- v0.5.0 之前世界菜单旧层级截图与新层级对照需补充（面向旧版用户说明路径变化）。
- `mud.app.config.reload` 帧在旧版本前端上的兼容表现需实测确认。
