# 常见问题（FAQ）

> 按现象查原因与解决步骤：启动、账号、会话、配置、存档、脚本、回放与日志。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

| 分类 | 典型问题 |
|---|---|
| 安装与启动 | 端口占用、页面黑屏、启动目录、后台服务 |
| 账号与登录 | 默认账号、忘记密码、关闭注册、登录态 |
| 会话与连接 | 关浏览器会不会断、重启后的会话、多设备、反向代理 |
| 配置 | 配置文件位置、生效时机、改端口、主题、小键盘 |
| 变量与存档 | 变量怎么保存恢复、旧存档、会话库在哪、回放为空 |
| 脚本与触发 | 脚本不生效、触发器不匹配、别名不生效、`#message` |
| 回放与日志 | 回放没有内容、日志页为空、删除后能否恢复 |

## 2. 安装与启动

| 问题 | 回答 |
|---|---|
| 启动时提示端口被占用？ | 当前启动失败通常由 Uvicorn 抛异常 / 启动日志体现（`33103` / `10703` 为预留登记码，当前未实际发射）。停掉占用端口的进程，或在配置 / 配置页修改 `fastapi.port`（改后需重启），或先用「服务端日志」确认是否有旧进程仍在运行 |
| 浏览器打开是黑屏 / 白屏？ | 新版已修复 Windows 下 `.js` 被识别为 `text/plain` 导致页面黑屏的缺陷（按扩展名强制 `Content-Type`）。仍出现时：清浏览器缓存后重试；确认用的是最新版本；若经反向代理，检查是否被代理改写了 `Content-Type` |
| 启动目录是什么？ | PyMUD 运行时的基准目录（`-s <目录>` 指定，默认当前目录），配置与脚本查找以此为基准；`app.db` 与会话库位于 `fastapi.files_root_dir`——启动目录命中用户配置文件时就是启动目录，否则落到程序侧 `userscripts_dir()`，见 [安装与启动](getting-started/install-and-run.md) |
| 如何后台常驻 / 注册为系统服务？ | 使用 `pymud service` 子命令（`install` / `list` / `status` / `enable` / `disable` / `start` / `stop` / `restart` / `uninstall`），支持 systemd（Linux）与 launchd（macOS） |
| 启动日志在哪？ | 系统日志按配置写入 `fastapi.db_url` 指向的 `app.db`（默认随 `fastapi.files_root_dir`），可在 `/replay?src=logs` 服务端日志来源查看；`-l/--logfile` 当前仅解析参数、不生效 |
| 为什么会话库 / 存档目录不同？ | 会话库根目录由 `persistence.dir` 决定（当前默认 `save`），相对 `fastapi.files_root_dir`（启动目录命中用户配置时为启动目录，否则为 `userscripts_dir()`）；所有持久化统一在会话 SQLite 库中，见 [配置（pymud.yaml）](getting-started/settings.md) |

## 3. 账号与登录

| 问题 | 回答 |
|---|---|
| 默认管理员账号是什么？ | 用户名 `admin`，密码 `admin123`（首次启动自动创建，受 `fastapi.create_default_admin` 控制）。登录后请立即改密，见 [首次登录](getting-started/first-login.md) |
| 在哪里改用户名 / 密码？ | 主界面菜单「系统 → 修改用户名/密码」；该入口仅对默认账号生效 |
| 忘记密码怎么办？ | 没有命令行重置用户密码的接口：停服后删除 `fastapi.files_root_dir` 下的 `app.db`（通常为启动目录，未命中用户配置时在 `userscripts_dir()`；会丢失账号 / 日志等活动数据）重启可重新生成 `admin/admin123`；或用其它仍可登录的账号 / 临时开启注册建号 |
| 如何关闭自助注册？ | 配置 `fastapi.register_enabled=false` 并重启服务 |
| 刷新页面要重新登录吗？ | 通常不用：refresh 令牌保存在浏览器 `localStorage`，未过期时自动续期；access 令牌只在内存中 |
| 修改 `fastapi.jwt_secret` 会怎样？ | 所有已签发令牌立即失效，全部设备需要重新登录 |
| 退出登录后令牌立即失效吗？ | 退出登录只清除本地令牌，不主动吊销服务端 refresh 记录，该记录保留到自然过期 |
| 多设备的登录态共享吗？ | 不共享：每个浏览器各自保存登录态与令牌；但会话事件广播与配置是服务端全局共享的 |

## 4. 会话与连接

| 问题 | 回答 |
|---|---|
| 关闭浏览器会断开 MUD 连接吗？ | 不会。会话运行在后端进程中，关闭浏览器只是断开前端订阅；重新打开或换设备仍能看到同一批会话。真正结束会话用「关闭会话」或 `#close` |
| 重启后端后会话还在吗？ | 进程重启**不会自动重建会话 / 重连**；需要在界面重新创建会话（或由脚本自动加载逻辑触发）。变量快照与 Trace 仍保存在会话库中，重建同名会话后可恢复变量 |
| 多台设备 / 多个浏览器能同时用吗？ | 可以。同一会话的事件广播给所有订阅连接；配置为服务端全局共享（如主题、按键绑定） |
| 如何从外网 / 反向代理访问？ | 反代必须透传 WebSocket：`proxy_http_version 1.1`、`Upgrade` / `Connection: upgrade` 头、足够长的读超时（心跳间隔 `fastapi.ws_heartbeat_interval` 默认 30 秒）。WS 端点为 `/api/v1/pymud/ws`，令牌经查询参数传递。前端可用登录页「连接到远程」或菜单「系统 → 切换后端地址」指定后端 |
| 为什么右侧面板消息偶尔丢失？ | `app_message` 离线缓冲仅在内存中保留，上限 200 条，且只补发给重连后的首个连接 |
| 改了 `fastapi.host` / `port` 没生效？ | 这些字段标注「需重启」，必须重启后端服务才生效 |

## 5. 配置

| 问题 | 回答 |
|---|---|
| 用户配置文件在哪、叫什么？ | 启动目录下按 `pymud.yaml` → `pymud.yml` → `pymud.cfg` → `pymud.json` 顺序查找；没有则用内置基线，首次保存时新建 `pymud.yaml` |
| 为什么我改了 YAML 没生效？ | 确认文件在启动目录且文件名在查找顺序中；确认键写在正确段（如服务器 / 框架配置在 `fastapi:` 下，平铺写顶层会被忽略）；`: 后` 留空格；YAML 不支持算式（大小要写整数）；改的是 `fastapi.*` 则需重启 |
| 配置页保存后何时生效？ | `fastapi.*` 重启后；`persistence.*` / `sessions` / `default` 下次建会话；`preset_servers` 重新拉取即见；`terminal.*` / `client.*` / `network.*` 立即生效并广播；详见 [配置字段速查](reference/settings-schema.md) |
| 如何改监听端口？ | 配置页或 `pymud.yaml` 修改 `fastapi.port`，保存后**重启后端** |
| 如何换终端主题？ | 菜单「视图 → 主题」快速切换，或配置 `terminal.theme`（预设名 / `custom`）；自定义配色见 `terminal.theme_custom`，见 [配置（pymud.yaml）](getting-started/settings.md) |
| 小键盘数字键怎么变成方向键了？ | 基线 `client.frontend.keys.pad_numpad.enabled=true`，小键盘数字区归方向 Pad 映射；想恢复原用途将其设为 `false`，见 [按键绑定](ui/key-bindings.md) |
| 为什么配置页没有 `appinfo` / `default`？ | 这两个段为只读隐藏段，不在配置页显示；`appinfo` 在「关于」面板查看，`default.*` 不允许写入 |

## 6. 变量与持久化

| 问题 | 回答 |
|---|---|
| 变量怎么保存和恢复？ | 运行期变量在会话库（SQLite）中保存快照；`#save` 也只写 SQLite 快照（不再生成 `.mud`）；变量恢复需要 `client.var_autoload=true` 且持久化可用 |
| 为什么重启后变量没恢复？ | 检查 `client.var_autoload` 是否为 `true`、`persistence.enabled` 是否开启、变量是否被 `persistence.variables_exclude` 排除、是否为不可 pickle 的变量（只跳过该变量并告警）。另注意 `globals`、变量历史、运行期对象不会持久化 |
| 旧版的 `save/<会话名>.mud` 会读吗？ | 不会：所有持久化统一到 SQLite，旧 `.mud` 不再写入也不再自动加载；如仍需旧数据请先自行导入/转换 |
| 会话库 `{会话名}.db` 在哪？ | 路径为 `{files_root_dir}/{persistence.dir}/{会话名}.db`（会话名会做清洗，冲突时附加哈希，如 `{slug}-{hash}.db`）；`files_root_dir` 通常为启动目录（需有用户配置文件，否则为 `userscripts_dir()`），默认即 `<files_root_dir>/save/<会话名>.db`；旧 `save/<会话名>/session.db` 自动迁移；可用 [编辑器与 SQLite](ui/editor-and-sqlite.md) 查看 |
| 回放页里没有内容？ | 默认 `persistence.trace_enabled=false`（Trace 不落库）；在配置页开启后再产生的新事件才会入库 |
| 条件命中会进回放吗？ | 默认会：`client.trace_watchers=true` 时命中以 `watcher_fired` 写入 Trace（占用 `seq`、原样记录变量值）；关掉即可不记录 |
| 如何备份 / 迁移数据？ | 备份启动目录下的 `pymud.yaml`，以及 `fastapi.files_root_dir` 下的 `app.db` 与 `save/`（会话 SQLite 库）；恢复时放回同一 `files_root_dir` |

## 7. 脚本与触发

| 问题 | 回答 |
|---|---|
| 脚本放在哪、怎么加载？ | 放在启动目录下（或包中），用 `#load <导入名>` 加载；也可以通过 `default_script` / `chars` 的第三项配置自动加载。见 [第一个脚本](getting-started/first-script.md) |
| 改了脚本代码为什么没生效？ | 用 `#reload <模块名>` 重载；被普通 `import` 进来的依赖模块不会被 `#reload` 重新导入，需重启后端 |
| 触发器为什么没匹配？ | 常见原因：正则使用 `match` 语义（**从行首匹配**，不是任意位置搜索；需要搜索时自行写 `.*` 前缀或用非正则子串模式）；`client.noparser` 前缀 `/` 不解析；`#ignore` 全局忽略；对象 `enabled=false`；多行模式行数不匹配；`raw` 与纯文本选择不对 |
| 为什么后面的触发器没执行？ | 触发器按 `priority` 升序匹配；前一个命中且 `keepEval=false` 会停止后续匹配；需要继续匹配设 `keepEval=true` |
| 别名为什么不生效？ | 别名只匹配**本地输入**（服务器输出走触发器）；处理顺序是命令对象优先、再别名；`#` / `@` / `%` 开头的输入按代码块处理不进入别名匹配；同样受 `priority` 与 `keepEval` 影响 |
| Watcher 为什么不触发 / 等不到？ | 检查条件是否依赖了未声明的变量（`Predicate` / `Custom` 必须写 `keys`）；状态型默认 `RISING`（由假变真才触发一次）；变化型不能进入 `AllOf` / `AnyOf` / `Not`；历史型条件需要历史样本（按需保留，注册不补基准样本） |
| 脚本报错去哪看？ | 终端错误行与 `/replay?src=logs` 服务端日志来源；在方法上加 `@exception` 可捕获并打印异常而不中断后续触发 |
| `SimpleCommand` 的回调怎么写？ | 它是**关键字参数**：`onSuccess(name=..., cmd=..., line="", wildcards=[])`、`onFailure(...)`、`onTimeout(name=..., cmd=..., timeout=...)` |
| 自己写的命令（Command）怎么被触发、怎么调？ | 输入文本匹配它的 `patterns` 即可；脚本里调用用 `await session.cmds.<id>.execute("...")`。详见 [命令对象（Command）](scripting/command.md) |
| `#message` 为什么没反应？ | `#message` / `#mess` 会向所有在线前端弹出模态提示（非阻塞，不写终端 / 历史；无在线前端时不缓存、不补发）。若需要可回看的消息，请用 `session.broadcast(...)` 推送右侧面板或写入终端 |
| `#echo` / `#clear` 怎么用？ | `#echo` 等价 `#test`（模拟收到文本以触发触发器）；`#clear` / `#cls` 清空当前会话终端显示 |

## 8. 回放与日志

| 问题 | 回答 |
|---|---|
| 回放页入口在哪？ | 「系统 → 服务 → 日志回放」，新标签页打开 `/replay`；需登录。见 [日志回放](ui/replay.md) |
| 服务端日志面板是空的？ | 需 `fastapi.log_enabled=true` 且 `fastapi.log_db_enabled=true`（部署基线已开启；只开一个会导致端点 404 或表格为空）；见 [服务端日志](ui/server-logs.md) |
| 删除了回放记录 / 清空库还能恢复吗？ | 不能。清空与按条件删除直接修改会话库，删除前先导出；删除后可用「回收空间」缩小库文件 |
| 页头「回收全部数据库空间」有什么用？ | 对 app.db、独立日志库与全部会话库逐库执行 checkpoint + VACUUM，释放已删除行占用的磁盘空间并展示逐库回收结果 |

## 9. 其它

| 问题 | 回答 |
|---|---|
| 怎么查看版本号？ | 浏览器标签页标题包含后端版本（如 `PYMUD - 0.27.dev+N`）；应用信息在「关于」面板只读展示；`api_version` 与包版本分别管理 |
| PyMUD 使用什么许可证？ | 自 **0.27 版**起采用 **MIT License**（0.27 之前含 0.22.x 仍为 GPL-3.0-or-later）；随包字体、libghostty-vt 与依赖组件保留各自许可证，详见发行包/仓库中的 `LICENSE` 与 `THIRD_PARTY_NOTICES.md` |
| 哪里查所有帮助文档？ | 本文档站首页；会话内也可输入 `#help`（部署默认把 `F2` 绑到 `#help`，直接按 F2 也能调出帮助） |
| 旧的终端客户端脚本还能用吗？ | 大体兼容，但类名、设置写法、`@async_exception`、`status_maker` 等需按 [从旧版迁移](migration/from-0.22.md) 修改 |

## 10. 待补充（需实测 / 核对）

- 反向代理（Nginx / Caddy）完整配置示例与常见 403 / 断连排错步骤需实测后补充。
- 「关于」面板当前展示字段与版本号格式需截图确认。
- 不同浏览器（Safari / Firefox）下小键盘与 F 键绑定的可用性差异需实测。
- 脚本 `#load` 失败的具体错误提示文案需按当前 i18n 版本核对。
