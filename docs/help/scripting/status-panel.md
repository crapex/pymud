# 状态面板

> 用 layout（结构）+ data（数据）两个生成器驱动终端下方的状态栏：布局尽量固定，数据每次刷新。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- `setStatusLayout` / `setStatusData` 双生成器与注册方式
- layout 各 widget 的字段、列表模板与 `panel` 分栏容器
- `progress` 进度条、`thresholds` 与三值形态
- data 绑定 `$bind`、背景色 token 与占位语义
- 校验降级、刷新与推送节奏
- 旧 `status_maker` 迁移与常见误区

```{tip}
本页讲**机制**（双生成器、绑定、校验、推送节奏）。
八类控件逐个怎么写、每类的实战例子与排错速查，见 [状态面板控件实战](status-panel-widgets.md)。
```

## 2. 最小可用：两个生成器

![状态面板渲染效果（由脚本的 layout / data 生成器驱动）](../_static/screenshots/07-status-panel.png)

- 状态面板由两个**只接受 callable**的方法注册：
  - `session.setStatusLayout(layout_maker)`：返回布局数组（`list[dict]`）；
  - `session.setStatusData(data_maker)`：返回数据表（`dict`）。
- 传方法本身（不要加括号调用）；传入非 callable 会被直接忽略。
- **必须至少有 `layout_maker` 才可能推送**：只设置 `status_data` 而没有 `layout` 不会推送任何状态（`status_payload` 返回 `None`）。
- 旧的单回调 `status_maker` / `setStatusMaker` **已不存在**；一个回调同时返回布局和数据的写法需拆成上面两个生成器。

```python
from pymud import IConfig, Session
class PanelConfig(IConfig):
    def __init__(self, session: Session, *args, **kwargs):
        super().__init__(session, *args, **kwargs)
        self.session.setStatusLayout(self._layout)
        self.session.setStatusData(self._data)

    def _layout(self):
        return [
            {"id": "hp_bar", "type": "progress", "slot": {"$bind": "hp"},
             "max": {"$bind": "hp_max"}, "width": {"flex": 1},
             "height": "compact", "showValue": True},
            {"id": "hp_text", "type": "text",
             "spans": [{"$bind": "hp_info", "tone": {"$bind": "hp_tone"}}]},
        ]

    def _data(self):
        hp = self.session.vars.get("hp", 0)
        return {"hp": hp, "hp_max": 100,
                "hp_info": f"气血 {hp}", "hp_tone": "warning" if hp < 30 else "default"}
```

- 字段级协议见 [状态面板协议速查](../reference/status-panel-schema.md)。

## 3. layout：结构稳定，只放“长什么样”

- 顶层必须是 `list[dict]`；widget 的 `id` 若给出，必须是非空字符串且在**同一 layout 作用域**内唯一（顶层、每个 `panel` 子栏、list 模板各自独立）。
- widget 类型与字段：

| `type` | 用途 | 关键字段 |
|---|---|---|
| `text` | 文本片段 | `label`（可选说明）、`spans`（片段数组，见下） |
| `progress` | 进度条 | `slot`、`max`（必填）；可选 `effSlot`、`width`、`height`、`showValue`、`displayFormat`、`valuePosition`、`thresholds`、`label` |
| `link` | 链接 | `text`（字面量 / `$bind` / Text 对象）、`link` 动作对象 |
| `button` | 按钮 | `label`（字面量 / `$bind` / Text 对象）、`link` 动作对象 |
| `list` | 按数组展开多行 | `items` 绑定数组、`item` 子项模板、可选 `separator` |
| `break` | 换行（切行） | — |
| `spacer` | 空白间隔 | `width`（字符宽，数字或绑定，缺省 1，`0` 表示不占宽） |
| `panel` | 分栏容器（v2） | `children`（必填，每栏独立 `layout`）；可选 `direction` / `wrap` / `divider` / `gap` / `background` |

- `text` 的 `spans` 是片段数组，每个片段为 `{"text": "..."}` 或 `{"$bind": "key"}`，可带 `tone`（字面量或 `$bind` 绑定）与 `background`（背景 token，字面量或 `$bind` 绑定）。同一片段同时给出 `text` 与 `$bind` 时 `$bind` 优先；绑定缺失显示占位符 `—`。
- **文本里可以直接写 ANSI 颜色码**：前景与背景各认 16 基本色（`30`–`37`/`90`–`97` 与 `40`–`47`/`100`–`107`），映射终端主题色板；`0` / `39` / `49` 复位，其余序列（含 256 色与真彩）剥除 —— 适合原样透传服务端带色原文（见 [控件实战](status-panel-widgets.md) §8）。
- **背景色 `background`（协议 v2）**：只接受主题 token —— `transparent` / `window` / `panel` / `term-black` … `term-white` / `term-bright-black` … `term-bright-white`。span 级可写 `background`（支持 `$bind`，非法/缺失按透明），`panel` 级可写 `background`（静态 token）。（见 [控件实战](status-panel-widgets.md) §10）
- **Text 对象**（`{"type":"text","spans":[...]}`）可以放在 `link.text` / `button.label` 以及 list 的 data 侧元素属性值上，让一段文字分段着色（见 [控件实战](status-panel-widgets.md) §9）。
- `link` 动作对象两种形态：
  - `{"kind": "command", "command": "..."}`：`command` 支持绑定；
  - `{"kind": "url", "url": "https://..."}`：`url` **只接受字面量**（不能绑定）。
- 没有 `indicator` 类型；需要表达状态颜色/提示时用 `text` 的 `spans[].tone`。
- `tone` 可选值：`default` / `muted` / `success` / `warning` / `danger` / `accent`；未设置用默认文本色，非法值或绑定结果非法降级 `muted`，绑定键缺失也降级 `muted`。
- **`underlay` 不是 layout 字段**：它是进度条在前端的渲染叠层算法，不需要也不应该在布局里声明。
- `col` 对齐锚点：
  - 必须是 1-based 正整数静态值（`bool` 不算整数，不支持绑定）；
  - 只有 `text` / `progress` / `link` / `button` / `list` 可声明，`break` / `spacer` / `panel` 不使用；
  - **作用域**：每个 layout 作用域（顶层或每个 `panel` 子栏）独立从第 1 列起算；
  - `list` 子项模板内**禁止**声明 `col`；
  - 非法 `col` 只剔除该字段，widget 保留，不作废整份布局。
- `list` 的要点：
  - `items` 必须恰好是绑定对象 `{"$bind": "<key>"}`（只含 `$bind` 一个键，值为非空字符串）；
  - `item` 模板非空、元素为 dict、内部 `id` 在模板内唯一、不得嵌套 `list` 或 `panel`；
  - `separator` 为可选字符串，在相邻两项之间插入分隔文本。
- `panel` 的要点（协议 v2）：
  - `children` 非空，每项形如 `{"id"?: "...", "layout": [...], "width"?: N | {"flex": N}, "minWidth"?: N}`；
  - `direction` 缺省 `row`（横向分栏），可选 `column`（纵向堆叠）；`wrap` 缺省 `true`、`divider` 缺省 `false`、`gap` 缺省 `0`（单位标准字符宽）；
  - `panel` 独占一行（前后相邻 widget 各起一行），自身不使用 `col`；
  - 子栏可嵌套 `panel`，最大嵌套深度 4（顶层为 0），超过则整份 layout 校验失败；`list` 模板内禁止 `panel`。

## 4. progress 进度条与 thresholds

- 必填 `slot` 与 `max`，二者都可以写字面量数字或 `{"$bind": "key"}` 绑定；绑定缺失、非数字或 `max <= 0` → 该进度条进入占位态（显示 `—`）。
- 三值形态：只要 layout 中声明了 `effSlot`（非 `null` 即触发）就进入三值形态，需满足不变式 `0 <= current <= eff <= max`，违反则占位。
- 可选外观字段：
  - `width`：正数（像素）或弹性宽度 `{"flex": N}`；
  - `height`：**字高倍数** —— `compact`（0.35）/ `normal`（0.65，缺省）/ `large`（1.2），或直接写正数（`1.5` = 1.5 倍字号）；像素高由客户端按当前字号换算，条高随字号缩放；
  - `showValue`：是否显示数值（默认 `true`）；
  - `displayFormat`：`value`（如 `30/100` 或 `30/60/100`）或 `percent`（如 `30%`）；
  - `valuePosition`：数值位置 —— `outside`（条右侧，缺省）或 `inside`（写在条中间，颜色取背景色反色；条太窄放不下时自动退回条右侧）；
  - `label`：可选标签；
  - `thresholds`：按比例分档着色。
- `thresholds` 结构：`list[dict]`，每项需含：
  - `value`：数字（`int` / `float`，`bool` 非法），范围 `0 <= value < 1`；
  - `tone`：非空字符串（语义色名）；
  - 数组内按 `value` **严格递增**；
  - 后端校验不通过会导致整份 layout 失败（保留旧布局、跳过本次推送）。

## 5. data 与绑定

- `data_maker` 返回 `dict`（扁平 slot 表）；返回非 dict 或抛异常都会记日志并跳过本次推送，**保留上一次有效帧**。
- 任何需要变化的文字、颜色（`tone`）、进度值、列表内容都放进 `data`，用绑定对象 `{"$bind": "key"}` 引用：
  - 绑定对象必须**恰好只含 `$bind` 一个键**，值为非空字符串；
  - `link` 的 `url` 只接受字面量，不能写绑定。
- 缺失值语义：绑定键在 `data` 中不存在时，该 widget（或该文本片段）进入**占位态**（文本显示 `—`、进度条占位），不影响其它 widget 渲染。
- `list` 子项取值的顺序：先查当前列表元素的同名属性，再回落到顶层 `data`。
- 设计建议：
  - **布局保持固定**：动态文字、颜色、进度、条目数都通过 data 变化；
  - 只有“这块 widget 在不在”的结构性开关才放进 layout；频繁切换 layout 会触发整份重推。

## 6. 校验降级、刷新与推送节奏

- 生成器调用异常 → 记日志，返回 `None`（跳过本次，保留旧值）。
- layout 校验失败（非 `list[dict]`、同一作用域内 `id` 重复、`thresholds` 非法、`list` 的 `items` / `item` 非法、`panel` 的 `children` 非法或嵌套过深等）→ 记日志，整份跳过并保留旧值。
- 链接白名单：`kind == "url"` 且 scheme 不是 `http`/`https` 时，`link` / `button` 整条丢弃，其它类型只摘掉 `link` 字段；校验与过滤会递归进入 `panel` 各子栏与 `list` 模板。
- 未知 widget `type` 后端不作废整份布局，前端渲染占位标记（提示“无法解析的组件”）。
- 协议版本：当前 `version = 2`；`version` 只随 layout 出现，低于 `2`（含缺失）时前端**整条状态丢弃**。
- 刷新由后端刷新循环按 `client.refresh_interval`（毫秒，默认 `100`；`0` 关闭推送）驱动：
  - 会话没有任何状态生成器 → 跳过；
  - 会话当前没有订阅者 → 跳过；
  - layout 与 data 都未变 → 不推送；
  - **layout 变化**（含首次）→ 推送 `{version, layout, data}`；
  - **仅 data 变化** → 只推送 `{data}`；
  - 新订阅建立时会补发一次完整快照。
- 去重按稳定 JSON（键排序）比较，因此 data 键顺序变化不会造成无谓推送。

## 7. 迁移与常见错误

| 现象 | 原因 | 处理 |
|---|---|---|
| 完全看不到状态栏 | 只设了 `status_data`，没设 `status_layout` | 两个生成器都注册 |
| 改了数据但面板不动 | `data_maker` 抛异常或返回非 dict | 查看会话错误输出，确保返回 dict |
| 面板突然不更新 | layout 校验失败（如 `thresholds` 不递增、`id` 重复、`items` 不是 `{"$bind": ...}`） | 对照校验规则修正 layout |
| 文本一直显示 `—` | `spans[].$bind` 的键在 data 中缺失，或 `text`/`$bind` 写法错 | 检查 data 键名，片段用 `spans` |
| 写了 `indicator` / `underlay` | 类型/字段不存在 | 改用 `text` + `spans[].tone`；`underlay` 无需声明 |
| 在模板里写了 `col` 或嵌套 `list` / `panel` | 校验不允许 | 去掉 `col`；列表只支持一层叶子模板 |
| 写了 `panel` 后整份布局不更新 | `children` 为空 / 子栏缺 `layout` / 同 panel 子栏 id 重复 / 嵌套超过 4 层 | 对照 `panel` 校验规则修正 |
| 背景色不生效 | 写了 hex / rgb 等自由色值，或 token 拼错 | 只能用 `transparent` / `window` / `panel` / `term-*` token |
| 用旧 `status_maker` 单回调 | API 已移除 | 拆成 `setStatusLayout` + `setStatusData` |

```{note}
状态面板只负责“会话级状态条”。会话概览（侧栏键值）、右侧面板消息广播与输入补全不在本页范围，见 [概览、广播、补全与日志](overview-and-broadcast.md)。
```

## 8. 待补充（需实测 / 截图）
- 各类 widget（`text`/`progress`/`link`/`button`/`break`/`spacer`/`list`/`panel`）在不同 `status_display` / `status_width` 下的渲染实拍。
- `panel` 横向分栏 / 纵向堆叠、`wrap` / `divider` / `gap` 与嵌套在窄窗口下的渲染实拍。
- `thresholds` 边界值（`0`、接近 `1`）与 `effSlot` 三值形态的实测截图。
- 布局校验失败时后端日志与前端“保持旧帧”的实际表现。
