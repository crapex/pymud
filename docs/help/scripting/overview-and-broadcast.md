# 概览、广播、补全与日志

> 会话概览、右侧面板消息广播、输入补全预测、文件日志与异步 HTTP 辅助接口。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- `setOverview`：会话概览字段与默认值合并
- `broadcast`：右侧面板消息与图片
- `getHttpClient`：异步网页/图片抓取
- `setCompletionPredictor`：输入补全与策略三态
- `getLogger` 与 `session.log`
- 常见误区与边界

## 2. 会话概览：`setOverview`

- `session.setOverview(fn)` 只接受 callable；`session.overview_maker` 是**只读属性**（未设置时返回 `lambda: {}`），不要给它赋值。
- 每次生成概览时先构造默认字典，再用 `fn()` 的返回**覆盖同名键**：
  - 默认键：`ID`（取会话变量 `vars.get("id")`）与 `CONNECTED`（当前是否已连接，布尔值）；
  - `fn` 必须返回 `dict`；返回非 dict 或抛异常时记日志并**跳过本次推送**（不打断刷新循环）。
- 与状态面板的关键差异：
  - **没有 maker 门控**：不设置 `setOverview` 也会推送默认的两个键；
  - 有订阅者门控：无人订阅该会话时不重新计算/推送；
  - 刷新周期同样是 `client.refresh_interval`（毫秒，默认 `100`，`0` 关闭）；
  - 去重按整份 dict 的稳定 JSON 比较，任一键变化就推送**整份快照**（无增量值），新订阅建立时补发一次。
- 前端渲染规则：
  - 所有会话概览的键取并集作为表格列，新出现的键追加在列尾；
  - 每个键就是普通一列（值直接显示）；
  - **`CONNECTED` 不显示为列**，只用于决定该行的颜色（连接状态）；
  - 不存在 `summary` 之类的特殊保留键——任何自定义键都会被当作一列渲染。

```python
from pymud import IConfig, Session

class OverviewConfig(IConfig):
    def __init__(self, session: Session, *args, **kwargs):
        super().__init__(session, *args, **kwargs)
        self.session.setOverview(self._overview)

    def _overview(self):
        return {
            "NAME": self.session.vars.get("name", ""),
            "ROOM": self.session.vars.get("room", ""),
            "HP": self.session.vars.get("hp", 0),
        }
        # ID / CONNECTED 会自动提供，无需重复写；写了会覆盖默认值
```

## 3. 右侧面板广播：`broadcast`

```python
session.broadcast(panel, text_message, img_data="")
```

- 向**所有已连接的 Web 端**广播一条应用消息（与会话订阅解耦），显示在名为 `panel` 的右侧面板中。
- 参数：
  - `panel`：面板 id（字符串）；后端不校验其是否存在，前端收到未知 id 会自动动态创建面板；
  - `text_message`：面板消息文本；
  - `img_data`：可选，字符串或字符串列表，内容是 `data:<mime>;base64,...` 形式的数据 URL（可用 `imageToBase64` 生成）。
- 边界与行为：
  - 消息走应用消息事件，**不会写进终端、TraceHistory，也不占用会话 `seq`**；
  - 面板集合初始来自配置项 `client.frontend.right_panels`；
  - 前端最多保留 **8 个面板**（达到上限后新的动态面板不会被创建）；
  - 每个面板本地保留最近 **200 条消息**，超出丢弃最旧；
  - 没有任何 WebSocket 连接时，消息进入 WS 管理层的内存离线缓冲（上限 200 条），首个连接建立时补发。
- 不适合用 `broadcast` 替代日志或调试输出：终端提示请用 `session.info/warning/error(...)`。

## 4. 异步 HTTP 客户端 `getHttpClient`

- `session.getHttpClient()` 返回一个 `HttpClient`，与会话共用同一套网络配置（代理、本地地址），基于异步 HTTP 客户端实现，**不会阻塞事件循环**。
- 使用步骤：
  1. `client = session.getHttpClient()`；
  2. `await client.start()`（未启动调用抓取会抛 `RuntimeError`）；
  3. `html = await client.retrieveWebpage(url)`：仅 HTTP 200 返回文本，其它状态返回 `None`；
     `data, filename = await client.retrieveWebImage(url)`：成功返回图片字节与文件名，否则 `(None, filename)`；
  4. `image_base64 = client.imageToBase64(data, filename)`：生成 `data:<mime>;base64,...`，可直接作为 `broadcast(..., img_data=...)` 的入参；
  5. `await client.close()`（务必用 `try/finally` 关闭）。
- 抓取结果不要直接 `session.writeline`，也不要同步写文件；需要输出时配合 `broadcast` / 变量 / 日志。

## 5. 输入补全：`setCompletionPredictor`

- `session.setCompletionPredictor(predictor)` 只接受 callable；`session.completion_predictor` 是只读属性（未设置时返回 `lambda: []`）。
- 约束（三条都要遵守）：
  - **同步函数**（不能是 `async def`）；
  - **快速纯函数**（不得做重计算或阻塞 IO，它在补全请求路径上被调用）；
  - 只拿到**整行输入字符串**（拿不到光标位置），判断语义请按首词/整行前缀处理。
- 返回形态：
  - 推荐 `CompletionResult`（候选 + 行为策略）；
  - 也可简写为 `list[str]`、`list[dict]`、`list[CompletionItem]`；
  - `CompletionItem` / `CompletionResult` 从 `pymud.models` 导入（不在 `pymud` 顶层导出）。
- 数据结构：
  - `CompletionItem(text, replace_from=0, display=None, source="predict")`：`text` 为选中后写入输入框的文本；`replace_from` 为替换起点（相对输入行起点的下标，`0` 表示整行替换）；`display` 缺省用 `text`；`source` 取 `predict` 或 `history`。
  - `CompletionResult(items, include_history=None, auto_show=None, digit_select=None)`：
    - 三个策略字段都是**三态**（`None` 表示不指定），优先级：预测函数显式值 > `Settings.client.frontend.completion` 配置 > 默认值（默认均为 `true`）；
    - `include_history`：是否并入历史前缀匹配；
    - `auto_show`：前端是否自动弹出候选面板；
    - `digit_select`：数字键 1–9 是否被候选占用。
  - 类方法：
    - `CompletionResult.disabled()`：本次完全禁用（无候选、不并历史、不自动弹、不抢数字键）；
    - `CompletionResult.passive(items, *, include_history=None, auto_show=None)`：候选照给但不抢数字键（`digit_select=False`），面板只作预览。

## 6. 日志：`getLogger` 与 `session.log`

```python
logger = session.getLogger("combat", mode="a", raw=False)  # 本会话命名记录器
logger.enabled = True                                      # 默认关闭，显式启用
logger.log("战斗中：气血低于阈值")
```

- `session.getLogger(name, mode="a", encoding="utf-8", encoding_errors="ignore", raw=False)` 获取或创建**本会话**的 `Logger`；同名 logger 在不同会话中互相独立，不再跨会话共享。
- 命名记录器日志写入**本会话 SQLite 库**（`save/{slug}.db`）的 `logger_logs` 表，不再写 `log/*.log` 文件：
  - `mode="a"`：追加到该 logger 默认流；
  - `mode="w"`：下次启动时清空该 logger 默认流旧记录后再写；
  - `mode="n"`：每次启动生成新的时间标签批次（保留历史批次）。
- 默认 `enabled=False`，调用 `log()` 不会落库；置 `True` 后经会话持久化队列批量写入；关闭置 `False`。
- `raw=False`（默认）在入库前剥离 ANSI 转义；`raw=True` 保留原始文本。`encoding` / `encoding_errors` 仅为兼容参数，不再生效。
- `session.log` 本身是一个以会话名为名称的 `Logger` 对象，**不是方法**；它只作为当前会话运行时 `trace_enabled` 开关（`#log start` / `#log stop`），不写入 `logger_logs`，其 trace 记录在回放页「事件回放」查看。需要文本日志请显式 `getLogger(...)`。
- 持久化关闭时记录器不可用；`#persist off` 总闸会拦截全部写入。完整说明见 [日志与回放](../logging.md)。

## 7. 常见误区与边界

| 误区 | 实际行为 / 处理 |
|---|---|
| 给 `overview_maker` 赋值 / 以为未设 `setOverview` 就没概览 | 只读属性；未设置也会推默认 `ID`、`CONNECTED` |
| 想用 `summary` 之类特殊键做汇总 | 没有特殊键，所有键都会成为概览表中的一列 |
| `broadcast` 发完后在终端里找消息 | 不进终端、不进 Trace、不占 `seq`，只在右侧面板显示 |
| 面板面板数超限 / 消息丢失 | 前端最多 8 个面板，每面板保留最近 200 条；离线缓冲上限 200 条 |
| `HttpClient` 忘了 `start()` / `close()` | 未启动会抛 `RuntimeError`；结束务必 `await client.close()` |
| 把补全预测写成 `async def` 或做网络查询 | 必须是同步快纯函数；耗时查询请提前缓存到变量 |
| `getLogger` 后直接 `log()` 没输出 | 默认 `enabled=False`，需显式置 `True` |
| 默认 `session.log.log()` 没产生 Logger 日志 | 默认会话日志只作 trace 开关，不写入 `logger_logs`；请用命名 Logger |

## 8. 待补充（需实测 / 截图）
- 概览表多列与 `CONNECTED` 行色在亮/暗主题下的截图。
- 右侧面板广播文本 + 图片消息的实际布局，以及超过 8 面板/200 条时的裁剪表现。
- 补全候选 `auto_show` / `digit_select` 三态组合在输入框中的交互录像。
- 日志 `mode="n"` 文件名格式与并发写入的实测。
