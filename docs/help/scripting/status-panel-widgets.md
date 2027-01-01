# 状态面板控件实战

> 八类控件逐个怎么写：每类给出最小示例、渲染效果、实战用法（取自 `newpkuxkx` 脚本）与常见坑。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖
- 一份完整 layout 的骨架（先看清整体，再看每类控件）
- `text`：文字与颜色两个独立绑定
- `progress`：档位色、阈值、数值位置（条内 / 条外）、条高
- `link` / `button`：命令型与 URL 型动作
- `list`：动态条数、作用域、ANSI 原文
- `break` / `spacer` / `col`：排版三件套
- ANSI 旁路与 Text 对象：一段文字多种颜色
- `panel` 分栏容器与背景色 token
- 排错速查

```{tip}
本页讲"怎么写"。协议字段的完整定义见 [状态面板协议速查](../reference/status-panel-schema.md)，
双生成器与推送节奏见 [状态面板](status-panel.md)。
```

## 2. 先看整体：一份真实 layout 的骨架

下面这段取自 `newpkuxkx`（MUD 脚本工程）的 `script/main.py`，是它实际在用的状态面板。
先扫一遍结构，再逐类展开：

```python
def _make_status_layout(self):
    layout = list()

    # 第一行：角色 / 饱食度 / 经验 …（标签 + 值 + 间隔）
    layout.append({"type": "text", "spans": [{"text": "【角色】"}]})
    layout.append({"type": "text", "spans": [{"$bind": "role"}]})
    layout.append({"type": "spacer", "width": 1})
    ...
    layout.append({"type": "break"})          # 换行

    # 第二行：三条进度条
    layout.append({"type": "text", "spans": [{"text": "【精神】"}]})
    layout.append({"type": "progress", "id": "jingBar",
                   "slot": {"$bind": "jing"}, "max": {"$bind": "max_jing"},
                   "height": "large", "valuePosition": "inside",
                   "thresholds": [{"value": 0.33, "tone": "danger"},
                                  {"value": 0.66, "tone": "warning"}]})
    ...
    return layout
```

**三句话说清 layout 的写法**：

1. **layout 是固定模板**：结构只写一次，运行时变化的东西全部放进 data，用 `{"$bind": "key"}` 引用。
2. **顺序即渲染顺序**：面板从上到下、从左到右按数组顺序排；`break` 负责换行。
3. **只有"这块内容在不在"可以写进 layout**：条数会变 → 用 `list`；文字会变 → 用绑定。

```{note}
改动 layout 会让客户端**重建整块面板**；只改 data 则原地更新。刷新周期默认 100 毫秒，
所以 layout 里千万别写 `if` 分支。
```

## 3. `text`：文字与颜色两个独立绑定

**用途**：面板的基本单位。一段文字可以拆成多个**片段（span）**，每个片段单独着色。

```python
{"type": "text", "spans": [{"text": "HP: "}, {"$bind": "hpText", "tone": "danger"}]}
```

| 字段 | 说明 |
|---|---|
| `spans` | 片段数组，**至少 1 个**；片段之间不自动插空格 |
| `text` | 字面文本 |
| `$bind` | 绑定到 data 的 key（与 `text` 二选一，同时给出时 `$bind` 优先） |
| `tone` | 语义色，可写死也可绑定 |
| `background` | 背景色 token（`transparent`/`window`/`panel`/`term-*`），可写死也可绑定；非法/缺失按透明 |

**实战（`newpkuxkx` 的"忙 / 战斗"指示）** —— 文字与颜色**各绑一个 key**：

```python
# layout
layout.append({"type": "text", "spans": [{"$bind": "busyText", "tone": {"$bind": "busyTone"}}]})
layout.append({"type": "text", "spans": [{"$bind": "fightText", "tone": {"$bind": "fightTone"}}]})

# data
if self.session.getVariable("is_busy", False):
    data["busyText"] = "【忙】"
    data["busyTone"] = "warning"
else:
    data["busyText"] = "【不忙】"
    data["busyTone"] = "success"
```

**为什么文字与颜色要分开绑**：客户端不需要"先取文字再猜颜色"的联动逻辑；
状态一变只改 data 的两个字符串，layout 一个字都不用动。

**常用 tone**：`default`（不额外着色）/ `muted`（弱化）/ `success` / `warning` / `danger` / `accent`（强调）。
未写 `tone` 用正文色；写错或绑定结果不是合法语义名 → 降级 `muted`。

**坑**：

- 片段绑定缺失 → 该片段显示 `—`，**其余片段照常显示**（不是整段消失）。
- `spans` 里写 `\n` **不是换行** —— 换行要用 `break` widget。
- 没有 `indicator` 类型（老版本的圆点状态已移除）：要表达状态色就用 `tone`。

## 4. `progress`：数值进度条

**用途**：把"当前值 / 上限"画成一条带颜色的条。

```python
{"type": "progress", "id": "hpBar",
 "slot": {"$bind": "hp"}, "max": {"$bind": "hpMax"},
 "width": {"flex": 1}, "height": "large",
 "showValue": True, "displayFormat": "value"}
```

| 字段 | 说明 |
|---|---|
| `slot` / `max` | **必填**：当前值与上限；都能写字面量或绑定 |
| `effSlot` | 有效上限；**写了就是三值形态**（见下） |
| `width` | 正数（像素）或 `{"flex": N}`（同行弹性权重） |
| `height` | 条高，见 §4.3 |
| `showValue` | 是否显示数值（缺省 `true`） |
| `displayFormat` | `value`（`80/100`）或 `percent`（`80%`） |
| `valuePosition` | 数值位置：`outside`（条右侧，缺省）/ `inside`（写在条中间） |
| `thresholds` | 按比例分档着色：`[{"value": 0.33, "tone": "danger"}, ...]` |

### 4.1 数值写进条中间（`valuePosition: "inside"`）

```python
{"type": "progress", "id": "qiBar", "slot": {"$bind": "qi"}, "max": {"$bind": "max_qi"},
 "height": "large", "valuePosition": "inside"}
```

- 数值**压在条上**，颜色取**背景色反色**（白字 + difference 混合）——
  落在填充段上是填充色反色，落在空轨道上是面板底色反色，**自动跟随主题**。
- **条太窄放不下时，数值自动退回条右侧显示**，不会被藏起来 —— 数值必须始终看得见。
- 内嵌数值的字号不会超过面板正文（数值是面板文字的一部分）。

### 4.2 三值形态（`effSlot`）

声明了 `effSlot` 就是三值形态：条分成三段 —— 当前值填充 / 有效上限未用 / **受损段（红）**。

```python
{"type": "progress", "slot": {"$bind": "hp"}, "max": {"$bind": "hpMax"},
 "effSlot": {"$bind": "effHp"}}
```

不变式 `0 <= current <= eff <= max` 被违反时，该进度条进入**占位态**（空轨道 + 数值位 `—`）。

### 4.3 条高：`height` 是「字高倍数」

`height` 可以写档位名，也可以直接写**倍数**（`1` = 一字高）：

| 写法 | 含义 | 13px 字号下 |
|---|---|---|
| `"compact"` | 0.35 倍字号 | 5px |
| `"normal"` | 0.65 倍字号（缺省） | 8px |
| `"large"` | **1.2 倍字号** | 16px |
| `1.5` | 1.5 倍字号 | 20px |

- **条高随字号缩放**：面板字号跟随「视图 → 字号」（6–20px 可调），条不会在放大字号后变成一条细缝。
- **`large` 高于一字高**：这是"数值写进条里"能读的前提 —— 条比字矮时数值会被裁掉。
- 未知档位 / 非正数 → 降级 `normal`。

### 4.4 实战：六条状态条

`newpkuxkx` 把精神 / 精力 / 食物 / 气血 / 内力 / 饮水画成六条 `large` 档、数值内嵌的条：

```python
layout.append({"type": "text", "spans": [{"text": "【精神】"}]})
layout.append({"type": "progress", "id": "jingBar",
               "slot": {"$bind": "jing"}, "max": {"$bind": "max_jing"},
               "height": "large", "valuePosition": "inside",
               "thresholds": [{"value": 0.33, "tone": "danger"},
                              {"value": 0.66, "tone": "warning"}]})
layout.append({"type": "spacer", "width": 1})
```

`thresholds` 的含义：**低于 33% 红色、33%–66% 黄色、66% 以上绿色**，命中后整条填充段单色。

**坑**：

- `max` 恒为必填；`max <= 0` 或绑定缺失 → 占位态（不是 0）。
- `thresholds` 必须**按 `value` 严格递增**且落在 `[0, 1)`；否则**整份 layout 校验失败**，
  面板保持上一帧不更新（后端日志里能看到原因）。
- `thresholds` 只在 `0 <= ratio <= 1` 生效；超上限时走档位色。

## 5. `link` 与 `button`：可点的入口

两者共用同一个 `link` 动作对象，区别只是外观（link 是文本流的一部分，button 是独立控件）。

```python
{"type": "link", "text": "帮助", "link": {"kind": "command", "command": "help"}}
{"type": "button", "label": "治疗", "link": {"kind": "command", "command": "use antidote"}}
```

| 动作 | 写法 | 说明 |
|---|---|---|
| 命令型 | `{"kind": "command", "command": "..."}` | `command` **支持绑定**（路径类链接随房间变） |
| URL 型 | `{"kind": "url", "url": "https://..."}` | `url` **只接受字面量**，且 scheme 只能是 `http` / `https` |

**为什么 `url` 不放开绑定**：URL 来自不可信输入，scheme 白名单必须由后端在出参处逐条校验；
若 `url` 可绑定，后端在出参时看不到最终值，安全边界就没了。

### 5.1 实战：把状态值做成开关

`newpkuxkx` 把"距上次饱食多久"做成了可点的链接 —— 点一下就发 `fullme` 命令：

```python
# layout：文字用 Text 对象承载，颜色仍由 fullmeTone 决定
layout.append({
    "type": "link",
    "text": {"type": "text", "spans": [{"$bind": "fullme", "tone": {"$bind": "fullmeTone"}}]},
    "link": {"kind": "command", "command": "fullme"},
})
```

```python
# data：状态色随时间走 → 下沉到 data，layout 只留 tone 绑定
fullme = int(self.session.getVariable("%fullme", 0))
delta = time.time() - fullme
data["fullme"] = f"{int(delta // 60)}" if fullme != 0 else "从未"
if fullme == 0:
    data["fullmeTone"] = "danger"
elif delta < 30 * 60:
    data["fullmeTone"] = "success"
elif delta < 60 * 60:
    data["fullmeTone"] = "warning"
else:
    data["fullmeTone"] = "danger"
```

同一个脚本里还有"持续 / 单次"开关（点击发 `job always`），做法完全一样。

### 5.2 实战：绑定到列表项的命令

路径链接的命令就是该项自己的属性：

```python
{
    "type": "list", "id": "pathLinks",
    "items": {"$bind": "links"},
    "item": [{
        "type": "link",
        "text": {"$bind": "label"},
        "link": {"kind": "command", "command": {"$bind": "path"}},
    }],
    "separator": " ",
}
```

绑定在渲染时求值 —— 数据一变，链接指向的命令就跟着变，等价于"点击时取当前值"。

**坑**：

- 命令型链接的 `command` 求值为空或绑定缺失 → 链接**不可点击**（保留外观）。
- URL 型链接的 scheme 非法 → **整条链接被丢弃**（后端出参处过滤）。
- 脚本需要"点击执行复杂逻辑"时，把逻辑注册成一条命令，再用命令型链接指向它。

## 6. `list`：条数会变的内容

**用途**：把"有几条、每条是什么"下沉到 data，layout 只留**子项模板**。

```python
{
    "type": "list", "id": "jobsList",
    "items": {"$bind": "jobs"},
    "item": [{"type": "text", "spans": [{"$bind": "label"}]}],
    "separator": ", ",
}
```

| 字段 | 说明 |
|---|---|
| `items` | **必须是** `{"$bind": "<key>"}`，指向 data 里的一个**数组** |
| `item` | 子项模板（至少 1 个），每个数组元素按它渲染一份 |
| `separator` | 相邻两项之间的分隔文本（缺省空串） |

**作用域**：模板内的绑定先查**当前数组元素的同名属性**，再回落顶层 data。

```python
# data
data["links"] = [{"path": "n", "label": "n: 扬州 客栈(12)"},
                 {"path": "s", "label": "s: 扬州 客栈(13)"}]
```

模板里 `{"$bind": "label"}` 取到的是**当前那一项**的 `label`；当前项没有该属性时才回落顶层。

**坑**：

- `items` 绑定缺失，或值不是数组 → 该 list 进入**占位态**（显示 `—`），其余 widget 照常。
- 数组为空 → 渲染**零项**（不占空间、不留空行）。
- **不支持嵌套 list**（作用域只有一层）；需要分组用 `break` 分行 + 多个平级 list。
- 子项模板内**不能声明 `col`**（模板会渲染多份，列位无意义）。

## 7. `break` / `spacer` / `col`：排版三件套

### 7.1 `break`：换行

```python
layout.append({"type": "break"})
```

- 其后的 widget **另起一行**；`break` 自身不占可见空间。
- 连续多个 `break` → 产生空行。
- **面板换行的唯一原语**：`text` 里的 `\n` 不是换行（它最多让单个 widget 内部折行）。

### 7.2 `spacer`：间隔

```python
layout.append({"type": "spacer", "width": 1})
```

- 渲染成一段**空白**，宽度 = `width` × **1 个标准字符宽**（等宽字体下 1 个英文字母宽）。
- `width` 可绑定；缺省 `1`；`0` 表示不占宽度；允许小数。
- **行内没有任何自动间距** —— 所有间隔都靠 `spacer` 显式表达，单位是字符宽（随字号缩放）。

### 7.3 `col`：列对齐

```python
layout.append({"type": "text", "col": 38, "spans": [{"text": "【精力】"}]})
```

- `col` 是 **1-based 的起始字符列位**（`col: 1` = 行首），单位是标准字符宽（全角字符占 2 列）。
- 只能给 `text` / `progress` / `link` / `button` / `list` 用；`break` / `spacer` / `panel` 不使用；**不支持绑定**。
- **作用域**：顶层与每个 `panel` 子栏各自独立从第 1 列起算；`list` 子项模板内禁止。
- 目标列位已被前面的内容越过 → **顺延**，不重叠、不回退。
- **不跨行**：`break` 之后每行独立从第 1 列开始。

**实战**：`newpkuxkx` 的第二、三行用 `col` 把六条进度条对齐成整齐的三列：

```python
layout.append({"type": "text", "spans": [{"text": "【精神】"}]})          # 第 1 列
layout.append({"type": "progress", "id": "jingBar", ...})
layout.append({"type": "spacer", "width": 1})

layout.append({"type": "text", "col": 38, "spans": [{"text": "【精力】"}]})   # 第 2 列
layout.append({"type": "progress", "id": "jingliBar", ...})
```

## 8. ANSI 旁路：直接透传带色的服务端原文

服务端原文（战斗伤害、装备描述、状态列表）本来就带 ANSI 颜色码。
**文本内容里可以直接写 ANSI**，客户端会解析成不同颜色的片段：

```python
# data：原样透传，不做任何处理
data["buffs"] = [{"label": item} for item in shown]
# shown = ["\x1b[1;36m铜皮铁骨\x1b[2;37;0m", ...]
```

**前景与背景各认 16 基本色**：

- 前景：`30`–`37`（基本色）与 `90`–`97`（亮色）；
- 背景：`40`–`47`（基本色）与 `100`–`107`（亮色）；
- 复位：`0` 同时复位前景与背景，`39` 只复位前景，`49` 只复位背景；复位后回到 span 的基础 `tone` / `background`；
- `1` 粗体只影响前景（按终端惯例升为亮色），不影响背景。

所有颜色映射到终端主题色板 —— 与终端里同色文本一致，换终端主题时面板一起换。
其余一律忽略/剥除：下划线、闪烁、256 色（`38;5;n` / `48;5;n`）、真彩色（`38;2;...` / `48;2;...`）。

**实战（`newpkuxkx` 的任务列表与状态列表）** —— 关键在于**别把颜色剥掉**：

```python
# ✘ 旧写法：用 prompt_toolkit 拆成纯文本，颜色丢了，还把数组拆成一堆单字
data["jobs"] = [{"label": item[1]} for item in to_formatted_text(ANSI(activeJobs))]

# ✔ 新写法：原样带上 ANSI 串
data["jobs"] = [{"label": item} for item in self.session.cmds.jobmanager.activeJobItems]
```

为此 `jobManager` 加了一个**不拼接**的属性（拼接后再切分会弄丢"颜色 ↔ 项"的对应关系）：

```python
@property
def activeJobItems(self):
    """当前可接任务列表（逐项，不拼接）；每项保留 ava_jobs 里的原始 ANSI 颜色串。"""
    jobs = []
    ava_jobs = self.session.vars["ava_jobs"]
    for id in self.jobs:
        job = self.all_jobs[id]
        if isinstance(job, Job):
            jobname = ava_jobs[f"{id}"].name if f"{id}" in ava_jobs else job.JOB_NAME
            jobs.append(f"[{job.JOB_ID}]{jobname}")
    return jobs

@property
def activeJobs(self):
    return ", ".join(self.activeJobItems)
```

**坑**：

- 面板禁止 HTML，ANSI 也**只走文本通道**：OSC 序列（含 OSC 8 超链接）会被整段剥除，
  不会变成协议外的可点元素。
- 语义色的正道仍是 `tone`；ANSI 是给"原文透传"用的旁路，不是样式系统。

## 9. Text 对象：一段文字多段着色

**Text 对象**是与 `text` widget 同形的**内容值**（`{"type":"text","spans":[...]}`），
可以放在"本来只接受纯文本"的位置：

| 位置 | 例子 |
|---|---|
| `link.text` | `{"type":"text","spans":[{"text":"n","tone":"danger"},{"text":" 扬州"}]}` |
| `button.label` | 同上 |
| list 的 **data 侧**元素属性值 | `{"label": {"type":"text","spans":[...]}}` |

**实战（`newpkuxkx` 的链接）** —— 链接文字因此能分段着色，而链接本身只提供"可点"这一层行为：

```python
{
    "type": "link",
    "text": {"type": "text", "spans": [{"$bind": "fullme", "tone": {"$bind": "fullmeTone"}}]},
    "link": {"kind": "command", "command": "fullme"},
}
```

- 作为内容值时**只认 `spans`**：`id` / `col` / `label` 是 widget 层的概念，放进内容里无意义。
- 片段没写 `tone` 时用**所在位置的缺省色**：放在 `link` 里是 accent（链接不能看着像普通文本），
  放在 `button` 里是按钮前景色。
- 片段可写 `background`（背景 token，支持绑定）与 ANSI 颜色码，与普通 span 完全一致。

## 10. `panel` 分栏与背景色

### 10.1 `panel`：把控件放进多栏

`panel` 是**块级容器**（协议 v2）：独占一行，内部按 `direction` 把 `children` 各栏并排或堆叠。
每栏有自己的独立 layout 与独立 `col` 坐标。

```python
layout.append({
    "type": "panel",
    "id": "statusCols",
    "direction": "row",       # 缺省 row；也可 "column" 纵向堆叠
    "wrap": True,             # 缺省 True（row 方向可换行）
    "divider": True,          # 相邻栏之间画分隔线（缺省 False）
    "gap": 1,                 # 栏间距，单位标准字符宽（缺省 0）
    "background": "panel",    # 容器背景 token（静态，可选）
    "children": [
        {"id": "left", "width": 16, "layout": [
            {"type": "text", "spans": [{"text": "角色"}]},
        ]},
        {"id": "mid", "width": {"flex": 1}, "minWidth": 20, "layout": [
            {"type": "progress", "slot": {"$bind": "hp"}, "max": {"$bind": "hpMax"}},
        ]},
        {"id": "right", "layout": [
            {"type": "text", "spans": [{"$bind": "hpText"}]},
        ]},
    ],
})
```

| 字段 | 说明 |
|---|---|
| `direction` | `row`（缺省，横向分栏）或 `column`（纵向堆叠） |
| `wrap` | `row` 方向是否允许换行，缺省 `true` |
| `divider` | 相邻栏之间是否画分隔线，缺省 `false` |
| `gap` | 栏间距（标准字符宽），缺省 `0` |
| `background` | 容器背景 token（静态） |
| `children` | 子栏数组，**至少 1 项**；每栏 `layout` 必填，可选 `id` / `width` / `minWidth` |
| 栏 `width` | 数字 = 固定标准字符列数；`{"flex": N}` = 弹性权重；缺省 `flex: 1` |
| 栏 `minWidth` | 最小栏宽（标准字符列数） |

**限制**：

- 子栏可嵌套 `panel`，最大嵌套深度 **4**（超过后端整份 layout 校验失败）；
- `list` 子项模板内**禁止** `panel`；
- `panel` 自身不使用 `col`，也没有 `label`；
- 各子栏的 `id` 只需在所属 panel 内唯一；`col` 从各栏自己的第 1 列起算。

### 10.2 背景色 `background`

协议 v2 支持 span 与 panel 两级背景，只接受**主题 token**（不允许 hex / rgb）：

| 类别 | 可用 token |
|---|---|
| 语义背景 | `transparent`（透明）、`window`（主窗口背景）、`panel`（面板背景） |
| 终端基本色 | `term-black` / `term-red` / `term-green` / `term-yellow` / `term-blue` / `term-magenta` / `term-cyan` / `term-white` |
| 终端亮色 | `term-bright-black` / `term-bright-red` / `term-bright-green` / `term-bright-yellow` / `term-bright-blue` / `term-bright-magenta` / `term-bright-cyan` / `term-bright-white` |

```python
# span 级：字面量或 $bind，非法/缺失按透明
{"type": "text", "spans": [
    {"text": "警报", "tone": "danger", "background": "term-black"},
    {"$bind": "tagText", "background": {"$bind": "tagBg"}},
]}
```

- span 级 `background` 支持 `$bind` 绑定；求值不是合法 token → 按透明。
- `panel.background` 为静态 token（不支持绑定），整块容器铺底。
- 背景与 `tone` 正交；ANSI 旁路中的 16 色背景也映射同一套 `term-*` 主题变量。

## 11. 排错速查

| 现象 | 原因 | 处理 |
|---|---|---|
| 完全看不到状态栏 | 只注册了 `status_data` | 两个生成器都注册 |
| 改了数据面板不动 | `data_maker` 抛异常 / 返回非 dict | 看会话错误输出，确保返回 dict |
| 面板突然不更新 | layout 校验失败 | 查 `thresholds` 递增、作用域内 `id` 唯一、`items` 是 `{"$bind":...}`、`panel` 子栏合法 |
| 某几项一直显示 `—` | 绑定的 key 在 data 里没有 | 检查 data 键名；缺的是**那一个 widget**，其余正常 |
| 进度条空着、数值是 `—` | `max` 绑定缺失或 `max <= 0` | 检查 `max` 的键名与取值 |
| 数值没进条中间 | 没写 `valuePosition: "inside"`，或条太窄放不下 | 补字段；条太窄时会自动退回条右侧 |
| 文字挤成一团 | 该用 `spacer` 却没加 | 行内没有自动间距，间隔全靠 `spacer`（单位是字符宽） |
| 列表显示的是一堆单字 | 用 `to_formatted_text` 拆过数组 | 数组元素逐项给 label，别先拼再拆 |
| 颜色没出来 | 用的是 256 色 / 真彩色 | 只认 16 基本前景色与背景色；语义色请用 `tone` |
| 背景色没生效 | 写了 hex/rgb 或拼错 token；或绑定值非法 | 改用 `transparent`/`window`/`panel`/`term-*`；检查绑定 key |
| 分栏没生效或整份不更新 | `panel` 缺 `children`、子栏缺 `layout`、超 4 层嵌套或写在 `list` 模板里 | 对照 §10.1 限制修正 |
| 链接点不动 | `command` 绑定缺失，或 `url` 的 scheme 非法 | 命令为空 → 不可点击；URL 非法 → 整条被丢弃 |

## 12. 待补充（需实测 / 截图）
- 八类控件在同一面板里的实拍截图（当前只有总览图 `07-status-panel.png`）。
- `panel` 三栏 / 嵌套 / `wrap` / `divider` 在窄窗口下的渲染实拍。
- `valuePosition: "inside"` 在 `compact` / `normal` 档下的可读性实测。
- ANSI 原文（含 16 色背景）在亮色主题下的对比度实测。
