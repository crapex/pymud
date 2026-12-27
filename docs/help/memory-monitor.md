# 内存监控调试

> 面向使用者和脚本作者：用 Python 标准库 `tracemalloc` 查看 pymud 后端进程的 Python 内存占用与变化，定位 pymud 本体或自定义脚本中的内存泄漏。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 适用场景与边界

- **作用范围**：整个 pymud 后端进程（进程级，所有会话共享同一份监控状态，不按会话隔离）。
- **能看什么**：Python 对象分配的位置（按文件名 / 行号 / 调用栈聚合）、相对基线的增减、GC 追踪对象数、进程 RSS。
- **看不到什么**：`tracemalloc` 只追踪 Python 层内存分配，不包含 C 扩展 / 原生库分配（如 SQLite、zlib）；前端浏览器的 WASM / Canvas 内存也不在后端进程内。发现 Python 内存未明显增长但进程总内存上涨时，结合 `#mem rss` 与 `#mem status` 判断；GC 对象统计可辅助发现容器 / 任务 / 触发器未释放。
- **开销**：开启监控会增加一定性能开销（分配追踪 + 栈帧记录），`nframe` 越大开销越高；默认关闭，排查完建议 `#mem off` 关闭。输出中的过长路径由前端按终端列宽裁切（保留尾部与行号）。

## 2. 启动方式

| 方式 | 说明 |
|---|---|
| 运行期 `#mem on [nframe]` | 立即开启并建立基线，无需重启；**启动前已分配的内存不会显示**；默认追踪 10 层栈帧。 |
| 配置 `memory.enabled: true` | 进程启动时即开启（能看到启动期分配）；`memory.frames` 为默认栈帧深度（默认 10）；修改后**需重启**生效。 |
| 命令行 `pymud -m` / `--memory` | 强制本次启动开启内存监控，**覆盖** `memory.enabled` 的值（即使配置为 `false` 也开启）。 |

- 多个会话共享同一份监控状态：任一会话执行 `#mem on` / `#mem off` 会影响整个进程。
- 监控已在运行时再次执行 `#mem on` 只会重建基线，**不会**修改已生效的栈帧深度；需要改深度时先 `#mem off` 再 `#mem on <nframe>`。
- 配置页中的 `memory.*` 字段标记「需重启」；详见 [配置说明](getting-started/settings.md) 与 [配置字段速查](reference/settings-schema.md)。

## 3. 命令速查（`#memory` / 别名 `#mem`）

| 写法 | 说明 |
|---|---|
| `#mem` / `#mem top [N]` | 显示当前内存占用最大的 N 个位置（默认 5） |
| `#mem on` / `#mem start [nframe]` | 启动监控并建立基线（默认 10 层栈帧） |
| `#mem off` / `#mem stop` | 关闭监控并清空基线 |
| `#mem diff [N]` | 显示与基线相比**内存增长**最大的 N 个位置（默认 5） |
| `#mem reset` | 把当前快照设为新基线（不改当前内存，只重置对比起点） |
| `#mem filename\|lineno\|traceback` | 切换统计维度：按文件名 / 按行号 / 按完整调用栈 |
| `#mem status` | 显示是否运行、统计维度、栈帧深度、当前 / 峰值 traced 内存、基线时间 |
| `#mem gc` | 执行一次 `gc.collect()`，报告回收对象数与当前 GC 追踪对象总数 |
| `#mem objects [N]` | 按对象类型统计 GC 追踪对象数（默认显示前 20 类） |
| `#mem rss` | 显示进程 RSS（Linux 读取当前 RSS；其他平台用 psutil，缺失时退回 `ru_maxrss` 峰值近似或提示不可用） |
| `#mem sample <command>` | 同步执行一条命令，并对比执行前后的 traced 内存与增长位置（Top 5） |

`#mem` 的交互输出统一通过 `session_view`（payload `kind=memory_report`）推送到前端渲染：

- 只在当前终端显示一次，**不进 TraceHistory、不占 seq、不进回放页、不写入会话库**，也不会挤掉真实 MUD 输出；
- 因此刷新页面、断线重连或事后回看回放页都看不到历史 `#mem` 输出，需要时重新执行命令即可；
- 报告按浏览器当前终端列数排版（窄窗口自动裁切路径与列对齐）；`#mem sample` 的目标命令输出仍走正常命令链路（例如 `#info` / 服务端文本照常进 trace）。

输出中的分配点前缀含义：

| 标签 | 含义 |
|---|---|
| `[pymud]` | pymud 自身源码（`src/pymud`） |
| `[script]` | 用户脚本目录 / 启动目录（`userscripts`、启动目录等） |
| `[stdlib]` | Python 标准库 |
| `[site]` | 第三方包（site-packages） |
| `[other]` | 其他路径或 `<string>` 之类的动态代码 |

统计行格式（前端渲染后的可见文本）：
- 当前占用：`块数 大小 MiB [归属] 文件, Line 行号`；
- 差异对比：`块数(块数变化) 大小(大小变化) [归属] 文件, Line 行号`。

## 4. 定位内存泄漏的推荐流程

1. **建立基线**：`#mem on 10`（想观察启动期分配则用 `memory.enabled: true` 或 `pymud -m` 重启）。
2. **复现可疑操作**：手动执行或让触发器 / 定时器反复触发可疑脚本逻辑，持续一段时间。
3. **看增长位置**：执行 `#mem diff 10`，重点查看 `[script]` 与 `[pymud]` 前缀中 `size_diff` 持续增大的分配点。
4. **重置基线再验证**：执行 `#mem reset` 把当前状态设为新基线，再重复第 2 步；如果某分配点依然持续增长，基本可锁定泄漏来源。
5. **定位对象类型**：如果内存增长难以对应到具体分配点（例如容器 / 闭包保留引用），执行 `#mem gc` 与 `#mem objects 20`，观察对象数（`list` / `dict` / `Task` / `Trigger` / `Watcher` 等）是否只增不减；结合脚本检查是否遗漏取消任务、注销触发器或清理缓存。
6. **单条命令验证**：修完脚本后可用 `#mem sample <command>` 观察单次执行的增量；注意采样是同步口径，只覆盖该命令同步执行期间的分配（异步回调、`#wait` 之后的后续分配不在一次采样区间内），且包含命令输出本身产生的分配，适合做相对比较。`sample` 的目标命令不能包含 `#mem` / `#memory`（防止递归采样或改变监控状态）。
7. **确认未追踪内存**：若 `#mem status` 的 traced 内存稳定但 `#mem rss` 持续上涨，可能是 C 扩展 / 原生库或 SQLite 缓存，需要换排查方向（例如持久化 / 协议层）。Linux 的 RSS 为当前值；非 Linux 或 psutil 不可用时可能显示为峰值近似，属预期行为。

示例（输出数值仅作格式示意）：

```text
> #mem diff 5
================ 内存监控 · 基线对比 Top 5 ================
  12(+12)  1.2 MiB(+1.20 MiB)  [script] my_script.py, Line 42
   3(+3)   0.4 MiB(+0.40 MiB)  [pymud] core/session.py, Line 318
==========================================================
```

## 5. 与其它调试命令的分工

- `#mem`：进程级 Python 内存占用与增长（本页）。
- `#task`：查看当前会话管理的异步任务，排查「忘了取消的任务」。
- `#log` / 回放页：查看会话 trace 与命名 Logger 日志，不做内存统计。
- `#py`：可直接执行 `self.application.memory` 相关 Python 代码，但属调试用且拥有后端进程权限，勿长期写入脚本。

## 6. 相关链接

- [命令参考](commands/index.md)
- [高级与调试](commands/advanced.md)
- [配置（pymud.yaml）](getting-started/settings.md)
- [配置字段速查](reference/settings-schema.md)
