# 状态面板与概览 Schema 速查

> 状态面板协议 v2 的载荷结构、8 种 widget（含 `panel` 分栏容器）、背景色 token、进度条算法、概览与补发规则（脚本作者向）。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

| 类别 | 内容 |
|---|---|
| 传输 | 点键 `session.status` / `session.overview`、刷新周期、增量与补发 |
| 载荷 | `version` / `layout` / `data` 与绑定语法 |
| 语义色 | `tone` 枚举与降级 |
| 背景色 | `background` token 列表、span / panel 两级背景 |
| Widget | `text` / `progress` / `link` / `button` / `break` / `spacer` / `list` / `panel` |
| 布局 | `col` 列对齐（按 layout 作用域）、`panel` 分栏容器、`link` 对象、`list` 子项作用域 |
| 进度算法 | 档位、阈值、叠层、三值形态、宽度与数值显示 |
| 校验降级 | 后端整份跳过 / 字段剔除 / 前端占位态 |
| 概览 | `overview_maker` 与 `session.directions` 等点键 |

## 2. 传输与点键

| 项 | 说明 |
|---|---|
| 通道 | WS 事件帧 `mud.session.event.publish`，事件类型 `session_data`，`raw_data` 为 `{点键: 值}` 的 JSON |
| 状态面板点键 | `session.status` |
| 概览点键 | `session.overview` |
| 方向点键 | `session.directions`（`string[]`，由脚本用 `session.publishSessionData("session.directions", [...])` 发布；空数组 / 非数组时前端隐藏方向 Pad） |
| 通用发布接口 | `session.publishSessionData(key, payload)`：推送一条 `session_data` 事件（不进 Trace、不占 `seq`、不进终端） |
| 刷新周期 | `client.refresh_interval`（毫秒，默认 `100`，`0` = 关闭刷新推送）；仅有订阅者的会话才重算 |
| 订阅补发 | 订阅成功后服务端向该连接单独补发一次 `session.status` 与 `session.overview`（不广播）；`connected` / `directions` 依赖实时推送 |

## 3. 状态面板载荷

| 字段 | 类型 | 出现条件 | 说明 |
|---|---|---|---|
| `version` | `int` | **仅随 `layout` 出现** | 当前值为 `2` |
| `layout` | `array` | layout 变化时（首次 / 布局变了 / 补发） | widget 数组，数组顺序即渲染顺序 |
| `data` | `object` | **每次出现** | 扁平表 `{slot_key: value}`；无数据时为 `{}` |

增量规则：

| 情况 | 载荷 |
|---|---|
| layout 变化 | `{"version": 2, "layout": [...], "data": {...}}` |
| layout 未变、data 变化 | `{"data": {...}}` |
| 两者都未变 | 不推送 |

- 客户端规则：收到 `layout` 重建 UI；只收到 `data` 只更新绑定值。
- `version` 低于最低支持版本（当前为 `2`，含缺失）→ **整条状态丢弃**；高于支持版本 → 尽力渲染已知 widget。
- 没有 layout 生成器 → **完全不推** `session.status`（不推空壳）。

## 4. 数据绑定

| 写法 | 含义 |
|---|---|
| 字面量（如 `100`、`"danger"`） | 固定值 |
| `{"$bind": "key"}` | 运行时从 `data.key` 取值；对象必须**恰好只有 `$bind` 一个键** |

- 解析顺序：`list` 子项模板内先查**当前数组元素**的属性，再回落顶层 `data`。
- 绑定 key 缺失（或解析结果非法）→ 该 widget 进入**占位态**，其余 widget 正常。
- 支持绑定的字段包括 `tone`、`background`（span 级）、`slot` / `max` / `effSlot`、`text` / `command` 等；`col`、`url`、`panel.background` 不支持绑定。
- `data` 值类型：`number` / `string` / `boolean` / `array`（`array` 仅供 `list.items` 绑定）/ Text 对象（仅供 list 元素属性值）。
- 数组元素是**属性对象**（`{"path": "n", "label": "..."}`），属性名与含义由脚本自定，属性值为标量类型。

## 5. 语义色 `tone` 与背景色 `background`

### 5.1 `tone`

| 值 | 语义 |
|---|---|
| `default` | 不额外着色（使用平台默认样式颜色）；注意「未写 `tone`」与显式 `default` 语义不同 |
| `muted` | 次要信息、弱化 |
| `success` | 正常 / 成功 / 健康 |
| `warning` | 警告 / 需注意 |
| `danger` | 危险 / 严重 |
| `accent` | 强调 / 交互提示 |

- `tone` 是语义名，不是色值。
- 文本片段（`text.spans[]`）的 `tone` 支持绑定（`Tone | Bind`）；求值结果不是合法 `Tone`（含 key 缺失）→ 降级为 `muted`。
- 未设置 `tone` 时由所在 widget 决定缺省色。

### 5.2 `background`（协议 v2）

`background` 只接受**主题 token**（不出现 hex / rgb 等自由色值）：

| Token | 含义 |
|---|---|
| `transparent` | 透明，不铺背景 |
| `window` | 主窗口背景 |
| `panel` | 状态面板背景 |
| `term-black` … `term-white` | 8 个终端基本色 |
| `term-bright-black` … `term-bright-white` | 8 个终端亮色 |

- 两级可用位置：
  - **span 级**：`text.spans[].background`（也适用于 Text 对象内的 span），**字面量或 `$bind` 绑定**；绑定缺失或 token 非法 → 按透明处理。
  - **panel 级**：`panel.background`，静态 token（不支持绑定），给整个分栏容器铺底色。
- 边界：ANSI 旁路里的 16 色背景（见 §6.2）只作用于文本片段内，且可被 ANSI 复位码清除；span 显式 `background` 是片段的基底背景。

## 6. 8 种 widget

### 6.1 通用字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | `string` | 必填，8 选 1：`text` / `progress` / `link` / `button` / `break` / `spacer` / `list` / `panel` |
| `id` | `string` | 可选；同一 layout 作用域内唯一（顶层 / 每个 panel 子栏 / list 模板各自作用域）；不得表达 UI 行为 |
| `label` | `string` | 可选；语义标签（无障碍等），不参与视觉渲染（`button` 的 `label` 是按钮文字） |

### 6.2 `text`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `spans` | `array` | 是 | 文本片段序列，**至少 1 个** |
| `id` / `label` / `col` | — | 否 | 见通用字段与 `col` |

Span 字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `text` | `string` | 二选一 | 字面文本 |
| `$bind` | `string` | 二选一 | 绑定到 `data` 的 key；同时给出时 `$bind` 优先 |
| `tone` | `Tone \| Bind` | 否 | 语义色；缺省普通文本色 |
| `background` | `BackgroundToken \| Bind` | 否 | 片段背景 token（§5.2）；缺省继承所在位置背景，非法/缺失按透明 |

- 片段之间不自动插入分隔符；**不允许 HTML**。
- **文本可含 ANSI 颜色码**：
  - 前景：16 基本色（`30`–`37` / `90`–`97`），映射终端主题色板；
  - 背景：16 基本色（`40`–`47` / `100`–`107`），映射终端主题色板；`49` 只复位背景；
  - `0` 同时复位前景与背景，回到该片段的基础色 / 基础背景；`39` 只复位前景；`1` 粗体不影响背景；
  - 256 色（`38;5;n` / `48;5;n`）、真彩色（`38;2;...` / `48;2;...`）与下划线、闪烁等非颜色属性一律剥除。
- 面板换行用 `break`，`text` 里的 `\n` 不是面板换行原语。

### 6.3 `progress`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `slot` | `number \| Bind` | 是 | 当前值 |
| `max` | `number > 0 \| Bind` | 是 | 上限基准 |
| `effSlot` | `number \| Bind` | 否 | 有效上限；**存在即为三值形态** |
| `id` / `label` / `col` | — | 否 | — |
| `width` | `number \| {"flex": N}` | 否 | 绝对宽度（CSS px）或弹性权重；缺省 `120px`；**不支持绑定** |
| `height` | `compact` / `normal` / `large` / number>0 | 否 | 条高：档位或**字高倍数**（`1` = 一字高），缺省 `normal` |
| `showValue` | `boolean` | 否 | 缺省 `true` |
| `displayFormat` | `value` / `percent` | 否 | 缺省 `value` |
| `valuePosition` | `outside` / `inside` | 否 | 数值位置：条右侧（缺省）/ 写在条中间（背景色反色） |
| `thresholds` | `array` | 否 | `[{value, tone}]`，`value ∈ [0,1)` 严格升序 |

### 6.4 `link` / `button`

| widget | 必填字段 | 可选字段 | 说明 |
|---|---|---|---|
| `link` | `text`（`string \| Bind` \| Text 对象）、`link`（Link Object） | `id` / `col` | 呈现为文本流中的可点文字 |
| `button` | `label`（`string \| Bind` \| Text 对象）、`link`（Link Object） | `id` / `col` | 呈现为独立按钮控件 |

- **Text 对象**：`{"type":"text","spans":[...]}`，与 `text` widget 同形的富文本内容值；
  作为内容值时只认 `spans`（`id` / `col` / `label` 无意义）。片段没写 `tone` 时用所在位置的缺省色
  （`link` → accent，`button` → 按钮前景色）；片段可写 `background` 与 ANSI 颜色码。

**Link Object**：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kind` | `string` | 是 | 开放枚举；当前支持 `command` / `url`；未知 `kind` 视为不可点击 |
| `command` | `string \| Bind` | `kind=command` 时必填 | 交给后端执行的命令原文；绑定求值为空或缺失 → 不可点击 |
| `url` | `string` | `kind=url` 时必填 | **只接受字面量**；scheme 仅允许 `http` / `https`，后端与前端各校验一次 |

- 命令型链接上行帧为 `mud.session.link.click`（`{type, session_id, command}`）；URL 型由前端直接打开新标签。
- 设计约束：**没有任意后端回调**；需要点击执行复杂逻辑时，把逻辑注册成命令再用 `command` 链接触发。

### 6.5 `break`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | `"break"` | 是 | 必填 |
| `id` | `string` | 否 | — |

- 语义：**其后出现的 widget 另起一行**。
- 自身不占可见空间、不占间距；连续多个 `break` 产生空行（行数 = `break` 数 + 1）。
- 是面板换行的**唯一原语**；不使用 `col`。

### 6.6 `spacer`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 否 | — |
| `width` | `number >= 0 \| Bind` | 否 | 间隔宽度，单位**标准字符宽**；缺省 `1`；`0` 合法；支持小数 |

- 行内 widget 之间不自动加间距，所有间隔由 `spacer` 显式表达；不使用 `col`。

### 6.7 `list`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `items` | `Bind` | 是 | 指向 `data` 中一个数组的 key |
| `item` | `LayoutItem[]` | 是 | 子项模板数组，**至少 1 项** |
| `id` / `col` | — | 否 | — |
| `separator` | `string` | 否 | 项之间的分隔文本；缺省 `""` |

- 模板内只允许叶子 widget（`text` / `progress` / `link` / `button` / `break` / `spacer`）；**禁止嵌套 `list` 与 `panel`**；模板内**禁止 `col`**；模板内 `id` 只需模板内唯一。
- 空数组渲染零项；`items` 缺失或非数组 → 该 `list` 进入占位态。
- **data 侧的元素属性值可以是 Text 对象**（`{"type":"text","spans":[...]}`）—— 每一行都能有自己的分段着色；
  属性值也可以是含 ANSI 颜色码的字符串（原样透传，客户端解析上色）。

### 6.8 `panel` —— 分栏容器（协议 v2）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `children` | `PanelChild[]` | 是 | 子栏数组，**至少 1 项** |
| `id` | `string` | 否 | 同一 layout 作用域内唯一 |
| `direction` | `"row"` / `"column"` | 否 | 子栏排列方向；缺省 `"row"`（横向分栏） |
| `wrap` | `boolean` | 否 | `row` 方向是否允许换行；缺省 `true` |
| `divider` | `boolean` | 否 | 是否在相邻子栏间画分隔线；缺省 `false` |
| `gap` | `number >= 0` | 否 | 子栏间距，单位**标准字符宽**；缺省 `0` |
| `background` | `BackgroundToken` | 否 | 容器整块背景 token（静态，不支持绑定）；缺省透明 |

**PanelChild 字段**：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `layout` | `LayoutItem[]` | 是 | 该栏的独立 layout（可含任意 widget，含嵌套 `panel`） |
| `id` | `string` | 否 | 同一 panel 内子栏唯一 |
| `width` | `number \| {"flex": N}` | 否 | 栏宽：number = 固定标准字符列数；`{flex:N}` = 弹性权重；缺省 `flex:1` |
| `minWidth` | `number >= 0` | 否 | 最小栏宽（标准字符列数） |

- `panel` 是**块级元素**：独占一行（前后相邻 widget 各起一行），不参与外层行内排列。
- 每个子栏有独立的 layout 作用域：`id` 唯一性、`col` 列游标都在各自作用域内独立判定（`col` 从第 1 列起算）。
- **最大嵌套深度 4**（顶层为 0）；超过上限 → 后端整份 layout 校验失败、整份跳过本次。
- `list` 子项模板内**禁止** `panel`。
- `panel` 自身不使用 `col`；`panel` 没有 `label` 字段（schema 不接受）。
- 前端超过深度上限时渲染 unknown 占位标记。

## 7. 列对齐 `col`

| 项 | 说明 |
|---|---|
| 类型 | `integer >= 1`（1-based 起始字符列位），静态值，**不支持绑定** |
| 可用 widget | 仅 `text` / `progress` / `link` / `button` / `list`；`break` / `spacer` / `panel` 不使用；list 模板内禁止 |
| 作用域 | 每个 layout 作用域（顶层或每个 `panel` 子栏）独立从第 1 列起算 |
| 单位 | 标准字符宽；中日韩全角字符占 2 列 |
| 冲突处理 | 目标列位已被占据时**顺延**到内容之后，不重叠、不回退 |
| 行边界 | 不跨行；`break` 后每行从第 1 列开始 |
| 非法处理 | 只剔除该字段，widget 仍保留渲染 |

## 8. `progress` 渲染算法

### 8.1 档位与选色

| 条件 | 档位 | 填充色 | 叠层色（未填充区） |
|---|---|---|---|
| `0 <= ratio <= 1` | `0` | 阈值选色或第 0 档默认色（绿） | 空管底色 `TRACK` |
| `ratio > 1` | `ceil(ratio) - 1` | 正向环 4 色循环（绿 / 天青 / 蓝 / 紫） | 上一档颜色 |
| `ratio < 0` | `floor(ratio)` | 负向灰 3 档循环 | 下一档灰 |

- 规则解耦：**选色看 `ratio = current / max`**，**填充量看 `divmod(current, max)`**。
- `current == max` 归**第 0 档**、填充 100%。
- 正向环 4 档、负向灰 3 档；档位过高时环回（第 4 档填充色回到绿，靠叠层色仍可区分）。

### 8.2 阈值 `thresholds`

| 项 | 说明 |
|---|---|
| 格式 | `[{"value": 0.33, "tone": "danger"}, {"value": 0.66, "tone": "warning"}]` |
| 约束 | `value ∈ [0,1)`、严格升序（后端校验；不合法 → 整份 layout 跳过本次） |
| 区间 | 左闭右开；N−1 条阈值表达 N 个区间，最高段继承第 0 档默认色 |
| 生效范围 | 仅在 `ratio ∈ [0,1]` 生效；**不作用于叠层色** |
| 渲染 | 命中后整条填充段用该色，不分段 |
| `tone` | 语义色，可为 `default` |

### 8.3 三值形态（`effSlot` 存在）

- 不变式：`0 <= current <= eff <= max`（前端钳制）。
- 条分三段：填充段 `[0, current]`（阈值选色或第 0 档默认色）、可用未用段 `[current, eff]`（空管底色）、受损段 `[eff, max]`（固定红 `DAMAGED`）。
- 三值形态恒为第 0 档，无叠层。

### 8.4 宽度、高度与数值显示

| 项 | 说明 |
|---|---|
| `width` 缺省 | 规范默认 `120px` |
| `{"flex": N}` | 与同行其它 `progress` 按权重分配剩余空间 |
| `height` | 档位名（`compact` 0.35 / `normal` 0.65 / `large` 1.2）或字高倍数（正数）；像素高按当前字号换算 |
| `showValue=false` | 不显示数值文本 |
| `valuePosition=inside` | 数值写在条中间，颜色取背景色反色；条太窄放不下时退回条右侧 |
| `displayFormat` | 二值 `80/100` 或 `80%`；三值 `70/75/100` 或 `70%/75%` |
| 渲染顺序 | `label` → 条 → 数值文本 |
| 原始值 | 数值文本始终显示原始值，不做 mod 折叠 |

## 9. 校验与降级

### 9.1 后端校验（`status_payload`）

| 情况 | 处理 |
|---|---|
| 没有 layout 生成器 | 不推 `session.status` |
| layout 生成器抛异常 / 返回非 list / 同一作用域内重复 id | 记日志，**整份跳过本次**（保留上一份有效内容） |
| `thresholds` 非法（非数组、非数字、越界、非严格升序） | 整份跳过本次 |
| `list` 的 `items` 不是合法 `Bind`、模板非法（空 / 非数组 / 含 `list` 或 `panel` / 模板内重复 id） | 整份跳过本次 |
| `panel` 的 `children` 非数组 / 为空 / 子栏缺合法 `layout` / 同 panel 内重复子栏 id / 嵌套超过 4 层 | 整份跳过本次 |
| link URL scheme 非法或 `url` 非字面量 | `link` / `button` **整条丢弃**；其它类型只摘掉 `link` 字段 |
| 非法 `col`（类型错、`< 1`、widget 不支持、模板内出现） | 只剔除 `col` 字段，widget 保留 |
| data 生成器抛异常或返回非 dict | 跳过本次推送 |

- 链接过滤、`col` 过滤与校验都会**递归进入 `panel` 各子栏**。
- `panel` 子栏 `layout` 的校验口径与顶层一致（`id` 唯一性按作用域分别判定）。
- 后端不做 `background` token 白名单校验：非法 token 由前端按透明处理。

### 9.2 前端兼容降级

| 情况 | 客户端行为 |
|---|---|
| `version` 缺失 | 按 `1` 处理 → 低于最低支持版本 `2` → 丢弃整条状态 |
| `version` 低于最低支持 | 丢弃整条状态 |
| `version` 高于最高支持 | 尽力渲染已知 widget |
| 未知 widget `type` | 跳过并保留占位标记 |
| 未知字段 | 忽略 |
| 未知 `tone`（含绑定缺失） | 降级为 `muted` |
| 未知 `background` token / span 背景绑定缺失 | 按透明处理 |
| 未知 `displayFormat` | 降级为 `value` |
| 未知 `height` / 非正数 | 降级为 `normal` |
| 未知 `link.kind` | 不可点击（保留外观） |
| 绑定 key 缺失 / `max` 值 `<= 0` | 该 widget 占位态，其余正常 |

## 10. 会话概览与 `session.directions`

| 项 | 说明 |
|---|---|
| 默认内容 | `{"ID": session.vars.get("id"), "CONNECTED": session.connected}`（`ID` 缺失为 `null`，不会换成会话名） |
| 合并规则 | `overview_maker()` 返回的 dict `update` 到默认值上，同名键覆盖默认值 |
| 推送门控 | 有订阅者才推；**无 maker 也推默认内容**（与状态面板相反） |
| 去重 | 整份 dict 序列化比较，变化才推整份（无增量） |
| `CONNECTED` | 前端渲染为**整行底色**（在线绿 / 离线灰），不是单元格 |
| maker 异常 / 非 dict | 记日志、跳过本次，不打断刷新循环 |
| `session.directions` | 前端消费的方向码数组；`client.frontend.pad.enabled` 控制方向 Pad 是否显示 |

- 脚本接口：`session.setOverview(fn)`、`session.setStatusLayout(fn)`、`session.setStatusData(fn)`（见 [Session API 速查](session-api.md)）。
- 面向用户的面板说明见 [面板](../ui/panels.md)；脚本接入教程见 [状态面板](../scripting/status-panel.md) 与 [会话概览与右侧面板](../scripting/overview-and-broadcast.md)；方向 Pad 见 [方向 Pad](../ui/direction-pad.md)。

## 11. 最小示例

```python
from pymud import IConfig


class PanelConfig(IConfig):
    def __init__(self, session, *args, **kwargs):
        super().__init__(session, *args, **kwargs)
        self.session.setStatusLayout(self.build_layout)
        self.session.setStatusData(self.build_data)

    def build_layout(self):
        # 固定模板：动态内容一律走 $bind
        return [
            {"type": "text", "spans": [{"text": "HP: "}, {"$bind": "hpText", "tone": {"$bind": "hpTone"}}]},
            {"type": "progress", "id": "hp", "slot": {"$bind": "hp"},
             "max": {"$bind": "hpMax"}, "width": {"flex": 2},
             "thresholds": [{"value": 0.33, "tone": "danger"}]},
            {"type": "break"},
            {"type": "list", "id": "links", "items": {"$bind": "links"},
             "item": [{"type": "link", "text": {"$bind": "label"},
                       "link": {"kind": "command", "command": {"$bind": "path"}}}],
             "separator": " "},
        ]

    def build_data(self):
        hp = self.session.getVariable("hp") or 0
        return {
            "hp": hp,
            "hpMax": self.session.getVariable("hpMax") or 100,
            "hpText": f"{hp}/100",
            "hpTone": "danger" if hp < 30 else "default",
            "links": [],          # 元素形如 {"path": "n", "label": "n: 北"}
        }
```

协议 v2 的 `panel` 分栏与背景色最小片段：

```python
{
    "type": "panel",
    "direction": "row",
    "gap": 1,
    "divider": True,
    "background": "panel",
    "children": [
        {"width": 16, "layout": [
            {"type": "text", "spans": [{"text": "气血", "background": "term-black"}]},
        ]},
        {"width": {"flex": 1}, "layout": [
            {"type": "progress", "slot": {"$bind": "hp"}, "max": {"$bind": "hpMax"}},
        ]},
    ],
}
```

## 12. 待补充（需实测 / 核对）

- `session.directions` 的标准方向码全集已核实：28 项简称（`n/s/e/w`、`ne/nw/se/sw`、`nu/su/eu/wu`、`nwd/swd/ned/sed/neu/seu/nwu/swu`、`ed`、`u/d`、`enter/out`）；前端同时接受对应全称并忽略大小写（如 `southwestup` / `SWU` → `swu`、`up` → `u`），归一化后去重并按简称绘制，标准方向点击发送全称（`enter`/`out` 原样）；非标准码保持原样归入「更多方向」下拉，不画扇区。
- `{"flex": N}` 与固定像素宽度混排时的实际分配比例需在不同窗口宽度下实测。
- 三值形态在 `current > eff` 或 `eff > max` 时前端的钳制结果需截图确认。
- 前端占位态与未知 widget 占位标记的具体视觉表现需补截图。
- `panel` 在窄窗口下的 `wrap` / `minWidth` 折行表现需实测截图。
